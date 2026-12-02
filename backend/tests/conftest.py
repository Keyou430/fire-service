from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import migrate
from app.integrations import Identity, IntegrationUnavailable, Providers
from app.main import create_app


class TestIdentity:
    # Test-only adapter: never imported by production code.
    def __init__(self):
        self.permissions = {"fire.content.edit", "fire.content.publish",
                            "fire.weather.review", "fire.weather.configure", "fire.weather.credentials.manage", "fire.map.manage",
                            "fire.read"}

    def verify_session(self, token):
        if token != "test-session":
            raise IntegrationUnavailable("identity")
        return Identity("tester", "org-a", frozenset(self.permissions), "p1", "csrf-test")

    def current_identity(self, subject, organization):
        return Identity(subject, organization, frozenset(self.permissions), "p1", "csrf-test")

    def audience(self, key, organization):
        if key != "all-staff":
            raise IntegrationUnavailable("audience")
        return {"key": key, "version": "a1", "organization": organization, "label": "测试全员", "count": 2}


@pytest.fixture
def app(tmp_path):
    settings = Settings(data_dir=tmp_path, public_origin="https://fire.example.test")
    migrate(settings)
    identity = TestIdentity()
    application = create_app(settings, Providers(identity=identity))
    application.state.test_identity = identity
    yield application
    application.state.database.dispose()


@pytest.fixture
def client(app):
    with TestClient(app) as value:
        value.cookies.set("fire_session", "test-session")
        value.headers.update({"X-CSRF-Token": "csrf-test", "Origin": "https://fire.example.test"})
        yield value


@pytest.fixture
def article(client):
    result = client.post("/api/fire/admin/v1/articles", json={"title": "消防知识", "content": "<p>人离断电</p>"})
    assert result.status_code == 200, result.text
    return result.json()["data"]


def publish(client, article):
    return client.post(f"/api/fire/admin/v1/articles/{article['id']}/publish", json={"revision": article["revision"], "publicationVersion": article["publicationVersion"]})


def transition(client, article, action, **extra):
    return client.post(f"/api/fire/admin/v1/articles/{article['id']}/{action}",
        json={"revision": article["revision"], "publicationVersion": article["publicationVersion"], **extra})
