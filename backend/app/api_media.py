from fastapi import APIRouter, Depends, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import select
import hashlib
import re
import json
from . import models as m, schemas as s, media
from .article_video import store_video
from .db import get_db
from .security import require_any_permission, require_permission
from .errors import not_found, DomainError
from .audit import record

router = APIRouter()
manager = require_permission("fire.map.manage")


def file_response(settings, item):
    if item.perm_url:
        return RedirectResponse(item.perm_url, status_code=307)
    path = settings.media_dir / item.storage_key
    if not path.is_file():
        raise DomainError(503, "file_unavailable", "文件暂不可用，请联系管理员")
    return FileResponse(path, media_type=item.media_type, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/api/fire/admin/v1/article-media", response_model=s.Envelope[s.MediaView])
def upload_article_media(request: Request, file: UploadFile = File(), identity=Depends(require_permission("fire.content.edit")), db=Depends(get_db)):
    data = file.file.read(request.app.state.settings.max_image_bytes + 1)
    item = media.store(db, request.app.state.settings, identity, data, "article")
    record(db, identity, "article.image", item.id)
    db.commit()
    return {"data": {"id": item.id, "previewUrl": item.perm_url or "/api/fire/admin/v1/article-media/" + item.id, "width": item.width, "height": item.height}}


@router.post("/api/fire/admin/v1/article-videos", response_model=s.Envelope[s.MediaView])
async def upload_article_video(request: Request, file: UploadFile = File(), identity=Depends(require_permission("fire.content.edit")), db=Depends(get_db)):
    settings = request.app.state.settings
    item = store_video(db, settings, identity, await file.read(settings.max_video_bytes + 1))
    record(db, identity, "article.video", item.id)
    db.commit()
    return {"data": {"id": item.id, "previewUrl": "/api/fire/admin/v1/article-media/" + item.id, "width": item.width, "height": item.height}}


@router.get("/api/fire/admin/v1/article-media/{media_id}")
def preview_media(media_id: str, request: Request,
                  identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish")), db=Depends(get_db)):
    item, _ = article_media_record(db, media_id, identity)
    return file_response(request.app.state.settings, item)


def article_media_record(db, media_id, identity):
    referenced = None
    if "fire.content.edit" not in identity.permissions:
        # 发布人员只可审阅本单位文章当前修订引用的附件；排除未入稿及已移除的上传。
        referenced = db.execute(select(m.Article.id, m.Article.revision).join(m.ArticleRevision,
            (m.Article.id == m.ArticleRevision.article_id) & (m.Article.revision == m.ArticleRevision.revision)).where(
                m.Article.organization == identity.organization,
                m.ArticleRevision.media_ids.contains('"' + media_id + '"', autoescape=True)).limit(1)).first()
        if not referenced:
            raise DomainError(403, "permission_denied", "当前账号仅可审阅文章当前版本引用的附件")
    item = db.get(m.Media, media_id)
    if not item or item.organization != identity.organization or item.purpose != "article":
        not_found()
    return item, referenced


@router.post("/api/fire/admin/v1/article-media/{media_id}/playback", response_model=s.Envelope[s.VideoPlaybackView])
def video_playback(media_id: str, request: Request,
                   data: s.VideoPlaybackInput,
                   identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish")), db=Depends(get_db)):
    item, _ = article_media_record(db, media_id, identity)
    if item.media_type != "video/mp4":
        raise DomainError(422, "invalid_video", "该附件不是视频")
    source_grant = None
    grant_path = f"{request.app.state.settings.public_origin.rstrip('/')}/api/fire/files/"
    match = re.fullmatch(re.escape(grant_path) + r"([A-Za-z0-9_-]{43})", data.source)
    if match:
        source_grant = db.get(m.FileGrant, hashlib.sha256(match[1].encode()).hexdigest())
    article_id = data.articleId or (source_grant.resource_id if source_grant and source_grant.resource_type in {"article", "article-preview"} else None)
    referenced = None
    if article_id:
        from .content import get_article
        article = get_article(db, article_id, identity.organization)
        version = db.get(m.ArticleRevision, (article.id, article.revision))
        if version and media_id in json.loads(version.media_ids):
            referenced = article
        elif "fire.content.edit" not in identity.permissions:
            raise DomainError(403, "permission_denied", "该文章当前修订未引用此视频")
    if not referenced:
        if "fire.content.edit" not in identity.permissions:
            raise DomainError(403, "permission_denied", "请从引用此视频的文章申请播放")
        if db.scalar(select(m.ArticleRevision.article_id).where(m.ArticleRevision.media_ids.contains('"' + media_id + '"', autoescape=True)).limit(1)):
            raise DomainError(409, "video_reference_changed", "视频已入稿，请保存当前文章后重新核对播放")
    direct_sources = {"/api/fire/media/" + media_id, "/api/fire/admin/v1/article-media/" + media_id}
    if data.source not in direct_sources:
        if not source_grant or source_grant.media_id != media_id or source_grant.organization != identity.organization:
            not_found()
        if referenced and (source_grant.resource_type not in {"article", "article-preview"}
                           or source_grant.resource_id != referenced.id or source_grant.revision != referenced.revision):
            not_found()
        if not referenced and source_grant.resource_type != "media-preview":
            not_found()
    settings = request.app.state.settings
    if not (settings.media_dir / item.storage_key).is_file():
        raise DomainError(503, "file_unavailable", "服务器视频原文件缺失，请维护人员核对媒体目录或恢复备份")
    # 原生 video/Range 请求不携带 API 的 Bearer；先鉴权再签发限时随机地址，不公开媒体目录。
    resource_type, resource_id, revision = ("article-preview", referenced.id, referenced.revision) if referenced else ("media-preview", item.id, 1)
    url, expires = media.grant(db, settings, item.id, identity.organization, resource_type, resource_id,
                               revision, lifetime=max(settings.grant_seconds, 3600))
    db.commit()
    return {"data": {"previewUrl": url, "expiresAt": expires}}


@router.get("/api/fire/admin/v1/floor-maps/{floor_id}", response_model=s.Envelope[s.FloorHistory])
def history(floor_id: s.FloorId, request: Request, identity=Depends(manager), db=Depends(get_db)):
    items = list(db.scalars(select(m.FloorMap).where(m.FloorMap.organization == identity.organization,
                 m.FloorMap.floor_id == floor_id).order_by(m.FloorMap.version.desc())))
    current = db.get(m.FloorCurrent, (identity.organization, floor_id))
    return {"data": {"items": [media.floor_view(db, request.app.state.settings, item, history=True) for item in items], "revision": current.revision if current else 0}}


@router.post("/api/fire/admin/v1/floor-maps/{floor_id}", response_model=s.Envelope[s.FloorMapView])
async def upload_floor(floor_id: s.FloorId, request: Request, revision: int = Form(ge=0),
                       operationId: str = Form(min_length=1, max_length=128), file: UploadFile = File(), identity=Depends(manager), db=Depends(get_db)):
    data = await file.read(request.app.state.settings.max_image_bytes + 1)
    item = media.upload_floor(db, request.app.state.settings, identity, floor_id, revision, operationId, data)
    result = media.floor_view(db, request.app.state.settings, item, True)
    db.commit()
    return {"data": result}


@router.get("/api/fire/admin/v1/floor-maps/{floor_id}/versions/{map_id}/image")
def historic_image(floor_id: s.FloorId, map_id: str, request: Request, identity=Depends(manager), db=Depends(get_db)):
    item = db.get(m.FloorMap, map_id)
    if not item or item.organization != identity.organization or item.floor_id != floor_id:
        not_found()
    return file_response(request.app.state.settings, db.get(m.Media, item.media_id))


@router.post("/api/fire/admin/v1/floor-maps/{floor_id}/versions/{map_id}/activate", response_model=s.Envelope[s.FloorMapView])
def activate(floor_id: s.FloorId, map_id: str, data: s.RevisionInput, request: Request, identity=Depends(manager), db=Depends(get_db)):
    item = media.activate_floor(db, identity, floor_id, map_id, data.revision)
    result = media.floor_view(db, request.app.state.settings, item, True)
    db.commit()
    return {"data": result}


@router.get("/api/fire/v1/floors/{floor_id}/map", response_model=s.Envelope[s.FloorMapView | None])
def current_map(floor_id: s.FloorId, request: Request, identity=Depends(require_permission("fire.read")), db=Depends(get_db)):
    current = db.get(m.FloorCurrent, (identity.organization, floor_id))
    if not current:
        return {"data": None}
    result = media.floor_view(db, request.app.state.settings, db.get(m.FloorMap, current.map_id))
    db.commit()
    return {"data": result}


@router.get("/api/fire/files/{token}")
def granted_file(token: str, request: Request, db=Depends(get_db)):
    return file_response(request.app.state.settings, media.resolve_grant(db, token))
