"""Durable human confirmation for the documented immediate/configured endpoint."""
import json
from sqlalchemy import select, text
from . import models as m, manual_yiyi as manual
from .audit import record
from .errors import DomainError
from .time import now, iso
from .yiyi_content import delivery_details
from .yiyi_diagnostics import diagnostic, delivery_diagnostic, YiyiRequestError

LABEL = "由上游后端 fire.module.yiyi-accts 配置；发送前无法查询人数或名单"


def preview_view(snapshot):
    value = json.loads(snapshot.audience)
    return {"id": snapshot.id, "articleId": snapshot.article_id, "title": snapshot.title,
        "publishedRevision": snapshot.published_revision, "publicationVersion": snapshot.publication_version,
        "scope": "configured", "scopeLabel": LABEL, "totalCount": None, "eligibleCount": None,
        "unboundCount": None, "expiresAt": iso(snapshot.expires_at), "scheduledAt": None,
        "textCodePoints": value["textCodePoints"],
        **{key: value.get(key) for key in ("notificationText", "attachmentType", "messageCount", "deliveryFormat")}}


def preview(db, provider, identity, article_id, data, settings=None, identities=None):
    manual.require_provider(provider)
    if data.scope != "configured" or data.memberIds or data.scheduledAt is not None:
        raise DomainError(422, "yiyi_immediate_configured_only", "最新接口不支持指定成员、全员选择或预约发送")
    item = manual.check_publication(db, identity, article_id, data.publishedRevision, data.publicationVersion)
    version = db.get(m.ArticleRevision, (item.id, item.published_revision))
    details = delivery_details(version.title, version.content)
    from .yiyi_publication import ensure_binding
    binding = ensure_binding(db, settings, provider, identities, identity, article_id, data)
    db.expire_all()
    item = manual.check_publication(db, identity, article_id, data.publishedRevision, data.publicationVersion)
    version = db.get(m.ArticleRevision, (item.id, item.published_revision))
    from .yiyi_publication import notification_details
    details = notification_details(db, provider, identity, item, version)
    points = len(details["notificationText"])
    snapshot = m.ManualYiyiPreview(organization=identity.organization, actor=identity.subject,
        article_id=item.id, published_revision=item.published_revision, publication_version=item.publication_version,
        title=version.title, scope="configured", member_ids="[]", audience=json.dumps({"binding": binding,
        "textCodePoints": points, "upstreamOrigin": getattr(provider.client, "origin", None),
        "credentialFingerprint": getattr(provider.client, "credential_fingerprint", None), **details}, ensure_ascii=False), audience_digest=manual.digest(binding), scheduled_at=None,
        expires_at=now() + 300)
    db.add(snapshot)
    db.flush()
    record(db, identity, "manual_yiyi.preview", snapshot.id)
    db.commit()
    return preview_view(snapshot)


def unknown(task_id=None):
    return {"status": "unknown", "acceptedCount": 0, "failedCount": 0, "unknownCount": 0,
        "providerTaskId": task_id, "notifyAccounts": None, "notifyOk": None, "notifyFail": None,
        "deliveryMayBePartial": True, "diagnostics": []}


def receipt(value):
    task_id = value.get("taskId") if isinstance(value, dict) else None
    task_id = task_id if isinstance(task_id, str) and 0 < len(task_id) <= 200 else None
    result = unknown(task_id)
    result["diagnostics"] = [delivery_diagnostic(value)]
    if not task_id:
        return result
    # done 仅表示至少一人完整成功；名单必须无重复且完整分区，缺回执不能补造成功。
    targets, ok, failed = (value.get(key) for key in ("notifyAccounts", "notifyOk", "notifyFail"))
    if not all(isinstance(items, list) and all(isinstance(account, str) and account.strip() and len(account) <= 200 for account in items)
               for items in (targets, ok, failed)):
        return result
    if (not targets or len(targets) != len(set(targets)) or len(ok + failed) != len(set(ok + failed))
            or set(ok + failed) != set(targets) or type(value.get("audienceCount")) is not int
            or value["audienceCount"] != len(targets)):
        return result
    remote = value.get("status")
    if not ((remote == "done" and ok) or (remote == "failed" and not ok)):
        return result
    result.update(status="accepted" if not failed else "partial" if ok else "failed", acceptedCount=len(ok),
        failedCount=len(failed), unknownCount=0, notifyAccounts=targets, notifyOk=ok, notifyFail=failed,
        deliveryMayBePartial=bool(failed), diagnostics=[delivery_diagnostic(value, complete=True)] if failed else [])
    return result


