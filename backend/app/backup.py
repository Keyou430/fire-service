"""Verified directory backups and non-replaying isolated recovery rehearsals."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from .time import now
from .content_integrity import validate_content_references

SCHEMA = "0011_reader_sessions"
SUPPORTED_SCHEMAS = {"0007_yiyi_schedule", "0008_weather_content", "0009_yiyi_publications", "0010_cos_image_url", SCHEMA}
ALLOWED = re.compile(r"(?:fire\.db|media/[a-f0-9]{48}\.(?:png|mp4)|weather-secrets/[a-f0-9]{32}\.(?:pem|key))")


def digest(file):
    value = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def readonly(file):
    return sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True)


def references(db_file):
    with readonly(db_file) as db:
        # 同一次只读快照核验所有指针，避免在线检查时混用并发保存前后的版本。
        db.execute("BEGIN")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("database_integrity_failed")
        if db.execute("SELECT version_num FROM alembic_version").fetchone()[0] not in SUPPORTED_SCHEMAS:
            raise ValueError("backup_schema_mismatch")
        validate_content_references(db)
        files = {"fire.db": None}
        for key, sha in db.execute("SELECT storage_key, sha256 FROM media"):
            files["media/" + key] = sha
        for (key,) in db.execute("SELECT key_storage_key FROM weather_credentials"):
            files["weather-secrets/" + key] = None
    if any(not ALLOWED.fullmatch(name) for name in files):
        raise ValueError("backup_invalid_reference")
    return files


def safe_file(folder, name):
    if not ALLOWED.fullmatch(name):
        raise ValueError("backup_invalid_path")
    file = folder / name
    if file.is_symlink() or any(p.is_symlink() for p in file.parents if p != folder.parent):
        raise ValueError("backup_symlink_rejected")
    if not file.is_file():
        raise ValueError("backup_file_missing")
    return file


def new_directory(destination, *sources):
    destination = Path(destination).resolve()
    for source in sources:
        source = Path(source).resolve()
        if destination == source or destination.is_relative_to(source) or source.is_relative_to(destination):
            raise ValueError("backup_destination_must_be_isolated")
    destination.mkdir(mode=0o700)  # Atomic refusal to overwrite any existing destination.
    return destination


def copy_private(source, destination):
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with source.open("rb") as stream, destination.open("xb") as target:
        os.chmod(destination, 0o600)
        shutil.copyfileobj(stream, target)
        target.flush()
        os.fsync(target.fileno())


def full_backup(settings, output):
    source = settings.data_dir.resolve()
    destination = new_directory(output, source)
    # Media and key files are immutable and retained. DB backup first fixes the reference set.
    with readonly(source / "fire.db") as database, sqlite3.connect(destination / "fire.db") as backup:
        database.backup(backup)
    os.chmod(destination / "fire.db", 0o600)
    refs = references(destination / "fire.db")
    for name in refs:
        if name != "fire.db":
            copy_private(safe_file(source, name), destination / name)
    files = [{"path": name, "bytes": safe_file(destination, name).stat().st_size,
              "sha256": digest(destination / name)} for name in sorted(refs)]
    with readonly(destination / "fire.db") as database:
        schema = database.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    manifest = {"format": 1, "schema": schema, "createdAt": now(), "files": files}
    with (destination / "manifest.json").open("x", encoding="utf-8") as stream:
        os.chmod(destination / "manifest.json", 0o600)
        json.dump(manifest, stream, ensure_ascii=False, indent=2)
    verify_backup(destination)
    return {"files": len(files), "verified": True}


def verify_backup(source):
    source = Path(source).resolve()
    manifest_file = source / "manifest.json"
    if manifest_file.is_symlink() or manifest_file.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("backup_invalid_manifest")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if manifest.get("format") != 1 or manifest.get("schema") not in SUPPORTED_SCHEMAS or not isinstance(manifest.get("files"), list):
        raise ValueError("backup_invalid_manifest")
    entries = {}
    for entry in manifest["files"]:
        name = entry["path"]
        if name in entries:
            raise ValueError("backup_duplicate_file")
        file = safe_file(source, name)
        if file.stat().st_size != entry["bytes"] or digest(file) != entry["sha256"]:
            raise ValueError("backup_checksum_failed")
        entries[name] = entry
    with readonly(safe_file(source, "fire.db")) as database:
        if database.execute("SELECT version_num FROM alembic_version").fetchone()[0] != manifest["schema"]:
            raise ValueError("backup_schema_mismatch")
    refs = references(safe_file(source, "fire.db"))
    if set(refs) != set(entries):
        raise ValueError("backup_references_mismatch")
    for name, sha in refs.items():
        if sha and entries[name]["sha256"] != sha:
            raise ValueError("backup_media_checksum_failed")
    return manifest


def restore_isolated(settings, source, output):
    source = Path(source).resolve()
    manifest = verify_backup(source)
    destination = new_directory(output, source, settings.data_dir)
    for entry in manifest["files"]:
        copy_private(safe_file(source, entry["path"]), destination / entry["path"])
        if digest(destination / entry["path"]) != entry["sha256"]:
            raise ValueError("restore_checksum_failed")
    # A rehearsal must not replay messages, keep old process leases or start live weather polling.
    with sqlite3.connect(destination / "fire.db") as db:
        for table in ["dispatches", "admin_notifications"]:
            db.execute(f"UPDATE {table} SET status='unknown', reason='interrupted_send' WHERE status='sending'")
            db.execute(f"UPDATE {table} SET status='blocked', reason='restored_requires_review' WHERE status IN ('pending','queued','scheduled')")
        for table in ["delivery_attempts", "notification_attempts"]:
            db.execute(f"UPDATE {table} SET status='unknown', finished_at=? WHERE status='sending'", (now(),))
        db.execute("UPDATE publication_jobs SET status='cancelled', reason='restored_requires_review', finished_at=? WHERE status='scheduled'", (now(),))
        db.execute("UPDATE articles SET scheduled_at=NULL, scheduled_revision=NULL, publication_version=publication_version+1, publication_reason='restored_requires_review' WHERE scheduled_at IS NOT NULL")
        db.execute("UPDATE manual_yiyi_previews SET expires_at=0")
        if manifest["schema"] == "0011_reader_sessions":
            # 恢复环境不能继承原环境仍有效的员工访问会话。
            db.execute("DELETE FROM employee_reader_sessions")
        db.execute("UPDATE weather_settings SET enabled=0")
        db.execute("UPDATE worker_state SET lease_until=0, heartbeat_at=0")
    references(destination / "fire.db")
    report = {"verified": True, "files": len(manifest["files"]), "liveJobsDisabled": True,
              "note": "隔离恢复演练完成；未启动服务、未调用外部接口；恢复投产须人工复核"}
    (destination / "restore-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
