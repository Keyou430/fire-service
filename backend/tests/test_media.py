from io import BytesIO
from PIL import Image
from conftest import publish, transition


def png():
    stream = BytesIO()
    Image.new("RGB", (30, 20), "white").save(stream, "PNG")
    return stream.getvalue()


def test_floor_versions_history_and_current_access(client):
    path = "/api/fire/admin/v1/floor-maps/28F"
    assert client.get("/api/fire/v1/floors/28F/map").json()["data"] is None
    first = client.post(path, data={"revision": "0", "operationId": "upload-a"}, files={"file": ("map.png", png(), "image/png")})
    assert first.status_code == 200, first.text
    old_url = client.get("/api/fire/v1/floors/28F/map").json()["data"]["imageUrl"]
    assert client.get(old_url).status_code == 200
    second = client.post(path, data={"revision": "1", "operationId": "upload-b"}, files={"file": ("map.png", png(), "image/png")})
    assert second.status_code == 200
    assert len(client.get(path).json()["data"]["items"]) == 2
    assert client.get(old_url).status_code == 403
    assert client.post(path, data={"revision": "1", "operationId": "upload-c"}, files={"file": ("m.png", png(), "image/png")}).status_code == 409


def test_invalid_floor_and_file_rejected(client):
    assert client.get("/api/fire/v1/floors/../../map").status_code == 404
    assert client.post("/api/fire/admin/v1/floor-maps/28F", data={"revision": "0", "operationId": "bad"}, files={"file": ("a.png", b"not an image", "image/png")}).status_code == 422


def test_article_media_is_private_then_published_then_revoked(client):
    media = client.post("/api/fire/admin/v1/article-media", files={"file": ("a.png", png(), "image/png")}).json()["data"]
    created = client.post("/api/fire/admin/v1/articles", json={"title": "带图", "content": f'<p>图片</p><img src="/api/fire/media/{media["id"]}">'}).json()["data"]
    published = publish(client, created).json()["data"]
    import re
    html = client.get(f"/api/fire/v1/news/{created['id']}").json()["data"]["content"]
    url = re.search(r'src="([^"]+)"', html).group(1)
    assert client.get(url).status_code == 200
    transition(client, published, "withdraw")
    assert client.get(url).status_code == 403
