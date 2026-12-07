"""Explicit LAN-only development reader. Never loaded by the production application."""
import argparse
from contextlib import asynccontextmanager
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import secrets
import sys
import threading
from urllib.parse import urlsplit

SERVICE = Path(__file__).resolve().parents[1]
BACKEND = SERVICE / 'backend'
sys.path.insert(0, str(BACKEND))

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from app.config import Settings
from app.errors import DomainError
from app.integrations import Identity, Providers
from app.main import create_app
from app.yiyi_fixed import MissingConfiguredYiyi
from app.time import now, iso


class SessionInput(BaseModel):
    code: str = Field(min_length=24, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')


class DevicePreviewIdentity:
    def __init__(self, origin, organization, expires_at):
        self.origin, self.organization, self.expires_at = origin, organization, expires_at
        self.invites, self.sessions = {}, {}
        self.lock = threading.Lock()

    def require_active(self):
        if now() >= self.expires_at:
            raise DomainError(401, 'device_preview_expired', '本次真机预览已到期，请重新生成预览二维码')

    def invite(self):
        self.require_active()
        code = secrets.token_urlsafe(32)
        expires = min(now() + 1800, self.expires_at)
        with self.lock:
            self.invites[hashlib.sha256(code.encode()).hexdigest()] = expires
        return {'code': code, 'expiresAt': iso(expires)}

    def exchange(self, code):
        self.require_active()
        digest = hashlib.sha256(code.encode()).hexdigest()
        with self.lock:
            expires = self.invites.pop(digest, 0)
            if expires <= now():
                raise DomainError(401, 'device_preview_invite_expired', '预览邀请码无效、已使用或已到期，请重新扫码')
            token = secrets.token_urlsafe(32)
            subject = 'LOCAL_DEVICE_READER_' + secrets.token_hex(12)
            self.sessions[hashlib.sha256(token.encode()).hexdigest()] = subject
        return {'origin': self.origin, 'accessToken': token, 'expiresAt': iso(self.expires_at)}

    def verify_session(self, token):
        self.require_active()
        with self.lock:
            subject = self.sessions.get(hashlib.sha256(token.encode()).hexdigest())
        if not subject:
            raise DomainError(401, 'device_preview_session_invalid', '真机预览会话无效，请重新扫码')
        return self.current_identity(subject, self.organization)

    def current_identity(self, subject, organization):
        self.require_active()
        with self.lock:
            valid = subject in self.sessions.values()
        if organization != self.organization or not valid:
            raise DomainError(401, 'device_preview_session_invalid', '真机预览会话无效，请重新扫码')
        return Identity(subject, organization, frozenset({'fire.read'}), 'device-preview-1', '')


def create_device_preview(settings, organization='local-manual', hours=8):
    parsed = urlsplit(settings.public_origin)
    try:
        address = ipaddress.ip_address(parsed.hostname or '')
        if address.version != 4 or address.is_loopback or address.is_unspecified or address.is_multicast:
            raise ValueError('not a LAN device address')
        if parsed.scheme != 'http' or parsed.port is None or parsed.path or parsed.query or parsed.fragment or parsed.username:
            raise ValueError('invalid preview origin')
    except ValueError:
        raise ValueError('Device preview requires an explicit HTTP IPv4 origin with port') from None
    if not 0 < hours <= 12 or not organization:
        raise ValueError('Device preview requires a bounded lifetime and organization')
    identity = DevicePreviewIdentity(settings.public_origin, organization, now() + int(hours * 3600))
    application = create_app(settings, Providers(identity=identity, manual_yiyi=MissingConfiguredYiyi()))
    application.state.device_preview = identity
    original_lifespan = application.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with original_lifespan(app) as state:
                yield state
        finally:
            app.state.database.dispose()

    application.router.lifespan_context = lifespan

    @application.middleware('http')
    async def reader_only(request: Request, call_next):
        path, method = request.url.path, request.method
        allowed = (method in {'GET', 'HEAD'} and (path in {'/healthz', '/readyz'}
                   or path.startswith('/api/fire/v1/') or path.startswith('/api/fire/files/')))
        allowed = allowed or (method == 'POST' and path in {'/local-device/session', '/local-device/invites'})
        if not allowed:
            return JSONResponse({'code': 404, 'msg': '仅提供开发预览只读接口', 'errorKey': 'not_found'}, 404)
        if now() >= identity.expires_at:
            return JSONResponse({'code': 401, 'msg': '本次真机预览已到期，请重新生成预览二维码', 'errorKey': 'device_preview_expired'}, 401)
        return await call_next(request)

    @application.post('/local-device/invites')
    def invite(request: Request):
        if not request.client or request.client.host != '127.0.0.1':
            raise DomainError(403, 'device_preview_local_only', '仅本机可以生成预览邀请码')
        return {'code': 200, 'data': identity.invite()}

    @application.post('/local-device/session')
    def exchange(data: SessionInput):
        return {'code': 200, 'data': identity.exchange(data.code)}

    return application


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--address', required=True)
    parser.add_argument('--port', type=int, default=8768)
    parser.add_argument('--hours', type=float, default=8)
    parser.add_argument('--organization', default='local-manual')
    parser.add_argument('--data-dir', type=Path, default=BACKEND / 'var' / 'standalone')
    parser.add_argument('--state-dir', type=Path, default=BACKEND / 'var' / 'device-preview')
    args = parser.parse_args()
    origin = 'http://' + args.address + ':' + str(args.port)
    settings = Settings(data_dir=args.data_dir.resolve(), public_origin=origin)
    if not (settings.data_dir / 'fire.db').is_file():
        raise RuntimeError('Local content library is missing; no empty library will be created')
    application = create_device_preview(settings, args.organization, args.hours)
    args.state_dir.mkdir(parents=True, exist_ok=True)
    running = {'mode': 'local-device-preview', 'origin': origin, 'port': args.port,
        'organization': args.organization, 'readerOnly': True, 'pid': os.getpid(),
        'dataDirectory': str(settings.data_dir), 'expiresAt': iso(application.state.device_preview.expires_at),
        'createdAt': iso(now()), 'scheduledWorkersEnabled': False, 'productionSso': False}
    (args.state_dir / 'running.json').write_text(json.dumps(running, ensure_ascii=False, indent=2), encoding='utf-8')
    import uvicorn
    uvicorn.run(application, host='0.0.0.0', port=args.port, access_log=False, log_level='warning')


if __name__ == '__main__':
    main()
