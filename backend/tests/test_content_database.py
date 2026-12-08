"""Content persistence must survive concurrent publishing and reject misleading backups."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json
import sqlite3
import subprocess
import sys
import os
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event, select

from app import content, worker, models as m
from app.backup import full_backup, verify_backup, restore_isolated
from app.config import Settings
from conftest import publish, transition


def test_different_articles_can_publish_concurrently_without_order_collision(app, client, article):
    other = client.post("/api/fire/admin/v1/articles", json={"title": "另一篇", "content": "<p>正文</p>"}).json()["data"]
    gate = Barrier(2)

    def synchronize_unprotected_reads(connection, cursor, statement, parameters, context, executemany):
        # 只同步没有 SQLite 写事务保护的 MAX 读取；写锁生效后两个请求本就不应同时到达这里。
        if (statement.lower().strip().startswith("select") and "max(articles.publication_order)" in statement.lower()
                and not connection.connection.driver_connection.in_transaction):
            gate.wait(timeout=5)

    event.listen(app.state.database.engine, "after_cursor_execute", synchronize_unprotected_reads)
    def send(item):
        with TestClient(app) as browser:
            browser.cookies.set("fire_session", "test-session")
            browser.headers.update({"Origin": app.state.settings.public_origin, "X-CSRF-Token": "csrf-test"})
            return publish(browser, item)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(send, [article, other]))
    finally:
        event.remove(app.state.database.engine, "after_cursor_execute", synchronize_unprotected_reads)
    assert [response.status_code for response in responses] == [200, 200]
    with app.state.database() as db:
        assert list(db.scalars(select(m.Article.publication_order).order_by(m.Article.publication_order))) == [1, 2]


@pytest.mark.parametrize("pointer", ["revision", "published_revision", "scheduled_revision"])
def test_backup_rejects_missing_article_revision_even_when_sqlite_checks_pass(app, client, article, tmp_path, pointer):
    with app.state.database.begin() as db:
        setattr(db.get(m.Article, article["id"]), pointer, 999)
    with sqlite3.connect(app.state.settings.data_dir / "fire.db") as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(ValueError, match="content_revision_reference_invalid"):
        full_backup(app.state.settings, tmp_path.parent / (tmp_path.name + "-backup"))


@pytest.mark.parametrize("value", ['["' + 'f' * 32 + '"]', '{"id": "bad"}', 'not-json'])
def test_backup_rejects_invalid_json_media_reference(app, client, article, tmp_path, value):
    with app.state.database.begin() as db:
        db.get(m.ArticleRevision, (article["id"], 1)).media_ids = value
    with pytest.raises(ValueError, match="content_media_reference_invalid"):
        full_backup(app.state.settings, tmp_path.parent / (tmp_path.name + "-backup"))


def test_backup_rejects_cross_organization_media_reference(app, client, article, tmp_path):
    from test_media import png
    upload = client.post("/api/fire/admin/v1/article-media", files={"file": ("image.png", png(), "image/png")}).json()["data"]
    with app.state.database.begin() as db:
        db.get(m.Media, upload["id"]).organization = "other-unit"
        db.get(m.ArticleRevision, (article["id"], 1)).media_ids = json.dumps([upload["id"]])
    with pytest.raises(ValueError, match="content_media_reference_invalid"):
        full_backup(app.state.settings, tmp_path.parent / (tmp_path.name + "-backup"))


def test_backup_rejects_body_and_media_id_list_disagreement(app, client, article, tmp_path):
    from test_media import png
    upload = client.post("/api/fire/admin/v1/article-media", files={"file": ("image.png", png(), "image/png")}).json()["data"]
    with app.state.database.begin() as db:
        db.get(m.ArticleRevision, (article["id"], 1)).content = '<img src="/api/fire/media/' + upload["id"] + '">'
    with pytest.raises(ValueError, match="content_media_reference_invalid"):
        full_backup(app.state.settings, tmp_path.parent / (tmp_path.name + "-backup"))


@pytest.mark.parametrize("corrupted", [False, True])
def test_content_database_check_is_readonly_and_returns_safe_error(app, client, article, corrupted):
    if corrupted:
        with app.state.database.begin() as db:
            db.get(m.Article, article["id"]).revision = 999
    source = app.state.settings.data_dir / "fire.db"
    before = source.read_bytes()
    result = subprocess.run([sys.executable, "-m", "app.cli", "check-content-db"], capture_output=True,
        text=True, encoding="utf-8", env={**os.environ, "FIRE_DATA_DIR": str(app.state.settings.data_dir), "PYTHONUTF8": "1"})
    assert result.returncode == (1 if corrupted else 0), result.stderr
    payload = json.loads(result.stdout)
    assert payload["verified"] is (not corrupted)
    assert "消防知识" not in result.stdout and "org-a" not in result.stdout and "tester" not in result.stdout
    assert source.read_bytes() == before
    if corrupted:
        assert payload["reason"] == "content_revision_reference_invalid"


def test_content_database_check_missing_database_does_not_create_one(tmp_path):
    missing = tmp_path / "not-created"
    result = subprocess.run([sys.executable, "-m", "app.cli", "check-content-db"], capture_output=True,
        text=True, encoding="utf-8", env={**os.environ, "FIRE_DATA_DIR": str(missing), "PYTHONUTF8": "1"})
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"verified": False, "reason": "content_database_unavailable"}
    assert not missing.exists()


def test_manual_publish_and_due_worker_share_one_order_sequence(app, client, article, monkeypatch):
    timestamp = (worker.now() // 60 + 1) * 60
    clock = {"time": timestamp}
    monkeypatch.setattr(content, "now", lambda: clock["time"])
    monkeypatch.setattr(worker, "now", lambda: clock["time"])
    other = client.post("/api/fire/admin/v1/articles", json={"title": "定时文章", "content": "<p>正文</p>"}).json()["data"]
    due = datetime.fromtimestamp(timestamp + 60, timezone.utc).isoformat()
    assert transition(client, other, "schedule", scheduledAt=due).status_code == 200
    clock["time"] += 60
    gate = Barrier(2)

    def immediate():
        gate.wait(timeout=5)
        return publish(client, article)

    def scheduled():
        gate.wait(timeout=5)
        return worker.run_once(app.state.database, app.state.settings, app.state.providers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        manual = pool.submit(immediate)
        automatic = pool.submit(scheduled)
        assert manual.result(timeout=10).status_code == 200
        assert automatic.result(timeout=10)["published"] == 1
    with app.state.database() as db:
        assert list(db.scalars(select(m.Article.publication_order).order_by(m.Article.publication_order))) == [1, 2]
        assert list(db.scalars(select(m.PublicationJob.status))) == ["published", "published"]


@pytest.mark.parametrize("schema", ["0007_yiyi_schedule", "0008_weather_content", "0009_yiyi_publications", "0010_cos_image_url"])
def test_logical_validation_preserves_supported_legacy_backup_and_restore(tmp_path, schema):
    source = tmp_path / "source"
    source.mkdir()
    settings = Settings(data_dir=source)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, schema)
    with sqlite3.connect(source / "fire.db") as db:
        db.execute("INSERT INTO articles (id,organization,revision,publication_batch,kind,withdrawn,created_at) VALUES (?,?,?,?,?,?,?)",
                   ("a" * 32, "legacy-unit", 1, "b" * 32, "news", False, 1))
        db.execute("INSERT INTO article_revisions (article_id,revision,title,summary,content,media_ids,author,created_at) VALUES (?,?,?,?,?,?,?,?)",
                   ("a" * 32, 1, "历史文章", "", "<p>原正文</p>", "[]", "legacy-actor", 1))
    backup = tmp_path / "backup"
    assert full_backup(settings, backup)["verified"] is True
    assert verify_backup(backup)["schema"] == schema
    restored = tmp_path / "restored"
    assert restore_isolated(settings, backup, restored)["verified"] is True
    with sqlite3.connect(restored / "fire.db") as db:
        assert db.execute("SELECT content FROM article_revisions").fetchone() == ("<p>原正文</p>",)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (schema,)
