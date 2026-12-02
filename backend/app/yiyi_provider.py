"""Internal adapter boundary. No real directory/scoped send endpoint has been supplied.

A connected implementation must resolve only the actor's authorized organization,
include every active member for `all`, honor EXACT eligible IDs on submit and
forward the durable idempotency key. query() is read-only and must never submit.
The current gray C09 ignores audienceKey, so it cannot implement this boundary.
"""
from typing import Protocol
from .integrations import Identity, IntegrationUnavailable
from .manual_yiyi_schemas import YiyiAudience, YiyiMemberPage, YiyiReceipt


class ManualYiyiProvider(Protocol):
    connected: bool

    def members(self, identity: Identity, keyword: str, cursor: str | None, limit: int) -> YiyiMemberPage: ...
    def resolve(self, identity: Identity, scope: str, member_ids: list[str]) -> YiyiAudience: ...
    def submit(self, identity: Identity, payload: dict, idempotency_key: str) -> YiyiReceipt: ...
    def query(self, identity: Identity, idempotency_key: str, provider_task_id: str | None) -> YiyiReceipt | None: ...


class MissingManualYiyi:
    connected = False

    def __getattr__(self, name):
        if name not in {'members', 'resolve', 'submit', 'query'}:
            raise AttributeError(name)
        def unavailable(*args, **kwargs):
            raise IntegrationUnavailable('manual_yiyi')
        return unavailable
