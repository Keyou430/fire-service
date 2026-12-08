"""Exchange a verified BDC self profile for a short-lived, read-only fire session."""
import json
import os
import hashlib
import re
import secrets
from pathlib import Path

import httpx
from fastapi import APIRouter, Request
from sqlalchemy import delete

from .errors import DomainError
from .integrations import Identity
from .models import EmployeeReaderSession
from .time import iso, now

router = APIRouter()
PREFIX = "bdc-reader."
PROFILE_URL = "https://grayscale.wygzc.cn/v1/api/hr/query/self"


class ReaderConfigurationError(DomainError):
    def __init__(self, reason):
        # 具体缺项仅由本机检查命令输出，HTTP 响应不暴露文件路径、密钥或人员映射。
        super().__init__(503, "employee_reader_unconfigured", "消防员工身份映射尚未配置，请联系维护人员")
        self.reason = reason


def configured():
    path = os.environ.get("FIRE_BDC_READER_CONFIG")
    if not path:
        raise ReaderConfigurationError("config_path_missing")
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError:
        raise ReaderConfigurationError("config_unreadable") from None
    except (ValueError, UnicodeError):
        raise ReaderConfigurationError("config_invalid_json") from None
    try:
        if not isinstance(config, dict) or not isinstance(config.get("bindings"), list):
            raise ValueError()
        for field in ("subjectPath", "organizationPath"):
            # 字符串表示对象字段，非负整数表示明确指定的数组下标；布尔值不能充当下标。
            if not isinstance(config[field], list) or not config[field] or not all(
                (isinstance(k, str) and k) or (type(k) is int and k >= 0) for k in config[field]
            ):
                raise ValueError()
        bindings = {}
        for row in config["bindings"]:
            fields = [row[k] for k in ("unit", "employee", "subject", "organization")]
            if not all(isinstance(v, str) and v.strip() and len(v) <= 128 for v in fields):
                raise ValueError()
            pair = (row["unit"], row["employee"])
            if pair in bindings:
                raise ValueError()
            bindings[pair] = (row["subject"], row["organization"])
        return config, bindings
    except (KeyError, TypeError, ValueError):
        raise ReaderConfigurationError("config_invalid_schema") from None


def profile_id(profile, path):
    value = profile
    for key in path:
        if isinstance(value, dict) and isinstance(key, str):
            value = value.get(key)
        elif isinstance(value, list) and type(key) is int and 0 <= key < len(value):
            # 只读取已配置的位置，不在多个部门中猜测或回退选择有权限的单位。
            value = value[key]
        else:
            value = None
    if type(value) not in (str, int) or not str(value).strip() or len(str(value)) > 128:
        raise DomainError(403, "employee_identity_missing", "员工资料缺少可核验的人员或单位编号")
    return str(value)


def authorized(request, bindings, unit, employee):
    pair = bindings.get((unit, employee))
    if not pair:
        raise DomainError(403, "employee_unmapped", "当前员工尚未关联消防单位和账号")
    subject, organization = pair
    live = request.app.state.providers.identity.current_identity(subject, organization)
    if live.subject != subject or live.organization != organization or "fire.read" not in live.permissions:
        raise DomainError(403, "permission_denied", "当前员工没有本单位消防阅读权限")
    return Identity(subject, organization, frozenset({"fire.read"}), live.permissions_version, "")


@router.post("/api/fire/v1/employee-session")
def exchange(request: Request):
    business_token = request.headers.get("token", "")
    if not business_token or len(business_token) > 8192 or not business_token.isascii() or not business_token.isprintable():
        raise DomainError(401, "login_required", "请先登录白大菜")
    config, bindings = configured()
    # 只向已核对的灰度本人资料接口发送业务凭据，不接受客户端指定的域名、人员或单位。
    try:
        response = httpx.post(PROFILE_URL, headers={"token": business_token}, timeout=8, follow_redirects=False,
            json={"dto": {"categories": "", "id": "", "status": "self"}})
        if response.status_code in (401, 403):
            raise DomainError(response.status_code, "employee_auth_failed", "白大菜登录或员工资料授权已失效")
        if response.status_code != 200:
            raise ValueError()
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError()
        code = str(body.get("code"))
        if code in ("401", "ERR_LOGIN", "403"):
            raise DomainError(403 if code == "403" else 401, "employee_auth_failed", "白大菜登录或员工资料授权已失效")
        if code != "200" or not isinstance(body.get("data"), dict):
            raise ValueError()
    except (httpx.HTTPError, ValueError):
        raise DomainError(502, "employee_profile_unavailable", "暂时无法核验白大菜员工资料") from None
    employee = profile_id(body["data"], config["subjectPath"])
    unit = profile_id(body["data"], config["organizationPath"])
    identity = authorized(request, bindings, unit, employee)
    origin = request.app.state.settings.public_origin.rstrip("/")
    issued = now()
    token = PREFIX + secrets.token_urlsafe(32)
    # 随机会话只保存摘要和已核实的身份范围，不保存业务 JWT 或可直接使用的会话原文。
    # 持久化到现有数据库，使不同 API 进程和重启后的进程使用同一份会话状态。
    with request.app.state.database.begin() as db:
        db.execute(delete(EmployeeReaderSession).where(EmployeeReaderSession.expires_at <= issued))
        db.add(EmployeeReaderSession(digest=hashlib.sha256(token.encode()).hexdigest(), origin=origin,
            subject=identity.subject, organization=identity.organization, unit=unit, employee=employee,
            issued_at=issued, expires_at=issued + 300))
    return {"code": 200, "data": {"origin": origin, "accessToken": token, "expiresAt": iso(issued + 300)}}


def read_identity(request, token):
    _, bindings = configured()
    if not re.fullmatch(re.escape(PREFIX) + r"[A-Za-z0-9_-]{43}", token):
        raise DomainError(401, "employee_session_expired", "消防阅读会话已失效，请重新进入")
    with request.app.state.database() as db:
        session = db.get(EmployeeReaderSession, hashlib.sha256(token.encode()).hexdigest())
        if (not session or not session.issued_at <= now() < session.expires_at
                or session.origin != request.app.state.settings.public_origin.rstrip("/")):
            raise DomainError(401, "employee_session_expired", "消防阅读会话已失效，请重新进入")
    # 每次读取都重查权限和绑定。变更单位后，旧凭据不能借新绑定读取新单位。
    identity = authorized(request, bindings, session.unit, session.employee)
    if (identity.subject, identity.organization) != (session.subject, session.organization):
        raise DomainError(403, "employee_binding_changed", "员工单位或账号已变更，请重新进入")
    return identity
