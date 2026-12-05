from fastapi import APIRouter, Depends, Request, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy import select
from . import models as m, schemas as s, media
from .article_video import store_video
from .db import get_db
from .security import require_any_permission, require_permission
from .errors import not_found, DomainError
from .audit import record

router = APIRouter()
manager = require_permission("fire.map.manage")


def file_response(settings, item):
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
    if "fire.content.edit" not in identity.permissions:
        # 发布人员只可审阅本单位文章当前修订引用的附件；排除未入稿及已移除的上传。
        referenced = select(m.ArticleRevision.article_id).join(m.Article, m.Article.id == m.ArticleRevision.article_id).where(
            m.Article.organization == identity.organization, m.ArticleRevision.revision == m.Article.revision,
            m.ArticleRevision.media_ids.contains('"' + media_id + '"', autoescape=True))
        if not db.scalar(select(referenced.exists())):
            raise DomainError(403, "permission_denied", "当前账号仅可审阅文章当前版本引用的附件")
    item = db.get(m.Media, media_id)
    if not item or item.organization != identity.organization or item.purpose != "article":
        not_found()
    return file_response(request.app.state.settings, item)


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
