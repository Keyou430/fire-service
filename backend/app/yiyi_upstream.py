from hashlib import sha256
from urllib.parse import quote, urlsplit

import httpx

from .errors import DomainError
from .yiyi_diagnostics import diagnostic, YiyiRequestError, YiyiResponse


def _invalid():
    raise ValueError("Invalid Yiyi client input")


def _revision(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        _invalid()


def _content_id(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 128
            or "/" in value or "\\" in value or value in (".", "..")
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        _invalid()
    return quote(value, safe="")


class YiyiRejected(YiyiRequestError):
    """上游明确拒绝且未执行写入，可在修复认证/输入后重新准备。"""
    def __init__(self, evidence=None):
        super().__init__("yiyi_upstream_rejected", "邑邑服务明确拒绝请求，请核查服务端认证或发布权限后重新核对；未发送通知",
                         evidence or diagnostic("yiyi_request_rejected"))


def validate_yiyi_origin(origin):
    if not isinstance(origin, str) or any(ord(c) <= 32 or ord(c) == 127 for c in origin):
        _invalid()
    try:
        url = urlsplit(origin)
        valid = (url.scheme == "https" and url.hostname and url.port != 0
                 and not url.username and not url.password and "@" not in url.netloc
                 and not url.path and not url.query and not url.fragment
                 and "?" not in origin and "#" not in origin)
    except ValueError:
        valid = False
    if not valid:
        _invalid()
    return origin


class YiyiUpstreamClient:
    def __init__(self, origin, token, transport=None):
        self.origin = validate_yiyi_origin(origin)
        if not isinstance(token, str) or not token.strip() or any(ord(c) < 32 or ord(c) == 127 for c in token):
            _invalid()
        self._token = token
        self._transport = transport
        self.credential_fingerprint = sha256(token.encode("utf-8")).hexdigest()

    def _request(self, method, content_id, action, payload):
        path = f"/v1/api/fire/content/{_content_id(content_id)}/{action}"
        return self._request_path(method, path, payload)

    def _request_path(self, method, path, payload=None, *, params=None):
        saving_draft = method == "PUT" and path.endswith("/draft")
        stage = ("query" if path.endswith("/send/tasks") else "save_draft" if saving_draft
                 else "create" if path.endswith("/draft") else "send" if path.endswith("/send")
                 else "publish" if path.endswith("/publish") else "read")
        source = "query" if stage == "query" else "send"
        # 大视频需先传输Base64并等待上游转存；只放宽草稿保存，通知发送仍为20秒且不重试。
        timeout = httpx.Timeout(120, connect=20, pool=20) if saving_draft else 20
        context = {"source": source, "stage": stage, "secrets": (self._token,)}
        try:
            # 不跟随重定向或系统代理，避免业务JWT离开配置的服务；发送请求不自动重试。
            with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False, transport=self._transport) as client:
                options = {"json": payload} if payload is not None else {}
                response = client.request(method, self.origin + path, params=params, **options,
                                          headers={"token": self._token, "Content-Type": "application/json"})
            context.update(http_status=response.status_code, request_id=response.headers.get("x-request-id"))
            try:
                result = response.json()
            except (ValueError, UnicodeError):
                result = None
            if isinstance(result, dict):
                context.update(business_code=result.get("code"), upstream_code=result.get("errorCode") if result.get("errorCode") is not None else result.get("errorKey"),
                               upstream_message=result.get("msg") or result.get("message"))
                if not context["request_id"]:
                    context["request_id"] = result.get("requestId") or result.get("traceId")
            rejected = {400, 401, 403, 404, 409, 413, 415, 422, 429}
            business = context.get("business_code")
            denied = response.status_code if response.status_code in rejected else business if type(business) is int and business in rejected else None
            if denied is not None:
                code = "yiyi_auth_rejected" if denied == 401 else "yiyi_permission_rejected" if denied == 403 else "yiyi_request_rejected"
                raise YiyiRejected(diagnostic(code, **context))
            if not 200 <= response.status_code < 300:
                raise YiyiRequestError("yiyi_upstream_error", "邑邑服务请求失败", diagnostic("yiyi_http_error", **context))
            if not isinstance(result, dict) or type(result.get("code")) is not int:
                raise YiyiRequestError("yiyi_upstream_error", "邑邑服务请求失败", diagnostic("yiyi_protocol_error", **context))
            if result["code"] != 200:
                raise YiyiRequestError("yiyi_upstream_error", "邑邑服务请求失败", diagnostic("yiyi_business_error", **context))
            if not isinstance(result.get("data"), dict):
                raise YiyiRequestError("yiyi_upstream_error", "邑邑服务请求失败", diagnostic("yiyi_protocol_error", **context))
            return YiyiResponse(result["data"], diagnostic("yiyi_query_complete", **context), secrets=(self._token,))
        except httpx.TimeoutException as error:
            code = ("yiyi_connect_timeout" if isinstance(error, httpx.ConnectTimeout) else
                    "yiyi_write_timeout" if isinstance(error, httpx.WriteTimeout) else
                    "yiyi_pool_timeout" if isinstance(error, httpx.PoolTimeout) else "yiyi_read_timeout")
            key = "yiyi_draft_upload_timeout" if saving_draft else "yiyi_upstream_error"
            message = "邑邑草稿上传或保存超时，状态已保留，请稍后重新核对；未发送通知" if saving_draft else "邑邑服务请求失败"
            raise YiyiRequestError(key, message, diagnostic(code, **context)) from None
        except httpx.HTTPError as error:
            code = "yiyi_connect_error" if isinstance(error, httpx.ConnectError) else "yiyi_transport_error"
            raise YiyiRequestError("yiyi_upstream_error", "邑邑服务请求失败", diagnostic(code, **context)) from None
        except (ValueError, UnicodeError):
            raise YiyiRequestError("yiyi_upstream_error", "邑邑服务请求失败", diagnostic("yiyi_protocol_error", **context)) from None

    def find_task(self, content_id, task_id):
        _content_id(content_id)
        if not isinstance(task_id, str) or not task_id or len(task_id) > 200 or any(ord(c) < 32 for c in task_id):
            _invalid()
        # 仅GET既有C10协议；查询绝不复用POST发送接口。最多读取500条，避免无界遍历。
        seen = set()
        for page in range(1, 6):
            data = self._request_path("GET", "/v1/api/fire/content/send/tasks",
                                      params={"contentId": content_id, "status": "all", "page": page, "pageSize": 100})
            rows = data.get("list")
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows) or len(rows) > 100:
                raise YiyiRequestError("yiyi_upstream_error", "邑邑任务查询格式异常", diagnostic("yiyi_protocol_error", source="query", stage="query"))
            for row in rows:
                if row.get("taskId") == task_id:
                    return YiyiResponse(row, data.diagnostic, secrets=data._secrets)
            ids = tuple(row.get("taskId") for row in rows if isinstance(row.get("taskId"), str))
            total = data.get("total")
            if len(rows) < 100 or ids in seen or type(total) is int and page * 100 >= total:
                break
            seen.add(ids)
        return None

    def create_draft(self, *, title, fixed_promo=False) -> dict:
        if not isinstance(title, str) or not title.strip() or len(title) > 200 or type(fixed_promo) is not bool:
            _invalid()
        return self._request_path("POST", "/v1/api/fire/content/draft", {"title": title, "fixedPromo": fixed_promo})

    def read_content(self, content_id) -> dict:
        return self._request_path("GET", f"/v1/api/fire/content/{_content_id(content_id)}")

    def save_draft(self, content_id, *, draft_revision, title, summary, body_html,
                   cover_url="", link_url="", images=(), fixed_promo=False) -> dict:
        _revision(draft_revision)
        from .yiyi_content import validate_notification
        validate_notification(title, body_html)
        # 本项目只通过正文携带附件；禁止额外文章卡片或另一组图片造成第三部分消息。
        if cover_url or link_url or images:
            raise DomainError(422, "yiyi_extra_attachment", "仅支持文本加单个正文附件，不得附加封面、文章卡片或图片列表")
        return self._request("PUT", content_id, "draft", {
            "draftRevision": draft_revision, "title": title, "summary": summary,
            "coverUrl": cover_url, "bodyHtml": body_html, "linkUrl": link_url,
            "images": list(images), "fixedPromo": fixed_promo,
        })

    def publish(self, content_id, *, draft_revision) -> dict:
        _revision(draft_revision)
        return self._request("POST", content_id, "publish", {
            "draftRevision": draft_revision, "confirm": True,
        })

    def send(self, content_id, *, article_revision, idempotency_key) -> dict:
        _revision(article_revision)
        if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
            _invalid()
        return self._request("POST", content_id, "send", {
            "articleRevision": article_revision, "sendMode": "immediate",
            "channel": "yiyi", "idempotencyKey": idempotency_key,
        })
