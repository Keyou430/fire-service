from urllib.parse import quote, urlsplit

import httpx

from .errors import DomainError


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


class YiyiRejected(DomainError):
    """上游明确拒绝且未执行写入，可在修复认证/输入后重新准备。"""
    def __init__(self):
        super().__init__(502, "yiyi_upstream_rejected", "邑邑服务明确拒绝请求，请核查服务端认证或发布权限后重新核对；未发送通知")


class YiyiUpstreamClient:
    def __init__(self, origin, token, transport=None):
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
        if not valid or not isinstance(token, str) or not token.strip() or any(ord(c) < 32 or ord(c) == 127 for c in token):
            _invalid()
        self.origin = origin
        self._token = token
        self._transport = transport

    def _request(self, method, content_id, action, payload):
        path = f"/v1/api/fire/content/{_content_id(content_id)}/{action}"
        return self._request_path(method, path, payload)

    def _request_path(self, method, path, payload=None):
        try:
            # 不跟随重定向或系统代理，避免业务 JWT 离开配置的服务；发送请求不自动重试。
            with httpx.Client(timeout=20, follow_redirects=False, trust_env=False, transport=self._transport) as client:
                response = client.request(method, self.origin + path, json=payload,
                                          headers={"token": self._token, "Content-Type": "application/json"})
            rejected = {400, 401, 403, 404, 409, 413, 415, 422, 429}
            if response.status_code in rejected:
                raise YiyiRejected()
            if not 200 <= response.status_code < 300:
                raise DomainError(502, "yiyi_upstream_error", "邑邑服务请求失败")
            result = response.json()
            if isinstance(result, dict) and type(result.get("code")) is int and result["code"] in rejected:
                raise YiyiRejected()
            if (not isinstance(result, dict) or type(result.get("code")) is not int
                    or result["code"] != 200 or not isinstance(result.get("data"), dict)):
                raise DomainError(502, "yiyi_upstream_error", "邑邑服务请求失败")
            return result["data"]
        except (httpx.HTTPError, ValueError, UnicodeError):
            raise DomainError(502, "yiyi_upstream_error", "邑邑服务请求失败") from None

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