def task_view(db, identity, task_id):
    item, snapshot = manual.task(db, identity, task_id)
    value = json.loads(snapshot.result) if snapshot.result else unknown()
    status = "submitting" if item.status == "sending" and now() - item.send_started_at < 90 else "unknown" if item.status == "sending" else item.status
    targets = value.get("notifyAccounts")
    reason = ("未获得完整回执，可能已部分送达；可查询原上游任务，不能据此直接重发" if status in {"unknown", "submitting"}
        else "部分或全部账号未完整发送成功，失败账号也可能已收到部分消息；不要直接重发" if status in {"partial", "failed"}
        else "发布版本或发送权限已变化，未执行发送" if status == "blocked" else "上游报告全部账号完整发送成功，不代表已读")
    evidence = value.get("diagnostics") or ([delivery_diagnostic({}, source="local", complete=status in {"partial", "failed"})]
        if status in {"unknown", "partial", "failed"} else [])
    return {"id": item.id, "articleId": item.article_id, "publishedRevision": item.article_revision,
        "publicationVersion": snapshot.publication_version, "title": snapshot.title, "scopeLabel": LABEL,
        "totalCount": len(targets) if targets is not None else None, "eligibleCount": None, "unboundCount": None,
        "status": status, "acceptedCount": value["acceptedCount"], "failedCount": value["failedCount"],
        "unknownCount": value["unknownCount"], "scheduledAt": None, "startedAt": iso(item.send_started_at),
        "reason": reason, "createdAt": iso(item.created_at), "providerTaskId": value.get("providerTaskId"),
        "notifyAccounts": targets, "notifyOk": value.get("notifyOk"), "notifyFail": value.get("notifyFail"),
        "deliveryMayBePartial": value.get("deliveryMayBePartial", True), "upstreamQueryAvailable": True,
        "diagnostics": evidence, "lastQueriedAt": value.get("lastQueriedAt"), "upstreamStatus": value.get("upstreamStatus"),
        "deliveryFormat": json.loads(snapshot.audience).get("deliveryFormat")}


