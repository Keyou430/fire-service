"""Reserved SG/W boundaries. No guessed URLs or production mock identities."""
from dataclasses import dataclass, field
from typing import Protocol

from .errors import DomainError


class IntegrationUnavailable(DomainError):
    def __init__(self, name):
        super().__init__(503, name + "_not_connected", "接口待提供/未接入")


@dataclass(frozen=True)
class Identity:
    subject: str
    organization: str
    permissions: frozenset[str]
    permissions_version: str
    csrf: str


class IdentityProvider(Protocol):
    def verify_session(self, token: str) -> Identity: ...
    def current_identity(self, subject: str, organization: str) -> Identity: ...


class MissingIdentity:
    def verify_session(self, token):
        raise IntegrationUnavailable("identity")

    def current_identity(self, subject, organization):
        raise IntegrationUnavailable("identity")


class MissingWeather:
    connected = False

    def __init__(self, status="not_connected"):
        self.status = status

    def current(self, location):
        raise IntegrationUnavailable("external_weather")

    def alerts(self, location):
        raise IntegrationUnavailable("external_weather")


class MissingNotifications:
    connected = False

    def recipients(self, organization):
        raise IntegrationUnavailable("shuguan_notifications")

    def send(self, payload, idempotency_key):
        raise IntegrationUnavailable("shuguan_notifications")


def missing_manual_yiyi():
    from .yiyi_fixed import MissingConfiguredYiyi
    return MissingConfiguredYiyi()


@dataclass
class Providers:
    identity: IdentityProvider = field(default_factory=MissingIdentity)
    weather: object = field(default_factory=MissingWeather)
    notifications: object = field(default_factory=MissingNotifications)

    manual_yiyi: object = field(default_factory=missing_manual_yiyi)

    def status(self, db=None, organization=None):
        weather = weather_for(self, db, organization) if db is not None and organization else self.weather
        return {"identity": "not_connected" if isinstance(self.identity, MissingIdentity) else "connected",
                "externalWeather": getattr(weather, "status", "connected" if weather.connected else "not_connected"),
                "shuguanNotifications": "connected" if self.notifications.connected else "not_connected"}


def weather_for(providers, db, organization):
    if hasattr(providers.weather, "for_organization"):
        return providers.weather.for_organization(db, organization)
    return providers.weather


def configured_providers(settings):
    from .weather_settings import ManagedWeather
    from .yiyi_fixed import configured_yiyi
    return Providers(weather=ManagedWeather(settings), manual_yiyi=configured_yiyi(settings))
