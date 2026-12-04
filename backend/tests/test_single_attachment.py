"""Single-attachment editing, historical publication and two-part upstream export."""
import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, func

from app import models as m
from app.errors import DomainError
from app.integrations import Identity
from app.yiyi_content import validate_single_attachment
from app.yiyi_fixed import ConfiguredYiyi, publish_existing
from app.yiyi_upstream import YiyiUpstreamClient
from conftest import publish, transition
from test_media import png

API = '/api/fire/admin/v1'


@pytest.fixture
def attachments(client):
    image = client.post(API + '/article-media', files={'file': ('a.png', png(), 'image/png')}).json()['data']
    image2 = client.post(API + '/article-media', files={'file': ('b.png', png(), 'image/png')}).json()['data']
    raw = (Path(__file__).parent / 'fixtures' / 'video-h264.mp4').read_bytes()
    video = client.post(API + '/article-videos', files={'file': ('a.mp4', raw, 'video/mp4')}).json()['data']
    return {'image': f'<img src="/api/fire/media/{image["id"]}">',
        'image2': f'<img src="/api/fire/media/{image2["id"]}">',
        'video': f'<video src="/api/fire/media/{video["id"]}"></video>'}


@pytest.mark.parametrize('html,count', [('<p>纯文本</p>', 0), ('<img src="a">', 1),
    ('<video src="v"></video>', 1), ('<video><source src="v"></video>', 1)])
def test_zero_or_one_attachment_is_valid(html, count):
    assert validate_single_attachment(html) == count


@pytest.mark.parametrize('html', ['<img src="a"><img src="a">', '<img src="a"/><video src="v"></video>',
    '<video src="a"></video><video src="a"></video>', '<video src="a"><source src="b"></video>',
    '<video><source src="a"><source src="b"></video>'])
def test_node_count_cannot_be_bypassed_by_duplicate_ids_or_video_sources(html):
    with pytest.raises(DomainError) as error:
        validate_single_attachment(html)
    assert error.value.status == 422 and error.value.key == 'article_attachment_limit'


@pytest.mark.parametrize('kind', ['news', 'notice'])
@pytest.mark.parametrize('pair', [('image', 'image'), ('image', 'image2'), ('image', 'video'), ('video', 'video')])
def test_create_and_save_reject_multiple_attachments_without_changing_draft(app, client, article, attachments, kind, pair):
    body = '<p>正文</p>' + ''.join(attachments[value] for value in pair)
    with app.state.database() as db:
        before = db.scalar(select(func.count()).select_from(m.Article))
    created = client.post(API + '/articles', json={'title': '不应新增', 'kind': kind, 'content': body})
    saved = client.put(API + '/articles/' + article['id'], json={'title': '不应保存', 'kind': kind, 'content': body,
        'revision': article['revision'], 'publicationVersion': article['publicationVersion']})
    for response in (created, saved):
        assert response.status_code == 422 and response.json()['errorKey'] == 'article_attachment_limit'
    unchanged = client.get(API + '/articles/' + article['id']).json()['data']
    assert unchanged['content'] == article['content'] and unchanged['revision'] == article['revision']
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Article)) == before


