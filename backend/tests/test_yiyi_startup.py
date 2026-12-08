"""Configured channels use authenticated login credentials and never send in startup checks."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from app.integrations import Providers
from app.main import create_app
from app.yiyi_fixed import MissingConfiguredYiyi, configured_yiyi


@pytest.fixture
def yiyi_settings(app, tmp_path):
    config = tmp_path / "private-yiyi.json"
    config.write_text(json.dumps({"origin": "https://upstream.example.invalid",
        "organization": "org-a", "bindings": []}), encoding="utf-8")
    return replace(app.state.settings, yiyi_config_file=str(config))


def test_injected_login_adapter_keeps_configured_yiyi_without_environment_token(app, yiyi_settings, monkeypatch):
    monkeypatch.delenv("FIRE_YIYI_TOKEN", raising=False)
    app.state.test_identity.permissions.add("fire.content.send")
    supplied = Providers(identity=app.state.test_identity)
    application = create_app(yiyi_settings, supplied)
    try:
        with TestClient(application) as browser:
            browser.cookies.set("fire_session", "test-session")
            response = browser.get("/api/fire/admin/v1/manual-yiyi/capabilities",
                headers={"token": "private-browser-token"})
        assert response.status_code == 200
        assert response.json()["data"]["available"] is True
        assert application.state.providers.identity is supplied.identity
        assert application.state.providers.manual_yiyi.configuration_valid
        assert not application.state.providers.manual_yiyi.connected
        assert "private" not in response.text
    finally:
        application.state.database.dispose()


def test_explicitly_disabled_yiyi_is_not_reenabled_by_environment(app, yiyi_settings):
    disabled = MissingConfiguredYiyi()
    supplied = Providers(identity=app.state.test_identity, manual_yiyi=disabled)
    application = create_app(yiyi_settings, supplied)
    try:
        assert application.state.providers.manual_yiyi is disabled
        assert not disabled.connected
    finally:
        application.state.database.dispose()


def test_custom_yiyi_adapter_is_preserved(app, yiyi_settings):
    custom = object()
    application = create_app(yiyi_settings, Providers(identity=app.state.test_identity, manual_yiyi=custom))
    try:
        assert application.state.providers.manual_yiyi is custom
    finally:
        application.state.database.dispose()


@pytest.mark.parametrize("problem,reason,visible", [
    ("path", "config_path_missing", "FIRE_YIYI_CONFIG_FILE"),
    ("file", "config_unreadable", "读取"),
    ("json", "config_invalid_json", "JSON"),
    ("schema", "config_invalid_schema", "结构"),
    ("origin", "origin_invalid", "地址"),
    ("organization", "bindings_invalid", "单位"),
    ("bindings", "bindings_invalid", "绑定"),
])
def test_missing_or_invalid_configuration_has_a_specific_safe_reason(yiyi_settings, problem, reason, visible):
    settings = yiyi_settings
    config = Path(settings.yiyi_config_file)
    value = json.loads(config.read_text(encoding="utf-8"))
    if problem == "path":
        settings = replace(settings, yiyi_config_file="")
    elif problem == "file":
        settings = replace(settings, yiyi_config_file=str(config.parent / "private-missing.json"))
    elif problem == "json":
        config.write_text("{private-invalid", encoding="utf-8")
    elif problem == "schema":
        config.write_text("[]", encoding="utf-8")
    else:
        value[problem] = "http://private-host.invalid" if problem == "origin" else " " if problem == "organization" else [{}]
        config.write_text(json.dumps(value), encoding="utf-8")
    provider = configured_yiyi(settings)
    assert not provider.connected
    assert getattr(provider, "config_error", "") == reason
    assert visible in provider.reason
    assert "private" not in provider.reason


def test_configuration_rejects_embedded_token_even_with_authenticated_login(app, yiyi_settings):
    config = Path(yiyi_settings.yiyi_config_file)
    value = json.loads(config.read_text(encoding="utf-8"))
    value["token"] = "private-file-token"
    config.write_text(json.dumps(value), encoding="utf-8")
    settings = yiyi_settings
    application = create_app(settings, Providers(identity=app.state.test_identity))
    try:
        with TestClient(application) as browser:
            browser.cookies.set("fire_session", "test-session")
            response = browser.get("/api/fire/admin/v1/manual-yiyi/capabilities", headers={"token": "private-browser-token"})
        assert response.status_code == 200 and response.json()["data"]["available"] is False
        assert "private" not in response.text
    finally:
        application.state.database.dispose()


@pytest.mark.parametrize("enabled", [True, False])
def test_configuration_cli_checks_process_environment_without_disclosing_secrets(yiyi_settings, tmp_path, enabled):
    env = {**os.environ, "PYTHONUTF8": "1", "FIRE_DATA_DIR": str(tmp_path / "unused-data"),
        "FIRE_YIYI_CONFIG_FILE": yiyi_settings.yiyi_config_file if enabled else "",
        "FIRE_YIYI_TOKEN": "private-expired-environment-token"}
    result = subprocess.run([sys.executable, "-m", "app.cli", "check-yiyi"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8", env=env, timeout=20)
    assert result.returncode == (0 if enabled else 1), result.stderr
    expected = {"configured": True, "bindingCount": 0, "scope": "configuration_only",
                "credentialSource": "current_session"} if enabled else {
        "configured": False, "errorKey": "yiyi_configuration_invalid", "reason": "config_path_missing"}
    assert json.loads(result.stdout) == expected
    assert "private" not in result.stdout + result.stderr
    assert not (tmp_path / "unused-data").exists()
