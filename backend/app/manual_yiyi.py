"""Explicitly confirmed delivery, immediate or scheduled; queries never resubmit."""
import hashlib
import json
from sqlalchemy import select, text
from . import models as m, content
from .audit import record
from .errors import DomainError
from .manual_yiyi_schemas import YiyiAudience, YiyiMemberPage, YiyiReceipt
from .time import now, iso

MISSING_REASON = "成员目录、真实接收范围与服务端发送授权尚未接通；当前灰度C09忽略接收范围并固定测试收件人，不能执行指定成员或全部人员发送"


def capabilities(provider, identity):
    if not provider.connected:
        return {"available": False, "reason": getattr(provider, "reason", MISSING_REASON), "recipientPolicy": "configured"}
    allowed = "fire.content.send" in identity.permissions
    return {"available": allowed, "reason": "" if allowed else "当前账号未获数管映射的邑邑发送权限",
        "recipientPolicy": "configured" if getattr(provider, "configured_recipients", False) else "scoped"}


def require_provider(provider):
    if not provider.connected:
        raise DomainError(503, "manual_yiyi_not_connected", getattr(provider, "reason", MISSING_REASON))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def external_read(call, model):
    try:
        return model.model_validate(call())
    except DomainError:
        raise
    except Exception:
        raise DomainError(503, "manual_yiyi_directory_unavailable", "成员接口不可用或返回不完整，请稍后重新核对") from None


def check_members(members, identity):
    ids = [member.id for member in members]
    if len(set(ids)) != len(ids) or any(member.organization != identity.organization or not member.active for member in members):
        raise DomainError(403, "manual_yiyi_scope_invalid", "成员不属于当前有效授权范围，请重新核对")


def members(provider, identity, keyword, cursor, limit):
    if getattr(provider, "configured_recipients", False):
        raise DomainError(422, "yiyi_members_unsupported", "最新接口不提供前端选人或全员目录")
    require_provider(provider)
    result = external_read(lambda: provider.members(identity, keyword, cursor, limit), YiyiMemberPage)
    check_members(result.items, identity)
    if len(result.items) > limit or result.hasMore and not result.nextCursor:
        raise DomainError(503, "manual_yiyi_directory_invalid", "成员分页结果不完整")
    return result


def resolve(provider, identity, scope, member_ids):
    result = external_read(lambda: provider.resolve(identity, scope, member_ids), YiyiAudience)
    check_members(result.members, identity)
    if scope == "selected" and {member.id for member in result.members} != set(member_ids):
        raise DomainError(403, "manual_yiyi_scope_invalid", "部分所选成员已失效或不在授权范围，请重新选择")
    # Order from directory pages must not affect idempotency or snapshot comparison.
    result.members.sort(key=lambda member: member.id)
    return result


def check_publication(db, identity, article_id, revision, publication_version):
    item = content.get_article(db, article_id, identity.organization)
    if item.withdrawn or item.published_revision != revision or item.publication_version != publication_version:
        raise DomainError(409, "manual_yiyi_publication_changed", "文章未发布或正式版已变化，请刷新文章并重新核对")
    from .weather_content import require_current
    require_current(db, item)
    return item


def counts(audience):
    eligible = sum(member.bound for member in audience.members)
    return {"totalCount": len(audience.members), "eligibleCount": eligible, "unboundCount": len(audience.members) - eligible}


def check_schedule(timestamp):
    if timestamp is not None and timestamp <= now():
        raise DomainError(422, "manual_yiyi_schedule_past", "预约发送时间必须晚于当前时间，请重新核对")


def preview_view(item):
    audience = YiyiAudience.model_validate_json(item.audience)
    return {"id": item.id, "articleId": item.article_id, "title": item.title,
        "publishedRevision": item.published_revision, "publicationVersion": item.publication_version,
        "scope": item.scope, "scopeLabel": audience.scopeLabel, **counts(audience), "expiresAt": iso(item.expires_at),
        "scheduledAt": iso(item.scheduled_at)}


