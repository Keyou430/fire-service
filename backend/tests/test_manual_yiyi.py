"""Isolated adapters only. No real upstream credentials or message delivery."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
import json
import sqlite3
import pytest
from sqlalchemy import select, func
from app import models as m
from app.manual_yiyi_schemas import YiyiMember, YiyiMemberPage, YiyiAudience, YiyiReceipt
from app.integrations import Identity
from app.time import now
from conftest import publish, transition

API = "/api/fire/admin/v1"


class IsolatedYiyi:
    connected = True

    def __init__(self):
        self.people = [YiyiMember(id="a", name="隔离成员甲", organization="org-a", active=True, bound=True),
            YiyiMember(id="b", name="隔离成员乙", organization="org-a", active=True, bound=False),
            YiyiMember(id="c", name="隔离成员丙", organization="org-a", active=True, bound=True)]
        self.version = "scope-1"
        self.sent, self.queries = [], []
        self.failure = None
        self.on_resolve = None
        self.barrier = None
        self.lock = Lock()

    def members(self, identity, keyword, cursor, limit):
        people = [p for p in self.people if keyword in p.name]
        start = int(cursor or 0)
        return YiyiMemberPage(items=people[start:start + limit], hasMore=start + limit < len(people),
            nextCursor=str(start + limit) if start + limit < len(people) else None, scopeLabel="隔离单位有效成员")

    def resolve(self, identity, scope, member_ids):
        if self.on_resolve:
            self.on_resolve()
        if self.barrier:
            self.barrier.wait(timeout=10)
        return YiyiAudience(scopeVersion=self.version, scopeLabel="隔离单位全员" if scope == "all" else "指定成员",
            members=[p for p in self.people if scope == "all" or p.id in member_ids])

    def submit(self, identity, payload, idempotency_key):
        with self.lock:
            self.sent.append((payload, idempotency_key))
        if self.failure:
            if isinstance(self.failure, Exception):
                raise self.failure
            return self.failure
        return YiyiReceipt(status="accepted", acceptedCount=len(payload["memberIds"]), failedCount=0, unknownCount=0, providerTaskId="isolated-task")

    def query(self, identity, key, provider_task_id):
        self.queries.append((key, provider_task_id))
        return YiyiReceipt(status="partial", acceptedCount=1, failedCount=1, unknownCount=0, providerTaskId="isolated-task")


@pytest.fixture
def yiyi(app):
    provider = IsolatedYiyi()
    app.state.providers.manual_yiyi = provider
    app.state.test_identity.permissions.add("fire.content.send")
    return provider


@pytest.fixture
def formal(client, article):
    return publish(client, article).json()["data"]


def preview(client, formal, scope="selected", ids=None):
    return client.post(API + f"/articles/{formal['id']}/yiyi/previews", json={"publishedRevision": formal["publishedRevision"] or 1,
        "publicationVersion": formal["publicationVersion"], "scope": scope, "memberIds": ids if ids is not None else ["a", "b"]})


def confirm(client, snapshot, key="manual-request-0001"):
    return client.post(API + f"/manual-yiyi/previews/{snapshot['id']}/confirm", json={"confirm": True, "requestKey": key})


def task_count(app):
    with app.state.database() as db:
        return db.scalar(select(func.count()).select_from(m.Dispatch))


def test_default_capability_blocks_missing_real_scope(app, client, formal):
    app.state.test_identity.permissions.add("fire.content.send")
    value = client.get(API + "/manual-yiyi/capabilities").json()["data"]
    assert not value["available"] and value["recipientPolicy"] == "configured" and "后端配置" in value["reason"]
    assert preview(client, formal).status_code == 503
    assert client.get(API + "/manual-yiyi/members").status_code == 422
    assert task_count(app) == 0


def test_publication_and_preview_have_no_send_side_effects(app, client, article, yiyi):
    assert yiyi.sent == []
    formal = publish(client, article).json()["data"]
    assert preview(client, formal).status_code == 200
    assert client.get(API + f"/articles/{formal['id']}").status_code == 200
    assert yiyi.sent == [] and task_count(app) == 0
    fresh = client.post(API + "/articles", json={"title": "预约隔离", "content": "正文"}).json()["data"]
    from datetime import datetime, timezone
    scheduled = datetime.fromtimestamp(((now() + 600) // 60) * 60, timezone.utc).isoformat()
    assert transition(client, fresh, "schedule", scheduledAt=scheduled).status_code == 200
    assert yiyi.sent == [] and task_count(app) == 0


def test_directory_search_pagination_and_scope(app, client, yiyi):
    assert client.get(API + "/manual-yiyi/capabilities").json()["data"]["available"]
    first = client.get(API + "/manual-yiyi/members?limit=2").json()["data"]
    assert len(first["items"]) == 2 and first["hasMore"]
    second = client.get(API + "/manual-yiyi/members", params={"limit": 2, "cursor": first["nextCursor"]}).json()["data"]
    assert [p["id"] for p in second["items"]] == ["c"]
    assert len(client.get(API + "/manual-yiyi/members?keyword=成员甲").json()["data"]["items"]) == 1
    yiyi.people[0].organization = "other-org"
    assert client.get(API + "/manual-yiyi/members").status_code == 403


@pytest.mark.parametrize("scope,ids,expected", [("selected", ["a", "b"], ["a"]), ("all", [], ["a", "c"])])
def test_exact_selected_and_authoritative_all(app, client, formal, yiyi, scope, ids, expected):
    snapshot = preview(client, formal, scope, ids).json()["data"]
    assert snapshot["eligibleCount"] == len(expected) and snapshot["unboundCount"] == 1
    assert not yiyi.sent
    result = confirm(client, snapshot).json()["data"]
    assert result["status"] == "accepted" and result["acceptedCount"] == len(expected)
    assert yiyi.sent[0][0]["memberIds"] == expected
    assert yiyi.sent[0][0]["publishedRevision"] == formal["publishedRevision"]
    assert result["eligibleCount"] + result["unboundCount"] == result["totalCount"]
    assert client.get(API + f"/articles/{formal['id']}/yiyi/tasks").json()["data"]["items"][0]["id"] == result["id"]


@pytest.mark.parametrize("scope,ids", [("all", ["a"]), ("selected", []), ("selected", ["a", "a"]), ("selected", [""])])
def test_invalid_scope_inputs_do_not_create_tasks(app, client, formal, yiyi, scope, ids):
    assert preview(client, formal, scope, ids).status_code == 422
    assert not yiyi.sent and task_count(app) == 0


def test_unbound_empty_or_unauthorized_selection(app, client, formal, yiyi):
    assert preview(client, formal, ids=["outside"]).status_code == 403
    snapshot = preview(client, formal, ids=["b"]).json()["data"]
    assert snapshot["eligibleCount"] == 0
    assert confirm(client, snapshot).status_code == 422
    assert not yiyi.sent and task_count(app) == 0


@pytest.mark.parametrize("change", ["scope", "binding", "expired", "withdraw", "revision", "permission"])
def test_revalidation_rejects_changed_snapshots(app, client, formal, yiyi, change):
    snapshot = preview(client, formal).json()["data"]
    if change == "scope":
        yiyi.version = "scope-2"
    elif change == "binding":
        yiyi.people[0].bound = False
    elif change == "expired":
        with app.state.database.begin() as db:
            db.get(m.ManualYiyiPreview, snapshot["id"]).expires_at = now() - 1
    elif change == "withdraw":
        assert transition(client, formal, "withdraw").status_code == 200
    elif change == "revision":
        with app.state.database.begin() as db:
            db.get(m.Article, formal["id"]).publication_version += 1
    elif change == "permission":
        yiyi.on_resolve = lambda: app.state.test_identity.permissions.discard("fire.content.send")
    assert confirm(client, snapshot).status_code in {403, 409}
    assert not yiyi.sent and task_count(app) == 0


def test_draft_and_cross_organization_are_rejected(app, client, article, yiyi):
    assert preview(client, article).status_code == 409
    formal = publish(client, article).json()["data"]
    yiyi.people[0].organization = "org-b"
    assert preview(client, formal).status_code == 403
    with app.state.database.begin() as db:
        db.get(m.Article, article["id"]).organization = "org-b"
    assert preview(client, formal).status_code == 404


def test_permission_csrf_and_snapshot_ownership(app, client, formal, yiyi):
    snapshot = preview(client, formal).json()["data"]
    assert client.post(API + f"/manual-yiyi/previews/{snapshot['id']}/confirm", json={"confirm": True, "requestKey": "manual-request-0001"}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    app.state.test_identity.permissions.discard("fire.content.send")
    assert confirm(client, snapshot).status_code == 403
    assert client.get(API + "/manual-yiyi/members").status_code == 403
    app.state.test_identity.permissions.add("fire.content.send")
    with app.state.database.begin() as db:
        db.get(m.ManualYiyiPreview, snapshot["id"]).actor = "another-maintainer"
    assert confirm(client, snapshot).status_code == 404
    assert not yiyi.sent


def test_duplicate_confirmation_and_recipient_set_reuse_original_task(app, client, formal, yiyi):
    snapshot = preview(client, formal).json()["data"]
    first = confirm(client, snapshot).json()["data"]
    for key in ["manual-request-0001", "manual-request-0002"]:
        assert confirm(client, snapshot, key).json()["data"]["id"] == first["id"]
    again = preview(client, formal, ids=["b", "a"]).json()["data"]
    assert confirm(client, again, "manual-request-0003").json()["data"]["id"] == first["id"]
    assert confirm(client, again, "manual-request-0001").status_code == 409
    assert len(yiyi.sent) == 1 and task_count(app) == 1


def test_simultaneous_confirmations_submit_once(app, client, formal, yiyi):
    snapshot = preview(client, formal, "all", []).json()["data"]
    yiyi.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(confirm, client, snapshot) for _ in range(2)]
        results = [future.result(timeout=20) for future in futures]
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert results[0].json()["data"]["id"] == results[1].json()["data"]["id"]
    assert len(yiyi.sent) == 1 and task_count(app) == 1


@pytest.mark.parametrize("failure", [TimeoutError("isolated"), {"bad": "response"}, {"status": "accepted", "acceptedCount": 99, "failedCount": 0, "unknownCount": 0}])
def test_ambiguous_submission_never_retries_and_queries_are_read_only(app, client, formal, yiyi, failure):
    yiyi.failure = failure
    snapshot = preview(client, formal, "all", []).json()["data"]
    result = confirm(client, snapshot).json()["data"]
    assert result["status"] == "unknown" and result["unknownCount"] == 2
    assert confirm(client, snapshot).json()["data"]["id"] == result["id"]
    value = client.post(API + f"/manual-yiyi/tasks/{result['id']}/refresh", json={}).json()["data"]
    assert value["status"] == "partial" and value["acceptedCount"] == 1 and value["failedCount"] == 1
    assert len(yiyi.sent) == 1 and len(yiyi.queries) == 1


@pytest.mark.parametrize("status,a,f,u", [("partial", 1, 1, 0), ("failed", 0, 2, 0), ("unknown", 1, 0, 1)])
def test_provider_result_counts_are_not_reported_as_delivered(client, formal, yiyi, status, a, f, u):
    yiyi.failure = {"status": status, "acceptedCount": a, "failedCount": f, "unknownCount": u}
    snapshot = preview(client, formal, "all", []).json()["data"]
    result = confirm(client, snapshot).json()["data"]
    assert result["status"] == status and result["acceptedCount"] == a


def test_recovery_invalidates_previews_and_does_not_replay(app, client, formal, yiyi, tmp_path_factory):
    from app.backup import full_backup, restore_isolated
    one = preview(client, formal, ids=["a"]).json()["data"]
    two = preview(client, formal, ids=["c"]).json()["data"]
    task = confirm(client, one).json()["data"]
    with app.state.database.begin() as db:
        db.get(m.Dispatch, task["id"]).status = "sending"
        db.scalar(select(m.DeliveryAttempt)).status = "sending"
    isolated = tmp_path_factory.mktemp("manual-recovery")
    source, restored = isolated / "backup", isolated / "restored"
    full_backup(app.state.settings, source)
    restore_isolated(app.state.settings, source, restored)
    with sqlite3.connect(restored / "fire.db") as db:
        assert db.execute("SELECT status FROM dispatches").fetchone() == ("unknown",)
        assert db.execute("SELECT status FROM delivery_attempts").fetchone() == ("unknown",)
        assert db.execute("SELECT expires_at FROM manual_yiyi_previews WHERE id=?", (two["id"],)).fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert len(yiyi.sent) == 1


def test_task_is_private_to_actor_and_org(app, client, formal, yiyi):
    snapshot = preview(client, formal).json()["data"]
    task = confirm(client, snapshot).json()["data"]
    with app.state.database.begin() as db:
        db.get(m.Dispatch, task["id"]).created_by = "other"
    assert client.get(API + f"/manual-yiyi/tasks/{task['id']}").status_code == 404
    assert client.post(API + f"/manual-yiyi/tasks/{task['id']}/refresh", json={}).status_code == 404
    assert client.get(API + f"/articles/{formal['id']}/yiyi/tasks").json()["data"]["items"] == []


def test_late_unknown_cannot_overwrite_final_receipt(app, client, formal, yiyi):
    from app.manual_yiyi import save_result
    snapshot = preview(client, formal).json()["data"]
    result = confirm(client, snapshot).json()["data"]
    identity = app.state.test_identity.current_identity("tester", "org-a")
    with app.state.database() as db:
        value = save_result(db, identity, result["id"], YiyiReceipt(status="unknown", acceptedCount=0, failedCount=0, unknownCount=1))
    assert value["status"] == "accepted" and value["acceptedCount"] == 1
    assert len(yiyi.sent) == 1


def test_missing_explicit_confirmation_never_submits(app, client, formal, yiyi):
    snapshot = preview(client, formal).json()["data"]
    path = API + f"/manual-yiyi/previews/{snapshot['id']}/confirm"
    for body in [{"requestKey": "manual-request-0001"}, {"confirm": False, "requestKey": "manual-request-0001"}]:
        assert client.post(path, json=body).status_code == 422
    assert not yiyi.sent and task_count(app) == 0


def test_withdrawn_article_history_remains_readable_and_pending_task_cancellable(app, client, formal, yiyi):
    from datetime import datetime, timezone
    when = datetime.fromtimestamp(((now() + 600) // 60) * 60, timezone.utc).isoformat()
    snapshot = client.post(API + f"/articles/{formal['id']}/yiyi/previews", json={
        'publishedRevision': formal['publishedRevision'], 'publicationVersion': formal['publicationVersion'],
        'scope': 'selected', 'memberIds': ['a'], 'scheduledAt': when}).json()['data']
    pending = confirm(client, snapshot, key='withdraw-history-regression').json()['data']
    assert pending['status'] == 'scheduled'
    assert transition(client, formal, 'withdraw').status_code == 200
    history = client.get(API + f"/articles/{formal['id']}/yiyi/tasks").json()['data']['items']
    assert history[0]['id'] == pending['id']
    assert client.post(API + '/manual-yiyi/tasks/' + pending['id'] + '/cancel').json()['data']['status'] == 'cancelled'
    assert preview(client, formal).status_code == 409
    assert yiyi.sent == []


def test_unknown_history_survives_withdraw_edit_and_republish_without_resend(app, client, formal, yiyi):
    yiyi.failure = TimeoutError('isolated unknown result')
    snapshot = preview(client, formal, 'all', []).json()['data']
    task = confirm(client, snapshot).json()['data']
    assert task['status'] == 'unknown' and len(yiyi.sent) == 1
    withdrawn = transition(client, formal, 'withdraw').json()['data']
    saved = client.put(API + '/articles/' + formal['id'], json={
        'kind': withdrawn['kind'], 'title': '撤回后重新编辑', 'summary': '', 'content': '<p>新版本</p>',
        'revision': withdrawn['revision'], 'publicationVersion': withdrawn['publicationVersion']})
    assert saved.status_code == 200
    republished = publish(client, saved.json()['data'])
    assert republished.status_code == 200
    history = client.get(API + f"/articles/{formal['id']}/yiyi/tasks").json()['data']['items']
    assert len(history) == 1 and history[0]['id'] == task['id']
    refreshed = client.post(API + f"/manual-yiyi/tasks/{task['id']}/refresh", json={})
    assert refreshed.status_code == 200 and refreshed.json()['data']['id'] == task['id']
    assert refreshed.json()['data']['status'] == 'partial'
    assert len(yiyi.sent) == 1 and len(yiyi.queries) == 1


def test_sender_without_readable_article_can_manage_only_own_recent_history(app, client, formal, yiyi):
    snapshot = preview(client, formal, 'all', []).json()['data']
    task = confirm(client, snapshot).json()['data']
    assert transition(client, formal, 'withdraw').status_code == 200
    app.state.test_identity.permissions = {'fire.content.send'}
    assert client.get(API + '/articles').json()['data']['items'] == []
    assert client.get(API + '/articles/' + formal['id']).status_code == 404
    rows = client.get(API + '/manual-yiyi/tasks').json()['data']['items']
    assert [row['id'] for row in rows] == [task['id']]
    assert 'content' not in rows[0]
    with app.state.database.begin() as db:
        db.get(m.Dispatch, task['id']).created_by = 'another-sender'
    assert client.get(API + '/manual-yiyi/tasks').json()['data']['items'] == []
    with app.state.database.begin() as db:
        item = db.get(m.Dispatch, task['id']); item.created_by = 'tester'; item.organization = 'other-org'
    assert client.get(API + '/manual-yiyi/tasks').json()['data']['items'] == []
    app.state.test_identity.permissions = {'fire.read'}
    assert client.get(API + '/manual-yiyi/tasks').status_code == 403
    assert len(yiyi.sent) == 1