def confirm(db, providers, identity, preview_id, data):
    provider = providers.manual_yiyi
    snapshot = manual.owned_preview(db, identity, preview_id)
    if snapshot.scope != "configured":
        raise DomainError(409, "yiyi_legacy_preview", "旧接收范围核对记录不可按最新接口发送，请重新核对")
    request_digest = manual.digest({"actor": identity.subject, "preview": snapshot.id})
    # SQLite 写锁内领取确认，防止双击/并发生成两次出站；外部发送前必须先提交记录。
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    snapshot = manual.owned_preview(db, identity, preview_id)
    keyed = db.scalar(select(m.Dispatch).where(m.Dispatch.organization == identity.organization,
        m.Dispatch.request_key == data.requestKey))
    if keyed and keyed.request_digest != request_digest:
        raise DomainError(409, "manual_yiyi_key_conflict", "确认键已用于其他核对记录")
    if snapshot.dispatch_id:
        return task_view(db, identity, snapshot.dispatch_id)
    manual.require_provider(provider)
    if snapshot.expires_at <= now():
        raise DomainError(409, "manual_yiyi_preview_expired", "发送核对已过期，请重新核对")
    live = providers.identity.current_identity(identity.subject, identity.organization)
    if live.subject != identity.subject or live.organization != identity.organization or "fire.content.send" not in live.permissions:
        raise DomainError(403, "permission_denied", "发送权限已变化")
    article = manual.check_publication(db, live, snapshot.article_id, snapshot.published_revision, snapshot.publication_version)
    version = db.get(m.ArticleRevision, (article.id, article.published_revision))
    from .yiyi_publication import notification_details
    details = notification_details(db, provider, live, article, version)
    reviewed = json.loads(snapshot.audience)
    if any(reviewed.get(key) != value for key, value in details.items()):
        raise DomainError(409, "yiyi_preview_format_changed", "发送排版或消息条数核对记录已变化，请重新同步核对后确认")
    binding = provider.binding(live, article, version, db=db)
    if manual.digest(binding) != snapshot.audience_digest:
        raise DomainError(409, "yiyi_binding_changed", "上游正式版绑定已变化，请重新核对")
    business_key = "configured-yiyi:" + manual.digest({"organization": live.organization, "preview": snapshot.id})
    # 失败也可能已部分送达，不能通过新建预览、换一个幂等键绕过原任务核查。
    incomplete = db.scalar(select(m.Dispatch).join(m.ManualYiyiPreview, m.ManualYiyiPreview.dispatch_id == m.Dispatch.id).where(
        m.Dispatch.organization == live.organization, m.Dispatch.article_id == article.id,
        m.Dispatch.audience_key == "configured", m.Dispatch.status.in_(["sending", "unknown", "partial", "failed"]),
        m.ManualYiyiPreview.publication_version == article.publication_version).order_by(m.Dispatch.created_at.desc()))
    if incomplete:
        if incomplete.created_by != live.subject:
            raise DomainError(409, "yiyi_previous_incomplete", "该正式版存在待核查或不完整发送，请由原操作人核查，不得换键重发")
        db.rollback()
        return task_view(db, live, incomplete.id)
    previous = db.scalar(select(m.Dispatch).where(m.Dispatch.business_key == business_key))
    if previous:
        if previous.created_by != live.subject:
            raise DomainError(409, "manual_yiyi_already_submitted", "该正式版已有发送任务，请由原操作人核查")
        db.rollback()
        return task_view(db, live, previous.id)
    item = m.Dispatch(organization=live.organization, article_id=article.id, article_revision=article.published_revision,
        business_key=business_key, request_key=data.requestKey, request_digest=request_digest, audience_key="configured",
        audience_version=manual.digest(binding), mode="manual-yiyi", scheduled_at=now(), status="sending",
        created_by=live.subject, send_started_at=now())
    db.add(item)
    db.flush()
    snapshot.dispatch_id = item.id
    db.add(m.DeliveryAttempt(dispatch_id=item.id, attempt_no=1, status="sending"))
    record(db, live, "manual_yiyi.confirm", item.id)
    dispatch_id = item.id
    db.commit()  # 先落盘再发送：进程崩溃或网络超时后仍保留同一任务，绝不自动重发。
    try:
        db.expire_all()
        manual.check_publication(db, live, snapshot.article_id, snapshot.published_revision, snapshot.publication_version)
    except DomainError:
        status = "blocked"
        value = unknown()
    else:
        try:
            value = receipt(provider.send(live, binding, dispatch_id))
        except YiyiRequestError as error:
            value = unknown()
            value["diagnostics"] = [error.diagnostic]
        except Exception as error:
            value = unknown()
            code = "yiyi_read_timeout" if isinstance(error, TimeoutError) else "yiyi_unexpected_error"
            value["diagnostics"] = [diagnostic(code, source="local", stage="send")]
        status = value["status"]
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    item, snapshot = manual.task(db, live, dispatch_id)
    item.status = status
    if status == "blocked":
        item.reason = "manual_yiyi_publication_changed"
    snapshot.result = json.dumps(value, ensure_ascii=False)
    item.submitted_at = now()
    attempt = db.scalar(select(m.DeliveryAttempt).where(m.DeliveryAttempt.dispatch_id == item.id))
    attempt.status, attempt.finished_at, attempt.provider_message_id = item.status, now(), value["providerTaskId"]
    record(db, live, "manual_yiyi.result", item.id)
    db.commit()
    return task_view(db, live, item.id)


