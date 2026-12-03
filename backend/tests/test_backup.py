import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from conftest import publish
from test_media import png


def test_database_backup_preserves_publication_and_floor_references(app, client, article, tmp_path):
    publish(client, article)
    floor = client.post("/api/fire/admin/v1/floor-maps/28F", data={"revision": "0", "operationId": "backup-test"}, files={"file": ("map.png", png(), "image/png")})
    assert floor.status_code == 200
    destination = tmp_path / "snapshot.db"
    result = subprocess.run([sys.executable, "-m", "app.cli", "backup", "--output", str(destination)],
                            env={**os.environ, "FIRE_DATA_DIR": str(app.state.settings.data_dir), "PYTHONUTF8": "1"},
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    connection = sqlite3.connect(destination)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT published_revision FROM articles WHERE id=?", (article["id"],)).fetchone()[0] == 1
        storage_key = connection.execute("SELECT media.storage_key FROM floor_current JOIN floor_maps ON floor_current.map_id=floor_maps.id JOIN media ON floor_maps.media_id=media.id").fetchone()[0]
        assert (app.state.settings.media_dir / storage_key).is_file()
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0009_yiyi_publications"
    finally:
        connection.close()


def test_database_backup_preserves_weather_location(app, client, tmp_path):
    from test_weather_integration import location
    result = client.put("/api/fire/admin/v1/weather-location", json=location())
    assert result.status_code == 200
    destination = tmp_path / "weather-snapshot.db"
    process = subprocess.run([sys.executable, "-m", "app.cli", "backup", "--output", str(destination)],
        env={**os.environ, "FIRE_DATA_DIR": str(app.state.settings.data_dir), "PYTHONUTF8": "1"},
        capture_output=True, text=True, encoding="utf-8")
    assert process.returncode == 0, process.stderr
    with sqlite3.connect(destination) as db:
        assert db.execute("SELECT label, revision, confirmed_by FROM weather_locations").fetchone() == ("隔离测试大厦", 1, "tester")
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_backup_references_and_controlled_secret_copy_restore_weather_credentials(app, client, tmp_path):
    import shutil
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
    from app import models as m
    from app.config import Settings
    from app.db import connect
    from app.integrations import configured_providers, weather_for
    key = Ed25519PrivateKey.generate()
    value = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    response = client.put("/api/fire/admin/v1/weather-credentials", json={"revision": 0,
        "apiHost": "backup-test.qweatherapi.com", "credentialId": "TEST-KID", "developerId": "TEST-ISS",
        "projectId": "TEST-SUB", "privateKey": value})
    assert response.status_code == 200
    with app.state.database.begin() as db:
        db.add(m.WeatherSettings(organization="org-a", revision=1, enabled=True, poll_seconds=300,
            fresh_seconds=900, event_codes='["1025"]', updated_by="test-backup"))
    restored = tmp_path / "isolated-restore"
    restored.mkdir()
    destination = restored / "fire.db"
    process = subprocess.run([sys.executable, "-m", "app.cli", "backup", "--output", str(destination)],
        env={**os.environ, "FIRE_DATA_DIR": str(app.state.settings.data_dir), "PYTHONUTF8": "1"},
        capture_output=True, text=True, encoding="utf-8")
    assert process.returncode == 0, process.stderr
    assert "PRIVATE KEY" not in process.stdout and value not in process.stdout
    shutil.copytree(app.state.settings.data_dir / "weather-secrets", restored / "weather-secrets")
    settings = Settings(data_dir=restored)
    database = connect(settings)
    try:
        with database() as db:
            provider = weather_for(configured_providers(settings), db, "org-a")
            assert provider.connected and provider.settings.qweather_project_id == "TEST-SUB"
    finally:
        database.dispose()
