from hmac import compare_digest
from fastapi import Request
from .errors import DomainError


def current_identity(request: Request):
    from .employee_reader import PREFIX, read_identity
    authorization = request.headers.get("Authorization", "")
    if authorization.startswith("Bearer " + PREFIX):
        if request.method != "GET" or not request.url.path.startswith("/api/fire/v1/"):
            raise DomainError(403, "permission_denied", "消防阅读会话仅可读取员工内容")
        return read_identity(request, authorization[7:])
    token = request.cookies.get("fire_session")
    if not token:
        authorization = request.headers.get("Authorization", "")
        if authorization.startswith("Bearer "):
            token = authorization[7:]
    if not token:
        raise DomainError(401, "login_required", "请从数管授权入口登录；员工请使用原业务登录")
    verified = request.app.state.providers.identity.verify_session(token)
    identity = request.app.state.providers.identity.current_identity(verified.subject, verified.organization)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        expected = request.app.state.settings.public_origin.rstrip("/")
        if request.headers.get("Origin") != expected or not compare_digest(request.headers.get("X-CSRF-Token", ""), identity.csrf):
            raise DomainError(403, "csrf_failed", "请求来源或安全校验失败")
    # 邑邑与本次管理员登录使用同一业务 JWT。只把已验证的会话放到本次请求上下文，
    # 不读取任意 token 请求头、不保存到全局渠道或数据库，也不返回给浏览器。
    request.state.verified_business_session = (token, verified.subject, verified.organization)
    return identity


def require_permission(permission):
    def dependency(request: Request):
        identity = current_identity(request)
        if permission not in identity.permissions:
            raise DomainError(403, "permission_denied", "当前账号无此操作权限")
        return identity
    return dependency


def require_any_permission(*permissions):
    def dependency(request: Request):
        identity = current_identity(request)
        if not set(permissions).intersection(identity.permissions):
            raise DomainError(403, "permission_denied", "当前账号无内容读取权限")
        return identity
    return dependency
