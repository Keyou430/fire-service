import mimetypes
import re
import uuid
from time import perf_counter
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from .config import Settings
from .request_log import RequestLog
from .db import connect
from .errors import DomainError
from .integrations import configured_providers, IntegrationUnavailable
from .publication_loop import lifespan as publication_lifespan
from .api_content import router as content_router
from .employee_reader import router as employee_reader_router
from .api_media import router as media_router
from .api_operations import router as operations_router
from .api_weather import router as weather_router
from .api_weather_content import router as weather_content_router
from .api_runtime import router as runtime_router
from .api_audit import router as audit_router
from .api_manual_yiyi import router as manual_yiyi_router


class BodyLimit:
    def __init__(self, app, limit, video_limit=None):
        self.app, self.limit, self.video_limit = app, limit, video_limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.video_limit if self.video_limit and scope["method"] == "POST" and scope["path"] == "/api/fire/admin/v1/article-videos" else self.limit
        headers = dict(scope["headers"])
        try:
            size = int(headers.get(b"content-length", b"0"))
        except ValueError:
            size = limit + 1
        if size > limit:
            return await JSONResponse({"code": 413, "msg": "请求内容超过限制", "errorKey": "body_too_large"}, 413)(scope, receive, send)
        total = 0
        async def bounded_receive():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > limit:
                raise DomainError(413, "body_too_large", "请求内容超过限制")
            return message
        await self.app(scope, bounded_receive, send)


def create_app(settings=None, providers=None):
    # Windows registry MIME associations must not turn JavaScript modules into text/plain.
    mimetypes.add_type("text/javascript", ".js")
    settings = settings or Settings()
    application = FastAPI(title="白大菜消防独立服务", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None,
                          lifespan=publication_lifespan)
    application.state.settings = settings
    application.state.providers = providers or configured_providers(settings)
    from .yiyi_fixed import UninitializedYiyi, configured_yiyi
    # 只注入登录适配器时，仍加载服务端邑邑配置；明确传入的禁用或自定义渠道保持原样。
    if isinstance(application.state.providers.manual_yiyi, UninitializedYiyi):
        application.state.providers.manual_yiyi = configured_yiyi(settings)
    application.state.database = connect(settings)
    application.add_middleware(BodyLimit, limit=settings.max_image_bytes + 65536, video_limit=settings.max_video_bytes + 65536)

    request_log = RequestLog(settings.data_dir)
    application.state.request_log = request_log

    @application.middleware("http")
    async def response_headers(request, call_next):
        request.state.request_id = uuid.uuid4().hex
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            request.state.error_key = "internal_error"
            response = JSONResponse({"code": 500, "msg": "服务暂时异常，请提供请求编号联系维护人员",
                                     "errorKey": "internal_error", "requestId": request.state.request_id}, 500)
        request_log.write(request, response.status_code, (perf_counter() - started) * 1000)
        response.headers["X-Request-Id"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if response.status_code in (200, 304) and re.fullmatch(r"/admin/assets/[^/]+-[A-Za-z0-9_-]{8}\.(?:js|css)", request.url.path):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @application.exception_handler(DomainError)
    async def domain_error(request, error):
        request.state.error_key = error.key
        payload = {"code": error.status, "msg": error.message, "errorKey": error.key,
                   "requestId": getattr(request.state, "request_id", "")}
        from .yiyi_diagnostics import YiyiRequestError
        if isinstance(error, YiyiRequestError):
            payload["diagnostic"] = error.diagnostic
            request.state.yiyi_diagnostic = error.diagnostic
        return JSONResponse(payload, error.status)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        request.state.error_key = "validation_failed"
        # Do not echo submitted credentials, HTML or uploaded bytes in errors.
        return JSONResponse({"code": 422, "msg": "参数不合法，请检查输入格式和时间", "errorKey": "validation_failed",
                             "requestId": getattr(request.state, "request_id", "")}, 422)

    @application.exception_handler(IntegrityError)
    async def integrity_error(request, error):
        request.state.error_key = "conflict"
        return JSONResponse({"code": 409, "msg": "记录或版本冲突，请刷新后重试", "errorKey": "conflict", "requestId": request.state.request_id}, 409)

    @application.exception_handler(OperationalError)
    async def storage_error(request, error):
        request.state.error_key = "storage_unavailable"
        return JSONResponse({"code": 503, "msg": "存储暂不可用，请联系维护人员", "errorKey": "storage_unavailable", "requestId": request.state.request_id}, 503)

    @application.get("/healthz")
    def health():
        return {"status": "alive"}

    @application.get("/readyz")
    def ready():
        try:
            with application.state.database() as db:
                version = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                if version != "0011_reader_sessions":
                    raise ValueError("schema mismatch")
            return {"status": "ready", "externalIntegrations": "separately_gated"}
        except Exception:
            return JSONResponse({"status": "not_ready"}, 503)

    @application.get("/auth/shuguan/start")
    @application.get("/auth/shuguan/callback")
    def missing_sso():
        raise IntegrationUnavailable("identity")

    application.include_router(content_router)
    application.include_router(employee_reader_router)
    application.include_router(manual_yiyi_router)
    application.include_router(media_router)
    application.include_router(operations_router)
    application.include_router(weather_router)
    application.include_router(weather_content_router)
    application.include_router(runtime_router)
    application.include_router(audit_router)
    static = Path(__file__).resolve().parents[2] / "admin-web" / "dist"
    if static.is_dir():
        application.mount("/admin", StaticFiles(directory=static, html=True), name="admin")
    return application


app = create_app()
