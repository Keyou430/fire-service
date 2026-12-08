from dataclasses import replace
from pathlib import Path
from io import BytesIO
import hashlib
import re
import av
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from app import models as m
from app.backup import full_backup, verify_backup, restore_isolated
from conftest import publish, transition
from test_media import png

FIXTURES = Path(__file__).parent / 'fixtures'


def upload(client, name='video-h264.mp4'):
    return client.post('/api/fire/admin/v1/article-videos', files={'file': ('sample.mp4', (FIXTURES / name).read_bytes(), 'video/mp4')})


def create_video(client, media_id):
    return client.post('/api/fire/admin/v1/articles', json={'title': '视频资讯', 'content': f'<p>视频前</p><video src="/api/fire/media/{media_id}" autoplay onerror="bad()"></video><p>视频后</p>'})


def test_video_upload_publish_range_and_withdraw(client, app):
    response = upload(client)
    assert response.status_code == 200, response.text
    item = response.json()['data']
    assert item['width'] == 320 and item['height'] == 180
    preview = client.get(item['previewUrl'])
    assert preview.status_code == 200 and preview.headers['content-type'] == 'video/mp4'
    assert preview.content == (FIXTURES / 'video-h264.mp4').read_bytes()
    created_response = create_video(client, item['id'])
    assert created_response.status_code == 200, created_response.text
    created = created_response.json()['data']
    assert '<video controls' in created['content'] and 'autoplay' not in created['content'] and 'onerror' not in created['content']
    assert client.get('/api/fire/v1/news/' + created['id']).status_code == 404
    published = publish(client, created).json()['data']
    reader = client.get('/api/fire/v1/news/' + created['id']).json()['data']
    url = re.search(r'<video[^>]*src="([^"]+)"', reader['content']).group(1)
    chunk = client.get(url, headers={'Range': 'bytes=0-11'})
    assert chunk.status_code == 206 and chunk.content == preview.content[:12]
    assert chunk.headers['content-range'].startswith('bytes 0-11/')
    transition(client, published, 'withdraw')
    assert client.get(url, headers={'Range': 'bytes=0-11'}).status_code == 403


def test_fake_and_unsupported_video_rejected(client):
    for data in (b'not mp4', png(), b'\x00\x00\x00\x18ftypisom' + b'broken' * 10):
        response = client.post('/api/fire/admin/v1/article-videos', files={'file': ('renamed.mp4', data, 'video/mp4')})
        assert response.status_code == 422 and response.json()['errorKey'] == 'invalid_video'
    assert upload(client, 'video-mpeg4.mp4').status_code == 422


def test_video_limit_and_original_image_limit_preserved(client, app):
    original = app.state.settings
    app.state.settings = replace(original, max_video_bytes=10)
    response = upload(client)
    assert response.status_code == 413 and response.json()['errorKey'] == 'video_too_large'
    app.state.settings = original
    assert client.post('/api/fire/admin/v1/article-videos', content=b'x', headers={'Content-Length': str(original.max_video_bytes + 65537)}).status_code == 413
    assert client.post('/api/fire/admin/v1/article-media', content=b'x', headers={'Content-Length': str(original.max_image_bytes + 65537)}).status_code == 413
    assert client.post('/api/fire/admin/v1/article-media', files={'file': ('bad.png', (FIXTURES / 'video-h264.mp4').read_bytes(), 'image/png')}).status_code == 422


def test_video_permissions_csrf_and_employee_preview(client, app):
    item = upload(client).json()['data']
    app.state.test_identity.permissions.remove('fire.content.edit')
    assert upload(client).status_code == 403
    assert client.get(item['previewUrl']).status_code == 403
    app.state.test_identity.permissions.add('fire.content.edit')
    client.headers['X-CSRF-Token'] = 'wrong'
    assert upload(client).status_code == 403


def test_video_reference_types_and_cross_unit_rejected(client, app):
    video = upload(client).json()['data']
    assert client.post('/api/fire/admin/v1/articles', json={'title': '错误类型', 'content': f'<img src="/api/fire/media/{video["id"]}">'}).status_code == 422
    image = client.post('/api/fire/admin/v1/article-media', files={'file': ('a.png', png(), 'image/png')}).json()['data']
    assert create_video(client, image['id']).status_code == 422
    assert client.post('/api/fire/admin/v1/articles', json={'title': '外部视频', 'content': '<video src="https://outside.test/a.mp4"></video>'}).status_code == 422
    with app.state.database.begin() as db:
        db.execute(update(m.Media).where(m.Media.id == video['id']).values(organization='other'))
    assert create_video(client, video['id']).status_code == 422
    assert client.get(video['previewUrl']).status_code == 404


def test_video_duration_pixels_and_backups(client, app):
    original = app.state.settings
    app.state.settings = replace(original, max_video_seconds=0)
    assert upload(client).status_code == 422
    app.state.settings = replace(original, max_video_pixels=1)
    assert upload(client).status_code == 422
    app.state.settings = original
    item = upload(client).json()['data']
    created = create_video(client, item['id']).json()['data']
    publish(client, created)
    backup = original.data_dir.parent / (original.data_dir.name + '-video-backup')
    restored = original.data_dir.parent / (original.data_dir.name + '-video-restored')
    assert full_backup(original, backup)['verified']
    manifest = verify_backup(backup)
    video_entry = next(entry for entry in manifest['files'] if entry['path'].endswith('.mp4'))
    assert video_entry['sha256'] == hashlib.sha256((FIXTURES / 'video-h264.mp4').read_bytes()).hexdigest()
    assert restore_isolated(original, backup, restored)['liveJobsDisabled']
    assert (restored / video_entry['path']).read_bytes() == (FIXTURES / 'video-h264.mp4').read_bytes()


