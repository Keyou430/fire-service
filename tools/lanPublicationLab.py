"""Explicit, expiring LAN publication lab; never imported by the production app."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from app.config import Settings
from app.db import migrate
from app.errors import DomainError
from app.integrations import Identity, Providers
from app.main import create_app
from app.yiyi_fixed import MissingConfiguredYiyi

COOKIE = "fire_lan_test_session"
MODE = "isolated_lan_publication_test"
MARKER = ".isolated-lan-publication-test"
PERMISSIONS = frozenset({"fire.content.edit", "fire.content.publish", "fire.weather.review", "fire.map.manage", "fire.read"})


def runtime_root():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise ValueError("LOCALAPPDATA is required for an isolated lab")
    return (Path(local) / "FireAdminLanTests").resolve()


def validate_config(config):
    if config.get("mode") != MODE:
        raise ValueError("Explicit isolated lab configuration is required")
    origin = urlsplit(config["origin"])
    if origin.scheme != "http" or origin.username or origin.password or origin.path or origin.query or origin.fragment or not origin.port:
        raise ValueError("Use one explicit HTTP IPv4 origin without a path")
    host = ipaddress.IPv4Address(origin.hostname)
    network = ipaddress.IPv4Network(config["subnet"], strict=True)
    if network.prefixlen < 16 or host not in network:
        raise ValueError("Limit the lab to the configured LAN subnet")
    if not 1024 <= int(config["backend_port"]) <= 65535 or origin.port == int(config["backend_port"]):
        raise ValueError("Use distinct non-privileged frontend and backend ports")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", config.get("access_token", "")):
        raise ValueError("A high-entropy test access ticket is required")
    if not time.time() < config["expires_at"] <= time.time() + 86460:
        raise ValueError("The test access window must be current and no longer than 24 hours")
    directory = Path(config["data_dir"]).resolve()
    base = runtime_root()
    if directory == base or not directory.is_relative_to(base):
        raise ValueError("Refusing to use data outside the dedicated lab root")
    marker = directory / MARKER
    if (directory / "fire.db").exists() and not marker.is_file():
        raise ValueError("Refusing an existing database without a lab marker")
    if marker.exists() and marker.read_text(encoding="utf-8") != MODE:
        raise ValueError("Invalid lab marker")
    return directory


class LabIdentity:
    def __init__(self, expires_at):
        self.expires_at = expires_at
        self.sessions = {}
        self.identities = {}

    def require_active(self):
        if time.time() >= self.expires_at:
            raise DomainError(401, "lan_test_expired", "内网测试已到期，请联系发起人重新开启")

    def issue(self):
        self.require_active()
        if len(self.sessions) >= 256:
            raise DomainError(429, "lan_test_session_limit", "测试会话数量已达上限，请联系发起人")
        token = secrets.token_urlsafe(32)
        subject = "LAN_TEST_" + secrets.token_hex(6)
        identity = Identity(subject, "LAN_PUBLICATION_TEST", PERMISSIONS, "lan-test-v1", secrets.token_urlsafe(32))
        self.sessions[token] = identity
        self.identities[subject] = identity
        return token

    def verify_session(self, token):
        self.require_active()
        identity = self.sessions.get(token)
        if not identity:
            raise DomainError(401, "lan_test_login_required", "请使用发起人提供的内网测试分享链接进入")
        return identity

    def current_identity(self, subject, organization):
        self.require_active()
        identity = self.identities.get(subject)
        if not identity or identity.organization != organization:
            raise DomainError(401, "lan_test_login_required", "测试会话无效，请重新打开测试分享链接")
        return identity


class LabProviders(Providers):
    def status(self, db=None, organization=None):
        # Local test authentication must not be reported as a connected real SSO.
        return {**super().status(db, organization), "identity": "not_connected"}


WRAPPER = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>内网发布测试｜消防安全管理</title><link rel="icon" href="data:,"><style>*{box-sizing:border-box}html,body{height:100%;margin:0}body{display:flex;flex-direction:column;font-family:system-ui,sans-serif}.lab-banner{flex:none;padding:9px 16px;background:#fff3cd;color:#6b4700;border-bottom:1px solid #e2bc5e;font-size:13px;line-height:20px}.lab-banner strong{margin-right:12px}iframe{display:block;width:100%;flex:1;min-height:0;border:0}</style></head><body><aside class="lab-banner" role="note"><strong>内网发布测试环境 · 独立测试库</strong>保存、立即发布、撤回会在测试库真实生效；不影响正式内容，不发送通知。预约发布/发送未启用。</aside><iframe src="/admin/" title="消防安全发布测试"></iframe></body></html>"""


