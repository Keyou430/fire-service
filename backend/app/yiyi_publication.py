"""自动同步本地正式版；只准备发送，不调用通知接口。"""
import json
import re
from urllib.parse import urlsplit
from sqlalchemy import select, text
from . import models as m, manual_yiyi as manual
from .audit import record
from .errors import DomainError
from .time import now
from .yiyi_content import content_fingerprint, export_draft, validate_notification, delivery_details, video_link_document, uploaded_video_url

# 覆盖草稿写入和等待上游响应的时限，避免大附件上传期间被并发请求接管。
LEASE_SECONDS = 300


def mismatch():
    raise DomainError(502, "yiyi_sync_mismatch", "上游读回内容与正式版不一致，已停止发布或绑定；未发送通知")


def positive(value):
    return type(value) is int and value > 0


def markup(html, *, media_placeholder=False):
    if not isinstance(html, str):
        mismatch()
    if media_placeholder:
        def source(match):
            value = match.group(2)
            if not (value.startswith("data:") or value.startswith("/api/fire/")):
                try:
                    url = urlsplit(value)
                    if url.scheme != "https" or not url.hostname or url.username or url.password:
                        mismatch()
                except ValueError:
                    mismatch()
            return match.group(1) + "__owned_media__" + match.group(3)
        html = re.sub(r'(\bsrc=")([^"]*)(")', source, html)
    # 上游Jsoup会在br后插入换行缩进；发送稿已按行去空白，只忽略该格式化前缀。
    html = re.sub(r"(<br\s*/?>)\s+", r"\1", html, flags=re.I)
    return re.sub(r">\s+<", "><", html).strip()


def draft_snapshot(remote, expected, fixed_promo, expected_revision=None):
    draft = remote.get("draft")
    if (not isinstance(draft, dict) or type(remote.get("fixedPromo")) is not bool
            or remote["fixedPromo"] != fixed_promo):
        mismatch()
    revision = draft.get("draftRevision")
    if not positive(revision) or expected_revision is not None and revision != expected_revision:
        mismatch()
    if (draft.get("title") != expected["title"] or draft.get("coverUrl") != ""
            or draft.get("linkUrl") != "" or draft.get("images") != []):
        mismatch()
    summary = draft.get("summary")
    if not isinstance(summary, str):
        mismatch()
    if expected["summary"]:
        if summary != expected["summary"]:
            mismatch()
    elif summary and (not isinstance(draft.get("bodyText"), str) or not draft["bodyText"].startswith(summary)):
        mismatch()
    html = draft.get("bodyHtml")
    validate_notification(expected["title"], html if isinstance(html, str) else "")
    if markup(html, media_placeholder=True) != markup(expected["body_html"], media_placeholder=True):
        mismatch()
    # 转换后的实际媒体URL只从已核对草稿取值，正式版不能再次放宽为占位符。
    if any(not value.startswith("https://") for value in re.findall(r'\bsrc="([^"]*)"', html)):
        mismatch()
    return {"title": draft["title"], "summary": summary, "bodyHtml": markup(html),
            "coverUrl": "", "linkUrl": "", "fixedPromo": fixed_promo}


def published_revision(remote, snapshot, expected_revision=None):
    published = remote.get("published")
    if (remote.get("status") != "published" or remote.get("fixedPromo") != snapshot["fixedPromo"]
            or not isinstance(published, dict)):
        mismatch()
    revision = published.get("articleRevision")
    if not positive(revision) or expected_revision is not None and revision != expected_revision:
        mismatch()
    if any(published.get(key) != snapshot[key] for key in ("title", "summary", "coverUrl", "linkUrl")):
        mismatch()
    if published.get("images", []) != [] or markup(published.get("bodyHtml")) != snapshot["bodyHtml"]:
        mismatch()
    return revision


