"""Independent scheduler for the explicitly enabled loopback fixed-two bridge only."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import json
import logging

from app import content
from app.errors import DomainError
from app.schemas import PublicationInput
from app.time import now, iso

logger = logging.getLogger('local.fixed_two_schedule')


def claim(bridge, key):
    with bridge.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT request_key,result FROM sends WHERE key=?', (key,)).fetchone()
        if not row:
            return None
        value = json.loads(row[1])
        if (value.get('schedulerOwner') != 'independent' or value.get('status') != 'scheduled'
                or datetime.fromisoformat(value['scheduledAt']).timestamp() > now()):
            return None
        value.update(status='unknown', startedAt=iso(now()),
                     reason='独立后端已领取预约；先核验再出站，结果不明时只查询原任务，不重发')
        db.execute('UPDATE sends SET result=? WHERE key=?', (json.dumps(value, ensure_ascii=False), key))
        return row[0], value


def validate(application, value):
    identity = application.state.providers.identity.current_identity(value['actor'], value['organization'])
    if (identity.subject != value['actor'] or identity.organization != value['organization']
            or 'fire.content.send' not in identity.permissions):
        raise DomainError(403, 'schedule_permission_changed', '预约操作者的单位或发送权限已变化')
    from localFixedYiyiTest import ACCOUNTS
    if value['accounts'] != ACCOUNTS:
        raise DomainError(409, 'schedule_audience_changed', '预约接收范围已变化')
    with application.state.database() as db:
        item = content.get_article(db, value['articleId'], identity.organization)
        content.check_version(item, PublicationInput(revision=value['revision'], publicationVersion=value['publicationVersion']))
        if item.published_revision != value['revision'] or item.withdrawn:
            raise DomainError(409, 'schedule_article_changed', '原正式版已变化或撤回')
        content.require_media(db, application.state.settings, item, value['revision'])
    return identity


def run_once(application):
    bridge = application.state.fixed_two_test
    counts = {'executed': 0, 'blocked': 0}
    bridge.scheduler_heartbeat = now()
    with bridge.connect() as db:
        keys = [row[0] for row in db.execute("""SELECT key FROM sends
            WHERE json_extract(result,'$.schedulerOwner')='independent'
              AND json_extract(result,'$.status')='scheduled'
              AND CAST(strftime('%s',json_extract(result,'$.scheduledAt')) AS INTEGER)<=?
            ORDER BY CAST(strftime('%s',json_extract(result,'$.scheduledAt')) AS INTEGER),rowid LIMIT 20""", (now(),))]
    for key in keys:
        claimed = claim(bridge, key)
        if not claimed:
            continue
        request_key, value = claimed
        try:
            validate(application, value)
        except Exception as error:
            value['blockReason'] = error.key if isinstance(error, DomainError) else 'schedule_verification_unavailable'
            value.update(status='blocked', reason='预约执行核验未通过：原操作者权限、单位、文章版本、媒体或接收范围不可核验；未发送，不自动重试')
            bridge.save(key, value)
            counts['blocked'] += 1
            continue
        bridge.deliver(key, value, request_key, lambda: validate(application, value))
        counts['executed'] += 1
    return counts


def install(application, interval=5):
    if application.state.settings.public_origin != 'https://127.0.0.1:8766' or interval <= 0:
        raise RuntimeError('Independent fixed-two scheduler requires the explicit loopback environment')
    original_lifespan = application.router.lifespan_context

    async def tick():
        result = await asyncio.to_thread(run_once, application)
        if any(result.values()):
            logger.warning('fixed_two_schedule executed=%s blocked=%s', result['executed'], result['blocked'])

    @asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app) as state:
            await tick()
            stop = asyncio.Event()

            async def poll():
                while not stop.is_set():
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=interval)
                    except TimeoutError:
                        try:
                            await tick()
                        except Exception:
                            logger.exception('fixed_two_schedule_failed; persisted attempts are never replayed')
            task = asyncio.create_task(poll(), name='local-fixed-two-scheduler')
            try:
                yield state
            finally:
                stop.set()
                await task
                application.state.fixed_two_test.client.close()
    application.router.lifespan_context = lifespan
