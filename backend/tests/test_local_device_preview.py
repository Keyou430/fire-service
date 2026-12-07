"""LAN preview permissions, one-use enrollment, expiry and published media only."""
from dataclasses import replace
import json
import re
from pathlib import Path
import sys

import pytest
from fastapi.testclient import TestClient
from conftest import publish, transition

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from localDevicePreview import create_device_preview

ORIGIN = 'http://192.0.2.10:8767'


def preview(app):
    return create_device_preview(replace(app.state.settings, public_origin=ORIGIN), 'org-a')


def enroll(application):
    with TestClient(application, client=('127.0.0.1', 9000)) as control:
        code = control.post('/local-device/invites').json()['data']['code']
    with TestClient(application, client=('192.0.2.50', 9000)) as phone:
        value = phone.post('/local-device/session', json={'code': code})
    assert value.status_code == 200
    session = value.json()['data']
    return session, code


def test_device_preview_is_not_installed_in_production(client):
    assert client.post('/local-device/session', json={'code': 'a' * 43}).status_code == 404


def test_device_preview_keeps_yiyi_disabled_with_valid_service_configuration(app, tmp_path):
    config = tmp_path / 'yiyi.json'
    config.write_text(json.dumps({'origin': 'https://upstream.example.invalid',
        'organization': 'org-a', 'bindings': []}), encoding='utf-8')
    settings = replace(app.state.settings, public_origin=ORIGIN, yiyi_config_file=str(config),
                       yiyi_business_token='fixture-service-token')
    application = create_device_preview(settings, 'org-a')
    try:
        assert application.state.providers.manual_yiyi.connected is False
    finally:
        application.state.database.dispose()


@pytest.mark.parametrize('origin', ['http://127.0.0.1:8767', 'http://0.0.0.0:8767', 'https://fire.example.test', 'http://192.0.2.10:8767/path', 'http://192.0.2.10:8767?x=1'])
def test_requires_explicit_device_origin(app, origin):
    with pytest.raises(ValueError):
        create_device_preview(replace(app.state.settings, public_origin=origin), 'org-a')


def test_only_loopback_can_issue_invites_and_codes_are_single_use(app):
    application = preview(app)
    with TestClient(application, client=('192.0.2.50', 9000)) as phone:
        assert phone.post('/local-device/invites').status_code == 403
        assert phone.post('/local-device/session', json={'code': 'bad'}).status_code == 422
        assert phone.post('/local-device/session', json={'code': 'a' * 43}).status_code == 401
    session, code = enroll(application)
    assert session['origin'] == ORIGIN and session['accessToken'] != code
    with TestClient(application, client=('192.0.2.50', 9000)) as phone:
        assert phone.post('/local-device/session', json={'code': code}).status_code == 401
    assert application.state.device_preview.verify_session(session['accessToken']).permissions == frozenset({'fire.read'})


def test_phone_reads_published_content_but_not_drafts_admin_or_other_units(app, client, article):
    formal = publish(client, article).json()['data']
    draft = client.post('/api/fire/admin/v1/articles', json={'title': '未发布', 'content': '<p>草稿</p>'}).json()['data']
    application = preview(app)
    session, _ = enroll(application)
    with TestClient(application, client=('192.0.2.50', 9000)) as phone:
        assert phone.get('/api/fire/v1/news').status_code == 401
        phone.headers['Authorization'] = 'Bearer ' + session['accessToken']
        items = phone.get('/api/fire/v1/news').json()['data']['items']
        assert [item['id'] for item in items] == [formal['id']]
        assert phone.get('/api/fire/v1/news/' + formal['id']).status_code == 200
        assert phone.get('/api/fire/v1/news/' + draft['id']).status_code == 404
        assert phone.get('/api/fire/admin/v1/articles').status_code == 404
        assert phone.get('/admin/').status_code == 404
        assert phone.post('/api/fire/admin/v1/articles', json={}).status_code == 404
    from sqlalchemy import update
    from app import models as m
    with app.state.database.begin() as db:
        db.execute(update(m.Article).where(m.Article.id == formal['id']).values(organization='other'))
    with TestClient(application) as phone:
        phone.headers['Authorization'] = 'Bearer ' + session['accessToken']
        assert phone.get('/api/fire/v1/news/' + formal['id']).status_code == 404


@pytest.mark.parametrize('kind', ['image', 'video'])
def test_phone_single_attachment_grants_support_range_and_withdraw(app, client, kind):
    from test_media import png
    video_bytes = (Path(__file__).parent / 'fixtures' / 'video-h264.mp4').read_bytes()
    if kind == 'image':
        uploaded = client.post('/api/fire/admin/v1/article-media', files={'file': ('a.png', png(), 'image/png')}).json()['data']
        attachment = f'<img src="/api/fire/media/{uploaded["id"]}">'
    else:
        uploaded = client.post('/api/fire/admin/v1/article-videos', files={'file': ('a.mp4', video_bytes, 'video/mp4')}).json()['data']
        attachment = f'<video src="/api/fire/media/{uploaded["id"]}"></video>'
    created = client.post('/api/fire/admin/v1/articles', json={'title': '真机单附件', 'content': '<p>正文</p>' + attachment}).json()['data']
    formal = publish(client, created).json()['data']
    application = preview(app)
    session, _ = enroll(application)
    with TestClient(application) as phone:
        phone.headers['Authorization'] = 'Bearer ' + session['accessToken']
        detail = phone.get('/api/fire/v1/news/' + formal['id']).json()['data']
        urls = re.findall(r'src="([^"]+)"', detail['content'])
        assert len(urls) == 1 and urls[0].startswith(ORIGIN + '/api/fire/files/')
        if kind == 'image':
            assert phone.get(urls[0]).headers['content-type'] == 'image/png'
        else:
            chunk = phone.get(urls[0], headers={'Range': 'bytes=0-11'})
            assert chunk.status_code == 206 and chunk.content == video_bytes[:12]
        assert transition(client, formal, 'withdraw').status_code == 200
        assert phone.get(urls[0]).status_code == 403


def test_expired_invite_and_service_are_rejected(app, monkeypatch):
    application = preview(app)
    clock = application.state.device_preview.expires_at - 8 * 3600
    with TestClient(application, client=('127.0.0.1', 9000)) as control:
        code = control.post('/local-device/invites').json()['data']['code']
    monkeypatch.setattr('localDevicePreview.now', lambda: clock + 1801)
    with TestClient(application) as phone:
        assert phone.post('/local-device/session', json={'code': code}).status_code == 401
    monkeypatch.setattr('localDevicePreview.now', lambda: application.state.device_preview.expires_at)
    with TestClient(application) as phone:
        assert phone.get('/healthz').status_code == 401
        assert phone.get('/api/fire/v1/news').status_code == 401
        assert phone.get('/api/fire/files/anything').status_code == 401
