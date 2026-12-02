"""Explicit loopback-only fixed-two-account test bridge; never installed by production."""
import html
from datetime import datetime
from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path
from urllib.parse import quote
import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from typing import Literal
from app import content
from app.db import get_db
from app.errors import DomainError
from app.schemas import PublicationInput
from app.security import require_permission
from app.time import now, iso

ORIGIN = 'https://upstream.example.invalid'
ACCOUNTS = ['test-member-a', 'test-member-b']
PREFIX = '/api/fire/admin/v1/local-test-yiyi'


class TestSendInput(PublicationInput):
    confirm: Literal[True]
    sendMode: Literal['immediate', 'schedule'] = 'immediate'
    scheduledAt: datetime | None = None
    requestKey: str = Field(min_length=16, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')


    @model_validator(mode='after')
    def valid_schedule(self):
        if self.sendMode == 'schedule':
            value = self.scheduledAt
            if value is None or value.tzinfo is None or value.utcoffset() is None or value.second or value.microsecond:
                raise ValueError('预约发送须带时区并精确到分钟')
            if value.timestamp() <= now():
                raise ValueError('预约发送时间必须晚于当前时间')
        elif self.scheduledAt is not None:
            raise ValueError('立即发送不能携带预约时间')
        return self


class TestCancelInput(BaseModel):
    confirm: Literal[True]
    publicationVersion: int = Field(ge=1)
    upstreamTaskId: str | None = Field(default=None, max_length=128)


class FixedTwoTest:
    def __init__(self, state_path, transport=None):
        self.path = Path(state_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(base_url=ORIGIN, timeout=20, follow_redirects=False, transport=transport)
        self.token = ''
        self.scheduler_heartbeat = None
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS sends (key TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, actor TEXT NOT NULL, article_id TEXT NOT NULL, version INTEGER NOT NULL, result TEXT NOT NULL)')

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def call(self, method, path, **kwargs):
        response = self.client.request(method, path, headers={'token': self.token} if self.token else {}, **kwargs)
        value = response.json()
        if response.status_code != 200 or not isinstance(value, dict) or value.get('code') != 200:
            raise ValueError('上游接口未返回成功；请核查原任务，不会自动重发')
        return value

    def login(self):
        if not self.token:
            value = self.call('POST', '/v1/api/login/testToken', json={'account': ACCOUNTS[0]})
            if value.get('account') != ACCOUNTS[0] or not isinstance(value.get('token'), str) or not value['token']:
                raise ValueError('测试登录返回不符合契约')
            self.token = value['token']

    def save(self, key, value):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT result FROM sends WHERE key=?', (key,)).fetchone()
            if current and json.loads(current[0]).get('status') == 'cancelled':
                return json.loads(current[0])
            db.execute('UPDATE sends SET result=? WHERE key=?', (json.dumps(value, ensure_ascii=False), key))
        return value

    def send(self, identity, article, request_key, recheck, send_mode='immediate', scheduled_at=None):
        key = identity.organization + ':' + identity.subject + ':' + article['id'] + ':' + str(article['publicationVersion'])
        result = {'articleId': article['id'], 'title': article['title'], 'publicationVersion': article['publicationVersion'],
                  'accounts': ACCOUNTS, 'status': 'preparing', 'notifyOk': [], 'notifyFail': [],
                  'upstreamContentId': None, 'upstreamTaskId': None, 'sendMode': send_mode, 'scheduledAt': scheduled_at,
                  'schedulerOwner': 'independent', 'organization': identity.organization, 'actor': identity.subject,
                  'revision': article['revision'], 'startedAt': None, 'submittedAt': None,
                  'reason': '正在准备测试通知引用，尚未确认发送结果'}
        if send_mode == 'schedule':
            if not scheduled_at or datetime.fromisoformat(scheduled_at).timestamp() <= now():
                raise DomainError(422, 'invalid_schedule', '预约发送时间必须晚于当前时间')
            result.update(status='scheduled', reason='独立后端已保存预约；到点核验后调用立即发送，上游未创建预约任务')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT result FROM sends WHERE key=?', (key,)).fetchone()
            if existing:
                value = json.loads(existing[0])
                value['reused'] = True
                return value
            if db.execute('SELECT 1 FROM sends WHERE request_key=?', (request_key,)).fetchone():
                raise DomainError(409, 'test_send_key_conflict', '确认键已用于其他文章版本')
            db.execute('INSERT INTO sends VALUES (?,?,?,?,?,?)', (key, request_key, identity.subject, article['id'], article['publicationVersion'], json.dumps(result, ensure_ascii=False)))
        if send_mode == 'schedule':
            return result
        return self.deliver(key, result, request_key, recheck)

    def deliver(self, key, result, request_key, recheck):
        try:
            recheck()
            self.login()
            title = ('[本机联调] ' + result['title'])[:80]
            created = self.call('POST', '/v1/api/fire/content/draft', json={'title': title, 'fixedPromo': False})['data']
            remote_id = created['id']
            if not isinstance(remote_id, str) or not remote_id or not isinstance(created['draftRevision'], int):
                raise ValueError('测试引用返回不符合契约')
            result['upstreamContentId'] = remote_id
            self.save(key, result)
            path = '/v1/api/fire/content/' + quote(remote_id, safe='')
            body = '<p>固定两个账号的本机联调通知，不是正式全员推送。</p><p>文章：' + html.escape(result['title']) + '</p><p>独立文章ID：' + result['articleId'] + '</p><p>正文请在当前电脑的白大菜微信开发者工具中查看；手机无法访问本机服务。此处仅为通知引用，不复制独立库正文。</p>'
            saved = self.call('PUT', path + '/draft', json={'draftRevision': created['draftRevision'], 'title': title,
                'summary': '仅固定两个测试账号；正文在当前电脑的白大菜开发者工具预览。', 'bodyHtml': body,
                'images': [], 'coverUrl': '', 'linkUrl': '', 'fixedPromo': False})['data']
            published = self.call('POST', path + '/publish', json={'draftRevision': saved['draftRevision'], 'confirm': True})['data']
            remote_revision = published['articleRevision']
            if not isinstance(remote_revision, int) or remote_revision < 1:
                raise ValueError('测试引用发布修订无效')
            result['upstreamArticleRevision'] = remote_revision
            recheck()
            result.update(status='unknown', reason='已持久化出站尝试；如响应中断，只查询原任务，不自动重发')
            self.save(key, result)
            payload = {'articleRevision': remote_revision, 'sendMode': 'immediate',
                'channel': 'yiyi', 'audienceKey': 'fixed:' + ','.join(ACCOUNTS), 'idempotencyKey': 'local-two:' + request_key}
            result['submittedAt'] = iso(now())
            self.save(key, result)
            receipt = self.call('POST', path + '/send', json=payload)['data']
            result = self.receipt(result, receipt)
        except DomainError as error:
            if not result.get('submittedAt'):
                result.update(status='blocked', blockReason=error.key, reason=error.message + '；未发送，不自动重试')
            else:
                result.update(status='unknown', reason='出站后结果待核查，不自动重发')
        except Exception:
            result.update(status='unknown', reason='上游调用未能确认完成；不要重发，请查询原测试记录或联系维护人员核查')
        return self.save(key, result)

    def receipt(self, result, value):
        result['upstreamReceipt'] = {key: value[key] for key in ('taskId', 'status', 'notifyAccounts', 'notifyOk', 'notifyFail', 'audienceCount', 'scheduleAt', 'finishedAt', 'errorMsg') if key in value}
        task_id = value.get('taskId')
        if not isinstance(task_id, str) or not task_id:
            raise ValueError('缺少原任务编号')
        result['upstreamTaskId'] = task_id
        accounts = value.get('notifyAccounts')
        if accounts is not None and sorted(accounts) != sorted(ACCOUNTS):
            result.update(status='unknown', reason='上游返回的接收范围不符，已停止后续操作，请人工核查；不会重发')
            return result
        remote_status = value.get('status')
        if remote_status in {'pending', 'scheduled'} and result.get('sendMode') == 'schedule' and result.get('schedulerOwner') != 'independent':
            result.update(status='scheduled', reason='上游已保存预约，尚未确认出站；到点后请查询原任务逐账号回执')
            return result
        if remote_status in {'blocked', 'cancelled'}:
            result.update(status=remote_status, reason='上游预约任务已阻断或取消；请核查原任务，不会自动重发')
            return result
        if remote_status == 'submitted':
            result.update(status='unknown', reason='上游渠道已受理，逐账号回执待核查；仅查询原任务，不重复发送')
            return result
        ok, failed = value.get('notifyOk'), value.get('notifyFail')
        if (isinstance(ok, list) and isinstance(failed, list) and all(isinstance(x, str) for x in ok + failed)
                and len(ok + failed) == len(set(ok + failed)) and set(ok + failed) == set(ACCOUNTS)):
            result.update(status='reported' if not failed else 'partial' if ok else 'failed', notifyOk=ok, notifyFail=failed,
                          reason='上游接口报告结果，不代表微信已读或手机能访问本机正文')
        else:
            result.update(status='unknown', reason='任务已创建，缺少逐账号确认；仅查询原任务，不自动重发')
        return result

    def original_task(self, value):
        self.login()
        rows = self.call('GET', '/v1/api/fire/content/send/tasks', params={
            'contentId': value['upstreamContentId'], 'status': 'all', 'page': 1, 'pageSize': 100})['data']['list']
        matches = [row for row in rows if row.get('contentId') == value['upstreamContentId']
                   and (not value.get('upstreamTaskId') or row.get('taskId') == value['upstreamTaskId'])]
        if len(matches) != 1:
            raise ValueError('原任务查询无唯一结果；不会重新发送')
        return matches[0]

    def cancel(self, identity, article_id, data):
        key = identity.organization + ':' + identity.subject + ':' + article_id + ':' + str(data.publicationVersion)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT result FROM sends WHERE key=? AND actor=?', (key, identity.subject)).fetchone()
            if not row:
                raise DomainError(404, 'test_send_not_found', '未找到当前单位本人原预约')
            value = json.loads(row[0])
            if value.get('upstreamTaskId') != data.upstreamTaskId:
                raise DomainError(409, 'test_send_changed', '原任务已变化，请先查询记录')
            if value['status'] == 'cancelled':
                return value
            if value.get('sendMode') != 'schedule' or value['status'] not in {'scheduled', 'unknown', 'blocked', 'cancelling'}:
                raise DomainError(409, 'test_send_already_claimed', '已开始执行或已有结果，只能查询原任务，不能取消或重发')
            local = value.get('schedulerOwner') == 'independent'
            if local and value['status'] != 'scheduled':
                raise DomainError(409, 'test_send_already_claimed', '预约已领取，不能取消或重发')
            value.update(status='cancelled' if local else 'cancelling', cancelRequestedAt=iso(now()))
            if local:
                value.update(cancelledAt=iso(now()), reason='独立后端未领取的预约已取消，未调用上游发送；保留防重记录')
            db.execute('UPDATE sends SET result=? WHERE key=?', (json.dumps(value, ensure_ascii=False), key))
        if local:
            return value
        try:
            original = self.original_task(value)
            if original.get('status') != 'cancelled':
                if original.get('status') not in {'pending', 'blocked'}:
                    self.save(key, self.receipt(value, original))
                    raise DomainError(409, 'upstream_task_already_started', '上游任务已开始出站或已有结果，不取消、不补发')
                cancelled = self.call('POST', '/v1/api/fire/content/send/tasks/' + quote(value['upstreamTaskId'], safe='') + '/cancel',
                                      json={'reason': '调度归属调整：停用旧上游预约，不自动补发'})['data']
                if cancelled.get('taskId') != value['upstreamTaskId'] or cancelled.get('status') != 'cancelled':
                    raise ValueError('原任务取消未确认')
                original = self.original_task(value)
            if original.get('status') != 'cancelled':
                raise ValueError('上游原任务尚未确认取消')
            value = self.receipt(value, original)
            value.update(cancelledAt=iso(now()), cancellationVerifiedAt=iso(now()),
                         reason='旧上游预约已取消并经原任务查询确认；不补发、不转换为本地任务，保留防重记录')
        except DomainError:
            raise
        except Exception:
            value.update(status='unknown', reason='旧上游预约取消结果未能确认；仅查询原任务，禁止补发或本地接管')
        return self.save(key, value)

    def records(self, identity):
        with self.connect() as db:
            rows = db.execute('SELECT key,result FROM sends WHERE actor=? ORDER BY rowid DESC LIMIT 20', (identity.subject,)).fetchall()
        values = []
        for key, raw in rows:
            value = json.loads(raw)
            if not key.startswith(identity.organization + ':' + identity.subject + ':'):
                continue
            remote_pending = value.get('schedulerOwner') != 'independent' and value['status'] == 'scheduled'
            if (value['status'] in {'preparing', 'unknown', 'cancelling'} or remote_pending) and value.get('upstreamContentId'):
                try:
                    value['lastCheckedAt'] = iso(now())
                    value = self.save(key, self.receipt(value, self.original_task(value)))
                except Exception:
                    value['lastQueryError'] = '原任务查询暂不可用；保留原结果，不重新发送'
            values.append(value)
        return values


def install(application, state_path, transport=None):
    if application.state.settings.public_origin != 'https://127.0.0.1:8766':
        raise RuntimeError('Fixed-two testing requires the explicit loopback HTTPS origin')
    bridge = FixedTwoTest(state_path, transport)
    application.state.fixed_two_test = bridge
    from localFixedYiyiSchedule import install as install_schedule
    install_schedule(application)
    router = APIRouter()
    sender = require_permission('fire.content.send')

    @router.get(PREFIX + '/capabilities')
    def capabilities(identity=Depends(sender)):
        return {'code': 200, 'msg': '成功', 'data': {'available': True, 'testOnly': True, 'accounts': ACCOUNTS,
            'scheduledSend': True, 'schedulerOwner': 'independent', 'schedulerHeartbeatAt': iso(bridge.scheduler_heartbeat),
            'reason': '仅固定两个测试账号；预约由独立后端执行，到点调用C09立即发送；不能选人或全员，不随发布自动发送'}}

    @router.post(PREFIX + '/articles/{article_id}/send')
    def send(article_id: str, data: TestSendInput, identity=Depends(sender), db=Depends(get_db)):
        def recheck():
            db.expire_all()
            item = content.get_article(db, article_id, identity.organization)
            content.check_version(item, data)
            if item.published_revision is None or item.withdrawn:
                raise DomainError(409, 'test_article_not_published', '请先保存并发布当前正式版本')
            content.require_media(db, application.state.settings, item, item.published_revision)
            return content.view(db, item, published=True)
        article = recheck()
        return {'code': 200, 'msg': '成功', 'data': bridge.send(identity, article, data.requestKey, recheck, data.sendMode, data.scheduledAt.isoformat() if data.scheduledAt else None)}

    @router.post(PREFIX + '/articles/{article_id}/cancel')
    def cancel(article_id: str, data: TestCancelInput, identity=Depends(sender)):
        return {'code': 200, 'msg': '成功', 'data': bridge.cancel(identity, article_id, data)}

    @router.get(PREFIX + '/records')
    def records(identity=Depends(sender)):
        return {'code': 200, 'msg': '成功', 'data': {'items': bridge.records(identity)}}

    application.include_router(router)
