"""Draft revisions and four publication transitions. No content delivery side effects."""
from html.parser import HTMLParser
from html import escape, unescape
import hashlib
import json
import re
import nh3
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy import update, select, func, text
from . import models as m
from .errors import DomainError, conflict, not_found
from .audit import record
from .time import now, iso
from .cos_images import permanent_image_url

MEDIA = re.compile(r"^/api/fire/(?:admin/v1/article-media|media)/([a-f0-9]{32})$")
IMAGE_SRC = re.compile(r'(<img\b[^>]*?\ssrc=")([^"]*)(")')


class MediaParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.kinds = {}

    def handle_starttag(self, tag, attrs):
        if tag not in {"img", "video"}:
            return
        match = MEDIA.fullmatch(dict(attrs).get("src", ""))
        if not match:
            raise DomainError(422, "invalid_media", "正文媒体必须使用本后台已上传文件")
        media_id = match.group(1)
        self.ids.add(media_id)
        self.kinds.setdefault(media_id, set()).add(tag)

    handle_startendtag = handle_starttag


def sanitize(db, organization, html):
    clean = nh3.clean(html, tags={"p", "br", "h2", "h3", "strong", "b", "em", "i", "ul", "ol", "li", "blockquote", "a", "img", "video"},
        attributes={"a": {"href", "title"}, "img": {"src", "alt", "title"}, "video": {"src"}},
        url_schemes={"https"}, link_rel="noopener noreferrer")
    clean = re.sub(r"<video\b", '<video controls preload="metadata" playsinline', clean)
    from .yiyi_content import validate_single_attachment
    validate_single_attachment(clean)
    def owned_image(match):
        src = unescape(match[2])
        if not permanent_image_url(src):
            return match[0]
        # 仅接受本单位成功上传登记的地址。修订仍保存媒体 ID，沿用撤回、备份和邑邑附件校验。
        media_id = db.scalar(select(m.Media.id).where(m.Media.organization == organization,
            m.Media.purpose == "article", m.Media.media_type == "image/png", m.Media.perm_url == src)
            .order_by(m.Media.created_at, m.Media.id).limit(1))
        if media_id is None:
            raise DomainError(422, "invalid_media", "图片未在当前单位上传登记")
        return match[1] + "/api/fire/media/" + media_id + match[3]
    clean = IMAGE_SRC.sub(owned_image, clean)
    parser = MediaParser()
    parser.feed(clean)
    for media_id in parser.ids:
        media = db.get(m.Media, media_id)
        if not media or media.organization != organization or media.purpose != "article":
            raise DomainError(422, "invalid_media", "媒体不存在或无权引用")
        if any(media.media_type != ("video/mp4" if kind == "video" else "image/png") for kind in parser.kinds[media_id]):
            raise DomainError(422, "invalid_media", "正文媒体类型与文件不符")
    return re.sub(r'/api/fire/admin/v1/article-media/([a-f0-9]{32})', r'/api/fire/media/\1', clean), sorted(parser.ids)


def get_article(db, article_id, organization):
    item = db.get(m.Article, article_id)
    if not item or item.organization != organization:
        not_found()
    return item


def view(db, article, published=False):
    revision = article.published_revision if published else article.revision
    if revision is None or (published and article.withdrawn):
        not_found()
    version = db.get(m.ArticleRevision, (article.id, revision))
    def display_image(match):
        reference = MEDIA.fullmatch(match[2])
        image = db.get(m.Media, reference[1]) if reference else None
        if image and image.organization == article.organization and image.perm_url:
            return match[1] + escape(image.perm_url, quote=True) + match[3]
        return match[0]
    html = IMAGE_SRC.sub(display_image, version.content)
    return {"id": article.id, "title": version.title, "summary": version.summary, "content": html,
        "kind": article.kind, "revision": revision, "publishedRevision": article.published_revision,
        "publishedAt": iso(article.published_at), "publicationBatch": article.publication_batch,
        "publicationVersion": article.publication_version, "scheduledAt": iso(article.scheduled_at),
        "publicationReason": article.publication_reason,
        "status": "published" if article.published_revision is not None and not article.withdrawn else "scheduled" if article.scheduled_at is not None else "draft"}


