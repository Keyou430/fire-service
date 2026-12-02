from sqlalchemy import select, func
from app.models import FloorMap, Dispatch
from conftest import publish
from test_media import png
from app.time import now


def test_floor_idempotency_and_historical_restore(client):
    path = "/api/fire/admin/v1/floor-maps/7F"
    first = client.post(path, data={"revision": "0", "operationId": "operation-a"}, files={"file": ("x.png", png(), "image/png")}).json()["data"]
    duplicate = client.post(path, data={"revision": "0", "operationId": "operation-a"}, files={"file": ("x.png", png(), "image/png")}).json()["data"]
    assert first["id"] == duplicate["id"]
    second = client.post(path, data={"revision": "1", "operationId": "operation-b"}, files={"file": ("x.png", png(), "image/png")}).json()["data"]
    restored = client.post(path + f"/versions/{first['id']}/activate", json={"revision": 2})
    assert restored.status_code == 200 and restored.json()["data"]["version"] == "1"
    history = client.get(path).json()["data"]
    assert len(history["items"]) == 2 and history["revision"] == 3
    assert next(i for i in history["items"] if i["id"] == first["id"])["isCurrent"]


def test_publication_duplicate_request_is_conflict(client, article):
    assert publish(client, article).status_code == 200
    assert publish(client, article).status_code == 409


def test_no_new_article_enters_existing_cursor_page(client):
    initial = []
    for i in range(3):
        article = client.post("/api/fire/admin/v1/articles", json={"title": str(i), "content": "test"}).json()["data"]
        publish(client, article)
        initial.append(article["id"])
    first = client.get("/api/fire/v1/news?pageSize=1").json()["data"]
    newer = client.post("/api/fire/admin/v1/articles", json={"title": "new", "content": "test"}).json()["data"]
    publish(client, newer)
    ids = [first["items"][0]["id"]]
    page = first
    while page["hasMore"]:
        page = client.get("/api/fire/v1/news", params={"pageSize": 1, "cursor": page["nextCursor"]}).json()["data"]
        ids += [i["id"] for i in page["items"]]
    assert set(ids) == set(initial) and newer["id"] not in ids


def test_retired_content_delivery_contract_is_not_exposed(app, client):
    for path in ["content-dispatches", "content-dispatches/old", "content-dispatches/old/cancel", "content-dispatches/old/attempts", "audiences/all-staff"]:
        for method in ["GET", "POST", "PUT"]:
            assert client.request(method, "/api/fire/admin/v1/"+path, json={}).status_code == 404
    contract = app.openapi()
    assert not any("content-dispatches" in p or "audiences" in p for p in contract["paths"])
    assert not any("Dispatch" in name or "Audience" in name for name in contract["components"]["schemas"])


def test_anonymous_file_and_admin_history_are_private(app):
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        assert client.get("/api/fire/files/not-a-grant").status_code == 403
        assert client.get("/api/fire/admin/v1/floor-maps/28F").status_code == 401