def preview(db, provider, identity, article_id, data, settings=None, identities=None):
    if getattr(provider, "configured_recipients", False):
        from .yiyi_configured_service import preview as configured_preview
        return configured_preview(db, provider, identity, article_id, data, settings, identities)
    require_provider(provider)
    scheduled_at = int(data.scheduledAt.timestamp()) if data.scheduledAt is not None else None
    check_schedule(scheduled_at)
    item = check_publication(db, identity, article_id, data.publishedRevision, data.publicationVersion)
    audience = resolve(provider, identity, data.scope, data.memberIds)
    version = db.get(m.ArticleRevision, (item.id, item.published_revision))
    snapshot = m.ManualYiyiPreview(organization=identity.organization, actor=identity.subject,
        article_id=item.id, published_revision=item.published_revision, publication_version=item.publication_version,
        title=version.title, scope=data.scope, member_ids=json.dumps(sorted(data.memberIds)),
        audience=audience.model_dump_json(), audience_digest=digest(audience.model_dump()), scheduled_at=scheduled_at, expires_at=now() + 300)
    db.add(snapshot)
    db.flush()
    record(db, identity, "manual_yiyi.preview", snapshot.id)
    db.commit()
    return preview_view(snapshot)


def owned_preview(db, identity, preview_id):
    item = db.get(m.ManualYiyiPreview, preview_id)
    if not item or item.organization != identity.organization or item.actor != identity.subject:
        raise DomainError(404, "manual_yiyi_not_found", "发送核对记录不存在")
    return item


def task(db, identity, task_id):
    item = db.get(m.Dispatch, task_id)
    if not item or item.organization != identity.organization or item.created_by != identity.subject or item.mode != "manual-yiyi":
        raise DomainError(404, "manual_yiyi_not_found", "发送任务不存在")
    snapshot = db.scalar(select(m.ManualYiyiPreview).where(m.ManualYiyiPreview.dispatch_id == item.id))
    return item, snapshot


from .weather_content import REASONS as WEATHER_BLOCK_REASONS

BLOCK_REASONS = {
    **WEATHER_BLOCK_REASONS,
    "restored_requires_review": "恢复后的预约已阻断，请核查后重新预约",
    "manual_yiyi_permission_revoked": "维护人员发送权限或所属单位已变化，预约未发送",
    "manual_yiyi_identity_unavailable": "到点无法核验维护人员身份，预约已阻断，请核查后重新预约",
    "manual_yiyi_not_connected": "到点发送接口未接通，预约已阻断，请核查后重新预约",
    "manual_yiyi_directory_unavailable": "到点无法核验成员目录，预约已阻断，请核查后重新预约",
    "manual_yiyi_scope_invalid": "成员已失效或超出授权范围，预约未发送",
    "manual_yiyi_audience_changed": "接收范围或邑邑绑定已变化，预约未发送，请重新核对",
    "manual_yiyi_publication_changed": "文章已撤回或正式版已变化，预约未发送",
    "manual_yiyi_snapshot_invalid": "预约核对记录不完整，预约未发送，请核查",
}


def task_view(db, identity, task_id):
    item, snapshot = task(db, identity, task_id)
    if snapshot.scope == "configured":
        from .yiyi_configured_service import task_view as configured_task
        return configured_task(db, identity, task_id)
    audience = YiyiAudience.model_validate_json(snapshot.audience)
    totals = counts(audience)
    receipt = YiyiReceipt.model_validate_json(snapshot.result) if snapshot.result else None
    # A crashed process leaves its durable claim intact. Never schedule a replay.
    status = "submitting" if item.status == "sending" and now() - item.send_started_at < 90 else "unknown" if item.status == "sending" else item.status
    return {"id": item.id, "articleId": item.article_id, "publishedRevision": item.article_revision,
        "publicationVersion": snapshot.publication_version, "title": snapshot.title, "scopeLabel": audience.scopeLabel,
        **totals, "status": status, "acceptedCount": receipt.acceptedCount if receipt else 0,
        "failedCount": receipt.failedCount if receipt else 0,
        "unknownCount": receipt.unknownCount if receipt else totals["eligibleCount"] if status in {"unknown", "submitting"} else 0,
        "scheduledAt": iso(snapshot.scheduled_at), "startedAt": iso(item.send_started_at),
        "reason": "提交结果待核查，请查询原任务，系统不会自动重新发送" if status == "unknown" else
            BLOCK_REASONS.get(item.reason, "任务已阻断，请核查后重新核对") if status == "blocked" else "",
        "createdAt": iso(item.created_at)}


