"""Upload validated article images through the configured business gateway."""
import hashlib
import re
from urllib.parse import unquote, urlsplit

import httpx

from .errors import DomainError


def permanent_image_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return False
    prefix = "https://media.wygzc.cn/com/test/perm/"
    if not value.startswith(prefix) or re.search(r"""[\s\\?#"'<>]""", value):
        return False
    return all(part not in {"", ".", ".."} and "/" not in part and "\\" not in part
               for part in (unquote(piece) for piece in value[len(prefix):].split("/")))


def upload_png(settings, encoded):
    try:
        endpoint = urlsplit(settings.cos_upload_url)
        if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment:
            raise ValueError()
    except ValueError:
        raise DomainError(503, "cos_upload_config", "请核对消防后端的 COS 上传网关地址") from None
    headers = {"token": settings.cos_upload_token} if settings.cos_upload_token else {}
    try:
        filename = hashlib.sha256(encoded).hexdigest() + ".png"
        response = httpx.post(settings.cos_upload_url, files={"file": (filename, encoded, "image/png")},
                              headers=headers, timeout=25, follow_redirects=False)
        if response.status_code in (401, 403):
            raise DomainError(502, "cos_upload_auth", "图片上传网关拒绝授权，请维护人员核对消防后端的上传 token")
        if not response.is_success:
            raise ValueError()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError()
        if result.get("code") in (401, 403, "401", "403"):
            raise DomainError(502, "cos_upload_auth", "图片上传网关拒绝授权，请维护人员核对消防后端的上传 token")
        data = result.get("data")
        if result.get("code") not in (200, "200") or not isinstance(data, dict) or not permanent_image_url(data.get("permUrl")):
            raise ValueError()
        return data["permUrl"]
    except (ValueError, httpx.HTTPError):
        raise DomainError(502, "cos_upload_failed", "未取得有效的 COS 图片永久地址，请核对上传网关响应") from None
