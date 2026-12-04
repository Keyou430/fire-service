"""邑邑错误证据白名单：只保留脱敏摘要，不记录凭据、正文或完整响应。"""
import re
from .errors import DomainError

MESSAGES = {
    "yiyi_auth_rejected": "上游认证被拒绝，请检查业务凭据是否有效或已过期",
    "yiyi_permission_rejected": "上游拒绝访问，请核查渠道发布或发送权限",
    "yiyi_request_rejected": "上游明确拒绝请求，请核查参数、内容状态或接口限制",
    "yiyi_business_error": "上游返回业务错误，请结合上游业务码和脱敏摘要核查",
    "yiyi_http_error": "上游HTTP请求失败，请核查上游服务状态",
    "yiyi_protocol_error": "上游响应格式与约定不符，不能确认执行结果",
    "yiyi_connect_timeout": "连接上游超时，发送结果不能确认，不得直接重发",
    "yiyi_read_timeout": "等待上游响应超时，可能已经执行，不得直接重发",
    "yiyi_write_timeout": "向上游写入请求超时，可能已经执行，不得直接重发",
    "yiyi_pool_timeout": "等待上游连接资源超时，请维护人员核查",
    "yiyi_connect_error": "无法连接上游，请核查网络、证书和服务状态",
    "yiyi_transport_error": "上游通信异常，执行结果不能确认，不得直接重发",
    "yiyi_delivery_failed_detail_missing": "上游报告账号未完整成功，但未提供逐消息错误码或失败环节；需按上游任务编号核查渠道日志",
    "yiyi_delivery_failed": "上游报告发送未完整成功，请核查上游错误码和脱敏摘要",
    "yiyi_receipt_incomplete": "回执缺少完整一致的账号分区，不能据此确认全部送达",
    "yiyi_unexpected_error": "本地处理发送结果异常，请按本地任务编号核查；不会自动重发",
    "yiyi_query_task_id_missing": "原发送未返回上游任务编号，不能精确匹配原任务；禁止换键重发，需维护人员核查",
    "yiyi_query_unavailable": "当前渠道适配器未接入任务查询，已保留原发送记录",
    "yiyi_query_not_found": "本次查询未找到原任务，不能认定未发送；已保留原发送记录",
    "yiyi_query_mismatch": "查询任务的编号、内容、版本或账号分区不匹配，已保留原发送记录",
    "yiyi_query_credential_changed": "渠道凭据已变化，不能确认与原发送属于同一上游账号；已停止查询，请维护人员核查",
    "yiyi_query_legacy_context": "历史任务缺少认证上下文指纹；查询仅保留诊断，不据此覆盖原发送回执",
    "yiyi_query_audience_mismatch": "任务列表人数与原发送回执不一致；已保留原账号名单和完整成功计数，请上游核查汇总数据",
    "yiyi_query_pending": "上游任务仍在处理中；本次只查询，不会重新发送",
    "yiyi_query_complete": "已查询到原上游任务；送达结果仍以完整账号回执为准",
    "yiyi_query_aggregate_only": "上游仅返回任务汇总状态，未提供完整账号回执；保留原发送结果",
}