def validate_receipt(value, eligible):
    result = YiyiReceipt.model_validate(value)
    a, f, u = result.acceptedCount, result.failedCount, result.unknownCount
    if a + f + u != eligible or (result.status == "accepted" and (a != eligible or u or f)) or (result.status == "partial" and not (a and f and not u)) or (result.status == "failed" and f != eligible) or (result.status == "unknown" and not u):
        raise ValueError("inconsistent provider counts")
    return result


def save_result(db, identity, task_id, receipt):
    # A late ambiguous response must not overwrite an already final channel result.
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    item, snapshot = task(db, identity, task_id)
    if item.status in {"accepted", "partial", "failed", "blocked", "cancelled", "scheduled"}:
        return task_view(db, identity, task_id)
    snapshot.result = receipt.model_dump_json()
    item.status, item.submitted_at = receipt.status, now()
    attempt = db.scalar(select(m.DeliveryAttempt).where(m.DeliveryAttempt.dispatch_id == item.id))
    attempt.status, attempt.finished_at, attempt.provider_message_id = receipt.status, now(), receipt.providerTaskId
    record(db, identity, "manual_yiyi.result", item.id)
    db.commit()
    return task_view(db, identity, item.id)


def confirm(db, providers, identity, preview_id, data):
    provider = providers.manual_yiyi
    if getattr(provider, "configured_recipients", False):
        from .yiyi_configured_service import confirm as configured_confirm
        return configured_confirm(db, providers, identity, preview_id, data)
    snapshot = owned_preview(db, identity, preview_id)
    request_digest = digest({"actor": identity.subject, "preview": snapshot.id})
    keyed = db.scalar(select(m.Dispatch).where(m.Dispatch.organization == identity.organization, m.Dispatch.request_key == data.requestKey))
    if keyed and keyed.request_digest != request_digest:
        raise DomainError(409, "manual_yiyi_key_conflict", "确认键已用于其他核对记录")
    if snapshot.dispatch_id:
        return task_view(db, identity, snapshot.dispatch_id)
    require_provider(provider)
    check_schedule(snapshot.scheduled_at)
    if snapshot.expires_at <= now():
        raise DomainError(409, "manual_yiyi_preview_expired", "核对结果已过期，请重新核对接收范围")
    audience = resolve(provider, identity, snapshot.scope, json.loads(snapshot.member_ids))
    if digest(audience.model_dump()) != snapshot.audience_digest:
        raise DomainError(409, "manual_yiyi_audience_changed", "成员范围或邑邑绑定已变化，请重新核对")
    eligible_ids = [member.id for member in audience.members if member.bound]
    if not eligible_ids:
        raise DomainError(422, "manual_yiyi_no_recipients", "没有已绑定邑邑的可发送成员")
    # Source authorization can be revoked during directory I/O; recheck before claiming.
    live = providers.identity.current_identity(identity.subject, identity.organization)
    if live.subject != identity.subject or live.organization != identity.organization or "fire.content.send" not in live.permissions:
        raise DomainError(403, "permission_denied", "当前账号的发送权限已变化")
    # SQLite is the deployed store. Acquire its write lock AFTER directory I/O,
    # then reload all mutable state, so concurrent confirms cannot both submit.
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    snapshot = owned_preview(db, identity, preview_id)
    keyed = db.scalar(select(m.Dispatch).where(m.Dispatch.organization == identity.organization, m.Dispatch.request_key == data.requestKey))
    if keyed and keyed.request_digest != request_digest:
        raise DomainError(409, "manual_yiyi_key_conflict", "确认键已用于其他核对记录")
    if snapshot.dispatch_id:
        return task_view(db, identity, snapshot.dispatch_id)
    if snapshot.expires_at <= now():
        raise DomainError(409, "manual_yiyi_preview_expired", "核对结果已过期，请重新核对")
    check_schedule(snapshot.scheduled_at)
    check_publication(db, identity, snapshot.article_id, snapshot.published_revision, snapshot.publication_version)
    business = {"organization": identity.organization, "article": snapshot.article_id,
        "version": snapshot.publication_version, "recipients": eligible_ids}
    if snapshot.scheduled_at is not None:
        business["scheduledAt"] = snapshot.scheduled_at
    business_key = "manual-yiyi:" + digest(business)
    previous = db.scalar(select(m.Dispatch).where(m.Dispatch.business_key == business_key))
    if previous:
        if previous.created_by != identity.subject:
            raise DomainError(409, "manual_yiyi_already_submitted", "该正式版及相同接收名单已有发送任务，请由原操作人核查")
        return task_view(db, identity, previous.id)
    item = m.Dispatch(organization=identity.organization, article_id=snapshot.article_id,
        article_revision=snapshot.published_revision, business_key=business_key, request_key=data.requestKey,
        request_digest=request_digest, audience_key=snapshot.scope, audience_version=audience.scopeVersion,
        mode="manual-yiyi", scheduled_at=snapshot.scheduled_at if snapshot.scheduled_at is not None else now(),
        status="scheduled" if snapshot.scheduled_at is not None else "sending", created_by=identity.subject,
        send_started_at=None if snapshot.scheduled_at is not None else now())
    db.add(item)
    db.flush()
    snapshot.dispatch_id = item.id
    if snapshot.scheduled_at is not None:
        record(db, identity, "manual_yiyi.schedule", item.id)
        db.commit()
        return task_view(db, identity, item.id)
    db.add(m.DeliveryAttempt(dispatch_id=item.id, attempt_no=1, status="sending"))
    record(db, identity, "manual_yiyi.confirm", item.id)
    db.commit()  # Durable before ANY delivery I/O, including a process crash.
    return submit_claimed(db, provider, live, item.id)


