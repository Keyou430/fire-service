import sqlite3
from pathlib import Path
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db import migrate


def test_upgrade_preserves_existing_alert_and_legacy_rules(tmp_path):
    settings = Settings(data_dir=tmp_path)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "0001_initial")
    with sqlite3.connect(tmp_path / "fire.db") as db:
        db.execute("INSERT INTO weather_alerts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("legacy-alert", "org-a", "legacy-source", "source-a", 3, "旧预警", "保留历史", "fire-risk", "region", "active", 1, 2, 1))
        db.execute("INSERT INTO reminder_configs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("legacy-rule", "org-a", "保留旧表", "legacy", "{}", 1, "draft", "tester"))
    migrate(settings)
    with sqlite3.connect(tmp_path / "fire.db") as db:
        row = db.execute("SELECT id, revision, title, location_revision, source_digest, attributions FROM weather_alerts").fetchone()
        assert row == ("legacy-alert", 3, "旧预警", None, "", "[]")
        assert db.execute("SELECT id FROM reminder_configs").fetchone()[0] == "legacy-rule"
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0009_yiyi_publications"
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_publication_upgrade_retires_pending_delivery_without_deleting_history(tmp_path):
    settings = Settings(data_dir=tmp_path)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "0004_operations")
    with sqlite3.connect(tmp_path / "fire.db") as db:
        def insert(table, values):
            columns = db.execute(f"PRAGMA table_info({table})").fetchall()
            for _, name, kind, required, default, _ in columns:
                if name not in values:
                    values[name] = ("" if "CHAR" in kind or "TEXT" in kind else 0) if required and default is None else None
            names = list(values)
            db.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})", [values[name] for name in names])
        insert("articles", {"id": "legacy", "organization": "org-a", "revision": 1, "publication_batch": "legacy"})
        for status in ["queued", "scheduled", "sending"]:
            insert("dispatches", {"id": status, "organization": "org-a", "article_id": "legacy", "article_revision": 1,
                "business_key": status, "request_key": status, "status": status})
        insert("delivery_attempts", {"id": "attempt", "dispatch_id": "sending", "attempt_no": 1, "status": "sending"})
    migrate(settings)
    with sqlite3.connect(tmp_path / "fire.db") as db:
        assert db.execute("SELECT id,status FROM dispatches ORDER BY id").fetchall() == [("queued", "blocked"), ("scheduled", "blocked"), ("sending", "unknown")]
        assert db.execute("SELECT status FROM delivery_attempts WHERE id='attempt'").fetchone() == ("unknown",)
        assert db.execute("SELECT publication_version,scheduled_at FROM articles WHERE id='legacy'").fetchone() == (1, None)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
