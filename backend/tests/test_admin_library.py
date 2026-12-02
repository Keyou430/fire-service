"""Admin library pagination and least-privilege sender regressions."""
import pytest
from sqlalchemy import select, func
from app import models as m
from app.time import now
from conftest import publish, transition

API = '/api/fire/admin/v1'


def seed(app, count=201):
    with app.state.database.begin() as db:
        for number in range(count):
            item = m.Article(id=f'{number:032x}', organization='org-a', created_at=now())
            db.add(item); db.flush()
            db.add(m.ArticleRevision(article_id=item.id, revision=1, title=f'文章{number}', summary='', content='<p>正文</p>', author='tester'))


def test_admin_201_articles_have_complete_stable_pagination(app, client):
    seed(app)
    first = client.get(API + '/articles').json()['data']
    assert len(first['items']) == 200 and first['hasMore'] and first['nextCursor']
    second = client.get(API + '/articles', params={'cursor': first['nextCursor']}).json()['data']
    ids = [row['id'] for row in first['items'] + second['items']]
    assert len(ids) == len(set(ids)) == 201
    assert not second['hasMore'] and second['nextCursor'] is None


def test_admin_snapshot_excludes_new_same_second_article(app, client):
    seed(app, 4)
    first = client.get(API + '/articles', params={'pageSize': 2}).json()['data']
    created = client.post(API + '/articles', json={'title': '分页后新建', 'content': '<p>正文</p>'}).json()['data']
    second = client.get(API + '/articles', params={'pageSize': 2, 'cursor': first['nextCursor']}).json()['data']
    ids = [row['id'] for row in first['items'] + second['items']]
    assert len(ids) == len(set(ids)) == 4 and created['id'] not in ids


def test_admin_cursor_is_bound_to_role_filter_actor_and_organization(app, client):
    seed(app, 3)
    cursor = client.get(API + '/articles', params={'pageSize': 1}).json()['data']['nextCursor']
    assert client.get(API + '/articles', params={'cursor': cursor, 'status': 'draft'}).status_code == 422
    app.state.test_identity.permissions = {'fire.content.send', 'fire.read'}
    assert client.get(API + '/articles', params={'cursor': cursor}).status_code == 422
    app.state.test_identity.permissions = {'fire.content.edit'}
    with app.state.database.begin() as db:
        marker = db.get(m.NewsCursor, cursor); marker.organization = 'other-org'
    assert client.get(API + '/articles', params={'cursor': cursor}).status_code == 422


@pytest.mark.parametrize('params', [{'pageSize': 0}, {'pageSize': 201}, {'status': 'invalid'}, {'cursor': 'x' * 65}, {'cursor': 'invalid'}])
def test_admin_invalid_pagination_is_rejected(client, params):
    assert client.get(API + '/articles', params=params).status_code == 422


def test_sender_reads_only_published_articles_without_mutation_privileges(app, client, article):
    formal = publish(client, article).json()['data']
    draft = client.post(API + '/articles', json={'title': '私有草稿', 'content': '<p>草稿</p>'}).json()['data']
    app.state.test_identity.permissions = {'fire.content.send'}
    page = client.get(API + '/articles').json()['data']
    assert [row['id'] for row in page['items']] == [formal['id']]
    assert client.get(API + '/articles/' + formal['id']).status_code == 200
    assert client.post(API + '/articles/' + formal['id'] + '/preview').status_code == 200
    assert client.get(API + '/articles/' + draft['id']).status_code == 404
    assert client.post(API + '/articles/' + draft['id'] + '/preview').status_code == 404
    assert client.post(API + '/articles', json={'title': '不允许', 'content': '正文'}).status_code == 403
    assert client.put(API + '/articles/' + formal['id'], json={'title': '不允许', 'content': '正文', 'revision': 1, 'publicationVersion': formal['publicationVersion']}).status_code == 403
    assert transition(client, formal, 'withdraw').status_code == 403
    assert publish(client, formal).status_code == 403


def test_sender_cannot_read_withdrawn_or_cross_org_content(app, client, article):
    formal = publish(client, article).json()['data']
    transition(client, formal, 'withdraw')
    app.state.test_identity.permissions = {'fire.content.send'}
    assert client.get(API + '/articles').json()['data']['items'] == []
    assert client.get(API + '/articles/' + formal['id']).status_code == 404
    with app.state.database.begin() as db:
        item = db.get(m.Article, formal['id']); item.organization = 'other-org'; item.withdrawn = False
    assert client.get(API + '/articles/' + formal['id']).status_code == 404


def test_admin_filters_and_empty_page(app, client, article):
    assert client.get(API + '/articles', params={'status': 'published'}).json()['data']['items'] == []
    formal = publish(client, article).json()['data']
    assert client.get(API + '/articles', params={'status': 'draft'}).json()['data']['items'] == []
    assert client.get(API + '/articles', params={'status': 'published'}).json()['data']['items'][0]['id'] == formal['id']


def test_admin_cursor_expiry_is_explicit(app, client):
    seed(app, 2)
    cursor = client.get(API + '/articles', params={'pageSize': 1}).json()['data']['nextCursor']
    with app.state.database.begin() as db:
        db.get(m.NewsCursor, cursor).expires_at = 0
    result = client.get(API + '/articles', params={'cursor': cursor})
    assert result.status_code == 422 and result.json()['errorKey'] == 'cursor_expired'


@pytest.mark.parametrize('endpoint', ['list', 'detail', 'preview'])
def test_sender_published_images_remain_accessible_after_response(app, client, endpoint):
    import re
    from test_media import png
    media = client.post(API + '/article-media', files={'file': ('sender.png', png(), 'image/png')}).json()['data']
    created = client.post(API + '/articles', json={'title': '已发布图文', 'content': f'<p>正式正文</p><img src="/api/fire/media/{media["id"]}">'}).json()['data']
    formal = publish(client, created).json()['data']
    updated = client.put(API + '/articles/' + formal['id'], json={'title': '未发布修改', 'content': '<p>不得泄漏</p>', 'revision': formal['revision'], 'publicationVersion': formal['publicationVersion']})
    assert updated.status_code == 409  # Published content must be withdrawn before editing.
    app.state.test_identity.permissions = {'fire.content.send'}
    if endpoint == 'list':
        result = client.get(API + '/articles').json()['data']['items'][0]
    elif endpoint == 'preview':
        result = client.post(API + '/articles/' + formal['id'] + '/preview').json()['data']
    else:
        result = client.get(API + '/articles/' + formal['id']).json()['data']
    assert result['title'] == '已发布图文' and '不得泄漏' not in result['content']
    url = re.search(r'src="([^"]+)"', result['content']).group(1)
    response = client.get(url)
    assert response.status_code == 200 and response.headers['content-type'] == 'image/png'
    app.state.test_identity.permissions = {'fire.content.publish'}
    assert transition(client, formal, 'withdraw').status_code == 200
    assert client.get(url).status_code == 403


@pytest.mark.parametrize('count', [0, 200])
def test_admin_page_exact_boundary_has_no_phantom_next_page(app, client, count):
    seed(app, count)
    page = client.get(API + '/articles').json()['data']
    assert len(page['items']) == count
    assert page['hasMore'] is False and page['nextCursor'] is None
