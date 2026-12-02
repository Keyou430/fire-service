import mimetypes

from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_static_javascript_mime_and_cache_do_not_affect_private_responses(tmp_path, monkeypatch):
    # Reproduce Windows registry MIME associations, regardless of the test host OS.
    monkeypatch.setitem(mimetypes.types_map, ".js", "text/plain")
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<p>Test page</p>", encoding="utf-8")
    (static / "assets" / "index-abCD1234.js").write_text("export const ok = true;", encoding="utf-8")
    (static / "assets" / "index-abCD1234.css").write_text("body{margin:0}", encoding="utf-8")
    (static / "assets" / "unversioned.js").write_text("export const ok = true;", encoding="utf-8")
    app = create_app(Settings(data_dir=tmp_path))
    app.router.routes = [route for route in app.router.routes if getattr(route, "path", None) != "/admin"]
    app.mount("/admin", StaticFiles(directory=static, html=True))
    try:
        with TestClient(app) as client:
            script = client.get("/admin/assets/index-abCD1234.js")
            assert script.status_code == 200
            assert script.headers["content-type"].split(";")[0] == "text/javascript"
            assert script.headers["x-content-type-options"] == "nosniff"
            assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
            assert client.get("/admin/assets/index-abCD1234.css").headers["cache-control"] == script.headers["cache-control"]
            for url in ("/admin/", "/admin/assets/unversioned.js", "/admin/assets/missing-abCD1234.js", "/api/fire/admin/v1/session", "/auth/shuguan/start"):
                assert client.get(url).headers["cache-control"] == "no-store"
    finally:
        app.state.database.dispose()