def submit_claimed(db, provider, identity, task_id):
    """Only the caller that atomically claimed sending may enter this function."""
    item, snapshot = task(db, identity, task_id)
    from .weather_content import require_current
    try:
        db.expire_all()
        require_current(db, content.get_article(db, item.article_id, identity.organization))
    except DomainError as error:
        item.status, item.reason = "blocked", error.key
        item.revision += 1
        attempt = db.scalar(select(m.DeliveryAttempt).where(m.DeliveryAttempt.dispatch_id == item.id, m.DeliveryAttempt.attempt_no == 1))
        attempt.status, attempt.finished_at = "blocked", now()
        record(db, identity, "manual_yiyi.block", item.id)
        db.commit()
        return task_view(db, identity, item.id)
    audience = YiyiAudience.model_validate_json(snapshot.audience)
    eligible_ids = [member.id for member in audience.members if member.bound]
    payload = {"articleId": item.article_id, "publishedRevision": item.article_revision,
        "publicationVersion": snapshot.publication_version, "title": snapshot.title,
        "organization": identity.organization, "scopeVersion": audience.scopeVersion, "memberIds": eligible_ids}
    try:
        receipt = validate_receipt(provider.submit(identity, payload, item.id), len(eligible_ids))
    except Exception:
        # The channel might already have accepted the message. Never retry here.
        receipt = YiyiReceipt(status="unknown", acceptedCount=0, failedCount=0, unknownCount=len(eligible_ids))
    return save_result(db, identity, item.id, receipt)


def cancel(db, identity, task_id):
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    item, _ = task(db, identity, task_id)
    if item.status == "cancelled":
        return task_view(db, identity, item.id)
    if item.status != "scheduled":
        raise DomainError(409, "manual_yiyi_not_cancellable", "任务已开始执行或不在待发送状态，不能取消，请查询原任务")
    item.status, item.reason = "cancelled", "cancelled_by_operator"
    item.revision += 1
    # Free this exact appointment for a new explicit confirmation, preserving
    # the cancelled task's request key and snapshot for all duplicate requests.
    item.business_key += ":cancelled:" + item.id
    record(db, identity, "manual_yiyi.cancel", item.id)
    db.commit()
    return task_view(db, identity, item.id)


def refresh(db, provider, identity, task_id):
    item, snapshot = task(db, identity, task_id)
    if snapshot.scope == "configured":
        from . import yiyi_configured_service
        return yiyi_configured_service.refresh(db, provider, identity, task_id)
    if item.status not in {"unknown", "sending"}:
        return task_view(db, identity, item.id)
    if item.status == "sending" and now() - item.send_started_at < 90:
        return task_view(db, identity, item.id)
    require_provider(provider)
    attempt = db.scalar(select(m.DeliveryAttempt).where(m.DeliveryAttempt.dispatch_id == item.id))
    try:
        value = provider.query(identity, item.id, attempt.provider_message_id)
        receipt = validate_receipt(value, counts(YiyiAudience.model_validate_json(snapshot.audience))["eligibleCount"]) if value is not None else None
    except Exception:
        receipt = None
    if receipt:
        return save_result(db, identity, item.id, receipt)
    return task_view(db, identity, item.id)