def create(db, identity, data, creation_key=None):
    html, media_ids = sanitize(db, identity.organization, data.content)
    if creation_key is None:
        item = m.Article(organization=identity.organization, kind=data.kind)
        db.add(item)
        db.flush()
    else:
        # 同一单位、账号和创建编号只对应一篇文章。用主键原子占位，让并发重试也只能创建一次。
        scope = json.dumps(["draft-create-v1", identity.organization, identity.subject, creation_key])
        article_id = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:32]
        inserted = db.execute(insert(m.Article).values(id=article_id, organization=identity.organization,
            kind=data.kind).on_conflict_do_nothing(index_elements=["id"])).rowcount
        item = db.get(m.Article, article_id)
        if not inserted:
            first = db.get(m.ArticleRevision, (article_id, 1))
            if (item.organization == identity.organization and first and first.author == identity.subject
                    and item.publication_version == 1 and item.revision == 1 and item.kind == data.kind
                    and (first.title, first.summary, first.content) == (data.title, data.summary, html)):
                return item
            raise DomainError(409, "draft_already_created", "这次创建已生成文章，请核对内容列表后从原文章继续编辑")
    db.add(m.ArticleRevision(article_id=item.id, revision=1, title=data.title, summary=data.summary,
        content=html, media_ids=json.dumps(media_ids), author=identity.subject))
    record(db, identity, "article.create", item.id)
    db.flush()
    return item


def save(db, identity, article_id, data):
    item = get_article(db, article_id, identity.organization)
    if item.published_revision is not None or item.scheduled_at is not None:
        raise DomainError(409, "article_not_draft", "请先撤回发布或取消预约，再编辑草稿")
    html, media_ids = sanitize(db, identity.organization, data.content)
    changed = db.execute(update(m.Article).where(m.Article.id == item.id, m.Article.revision == data.revision,
        m.Article.publication_version == data.publicationVersion, m.Article.published_revision.is_(None), m.Article.scheduled_at.is_(None))
        .values(revision=data.revision + 1, publication_version=data.publicationVersion + 1, publication_reason="", kind=data.kind)).rowcount
    if not changed:
        conflict()
    db.add(m.ArticleRevision(article_id=item.id, revision=data.revision + 1, title=data.title, summary=data.summary,
        content=html, media_ids=json.dumps(media_ids), author=identity.subject))
    record(db, identity, "article.save", item.id)
    db.flush()
    db.refresh(item)
    return item


def require_media(db, settings, item, revision):
    from .weather_content import require_current
    require_current(db, item)
    version = db.get(m.ArticleRevision, (item.id, revision))
    if not version or not version.title.strip() or not version.content.strip():
        raise DomainError(422, "invalid_publication", "请先保存完整标题与正文")
    from .yiyi_content import NotificationText, normalize_text, validate_notification
    parser = NotificationText()
    parser.feed(version.content)
    # 只在判空时忽略零宽连接符，保留正文中消防员等 Emoji 的原始组合。
    body = normalize_text("".join(parser.parts)).replace("\u200c", "").replace("\u200d", "").strip()
    if not body and not parser.attachments:
        raise DomainError(422, "invalid_publication", "正文不能为空，请填写文字或上传图片/视频")
    validate_notification(version.title, version.content)
    for media_id in json.loads(version.media_ids):
        media = db.get(m.Media, media_id)
        if (not media or media.organization != item.organization or media.purpose != "article"
                or (not media.perm_url and not (settings.media_dir / media.storage_key).is_file())):
            raise DomainError(409, "publication_media_unavailable", "正文媒体不可用，请核查后重新发布")
        if media.media_type == "image/png" and not media.perm_url and (settings.media_dir / media.storage_key).stat().st_size > 5 * 1024 * 1024:
            raise DomainError(422, "yiyi_image_too_large", "最新接口要求正文图片不超过5MB，请重新上传压缩后的图片")


def check_version(item, data):
    if item.revision != data.revision or item.publication_version != data.publicationVersion:
        conflict()


def finish_pending(db, article_id, status, reason):
    db.execute(update(m.PublicationJob).where(m.PublicationJob.article_id == article_id, m.PublicationJob.status == "scheduled")
        .values(status=status, reason=reason, finished_at=now()))


