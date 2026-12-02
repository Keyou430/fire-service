"""QWeather's documented coordinate APIs; server-only Ed25519 credentials."""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import httpx
import jwt
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from .errors import DomainError
from .time import now


class WeatherFailure(DomainError):
    def __init__(self, key):
        super().__init__(503, key, "外部天气暂不可用，请检查采集状态")


class Attribution(BaseModel):
    attributions: list[str] = Field(min_length=1, max_length=50)


class Measurement(BaseModel):
    value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=20)


class Condition(BaseModel):
    text: str = Field(min_length=1, max_length=100)


class Wind(BaseModel):
    speed: Measurement


class CurrentPayload(BaseModel):
    metadata: Attribution
    validTime: datetime
    condition: Condition
    temperature: Measurement
    humidity: float = Field(ge=0, le=1, allow_inf_nan=False)
    wind: Wind


class AlertMetadata(Attribution):
    zeroResult: StrictBool


class MessageType(BaseModel):
    code: str = Field(pattern="^(alert|update|cancel)$")
    supersedes: list[str] = Field(max_length=1000)


class EventType(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)


class SourceAlert(BaseModel):
    # Include source fields in the digest, so severity/instruction changes invalidate approval too.
    model_config = ConfigDict(extra="allow")
    id: str = Field(min_length=1, max_length=128)
    issuedTime: datetime
    effectiveTime: datetime
    expireTime: datetime
    messageType: MessageType
    eventType: EventType
    headline: str = Field(min_length=1, max_length=2000)
    description: str = Field(max_length=100_000)


class AlertPayload(BaseModel):
    metadata: AlertMetadata
    alerts: list[SourceAlert] = Field(max_length=1000)


def timestamp(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("source time must include timezone")
    return int(value.timestamp())


def coordinates(location):
    return f'{location["latitude"]:.2f}/{location["longitude"]:.2f}'


def valid_api_host(value):
    return bool(re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+qweatherapi\.com", value))


class QWeather:
    status = "configured"

    def __init__(self, settings, transport=None, auth_type="jwt"):
        self.settings, self.transport, self.auth_type = settings, transport, auth_type
        self.api_key = ""
        self.connected, self.key = False, None
        self.token, self.token_expires = "", 0
        try:
            if not valid_api_host(settings.qweather_api_host):
                raise ValueError("invalid API host")
            if auth_type == "api_key":
                self.api_key = Path(settings.qweather_private_key_file).read_text(encoding="utf-8").strip()
                if not re.fullmatch(r"[A-Za-z0-9]{16,128}", self.api_key) or not settings.qweather_project_id:
                    raise ValueError("invalid API Key configuration")
                self.connected = True
                return
            if auth_type != "jwt" or not all((settings.qweather_credential_id, settings.qweather_developer_id, settings.qweather_project_id)):
                raise ValueError("missing JWT identifiers")
            if not 60 <= settings.weather_poll_seconds <= 3600 or not settings.weather_event_codes:
                raise ValueError("invalid weather polling configuration")
            self.key = load_pem_private_key(Path(settings.qweather_private_key_file).read_bytes(), password=None)
            if not isinstance(self.key, Ed25519PrivateKey):
                raise ValueError("Ed25519 key required")
            self.connected = True
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
            self.status = "invalid_config"

    def _authorization(self):
        if not self.connected:
            raise WeatherFailure("weather_invalid_config")
        if self.token_expires <= now() + 60:
            self.token_expires = now() + 900
            self.token = jwt.encode({"iss": self.settings.qweather_developer_id,
                "sub": self.settings.qweather_project_id, "iat": now() - 30, "exp": self.token_expires},
                self.key, algorithm="EdDSA", headers={"kid": self.settings.qweather_credential_id})
        return "Bearer " + self.token

    def _get(self, path):
        try:
            with httpx.Client(timeout=8, follow_redirects=False, transport=self.transport) as client:
                response = client.get("https://" + self.settings.qweather_api_host + path,
                    params={"lang": "zh"}, headers={"X-QW-Api-Key": self.api_key} if self.auth_type == "api_key" else {"Authorization": self._authorization()})
            if response.status_code in (401, 403):
                raise WeatherFailure("weather_credentials_rejected")
            if response.status_code == 429:
                raise WeatherFailure("weather_rate_limited")
            if response.status_code != 200:
                raise WeatherFailure("weather_provider_failed")
            return response.json()
        except httpx.TimeoutException:
            raise WeatherFailure("weather_timeout") from None
        except httpx.HTTPError:
            raise WeatherFailure("weather_network_failed") from None
        except ValueError:
            raise WeatherFailure("weather_invalid_response") from None

    def current(self, location):
        payload = self._get("/weather/v1/current/" + coordinates(location))
        try:
            item = CurrentPayload.model_validate(payload)
            observed = timestamp(item.validTime)
            if observed > now() + 60:
                raise ValueError("future observation")
            return {"condition": item.condition.text, "temperature": item.temperature.value,
                "temperatureUnit": item.temperature.unit, "humidity": round(item.humidity * 100, 2),
                "windSpeed": item.wind.speed.value, "windUnit": item.wind.speed.unit,
                "observedAt": observed, "attributions": item.metadata.attributions}
        except (ValidationError, ValueError, TypeError):
            raise WeatherFailure("weather_invalid_response") from None

    def alerts(self, location):
        payload = self._get("/weatheralert/v1/current/" + coordinates(location))
        try:
            result = AlertPayload.model_validate(payload)
            if result.metadata.zeroResult != (len(result.alerts) == 0):
                raise ValueError("incomplete snapshot")
            alerts, seen = [], set()
            for item in result.alerts:
                issued, start, end = timestamp(item.issuedTime), timestamp(item.effectiveTime), timestamp(item.expireTime)
                if issued > now() + 60 or end <= start or item.id in seen or item.id in item.messageType.supersedes:
                    raise ValueError("invalid alert lifecycle")
                seen.add(item.id)
                canonical = json.dumps(item.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                alerts.append({"sourceId": item.id, "title": item.headline[:200], "description": item.description,
                    "category": item.eventType.code, "region": location["label"],
                    "status": "cancelled" if item.messageType.code == "cancel" else "active",
                    "validFrom": start, "expiresAt": end, "observedAt": issued,
                    "supersedes": item.messageType.supersedes, "digest": hashlib.sha256(canonical.encode()).hexdigest(),
                    "attributions": result.metadata.attributions})
            return alerts
        except (ValidationError, ValueError, TypeError):
            raise WeatherFailure("weather_invalid_response") from None


def configured_weather(settings):
    from .integrations import MissingWeather
    if not any((settings.qweather_api_host, settings.qweather_credential_id, settings.qweather_developer_id,
                settings.qweather_project_id, settings.qweather_private_key_file)):
        return MissingWeather()
    return QWeather(settings)