def refresh(db, provider, identity, task_id):
    """查询原上游任务，持久化证据；任何分支都不创建发送任务或调用send。"""
    item, snapshot = manual.task(db, identity, task_id)
    if item.status in {"blocked", "cancelled", "scheduled"} or (item.status == "sending" and now() - item.send_started_at < 90):
        return task_view(db, identity, task_id)
    original = snapshot.result
    value = json.loads(original) if original else unknown()
    upstream_id = value.get("providerTaskId")
    audience = json.loads(snapshot.audience)
    binding = audience["binding"]
    local_status = item.status
    query_evidence = []
    updates = {}
    next_status = None
    # 外部查询期间释放读事务；返回后重读原记录，防止覆盖并发确认或较新的查询结果。
    db.rollback()
    try:
        if not upstream_id:
            query_evidence = [diagnostic("yiyi_query_task_id_missing", source="query", stage="query")]
        elif not getattr(provider, "connected", False):
            query_evidence = [diagnostic("yiyi_query_unavailable", source="query", stage="query")]
        elif audience.get("credentialFingerprint") and audience["credentialFingerprint"] != getattr(provider.client, "credential_fingerprint", None):
            query_evidence = [diagnostic("yiyi_query_credential_changed", source="query", stage="query")]
        elif audience.get("upstreamOrigin") and audience["upstreamOrigin"] != getattr(provider.client, "origin", None):
            query_evidence = [diagnostic("yiyi_query_mismatch", source="query", stage="query")]
        else:
            manual.require_provider(provider)
            remote = provider.query_task(identity, binding, upstream_id)
            if remote is None:
                query_evidence = [diagnostic("yiyi_query_not_found", source="query", stage="query")]
            elif (not isinstance(remote, dict) or remote.get("taskId") != upstream_id
                  or remote.get("contentId") != binding["contentId"]
                  or type(remote.get("articleRevision")) is not int
                  or remote["articleRevision"] != binding["articleRevision"]):
                query_evidence = [diagnostic("yiyi_query_mismatch", source="query", stage="query")]
            else:
                remote_status = remote.get("status")
                if remote_status not in {"pending", "blocked", "submitted", "done", "failed", "cancelled"}:
                    query_evidence = [diagnostic("yiyi_protocol_error", source="query", stage="query")]
                else:
                    updates["upstreamStatus"] = remote_status
                    candidate = receipt(remote)
                    if candidate["status"] != "unknown":
                        targets = value.get("notifyAccounts")
                        consistent = (targets is None or set(targets) == set(candidate["notifyAccounts"]))
                        # 原完整回执是不可擦除的证据；终态账号分区冲突只能记录，不能用查询静默改写。
                        if targets is not None:
                            consistent = consistent and set(value.get("notifyOk") or []) == set(candidate["notifyOk"])
                            consistent = consistent and set(value.get("notifyFail") or []) == set(candidate["notifyFail"])
                        consistent = consistent and not (local_status == "accepted" and candidate["status"] != "accepted")
                        if consistent and audience.get("credentialFingerprint"):
                            updates.update({key: item for key, item in candidate.items() if key != "diagnostics"})
                            next_status = candidate["status"]
                        elif not consistent:
                            query_evidence = [diagnostic("yiyi_query_mismatch", source="query", stage="receipt")]
                    if not query_evidence:
                        if remote_status == "failed" or candidate["status"] == "partial":
                            query_evidence = [delivery_diagnostic(remote, source="query", complete=True)]
                        elif remote_status == "done" and candidate["status"] == "unknown":
                            query_evidence = [delivery_diagnostic(remote, source="query")]
                        else:
                            context = getattr(remote, "diagnostic", {})
                            code = ("yiyi_query_pending" if remote_status in {"pending", "submitted"} else
                                    "yiyi_query_complete" if candidate["status"] != "unknown" else "yiyi_query_aggregate_only")
                            query_evidence = [diagnostic(code, source="query", stage="query", http_status=context.get("httpStatus"),
                                                        business_code=context.get("businessCode"), request_id=context.get("upstreamRequestId"))]
                    if not audience.get("credentialFingerprint"):
                        query_evidence.append(diagnostic("yiyi_query_legacy_context", source="query", stage="receipt"))
                    targets = value.get("notifyAccounts")
                    if targets is not None and type(remote.get("audienceCount")) is int and remote["audienceCount"] != len(targets):
                        query_evidence.append(diagnostic("yiyi_query_audience_mismatch", source="query", stage="receipt"))
    except YiyiRequestError as error:
        query_evidence = [{**error.diagnostic, "source": "query"}]
    except DomainError as error:
        # 组织越权必须保持403，不能以查询失败掩盖授权错误。
        if error.status == 403:
            raise
        query_evidence = [diagnostic("yiyi_query_unavailable", source="query", stage="query")]
    except Exception:
        query_evidence = [diagnostic("yiyi_unexpected_error", source="query", stage="query")]
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    item, snapshot = manual.task(db, identity, task_id)
    if snapshot.result != original:
        db.rollback()
        return task_view(db, identity, task_id)
    value.update(updates)
    value["lastQueriedAt"] = iso(now())
    value["diagnostics"] = [entry for entry in value.get("diagnostics", []) if entry.get("source") != "query"] + query_evidence
    snapshot.result = json.dumps(value, ensure_ascii=False)
    if next_status is not None:
        item.status = next_status
    attempt = db.scalar(select(m.DeliveryAttempt).where(m.DeliveryAttempt.dispatch_id == item.id))
    if attempt is not None and next_status is not None:
        attempt.status = next_status
    record(db, identity, "manual_yiyi.query", item.id)
    db.commit()
    return task_view(db, identity, task_id)
