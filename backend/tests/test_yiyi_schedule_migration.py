"""The incremental migration preserves previously confirmed manual-send records."""
import sqlite3
from pathlib import Path
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db import migrate


def test_upgrade_from_0006_preserves_manual_tasks_and_null_means_immediate(tmp_path):
    settings = Settings(data_dir=tmp_path)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "0006_manual_yiyi")
    with sqlite3.connect(tmp_path / "fire.db") as db:
        def insert(table, values):
            for _, name, kind, required, default, _ in db.execute(f"PRAGMA table_info({table})").fetchall():
                if name not in values and required and default is None:
                    values[name] = "" if "CHAR" in kind or "TEXT" in kind else 0
            names = list(values)
            db.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})", list(values.values()))
        insert("articles", {"id": "prior-article", "organization": "org-a", "revision": 1})
        insert("dispatches", {"id": "prior-task", "article_id": "prior-article", "organization": "org-a",
            "business_key": "prior", "request_key": "prior", "mode": "manual-yiyi", "status": "accepted"})
        insert("manual_yiyi_previews", {"id": "prior-preview", "article_id": "prior-article", "organization": "org-a",
            "dispatch_id": "prior-task", "actor": "tester", "title": "历史人工发送", "result": '{"status":"accepted"}'})
    migrate(settings)
    with sqlite3.connect(tmp_path / "fire.db") as db:
        assert db.execute("SELECT title,scheduled_at,result FROM manual_yiyi_previews").fetchone() == ("历史人工发送", None, '{"status":"accepted"}')
        assert db.execute("SELECT id,status,mode FROM dispatches").fetchone() == ("prior-task", "accepted", "manual-yiyi")
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0009_yiyi_publications",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