def row_for(db, provider, identity, article_id):
    origin = getattr(provider.client, "origin", None)
    if not origin:
        return None
    return db.scalar(select(m.YiyiPublication).where(m.YiyiPublication.organization == identity.organization,
        m.YiyiPublication.article_id == article_id, m.YiyiPublication.origin == origin))


def binding_value(row):
    return {"localArticleId": row.article_id, "organization": row.organization,
        "publishedRevision": row.published_revision, "publicationVersion": row.publication_version,
        "contentSha256": row.content_sha256, "contentId": row.content_id, "articleRevision": row.article_revision}


def matches(row, item, version):
    return (row.published_revision == item.published_revision and row.publication_version == item.publication_version
        and row.content_sha256 == content_fingerprint(version.title, version.summary, version.content))


def stored_binding(db, provider, identity, item, version):
    row = row_for(db, provider, identity, item.id)
    if row is None:
        return None
    if row.phase == "verified" and matches(row, item, version):
        return binding_value(row)
    # 有持久记录时，旧静态绑定不能绕过同步中或未知状态。
    raise DomainError(409, "yiyi_publication_unbound", "当前正式版需要同步核验，请点击同步并核对发送内容")


def notification_details(db, provider, identity, item, version):
    details = delivery_details(version.title, version.content)
    if details["attachmentType"] != "video":
        return details
    row = row_for(db, provider, identity, item.id)
    if row is None or row.phase != "verified" or not matches(row, item, version):
        raise DomainError(409, "yiyi_preview_format_changed", "视频发送方式已变化，请重新同步核对视频网址")
    snapshot = json.loads(row.snapshot or "{}")
    if snapshot.get("deliveryFormat") != "video_link":
        raise DomainError(409, "yiyi_preview_format_changed", "旧视频卡片核对结果已失效，请重新同步为视频网址")
    document = video_link_document(version.title, version.content, snapshot.get("videoUrl"))
    if snapshot.get("title") != document["title"] or markup(snapshot.get("bodyHtml")) != markup(document["bodyHtml"]):
        mismatch()
    return {key: document[key] for key in ("notificationText", "attachmentType", "messageCount", "deliveryFormat")}


