"""Release boundaries: private files stay out; exported bytes match their manifest."""
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

spec = importlib.util.spec_from_file_location("prepare_release", Path(__file__).resolve().parents[2] / "tools" / "prepareShuguanRelease.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.mark.parametrize("name", ["backend/.env", "backend/.env.production", "deploy/yiyi-config.json",
    "deploy/yiyi-token.txt", "backend/var/private.json", "backend/weather-secrets/key.json",
    "backend/__pycache__/app.pyc", "admin-web/node_modules/pkg/index.js", "admin-web/dist/assets/a.js",
    "../private.json", "/private.json", "backend/fire.db", "backend/private.pem", "backend/user-upload.mp4"])
def test_private_files_are_not_source(name):
    assert not release.source_allowed(name)


@pytest.mark.parametrize("name", ["backend/.env.example", "deploy/yiyi-config.json.example", "VERSION",
    "backend/migrations/versions/0010_cos_image_url.py", "admin-web/pnpm-lock.yaml", "backend/requirements.in",
    "miniprogram/packageFire/styles/common.scss", "backend/tests/fixtures/video-h264.mp4"])
def test_required_templates_and_migrations_are_exported(name):
    assert release.source_allowed(name)


def test_export_preserves_uncommitted_files_and_excludes_private_data(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    sources = {"VERSION": "test.1", "backend/requirements.lock": "", "backend/migrations/versions/0010_cos_image_url.py": "",
        "backend/migrations/versions/0011_reader_sessions.py": "",
        "deploy/yiyi-config.grayscale.json": '{"origin":"https://grayscale.wygzc.cn","organization":null,"bindings":[]}',
        "docs/openapi.json": "{}", "docs/shuguan-integration-2026-12-03.md": "交接", "admin-web/pnpm-lock.yaml": "",
        "miniprogram/README.md": "小程序", "backend/requirements.in": "dependency",
        "miniprogram/packageFire/styles/common.scss": "$color: red;",
        "backend/tests/fixtures/video-h264.mp4": "test-media-fixture"}
    for name, text in sources.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)
    (root / "docs/new.md").write_text("未提交的新文档", encoding="utf-8")
    (root / "backend/.env").write_text("PRIVATE=hidden", encoding="utf-8")
    (root / "admin-web/dist/assets").mkdir(parents=True)
    (root / "admin-web/dist/index.html").write_text("<html></html>", encoding="utf-8")
    (root / "admin-web/dist/assets/test.js").write_text("export {}", encoding="utf-8")
    output = tmp_path / "delivery"
    result = release.prepare(root, output)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["migrationHead"] == "0011_reader_sessions"
    assert result["sourceFiles"] == len(sources) + 1
    assert manifest["includesUncommittedChanges"]
    with ZipFile(output / manifest["archives"][0]["name"]) as archive:
        assert "fire-service/docs/new.md" in archive.namelist()
        assert "fire-service/backend/migrations/versions/0011_reader_sessions.py" in archive.namelist()
        assert "fire-service/deploy/yiyi-config.grayscale.json" in archive.namelist()
        assert not any(name.endswith("/.env") or "/dist/" in name for name in archive.namelist())
    for item in manifest["archives"]:
        with ZipFile(output / item["name"]) as archive:
            assert set(archive.namelist()) == {record["path"] for record in item["files"]}
            for record in item["files"]:
                assert hashlib.sha256(archive.read(record["path"])).hexdigest() == record["sha256"]
    with pytest.raises(ValueError, match="已存在"):
        release.prepare(root, output)
    with pytest.raises(ValueError, match="仓库外"):
        release.prepare(root, root / "delivery")
    (root / "deploy/yiyi-config.grayscale.json").unlink()
    subprocess.run(["git", "-C", str(root), "rm", "--cached", "deploy/yiyi-config.grayscale.json"], check=True, capture_output=True)
    with pytest.raises(ValueError, match="交接必需"):
        release.prepare(root, tmp_path / "missing-yiyi-configuration")
    (root / "deploy/yiyi-config.grayscale.json").write_text(sources["deploy/yiyi-config.grayscale.json"], encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "deploy/yiyi-config.grayscale.json"], check=True)
    (root / "backend/migrations/versions/0011_reader_sessions.py").unlink()
    subprocess.run(["git", "-C", str(root), "rm", "--cached", "backend/migrations/versions/0011_reader_sessions.py"], check=True, capture_output=True)
    with pytest.raises(ValueError, match="交接必需"):
        release.prepare(root, tmp_path / "missing-reader-migration")


def test_private_key_marker_blocks_archive(tmp_path):
    (tmp_path / "secret.txt").write_text("-----BEGIN " + "PRIVATE KEY-----", encoding="utf-8")
    with pytest.raises(ValueError, match="私钥"):
        release.archive(tmp_path, ["secret.txt"], tmp_path / "bad.zip", "")
