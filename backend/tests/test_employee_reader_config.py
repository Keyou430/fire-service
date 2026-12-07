import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app.employee_reader import configured
from app.errors import DomainError


def reader_config():
    return {"subjectPath": ["employeeId"], "organizationPath": ["unitId"],
            "bindings": [{"unit": "unit-private", "employee": "employee-private",
                          "subject": "subject-private", "organization": "organization-private"}]}


def run_check(tmp_path, monkeypatch, config=None, raw=None):
    monkeypatch.setenv("FIRE_DATA_DIR", str(tmp_path / "unused-data"))
    monkeypatch.setenv("FIRE_BDC_READER_SIGNING_KEY", "private-signing-key" * 3)
    path = tmp_path / "private-reader.json"
    path.write_text(raw if raw is not None else json.dumps(config or reader_config()), encoding="utf-8")
    monkeypatch.setenv("FIRE_BDC_READER_CONFIG", str(path))


def check_cli():
    return subprocess.run([sys.executable, "-m", "app.cli", "check-employee-reader"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"}, timeout=20)


def test_checker_reports_valid_config_without_exposing_keys_or_people(tmp_path, monkeypatch):
    run_check(tmp_path, monkeypatch)
    result = check_cli()
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"configured": True, "bindingCount": 1,
                                        "scope": "configuration_only"}
    assert "private" not in result.stdout + result.stderr
    assert not (tmp_path / "unused-data").exists()


@pytest.mark.parametrize("problem,reason", [
    ("key", "signing_key_missing_or_short"), ("path", "config_path_missing"),
    ("unreadable", "config_unreadable"), ("json", "config_invalid_json"),
    ("schema", "config_invalid_schema"), ("empty", "bindings_empty"),
])
def test_checker_names_configuration_failure_without_exposing_values(tmp_path, monkeypatch, problem, reason):
    config = reader_config()
    if problem == "empty":
        config["bindings"] = []
    run_check(tmp_path, monkeypatch, config=config,
              raw="{private-invalid" if problem == "json" else "[]" if problem == "schema" else None)
    if problem == "key":
        monkeypatch.delenv("FIRE_BDC_READER_SIGNING_KEY")
    elif problem == "path":
        monkeypatch.delenv("FIRE_BDC_READER_CONFIG")
    elif problem == "unreadable":
        monkeypatch.setenv("FIRE_BDC_READER_CONFIG", str(tmp_path / "private-missing.json"))
    result = check_cli()
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"configured": False,
        "errorKey": "employee_reader_unconfigured", "reason": reason}
    assert "private" not in result.stdout + result.stderr


@pytest.mark.parametrize("value", [[], None, {"subjectPath": ["id"], "organizationPath": ["unit"], "bindings": "private"},
    {"subjectPath": ["id"], "organizationPath": ["unit"], "bindings": [None]},
    {**reader_config(), "bindings": reader_config()["bindings"] * 2}])
def test_malformed_mapping_fails_closed_as_configuration_error(tmp_path, monkeypatch, value):
    run_check(tmp_path, monkeypatch, raw=json.dumps(value))
    with pytest.raises(DomainError) as caught:
        configured()
    assert caught.value.status == 503 and caught.value.key == "employee_reader_unconfigured"
    assert "private" not in caught.value.message


@pytest.mark.parametrize("step", [-1, True, False, 0.0, None, {}, [], ""])
def test_reader_rejects_invalid_array_path_step(tmp_path, monkeypatch, step):
    config = reader_config()
    config["organizationPath"] = ["departments", step, "id"]
    run_check(tmp_path, monkeypatch, config=config)
    with pytest.raises(DomainError) as caught:
        configured()
    assert caught.value.status == 503 and caught.value.reason == "config_invalid_schema"


def test_http_configuration_error_stays_generic_and_never_calls_profile(client, monkeypatch):
    monkeypatch.delenv("FIRE_BDC_READER_SIGNING_KEY", raising=False)
    monkeypatch.delenv("FIRE_BDC_READER_CONFIG", raising=False)
    def unexpected(*args, **kwargs):
        pytest.fail("Unconfigured employee reader must not call the upstream profile")
    monkeypatch.setattr("httpx.post", unexpected)
    response = client.post("/api/fire/v1/employee-session", headers={"token": "private-business-token"})
    assert response.status_code == 503
    assert response.json()["errorKey"] == "employee_reader_unconfigured"
    assert "reason" not in response.json()
    assert "private" not in response.text and "signing_key" not in response.text