def test_video_playback_uses_short_grant_when_native_video_has_no_session(app, client):
    item = upload(client).json()['data']
    client.cookies.clear()
    client.headers['Authorization'] = 'Bearer test-session'
    with TestClient(app) as native:
        assert native.get(item['previewUrl']).status_code == 401
        response = client.post(item['previewUrl'] + '/playback', json={'source': item['previewUrl']})
        assert response.status_code == 200, response.text
        playback = response.json()['data']
        chunk = native.get(playback['previewUrl'], headers={'Range': 'bytes=0-11'})
        assert chunk.status_code == 206 and chunk.headers['content-type'] == 'video/mp4'
        assert chunk.content == (FIXTURES / 'video-h264.mp4').read_bytes()[:12]


def test_video_playback_does_not_grant_publishers_unreferenced_uploads(app, client):
    item = upload(client).json()['data']
    app.state.test_identity.permissions = {'fire.content.publish'}
    assert client.post(item['previewUrl'] + '/playback', json={'source': item['previewUrl']}).status_code == 403
    app.state.test_identity.permissions.add('fire.content.edit')
    article = create_video(client, item['id']).json()['data']
    app.state.test_identity.permissions = {'fire.content.publish'}
    response = client.post(item['previewUrl'] + '/playback', json={'source': item['previewUrl'], 'articleId': article['id']})
    assert response.status_code == 200, response.text
    assert client.get(response.json()['data']['previewUrl']).status_code == 200
    app.state.test_identity.permissions = {'fire.read'}
    assert client.post(item['previewUrl'] + '/playback', json={'source': item['previewUrl']}).status_code == 403


def test_published_video_can_exchange_its_scoped_employee_grant_and_revoke_after_withdraw(app, client):
    video = upload(client).json()['data']
    article = create_video(client, video['id']).json()['data']
    published = publish(client, article).json()['data']
    app.state.test_identity.permissions = {'fire.read'}
    employee = client.get('/api/fire/v1/news/' + article['id']).json()['data']
    employee_url = re.search(r'<video[^>]*src="([^"]+)"', employee['content']).group(1)
    app.state.test_identity.permissions = {'fire.content.publish'}
    exchanged = client.post(video['previewUrl'] + '/playback', json={'source': employee_url})
    assert exchanged.status_code == 200, exchanged.text
    playback = exchanged.json()['data']['previewUrl']
    assert client.get(playback, headers={'Range': 'bytes=0-11'}).status_code == 206
    assert transition(client, published, 'withdraw').status_code == 200
    assert client.get(playback, headers={'Range': 'bytes=0-11'}).status_code == 403


def test_upload_stage_playback_expires_as_soon_as_video_is_saved(client):
    video = upload(client).json()['data']
    response = client.post(video['previewUrl'] + '/playback', json={'source': video['previewUrl']})
    assert response.status_code == 200, response.text
    upload_url = response.json()['data']['previewUrl']
    assert client.get(upload_url, headers={'Range': 'bytes=0-11'}).status_code == 206
    article = create_video(client, video['id']).json()['data']
    assert client.get(upload_url).status_code == 403
    bound = client.post(video['previewUrl'] + '/playback', json={'source': video['previewUrl'], 'articleId': article['id']})
    assert bound.status_code == 200, bound.text
    assert client.get(bound.json()['data']['previewUrl']).status_code == 200


def test_shared_video_is_bound_to_selected_article_not_first_reference(client):
    video = upload(client).json()['data']
    first = create_video(client, video['id']).json()['data']
    second = create_video(client, video['id']).json()['data']
    response = client.post(video['previewUrl'] + '/playback', json={'source': video['previewUrl'], 'articleId': second['id']})
    assert response.status_code == 200, response.text
    url = response.json()['data']['previewUrl']
    changed = client.put('/api/fire/admin/v1/articles/' + first['id'], json={'title': '已移除视频', 'content': '<p>正文</p>',
        'revision': first['revision'], 'publicationVersion': first['publicationVersion']})
    assert changed.status_code == 200 and client.get(url).status_code == 200
    changed = client.put('/api/fire/admin/v1/articles/' + second['id'], json={'title': '也已移除视频', 'content': '<p>正文</p>',
        'revision': second['revision'], 'publicationVersion': second['publicationVersion']})
    assert changed.status_code == 200 and client.get(url).status_code == 403


@pytest.mark.parametrize('pixel_format', ['yuv444p', 'yuv420p10le'])
def test_h264_formats_without_common_browser_support_are_rejected(client, pixel_format):
    encoded = BytesIO()
    with av.open(encoded, 'w', format='mp4') as container:
        stream = container.add_stream('libx264', rate=1)
        stream.width, stream.height, stream.pix_fmt = 32, 32, pixel_format
        frame = av.VideoFrame(32, 32, pixel_format)
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    response = client.post('/api/fire/admin/v1/article-videos', files={'file': ('unsupported.mp4', encoded.getvalue(), 'video/mp4')})
    assert response.status_code == 422 and response.json()['errorKey'] == 'invalid_video'
