"""Organization-scoped runtime settings and write-only backend credential storage."""
import json
import os
import re
import uuid
from dataclasses import replace

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from sqlalchemy import select, update

from . import models as m
from .audit import record
from .errors import DomainError, conflict
from .time import now, iso

DEFAULT_CODES = ["1025", "1026", "1041", "1077", "1084"]


def settings_view(item):
    return {"revision": item.revision if item else 0, "enabled": item.enabled if item else False,
        "pollSeconds": item.poll_seconds if item else 300, "freshSeconds": item.fresh_seconds if item else 900,
        "eventCodes": json.loads(item.event_codes) if item else DEFAULT_CODES.copy(),
        "updatedBy": item.updated_by if item else None, "updatedAt": iso(item.updated_at) if item else None}


def secret_path(settings, storage_key):
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:pem|key)", storage_key):
        raise DomainError(503, "weather_secret_unavailable", "天气凭据文件不可用，请维护人员重新配置")
    return settings.data_dir.resolve() / "weather-secrets" / storage_key


def credentials_view(item, settings):
    has_key = False
    if item:
        try:
            has_key = secret_path(settings, item.key_storage_key).is_file()
        except DomainError:
            pass
    return {"authType": item.auth_type if item else "jwt", "hasApiKey": bool(has_key and item.auth_type == "api_key"),
        "revision": item.revision if item else 0, "apiHost": item.api_host if item else "",
        "credentialId": item.credential_id if item else "", "developerId": item.developer_id if item else "",
        "projectId": item.project_id if item else "", "hasPrivateKey": bool(has_key and item.auth_type == "jwt"),
        "keyUpdatedAt": iso(item.key_updated_at) if item else None,
        "updatedBy": item.updated_by if item else None, "updatedAt": iso(item.updated_at) if item else None}


def invalidate_collection(db, organization, allowed_codes=None):
    from .weather_monitor import block_pending
    db.execute(update(m.WeatherLocation).where(m.WeatherLocation.organization == organization).values(
        poll_after=0, observation=None, observation_error="", alerts_checked_at=None, alerts_error="", last_attempt_at=None))
    for alert in db.scalars(select(m.WeatherAlert).where(m.WeatherAlert.organization == organization,
            m.WeatherAlert.source == "qweather")):
        if allowed_codes is not None and alert.category not in allowed_codes and alert.status == "active":
            alert.status, alert.revision = "filtered", alert.revision + 1
        if alert.status == "active":
            # Recheck under the new configuration before issuing a fresh notification/version.
            alert.source_digest = ""
        block_pending(db, alert.id, "weather_configuration_changed")


def save_settings(db, settings, providers, identity, data):
    from .integrations import weather_for
    item = db.get(m.WeatherSettings, identity.organization)
    if data.revision != (item.revision if item else 0):
        conflict()
    fields = {"enabled": data.enabled, "poll_seconds": data.pollSeconds, "fresh_seconds": data.freshSeconds,
        "event_codes": json.dumps(data.eventCodes), "updated_by": identity.subject, "updated_at": now()}
    if item:
        changed = db.execute(update(m.WeatherSettings).where(m.WeatherSettings.organization == identity.organization,
            m.WeatherSettings.revision == data.revision).values(**fields, revision=data.revision + 1)).rowcount
        if not changed:
            conflict()
        db.expire(item)
    else:
        item = m.WeatherSettings(organization=identity.organization, revision=1, **fields)
        db.add(item)
        db.flush()
    if data.enabled and not weather_for(providers, db, identity.organization).connected:
        raise DomainError(422, "weather_credentials_required", "请先由维护人员保存有效的天气账号资料与密钥")
    invalidate_collection(db, identity.organization, set(data.eventCodes))
    record(db, identity, "weather.settings.update", identity.organization)
    return settings_view(item)


def save_credentials(db, settings, identity, data):
    item = db.get(m.WeatherCredentials, identity.organization)
    if data.revision != (item.revision if item else 0):
        conflict()
    secret = data.apiKey if data.authType == "api_key" else data.privateKey
    value = secret.get_secret_value().strip() if secret else ""
    if (not item or item.auth_type != data.authType) and not value:
        raise DomainError(422, "weather_private_key_required", "首次配置或切换认证方式时请提供对应密钥")
    if value and data.authType == "api_key" and not re.fullmatch(r"[A-Za-z0-9]{16,128}", value):
        raise DomainError(422, "weather_api_key_invalid", "请提供有效的API Key")
    if value and data.authType == "jwt":
        try:
            key = load_pem_private_key(value.encode("utf-8"), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise ValueError("invalid key type")
        except (ValueError, TypeError, UnsupportedAlgorithm):
            raise DomainError(422, "weather_private_key_invalid", "请提供有效的未加密Ed25519 PEM私钥文件") from None
    storage_key = uuid.uuid4().hex + (".key" if data.authType == "api_key" else ".pem") if value else item.key_storage_key
    new_file = secret_path(settings, storage_key) if value else None
    if not value and not secret_path(settings, storage_key).is_file():
        raise DomainError(422, "weather_private_key_required", "原密钥文件不可用，请重新上传")
    file_created = False
    try:
        if new_file:
            new_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(new_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            file_created = True
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(value + "\n")
        fields = {"auth_type": data.authType, "api_host": data.apiHost, "credential_id": data.credentialId,
            "developer_id": data.developerId, "project_id": data.projectId, "key_storage_key": storage_key,
            "key_updated_at": now() if value else item.key_updated_at,
            "updated_by": identity.subject, "updated_at": now()}
        if item:
            changed = db.execute(update(m.WeatherCredentials).where(m.WeatherCredentials.organization == identity.organization,
                m.WeatherCredentials.revision == data.revision).values(**fields, revision=data.revision + 1)).rowcount
            if not changed:
                conflict()
            db.expire(item)
        else:
            item = m.WeatherCredentials(organization=identity.organization, revision=1, **fields)
            db.add(item)
            db.flush()
        invalidate_collection(db, identity.organization)
        record(db, identity, "weather.credentials.replace" if value else "weather.credentials.update", identity.organization)
        db.commit()
    except Exception as error:
        db.rollback()
        if file_created:
            try:
                new_file.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(error, OSError):
            raise DomainError(503, "weather_secret_unavailable", "天气凭据保存失败，请维护人员检查存储权限") from None
        raise
    return credentials_view(item, settings)


class ManagedWeather:
    connected = False
    status = "not_connected"

    def __init__(self, settings, transport=None):
        self.settings, self.transport = settings, transport

    def for_organization(self, db, organization):
        from .integrations import MissingWeather
        from .qweather import QWeather
        policy = db.get(m.WeatherSettings, organization)
        if not policy or not policy.enabled:
            return MissingWeather("disabled")
        credentials = db.get(m.WeatherCredentials, organization)
        if not credentials:
            return MissingWeather()
        try:
            key_file = secret_path(self.settings, credentials.key_storage_key)
        except DomainError:
            return MissingWeather("invalid_config")
        config = replace(self.settings, qweather_api_host=credentials.api_host,
            qweather_credential_id=credentials.credential_id, qweather_developer_id=credentials.developer_id,
            qweather_project_id=credentials.project_id, qweather_private_key_file=str(key_file),
            weather_poll_seconds=policy.poll_seconds, weather_fresh_seconds=policy.fresh_seconds,
            weather_event_codes=frozenset(json.loads(policy.event_codes)))
        return QWeather(config, transport=self.transport, auth_type=credentials.auth_type)