def ensure_binding(db, settings, provider, identities, identity, article_id, data):
    from .yiyi_fixed import PublishedBinding
    if identity.organization != provider.organization:
        raise DomainError(403, "yiyi_organization_denied", "当前单位未配置该邑邑渠道")
    item = manual.check_publication(db, identity, article_id, data.publishedRevision, data.publicationVersion)
    version = db.get(m.ArticleRevision, (article_id, item.published_revision))
    validate_notification(version.title, version.content)
    is_video = delivery_details(version.title, version.content)["attachmentType"] == "video"
    try:
        binding = provider.binding(identity, item, version, db=db)
        row = row_for(db, provider, identity, article_id) if is_video else None
        if is_video and (row is None or json.loads(row.snapshot or "{}").get("deliveryFormat") != "video_link"):
            raise DomainError(409, "yiyi_publication_unbound", "视频通知须重新同步为普通网址后才能确认")
        return binding
    except DomainError as error:
        if error.key != "yiyi_publication_unbound":
            raise
        if settings is None or identities is None or not all(hasattr(provider.client, key) for key in ("origin", "create_draft", "read_content")):
            raise
    expected = export_draft(db, settings, identity, version)
    fixed_promo = item.kind == "notice"
    expected["fixed_promo"] = fixed_promo
    fingerprint = content_fingerprint(version.title, version.summary, version.content)
    owner = m.uid()

    def live_check():
        db.expire_all()
        live = identities.current_identity(identity.subject, identity.organization)
        if (live.subject != identity.subject or live.organization != identity.organization
                or not {"fire.content.publish", "fire.content.send"}.issubset(live.permissions)):
            raise DomainError(403, "permission_denied", "同步上游正式版需要当前有效的发布和发送权限")
        current = manual.check_publication(db, live, article_id, data.publishedRevision, data.publicationVersion)
        current_version = db.get(m.ArticleRevision, (article_id, current.published_revision))
        if content_fingerprint(current_version.title, current_version.summary, current_version.content) != fingerprint:
            raise DomainError(409, "yiyi_sync_changed", "同步期间正式版内容已变化，请刷新后重新核对")

    # 领取单文章同步权；每次出站前提交阶段，网络期间不持SQLite写锁。
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    live_check()
    row = row_for(db, provider, identity, article_id)
    if row and row.lease_until > now():
        raise DomainError(409, "yiyi_sync_busy", "该文章正在同步核验，请稍后再核对；不会重复创建或发送")
    if row and row.phase == "creating" and not row.content_id:
        raise DomainError(409, "yiyi_sync_unknown", "上游新建请求结果未知且未返回内容ID，已阻止重复新建；请维护人员核查该次请求，未发送通知")
    changed_target = row is not None and not matches(row, item, version)
    if row is None:
        prior = next((value for value in reversed(provider.bindings) if value.localArticleId == article_id), None)
        row = m.YiyiPublication(organization=identity.organization, article_id=article_id,
            origin=provider.client.origin, published_revision=data.publishedRevision,
            publication_version=data.publicationVersion, content_sha256=fingerprint,
            content_id=prior.contentId if prior else None, phase="new")
        db.add(row)
    elif changed_target and row.phase not in {"saving", "publishing", "uploading_video"}:
        row.published_revision, row.publication_version = data.publishedRevision, data.publicationVersion
        row.content_sha256, row.snapshot, row.article_revision, row.phase = fingerprint, "", None, "new"
        row.prior_article_revision = None
    if row.phase == "verified":
        db.commit()
        return binding_value(row)
    row.owner, row.lease_until, row.updated_at = owner, now() + LEASE_SECONDS, now()
    db.flush()
    row_id = row.id
    record(db, identity, "yiyi.sync.claim", row_id)
    db.commit()

    def checkpoint(phase=None, **values):
        db.rollback()
        db.execute(text("BEGIN IMMEDIATE"))
        db.expire_all()
        current = db.get(m.YiyiPublication, row_id)
        if current.owner != owner:
            raise DomainError(409, "yiyi_sync_busy", "同步任务已由其他请求接管，请重新核对")
        live_check()
        if phase:
            current.phase = phase
        for key, value in values.items():
            setattr(current, key, value)
        current.updated_at, current.lease_until, current.error_code = now(), now() + LEASE_SECONDS, ""
        db.commit()
        return current

    pending_write = None
    video_url = None
    try:
        if not row.content_id:
            row = checkpoint("creating")
            pending_write = "create"
            result = provider.client.create_draft(title=expected["title"], fixed_promo=fixed_promo)
            pending_write = None
            content_id, revision = result.get("id"), result.get("draftRevision")
            if not isinstance(content_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", content_id) is None:
                raise DomainError(502, "yiyi_sync_unknown", "上游新建响应未返回有效内容ID，已停止；未发送通知")
            # ID先落盘，即使本地被撤回，也不能丢掉已创建的远端映射。
            db.rollback()
            db.execute(text("BEGIN IMMEDIATE"))
            db.expire_all()
            row = db.get(m.YiyiPublication, row_id)
            if row.owner != owner:
                raise DomainError(409, "yiyi_sync_busy", "同步任务已变化，请重新核对")
            row.content_id, row.phase = content_id, "created"
            row.draft_revision = revision if positive(revision) else None
            db.commit()

        row = checkpoint()
        remote = provider.client.read_content(row.content_id)
        if remote.get("id") != row.content_id:
            mismatch()
        if changed_target and row.phase in {"saving", "publishing", "uploading_video"}:
            # 新正式版不能覆盖尚未核实的旧出站阶段；先只读消除旧操作的不确定性。
            if row.phase in {"saving", "uploading_video"}:
                previous_draft = remote.get("draft")
                if (not isinstance(previous_draft, dict) or not positive(previous_draft.get("draftRevision"))
                        or row.draft_revision is None or previous_draft["draftRevision"] <= row.draft_revision):
                    raise DomainError(409, "yiyi_sync_unknown", "旧版保存结果尚未确认，已暂停新版同步；未重复保存或发送")
            else:
                previous_revision = published_revision(remote, json.loads(row.snapshot), row.article_revision)
                if row.prior_article_revision is None or previous_revision <= row.prior_article_revision:
                    raise DomainError(409, "yiyi_sync_unknown", "旧版发布结果尚未确认，已暂停新版同步；未重复发布或发送")
            row = checkpoint("new", published_revision=data.publishedRevision,
                publication_version=data.publicationVersion, content_sha256=fingerprint,
                snapshot="", article_revision=None, prior_article_revision=None)
        if is_video:
            # 先上传取得正式媒体URL，再把通知副本保存为纯文字；阶段分开落盘，超时不盲目重复写入。
            if row.phase not in {"uploading_video", "video_uploaded", "saving", "saved", "publishing"}:
                draft = remote.get("draft")
                if not isinstance(draft, dict) or not positive(draft.get("draftRevision")):
                    mismatch()
                row = checkpoint("uploading_video", draft_revision=draft["draftRevision"], snapshot="")
                pending_write = "video_upload"
                saved = provider.client.save_draft(row.content_id, draft_revision=row.draft_revision, **expected)
                pending_write = None
                uploaded_revision = saved.get("draftRevision")
                if not positive(uploaded_revision):
                    raise DomainError(502, "yiyi_sync_unknown", "视频上传版本尚未确认，请稍后核对；未发送通知")
                remote = provider.client.read_content(row.content_id)
                if remote.get("id") != row.content_id:
                    mismatch()
                uploaded = draft_snapshot(remote, expected, fixed_promo, uploaded_revision)
                video_url = uploaded_video_url(uploaded)
                row = checkpoint("video_uploaded", draft_revision=uploaded_revision,
                    snapshot=json.dumps({"videoUrl": video_url}, ensure_ascii=False))
            elif row.phase == "uploading_video":
                draft = remote.get("draft")
                if (not isinstance(draft, dict) or not positive(draft.get("draftRevision"))
                        or row.draft_revision is None or draft["draftRevision"] <= row.draft_revision):
                    raise DomainError(409, "yiyi_sync_unknown", "原视频上传结果尚未确认，请稍后核对；未重复上传或发送")
                uploaded = draft_snapshot(remote, expected, fixed_promo)
                video_url = uploaded_video_url(uploaded)
                row = checkpoint("video_uploaded", draft_revision=draft["draftRevision"],
                    snapshot=json.dumps({"videoUrl": video_url}, ensure_ascii=False))
            else:
                video_url = json.loads(row.snapshot or "{}").get("videoUrl")
                if row.phase == "video_uploaded":
                    uploaded = draft_snapshot(remote, expected, fixed_promo, row.draft_revision)
                    if uploaded_video_url(uploaded) != video_url:
                        mismatch()
            document = video_link_document(version.title, version.content, video_url)
            expected = {**expected, "body_html": document["bodyHtml"]}

        def final_snapshot(remote, expected, fixed_promo, expected_revision=None):
            snapshot = draft_snapshot(remote, expected, fixed_promo, expected_revision)
            if is_video:
                snapshot.update(videoUrl=video_url, deliveryFormat="video_link")
            return snapshot

        if row.phase in {"saving", "saved", "publishing"}:
            snapshot = final_snapshot(remote, expected, fixed_promo,
                row.draft_revision if row.phase in {"saved", "publishing"} else None)
            if row.phase == "saving":
                draft_revision = remote["draft"]["draftRevision"]
                if row.draft_revision is not None and draft_revision <= row.draft_revision:
                    raise DomainError(409, "yiyi_sync_unknown", "上游保存结果尚不能确认，请稍后核对；未重复保存或发送")
                row = checkpoint("saved", draft_revision=draft_revision, snapshot=json.dumps(snapshot, ensure_ascii=False))
            elif json.loads(row.snapshot) != snapshot:
                mismatch()
            if row.phase == "publishing":
                revision = published_revision(remote, snapshot, row.article_revision)
                if row.prior_article_revision is None or revision <= row.prior_article_revision:
                    raise DomainError(409, "yiyi_sync_unknown", "上游发布版本尚未推进，请稍后核对；未重复发布或发送")
                row = checkpoint("verified", article_revision=revision)
                row.owner, row.lease_until = "", 0
                record(db, identity, "yiyi.sync.verified", row_id)
                db.commit()
                return binding_value(row)
        else:
            draft = remote.get("draft")
            if not isinstance(draft, dict) or not positive(draft.get("draftRevision")):
                mismatch()
            row = checkpoint("saving", draft_revision=draft["draftRevision"])
            pending_write = "save"
            saved = provider.client.save_draft(row.content_id, draft_revision=row.draft_revision, **expected)
            pending_write = None
            saved_revision = saved.get("draftRevision")
            if not positive(saved_revision):
                raise DomainError(502, "yiyi_sync_unknown", "上游草稿版本返回不完整，请重新核对以恢复；未发送通知")
            row = checkpoint()
            remote = provider.client.read_content(row.content_id)
            if remote.get("id") != row.content_id:
                mismatch()
            snapshot = final_snapshot(remote, expected, fixed_promo, saved_revision)
            row = checkpoint("saved", draft_revision=saved_revision, snapshot=json.dumps(snapshot, ensure_ascii=False))
        previous_published = remote.get("published")
        prior_revision = previous_published.get("articleRevision") if isinstance(previous_published, dict) else 0
        if type(prior_revision) is not int or prior_revision < 0:
            mismatch()
        row = checkpoint("publishing", article_revision=None, prior_article_revision=prior_revision)
        pending_write = "publish"
        published = provider.client.publish(row.content_id, draft_revision=row.draft_revision)
        pending_write = None
        revision = published.get("articleRevision")
        if not positive(revision):
            raise DomainError(502, "yiyi_sync_unknown", "上游发布版本返回不完整，请重新核对以恢复；未发送通知")
        row = checkpoint(article_revision=revision)
        remote = provider.client.read_content(row.content_id)
        if remote.get("id") != row.content_id:
            mismatch()
        snapshot = json.loads(row.snapshot)
        if final_snapshot(remote, expected, fixed_promo, row.draft_revision) != snapshot:
            mismatch()
        revision = published_revision(remote, snapshot, revision)
        if revision <= row.prior_article_revision:
            mismatch()
        row = checkpoint("verified", article_revision=revision)
        row.owner, row.lease_until = "", 0
        record(db, identity, "yiyi.sync.verified", row_id)
        db.commit()
        return PublishedBinding.model_validate(binding_value(row)).model_dump()
    except Exception as error:
        db.rollback()
        db.execute(text("BEGIN IMMEDIATE"))
        db.expire_all()
        current = db.get(m.YiyiPublication, row_id)
        if current.owner == owner:
            current.owner, current.lease_until, current.updated_at = "", 0, now()
            from .yiyi_upstream import YiyiRejected
            if isinstance(error, YiyiRejected) and pending_write:
                current.phase = {"create": "new", "video_upload": "created", "save": "video_uploaded" if is_video else "created", "publish": "saved"}[pending_write]
            current.error_code = error.key if isinstance(error, DomainError) else "yiyi_sync_unknown"
            record(db, identity, "yiyi.sync.interrupted", row_id)
            db.commit()
        if isinstance(error, DomainError):
            raise
        raise DomainError(502, "yiyi_sync_unknown", "上游同步结果暂未确认，状态已保存，请重新核对以恢复；未发送通知") from None
