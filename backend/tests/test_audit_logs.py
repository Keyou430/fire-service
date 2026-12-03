import json
from datetime import datetime, timezone
from sqlalchemy import select
from app import models as m

API = '/api/fire/admin/v1'


def test_query_is_organization_scoped_and_restricted_by_permission(client, app, article):
    with app.state.database.begin() as db:
        db.add(m.Audit(organization='org-b', actor='hidden', action='article.publish', target='other-org'))
        db.add(m.Audit(organization='org-a', actor='weather-user', action='weather.confirm', target='alert'))
    app.state.test_identity.permissions = {'fire.content.publish'}
    result = client.get(API + '/audit-logs').json()['data']
    assert len(result['items']) == 1
    assert result['items'][0]['action'] == 'article.create'
    app.state.test_identity.permissions = {'fire.weather.review'}
    result = client.get(API + '/audit-logs').json()['data']
    assert [r['target'] for r in result['items']] == ['alert']
    app.state.test_identity.permissions = {'fire.content.edit', 'fire.read'}
    assert client.get(API + '/audit-logs').status_code == 403


def test_publish_and_withdraw_are_visible_with_filters(client, article):
    url = API + '/articles/' + article['id']
    published = client.post(url + '/publish', json={'revision':article['revision'],'publicationVersion':article['publicationVersion']}).json()['data']
    result = client.get(API + '/audit-logs', params={'action':'article.publish','actor':'tester','target':article['id']})
    assert result.status_code == 200
    rows = result.json()['data']['items']
    assert len(rows) == 1 and rows[0]['actor'] == 'tester'
    assert set(rows[0]) == {'id','actor','action','target','createdAt'}
    client.post(url + '/withdraw', json={'revision':published['revision'],'publicationVersion':published['publicationVersion']})
    assert len(client.get(API + '/audit-logs', params={'target':article['id']}).json()['data']['items']) == 3
    # A failed operation is not a successfully committed business audit.
    client.post(url + '/publish', json={'revision':1,'publicationVersion':1})
    assert len(client.get(API + '/audit-logs', params={'target':article['id']}).json()['data']['items']) == 3


def test_cursor_is_stable_for_same_second_and_other_org_cannot_be_cursor(client, app):
    with app.state.database.begin() as db:
        for number in range(7):
            db.add(m.Audit(id=f'{number:032x}', organization='org-a', actor='tester', action='article.save', target='same', created_at=1700000000))
        db.add(m.Audit(id='f'*32, organization='org-b', actor='other', action='article.save', target='hidden'))
    found, cursor = [], None
    while True:
        page = client.get(API+'/audit-logs', params={'pageSize':2, **({'cursor':cursor} if cursor else {})}).json()['data']
        found += [r['id'] for r in page['items']]
        cursor = page['nextCursor']
        if not page['hasMore']:
            break
    assert found == [f'{n:032x}' for n in reversed(range(7))]
    assert client.get(API+'/audit-logs', params={'cursor':'f'*32}).status_code == 422


def test_invalid_filters_times_and_sql_like_input_are_safe(client, article):
    for params in [{'pageSize':0},{'pageSize':101},{'cursor':'invalid'},{'actor':'a'*129},
                   {'since':'2026-12-02T12:00:00'}, {'since':'2026-12-02T12:00:00+08:00','until':'2026-12-01T12:00:00+08:00'}]:
        assert client.get(API+'/audit-logs', params=params).status_code == 422
    assert client.get(API+'/audit-logs', params={'actor':"' OR 1=1 --"}).json()['data']['items'] == []
    assert client.get(API+'/audit-logs', params={'since':'2000-01-01T00:00:00Z','until':'2001-01-01T00:00:00Z'}).json()['data']['items'] == []


def test_no_audit_mutation_endpoint(client):
    assert client.delete(API+'/audit-logs').status_code == 405
