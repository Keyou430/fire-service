from fastapi import APIRouter, Depends, Request, Query
from dataclasses import replace
from sqlalchemy import select
from . import models as m, manual_yiyi as service, manual_yiyi_schemas as s
from .schemas import Envelope
from .db import get_db
from .security import require_permission, require_any_permission
from .yiyi_fixed import request_yiyi
from .content import get_article

router = APIRouter()
sender = require_permission("fire.content.send")
PREFIX = "/api/fire/admin/v1"


@router.get(PREFIX + "/manual-yiyi/capabilities", response_model=Envelope[s.YiyiCapabilities])
def capabilities(request: Request, identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish", "fire.content.send"))):
    return {"data": service.capabilities(request_yiyi(request, identity), identity)}


@router.get(PREFIX + "/manual-yiyi/members", response_model=Envelope[s.YiyiMemberPage])
def members(request: Request, keyword: str = Query(default="", max_length=100), cursor: str | None = Query(default=None, max_length=512), limit: int = Query(default=20, ge=1, le=50), identity=Depends(sender)):
    return {"data": service.members(request_yiyi(request, identity), identity, keyword, cursor, limit)}


@router.post(PREFIX + "/articles/{article_id}/yiyi/previews", response_model=Envelope[s.YiyiPreviewView])
def preview(article_id: str, data: s.YiyiPreviewInput, request: Request, identity=Depends(sender), db=Depends(get_db)):
    return {"data": service.preview(db, request_yiyi(request, identity), identity, article_id, data,
        request.app.state.settings, request.app.state.providers.identity)}


@router.post(PREFIX + "/manual-yiyi/previews/{preview_id}/confirm", response_model=Envelope[s.YiyiTaskView])
def confirm(preview_id: str, data: s.YiyiConfirmInput, request: Request, identity=Depends(sender), db=Depends(get_db)):
    providers = replace(request.app.state.providers, manual_yiyi=request_yiyi(request, identity))
    return {"data": service.confirm(db, providers, identity, preview_id, data)}


@router.get(PREFIX + "/manual-yiyi/tasks", response_model=Envelope[s.YiyiTaskPage])
def tasks(identity=Depends(sender), db=Depends(get_db)):
    ids = db.scalars(select(m.Dispatch.id).where(m.Dispatch.organization == identity.organization,
        m.Dispatch.created_by == identity.subject, m.Dispatch.mode == "manual-yiyi")
        .order_by(m.Dispatch.created_at.desc(), m.Dispatch.id.desc()).limit(50))
    return {"data": {"items": [service.task_view(db, identity, task_id) for task_id in ids]}}


@router.get(PREFIX + "/manual-yiyi/tasks/{task_id}", response_model=Envelope[s.YiyiTaskView])
def task(task_id: str, identity=Depends(sender), db=Depends(get_db)):
    return {"data": service.task_view(db, identity, task_id)}


@router.post(PREFIX + "/manual-yiyi/tasks/{task_id}/refresh", response_model=Envelope[s.YiyiTaskView])
def refresh(task_id: str, request: Request, identity=Depends(sender), db=Depends(get_db)):
    return {"data": service.refresh(db, request_yiyi(request, identity), identity, task_id)}


@router.post(PREFIX + "/manual-yiyi/tasks/{task_id}/cancel", response_model=Envelope[s.YiyiTaskView])
def cancel(task_id: str, identity=Depends(sender), db=Depends(get_db)):
    return {"data": service.cancel(db, identity, task_id)}


@router.get(PREFIX + "/articles/{article_id}/yiyi/tasks", response_model=Envelope[s.YiyiTaskPage])
def history(article_id: str, identity=Depends(sender), db=Depends(get_db)):
    get_article(db, article_id, identity.organization)
    ids = db.scalars(select(m.Dispatch.id).where(m.Dispatch.organization == identity.organization,
        m.Dispatch.article_id == article_id, m.Dispatch.created_by == identity.subject,
        m.Dispatch.mode == "manual-yiyi").order_by(m.Dispatch.created_at.desc(), m.Dispatch.id.desc()).limit(50))
    return {"data": {"items": [service.task_view(db, identity, task_id) for task_id in ids]}}