def publish(db, settings, identity, article_id, data):
    # publication_order 是全库唯一序号；先取得 SQLite 写锁，避免两个并发发布同时读到同一个 MAX。
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    item = get_article(db, article_id, identity.organization)
    check_version(item, data)
    if item.published_revision is not None:
        raise DomainError(409, "already_published", "内容已发布，请先撤回后编辑")
    require_media(db, settings, item, data.revision)
    order = (db.scalar(select(func.max(m.Article.publication_order))) or 0) + 1
    changed = db.execute(update(m.Article).where(m.Article.id == item.id, m.Article.revision == data.revision,
        m.Article.publication_version == data.publicationVersion, m.Article.published_revision.is_(None))
        .values(published_revision=data.revision, published_at=now(), withdrawn=False, publication_order=order,
            publication_version=data.publicationVersion + 1, scheduled_at=None, scheduled_revision=None, publication_reason="")).rowcount
    if not changed:
        conflict()
    from .weather_content import require_current
    require_current(db, item)  # Recheck after the version CAS holds the SQLite write lock.
    finish_pending(db, item.id, "cancelled", "published_immediately")
    db.add(m.PublicationJob(organization=item.organization, article_id=item.id, article_revision=data.revision,
        publication_version=data.publicationVersion + 1, scheduled_at=now(), created_by=identity.subject,
        status="published", finished_at=now()))
    record(db, identity, "article.publish", item.id)
    db.flush()
    db.refresh(item)
    return item


def schedule(db, settings, identity, article_id, data):
    item = get_article(db, article_id, identity.organization)
    check_version(item, data)
    if item.published_revision is not None or item.scheduled_at is not None:
        raise DomainError(409, "article_not_draft", "请先撤回或取消原预约")
    target = int(data.scheduledAt.timestamp())
    if target <= now():
        raise DomainError(422, "schedule_in_past", "预约发布时间必须晚于服务器当前时间")
    require_media(db, settings, item, data.revision)
    changed = db.execute(update(m.Article).where(m.Article.id == item.id, m.Article.revision == data.revision,
        m.Article.publication_version == data.publicationVersion, m.Article.published_revision.is_(None), m.Article.scheduled_at.is_(None))
        .values(publication_version=data.publicationVersion + 1, scheduled_at=target, scheduled_revision=data.revision,
            publication_reason="", withdrawn=False)).rowcount
    if not changed:
        conflict()
    from .weather_content import require_current
    require_current(db, item)  # Recheck after the version CAS holds the SQLite write lock.
    db.add(m.PublicationJob(organization=item.organization, article_id=item.id, article_revision=data.revision,
        publication_version=data.publicationVersion + 1, scheduled_at=target, created_by=identity.subject, status="scheduled"))
    record(db, identity, "article.schedule", item.id)
    db.flush()
    db.refresh(item)
    return item


def cancel(db, identity, article_id, data):
    item = get_article(db, article_id, identity.organization)
    changed = db.execute(update(m.Article).where(m.Article.id == item.id, m.Article.revision == data.revision,
        m.Article.publication_version == data.publicationVersion, m.Article.scheduled_at.is_not(None), m.Article.published_revision.is_(None))
        .values(publication_version=data.publicationVersion + 1, scheduled_at=None, scheduled_revision=None, publication_reason="")).rowcount
    if not changed:
        conflict()
    finish_pending(db, item.id, "cancelled", "administrator_cancelled")
    record(db, identity, "article.cancel_publication", item.id)
    db.flush()
    db.refresh(item)
    return item


def withdraw(db, identity, article_id, data):
    item = get_article(db, article_id, identity.organization)
    check_version(item, data)
    if item.published_revision is None:
        raise DomainError(409, "article_not_published", "内容尚未发布，请刷新状态")
    published = db.get(m.ArticleRevision, (item.id, item.published_revision))
    next_revision = item.revision + 1
    changed = db.execute(update(m.Article).where(m.Article.id == item.id, m.Article.revision == data.revision,
        m.Article.publication_version == data.publicationVersion, m.Article.published_revision == item.published_revision)
        .values(revision=next_revision, publication_version=data.publicationVersion + 1, published_revision=None,
            published_at=None, scheduled_at=None, scheduled_revision=None, publication_reason="", withdrawn=False)).rowcount
    if not changed:
        conflict()
    db.add(m.ArticleRevision(article_id=item.id, revision=next_revision, title=published.title, summary=published.summary,
        content=published.content, media_ids=published.media_ids, author=identity.subject))
    finish_pending(db, item.id, "cancelled", "publication_withdrawn")
    record(db, identity, "article.withdraw_to_draft", item.id)
    db.flush()
    db.refresh(item)
    return item
