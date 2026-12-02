import json
import sqlite3
import pytest
from app.backup import full_backup, verify_backup, restore_isolated
from app.config import Settings
from app.db import connect
from app import models as m
from conftest import publish
from test_media import png
from test_operations import alert
from app.time import now


def populate(client, article):
    publish(client, article)
    assert client.post("/api/fire/admin/v1/floor-maps/28F", data={"revision": "0", "operationId": "backup-full"},
        files={"file": ("map.png", png(), "image/png")}).status_code == 200
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
    private = Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    assert client.put("/api/fire/admin/v1/weather-credentials", json={"revision": 0,
        "apiHost": "test.qweatherapi.com", "credentialId": "TEST-KID", "developerId": "TEST-ISS",
        "projectId": "TEST-SUB", "privateKey": private}).status_code == 200
    return private


def test_full_backup_and_isolated_recovery_preserve_references_without_replaying(app, client, article, tmp_path):
    from datetime import datetime, timezone, timedelta
    from conftest import transition
    private = populate(client, article)
    alert(app)
    draft = client.post("/api/fire/admin/v1/articles", json={"title": "恢复预约", "content": "<p>待发布</p>"}).json()["data"]
    future = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0).isoformat()
    assert transition(client, draft, "schedule", scheduledAt=future).status_code == 200
    with app.state.database.begin() as db:
        db.add(m.WeatherSettings(organization="org-a", enabled=True, poll_seconds=300, fresh_seconds=900, event_codes='["1025"]', updated_by="test"))
        db.add(m.WorkerState(key="publication", owner="old", heartbeat_at=now(), lease_until=now()+120))
    source = tmp_path.parent / (tmp_path.name+"-complete")
    restored = tmp_path.parent / (tmp_path.name+"-rehearsal")
    assert full_backup(app.state.settings, source)["verified"]
    manifest = verify_backup(source)
    assert len(manifest["files"]) == 3 and private not in json.dumps(manifest)
    assert restore_isolated(app.state.settings, source, restored)["liveJobsDisabled"]
    settings = Settings(data_dir=restored)
    database = connect(settings)
    try:
        with database() as db:
            assert db.get(m.Article, article["id"]).published_revision == 1
            assert db.get(m.Article, draft["id"]).scheduled_at is None
            assert db.scalar(__import__('sqlalchemy').select(m.PublicationJob).where(m.PublicationJob.article_id == draft["id"])).reason == "restored_requires_review"
            media = db.scalar(__import__('sqlalchemy').select(m.Media))
            assert (settings.media_dir / media.storage_key).is_file()
            assert not db.get(m.WeatherSettings, "org-a").enabled
            assert db.get(m.WorkerState, "publication").lease_until == 0
            credential = db.get(m.WeatherCredentials, "org-a")
            assert (restored / "weather-secrets" / credential.key_storage_key).read_text() == private
        with app.state.database() as db:
            assert db.get(m.WeatherSettings, "org-a").enabled
            assert db.get(m.Article, draft["id"]).scheduled_at is not None
    finally:
        database.dispose()


@pytest.mark.parametrize("corruption", ["checksum", "missing", "path", "reference"])
def test_backup_rejects_corruption_before_restoring(app, client, article, tmp_path, corruption):
    populate(client, article)
    source = tmp_path.parent / (tmp_path.name+"-backup")
    destination = tmp_path.parent / (tmp_path.name+"-restore")
    full_backup(app.state.settings, source)
    manifest_file = source / "manifest.json"
    manifest = json.loads(manifest_file.read_text())
    media = next(v for v in manifest["files"] if v["path"].startswith("media/"))
    if corruption == "checksum":
        (source / media["path"]).write_bytes(b"tampered")
    elif corruption == "missing":
        (source / media["path"]).unlink()
    elif corruption == "path":
        media["path"] = "../outside"
        manifest_file.write_text(json.dumps(manifest))
    else:
        manifest["files"].remove(media)
        manifest_file.write_text(json.dumps(manifest))
    with pytest.raises((ValueError, OSError)):
        restore_isolated(app.state.settings, source, destination)
    assert not destination.exists()


def test_backup_and_restore_refuse_existing_or_nested_destination(app, tmp_path):
    with pytest.raises(ValueError):
        full_backup(app.state.settings, tmp_path / "nested")
    outside = tmp_path.parent / (tmp_path.name+"-snapshot")
    full_backup(app.state.settings, outside)
    marker = tmp_path / "keep.txt"
    marker.write_text("keep")
    with pytest.raises((ValueError, FileExistsError)):
        restore_isolated(app.state.settings, outside, tmp_path)
    assert marker.read_text() == "keep"
    with pytest.raises(FileExistsError):
        full_backup(app.state.settings, outside)


def test_media_grants_expire_and_cleanup_keeps_current_and_history(app, client):
    from sqlalchemy import select, func
    from app.maintenance import run_once
    for revision in range(2):
        assert client.post("/api/fire/admin/v1/floor-maps/28F", data={"revision": str(revision), "operationId": str(revision)},
            files={"file": ("map.png", png(), "image/png")}).status_code == 200
    current = client.get("/api/fire/v1/floors/28F/map").json()["data"]
    with app.state.database.begin() as db:
        for grant in db.scalars(select(m.FileGrant)):
            grant.expires_at = now()-1
    assert client.get(current["imageUrl"]).status_code == 403
    assert run_once(app.state.database)["fileGrants"] > 0
    refreshed = client.get("/api/fire/v1/floors/28F/map").json()["data"]
    assert refreshed["version"] == "2" and client.get(refreshed["imageUrl"]).status_code == 200
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.FloorMap)) == 2
        assert db.scalar(select(func.count()).select_from(m.Media)) == 2


def test_body_media_expiry_is_explicit_and_requery_issues_new_permit(client):
    media = client.post("/api/fire/admin/v1/article-media", files={"file": ("a.png", png(), "image/png")}).json()["data"]
    created = client.post("/api/fire/admin/v1/articles", json={"title": "带图正文", "content": f'<img src="/api/fire/media/{media["id"]}">'}).json()["data"]
    publish(client, created)
    url = f"/api/fire/v1/news/{created['id']}"
    first, second = client.get(url).json()["data"], client.get(url).json()["data"]
    assert first["mediaExpiresAt"] and first["content"] != second["content"]