@pytest.mark.parametrize('kind', ['news', 'notice'])
@pytest.mark.parametrize('media', ['image'])
def test_single_attachment_is_publishable_and_exported_as_exactly_text_plus_attachment(app, client, attachments, kind, media):
    app.state.test_identity.permissions.add('fire.content.send')
    draft = client.post(API + '/articles', json={'title': '单附件通知', 'content': '<p>完整正文</p>' + attachments[media], 'kind': kind}).json()['data']
    formal = publish(client, draft).json()['data']
    requests = []
    def handle(request):
        requests.append(request)
        if request.url.path.endswith('/draft'):
            result = {'draftRevision': 5}
        elif request.url.path.endswith('/publish'):
            result = {'articleRevision': 9}
        else:
            result = {'taskId': 'fake-task', 'status': 'done', 'audienceCount': 1,
                'notifyAccounts': ['fake-account'], 'notifyOk': ['fake-account'], 'notifyFail': []}
        return httpx.Response(200, json={'code': 200, 'data': result})
    upstream = YiyiUpstreamClient('https://example.test', 'fake-token', httpx.MockTransport(handle))
    identity = Identity('tester', 'org-a', frozenset({'fire.content.publish', 'fire.content.send'}), 'p1', 'csrf')
    with app.state.database() as db:
        binding = publish_existing(db, app.state.settings, identity, formal['id'], 'cnt_known', 4, upstream)
    app.state.providers.manual_yiyi = ConfiguredYiyi(upstream, 'org-a', [binding])
    preview = client.post(API + '/articles/' + formal['id'] + '/yiyi/previews', json={
        'publishedRevision': formal['publishedRevision'], 'publicationVersion': formal['publicationVersion'], 'scope': 'configured'}).json()['data']
    result = client.post(API + '/manual-yiyi/previews/' + preview['id'] + '/confirm', json={'requestKey': 'single-attachment-send-0001', 'confirm': True})
    assert result.status_code == 200 and result.json()['data']['status'] == 'accepted'
    assert len(requests) == 3
    saved = json.loads(requests[0].content)
    assert saved['linkUrl'] == saved['coverUrl'] == '' and saved['images'] == []
    assert saved['bodyHtml'].count('<img') + saved['bodyHtml'].count('<video') == 1
    assert ('data:image/png;base64,' if media == 'image' else 'data:video/mp4;base64,') in saved['bodyHtml']
    marker = '（如图）' if media == 'image' else '（见视频）'
    assert saved['bodyHtml'].startswith('<p>完整正文<br>' + marker + '</p>')
    assert saved['bodyHtml'].count('<p>') == 1 and saved['fixedPromo'] is (kind == 'notice')
    assert preview['messageCount'] == 2 and preview['attachmentType'] == media
    assert preview['notificationText'] == '《单附件通知》\n正文：\n完整正文\n' + marker
    assert json.loads(requests[1].content) == {'draftRevision': 5, 'confirm': True}
    sent = json.loads(requests[2].content)
    assert set(sent) == {'articleRevision', 'sendMode', 'channel', 'idempotencyKey'} and sent['articleRevision'] == 9


def test_historical_multiple_attachments_block_publish_and_schedule_until_repaired(app, client, article, attachments):
    with app.state.database.begin() as db:
        version = db.get(m.ArticleRevision, (article['id'], article['revision']))
        version.content = '<p>历史正文</p>' + attachments['image'] + attachments['video']
    failed_publish = publish(client, article)
    failed_schedule = transition(client, article, 'schedule', scheduledAt='2099-01-01T10:00:00+08:00')
    for response in (failed_publish, failed_schedule):
        assert response.status_code == 422 and response.json()['errorKey'] == 'article_attachment_limit'
    loaded = client.get(API + '/articles/' + article['id']).json()['data']
    assert '<img' in loaded['content'] and '<video' in loaded['content']
    repaired = client.put(API + '/articles/' + article['id'], json={'title': '修复后', 'content': '<p>正文</p>' + attachments['image'],
        'revision': loaded['revision'], 'publicationVersion': loaded['publicationVersion']})
    assert repaired.status_code == 200
    assert publish(client, repaired.json()['data']).status_code == 200


def test_legacy_maintenance_cannot_publish_a_video_card(app, client, attachments):
    app.state.test_identity.permissions.add('fire.content.send')
    draft=client.post(API+'/articles',json={'title':'视频网址','content':'<p>正文</p>'+attachments['video']}).json()['data']
    formal=publish(client,draft).json()['data']
    upstream=YiyiUpstreamClient('https://example.test','fake-token',httpx.MockTransport(lambda request:pytest.fail('No legacy video write')))
    identity=Identity('tester','org-a',frozenset({'fire.content.publish','fire.content.send'}),'p1','csrf')
    with app.state.database() as db,pytest.raises(DomainError) as failure:
        publish_existing(db,app.state.settings,identity,formal['id'],'cnt_known',4,upstream)
    assert failure.value.key=='yiyi_video_link_requires_sync'