def build_lab(config):
    directory = validate_config(config)
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / MARKER
    if not marker.exists():
        marker.write_text(MODE, encoding="utf-8")
    settings = Settings(data_dir=directory, public_origin=config["origin"])
    migrate(settings)
    identity = LabIdentity(config["expires_at"])
    application = create_app(settings, LabProviders(identity=identity, manual_yiyi=MissingConfiguredYiyi()))
    application.state.lab_identity = identity
    allowed_hosts = {urlsplit(config["origin"]).netloc, f"127.0.0.1:{config['backend_port']}"}

    @application.middleware("http")
    async def lab_boundary(request: Request, call_next):
        if request.headers.get("host") not in allowed_hosts:
            return JSONResponse({"code": 403, "msg": "测试地址不匹配"}, 403)
        # Use a separate browser cookie; never issue or trust a production cookie.
        token = request.cookies.get(COOKIE)
        request.scope["headers"] = [(key, value) for key, value in request.scope["headers"] if key.lower() not in {b"cookie", b"authorization"}]
        if token:
            request.scope["headers"].append((b"authorization", ("Bearer " + token).encode("ascii", errors="ignore")))
        if request.method == "POST" and request.url.path.endswith(("/schedule", "/cancel-publication")):
            return JSONResponse({"code": 409, "msg": "本轮仅测试立即发布与撤回，预约发布未启用", "errorKey": "lan_test_schedule_disabled"}, 409)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; frame-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'; form-action 'none'"
        return response

    @application.get("/auth/lan-test/access/{ticket}", include_in_schema=False)
    def access(ticket: str):
        if time.time() >= config["expires_at"] or not compare_digest(ticket.encode(), config["access_token"].encode()):
            return HTMLResponse("<h1>测试链接无效或已过期</h1><p>请联系测试发起人获取新链接。</p>", 403, headers={"Cache-Control": "no-store"})
        session = identity.issue()
        response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        # HTTP is deliberate for this isolated LAN lab only; never reused for SSO.
        response.set_cookie(COOKIE, session, max_age=int(config["expires_at"] - time.time()), httponly=True, samesite="lax", secure=False, path="/")
        return response

    @application.get("/", include_in_schema=False)
    def home(request: Request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        try:
            identity.verify_session(token)
        except DomainError:
            return HTMLResponse('<!doctype html><meta charset="utf-8"><title>内网发布测试入口</title><h1>内网发布测试环境</h1><p>请使用发起人提供的完整测试分享链接进入。不是数管正式登录。</p>', 401)
        return HTMLResponse(WRAPPER, headers={"Cache-Control": "no-store"})

    return application


def prepare(origin, subnet, backend_port, hours):
    if not 1 <= hours <= 24:
        raise ValueError("Test links may last 1 to 24 hours")
    runtime = runtime_root() / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(4))
    config = {"mode": MODE, "origin": origin.rstrip("/"), "subnet": subnet, "backend_port": backend_port, "data_dir": str(runtime / "data"), "expires_at": int(time.time()) + hours * 3600, "access_token": secrets.token_urlsafe(32)}
    validate_config(config)
    runtime.mkdir(parents=True, exist_ok=False)
    (runtime / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    deadline = datetime.fromtimestamp(config["expires_at"], timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S（北京时间）")
    share_url = config["origin"] + "/auth/lan-test/access/" + config["access_token"]
    (runtime / "access.txt").write_text("消防安全管理页发布测试\n\n测试入口：" + share_url + "\n有效期至：" + deadline + "\n\n请使用同一内网，并将此 IP 设为代理直连。此链接相当于测试通行凭证，请勿向外转发。\n\n1. 新建消防资讯或固定宣导，标题建议加自己的姓名或编号。\n2. 填写标题和正文，保存草稿。\n3. 点击发布并确认，刷新后检查已发布列表。\n4. 已发布文章须先撤回，再编辑、保存和重新发布；完成后撤回测试文章。\n\n这里使用独立测试库，不影响正式内容，也不向真实人员发消息。预约发布/发送未启用。\n", encoding="utf-8")
    node = shutil.which("node")
    if not node:
        raise ValueError("Node.js must be installed before preparing the LAN proxy")
    rule = "FireAdminLanTest-" + runtime.name
    ps_quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    firewall = "\n".join(["#Requires -RunAsAdministrator", "$ErrorActionPreference = 'Stop'", "$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)", "if (-not (Get-NetFirewallRule -Name " + ps_quote(rule) + " -ErrorAction SilentlyContinue)) { New-NetFirewallRule -Name " + ps_quote(rule) + " -DisplayName 'Fire admin isolated LAN publication test' -Direction Inbound -Action Allow -Program " + ps_quote(node) + " -Protocol TCP -LocalPort " + str(urlsplit(origin).port) + " -LocalAddress " + ps_quote(urlsplit(origin).hostname) + " -RemoteAddress " + ps_quote(subnet) + " -Profile Any | Out-Null }", "@{ rule=" + ps_quote(rule) + "; enabledAt=(Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'firewall-enabled.json') -Encoding UTF8", ""])
    (runtime / "enable-firewall.ps1").write_text(firewall, encoding="utf-8-sig")
    request_firewall = "\n".join(["$ErrorActionPreference = 'Stop'", "$script = Join-Path $PSScriptRoot 'enable-firewall.ps1'", "$arguments = @('-NoProfile', '-ExecutionPolicy', 'RemoteSigned', '-File', ('\"' + $script + '\"'))", "$process = Start-Process -FilePath powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList $arguments -PassThru -Wait", "exit $process.ExitCode", ""])
    (runtime / "request-firewall.ps1").write_text(request_firewall, encoding="utf-8-sig")
    (runtime / "allow-lan.cmd").write_text('@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0request-firewall.ps1"\r\n', encoding="ascii")
    (runtime / "remove-firewall.ps1").write_text("#Requires -RunAsAdministrator\nRemove-NetFirewallRule -Name " + ps_quote(rule) + " -ErrorAction SilentlyContinue\n", encoding="utf-8-sig")
    return {"runtime": str(runtime), "config": str(runtime / "config.json"), "accessInstructions": str(runtime / "access.txt"), "expiresAtBeijing": deadline, "origin": config["origin"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "serve"])
    parser.add_argument("--isolated-test", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--origin")
    parser.add_argument("--subnet")
    parser.add_argument("--backend-port", type=int, default=8767)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    if not args.isolated_test:
        parser.error("--isolated-test is required; production authentication is never changed")
    if args.command == "prepare":
        if not args.origin or not args.subnet:
            parser.error("prepare requires --origin and --subnet")
        print(json.dumps(prepare(args.origin, args.subnet, args.backend_port, args.hours), ensure_ascii=True))
    else:
        if not args.config:
            parser.error("serve requires --config")
        import uvicorn
        config = json.loads(args.config.read_text(encoding="utf-8"))
        if not (ROOT / "admin-web" / "dist" / "index.html").is_file():
            parser.error("Build admin-web before starting the publication lab")
        application = build_lab(config)
        uvicorn.run(application, host="127.0.0.1", port=config["backend_port"], access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