def safe_message(value, secrets=()):
    if not isinstance(value, str) or not value.strip():
        return None
    # 在截断前脱敏，避免JWT、签名URL或赋值字段被截成无法识别的半段。
    if len(value) > 16384:
        return "上游错误文本过长，已隐藏；请按关联号核查日志"
    text = value
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[凭据已隐藏]")
    text = re.sub(r"data:[^\s<>'\"]+", "[媒体已隐藏]", text, flags=re.I)
    text = re.sub(r"(?:https?://|www\.)[^\s<>\"']+", "[链接已隐藏]", text, flags=re.I)
    text = re.sub(r"(?:Bearer\s+)[^\s,;]+", "[凭据已隐藏]", text, flags=re.I)
    text = re.sub(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[凭据已隐藏]", text)
    text = re.sub(r"(?:token|password|secret|authorization|cookie|sign|access[_-]?key|密码|令牌|密钥)[\"']?\s*[:=：]\s*[\"']?[^\s,;，；]+", "[敏感字段已隐藏]", text, flags=re.I)
    text = re.sub(r"(?<!\d)(1\d{2})\d{4}(\d{4})(?!\d)", r"\1****\2", text)
    text = re.sub(r"(?<!\d)\d{7,}(?!\d)", "[账号已隐藏]", text)
    # 未知英文片段可能是凭据或原始请求；仅保留与协议有关的固定术语。
    allowed = {"wcid", "sendText", "sendUrl", "sendImage2", "HTTP", "HTTPS", "COS", "MP4", "mp4"}
    text = re.sub(r"[A-Za-z_][A-Za-z0-9_./+~=-]*", lambda m: m[0] if m[0] in allowed else "[字段已隐藏]", text)
    text = re.sub(r"[<>]", "", text)
    return re.sub(r"[\x00-\x20\x7f]+", " ", text).strip()[:400] or None


def safe_identifier(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value) if abs(value) < 10**12 else None
    if (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value)
            and not re.search(r"(?:token|secret|password|bearer|private)", value, re.I)):
        return value
    return None


def diagnostic(code, *, source="send", stage="send", http_status=None, business_code=None,
               upstream_code=None, upstream_message=None, request_id=None, secrets=()):
    def contains_secret(value):
        return isinstance(value, str) and any(secret and secret in value for secret in secrets)
    return {"source": source, "stage": stage, "code": code, "message": MESSAGES[code],
            "httpStatus": http_status if type(http_status) is int else None,
            "businessCode": business_code if type(business_code) is int else None,
            "upstreamCode": safe_identifier(upstream_code) if not contains_secret(upstream_code) else None,
            "upstreamMessage": safe_message(upstream_message, secrets),
            "upstreamRequestId": safe_identifier(request_id) if not contains_secret(request_id) else None}


class YiyiRequestError(DomainError):
    def __init__(self, key, message, evidence):
        super().__init__(502, key, message)
        self.diagnostic = evidence


class YiyiResponse(dict):
    """响应证据不混入上游data字段，避免被不可信的同名JSON字段伪造。"""
    def __init__(self, data, evidence, *, secrets=()):
        super().__init__(data)
        self.diagnostic = evidence
        self._secrets = secrets


def delivery_diagnostic(value, *, source="send", complete=False):
    value = value if isinstance(value, dict) else {}
    evidence = getattr(value, "diagnostic", {})
    secrets = getattr(value, "_secrets", ())
    upstream_code = value.get("errorCode")
    if upstream_code is None:
        upstream_code = value.get("errorKey")
    if upstream_code is None:
        upstream_code = evidence.get("upstreamCode")
    message = value.get("errorMsg") or value.get("errorMessage") or evidence.get("upstreamMessage")
    if not isinstance(message, str):
        message = None
    if message in {"发送任务已创建", "发送任务已存在", "查询成功", "操作成功", "发送成功"}:
        message = None
    # 旧接口的“通知失败:账号”只是汇总，不冒充具体的sendUrl失败原因。
    safe_code = safe_identifier(upstream_code)
    if isinstance(upstream_code, str) and any(secret and secret in upstream_code for secret in secrets):
        safe_code = None
    safe_text = safe_message(message, secrets)
    specific = safe_code is not None or bool(safe_text and not re.match(r"邑邑通知失败\s*[:：]", safe_text))
    code = ("yiyi_delivery_failed" if specific else "yiyi_delivery_failed_detail_missing") if complete else "yiyi_receipt_incomplete"
    return diagnostic(code, source=source, stage="delivery" if complete else "receipt",
                      http_status=evidence.get("httpStatus"), business_code=evidence.get("businessCode"),
                      upstream_code=safe_code, upstream_message=safe_text,
                      request_id=evidence.get("upstreamRequestId"), secrets=secrets)
