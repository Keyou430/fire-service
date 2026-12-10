"""Immutable local files with scoped, revocable short-lived grants."""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import os
import secrets
import re
import warnings
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select, update
from . import models as m
from .errors import DomainError, conflict, not_found
from .time import now, iso
from .audit import record
from .cos_images import upload_png

FLOORS = {"28F", "7F", "6F_STORAGE"}


def copy_published_images(db, settings, article_id):
    article = db.get(m.Article, article_id)
    if not article or article.withdrawn or article.published_revision is None:
        raise DomainError(404, "not_published", "请核对已发布文章编号")
    version = db.get(m.ArticleRevision, (article.id, article.published_revision))
    results = {}
    for media_id in json.loads(version.media_ids):
        item = db.get(m.Media, media_id)
        if not item or item.organization != article.organization or item.purpose != "article":
            raise DomainError(409, "invalid_media", "文章引用的附件记录不可用")
        if item.media_type != "image/png":
            continue
        if item.perm_url:
            results[media_id] = "already_copied"
            continue
        # 补存前校验原文件指纹，只给现有附件添加地址，不修改文章的发布版本。
        path = settings.media_dir / item.storage_key
        if not path.is_file() or path.stat().st_size > settings.max_image_bytes:
            raise DomainError(409, "file_unavailable", "本地原图缺失或大小异常，请从备份恢复后再补存")
        encoded = path.read_bytes()
        if hashlib.sha256(encoded).hexdigest() != item.sha256:
            raise DomainError(409, "file_changed", "本地原图与数据库指纹不一致，请核对备份")
        url = upload_png(settings, encoded)
        changed = db.execute(update(m.Media).where(m.Media.id == item.id, m.Media.perm_url.is_(None))
                             .values(perm_url=url)).rowcount
        db.commit()
        results[media_id] = "copied" if changed else "already_copied"
    return results


def store(db, settings, identity, data, purpose):
    if len(data) > settings.max_image_bytes:
        raise DomainError(413, "image_too_large", "图片超过大小限制")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as original:
                if original.format not in {"PNG", "JPEG"} or original.width * original.height > settings.max_image_pixels:
                    raise ValueError("format or pixel limit")
                original.load()
                image = original.convert("RGBA" if original.mode == "RGBA" else "RGB")
                output = BytesIO()
                image.save(output, "PNG")
                encoded = output.getvalue()
                width, height = image.size
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise DomainError(422, "invalid_image", "仅支持大小与像素合规的真实PNG/JPEG图片") from None
    if len(encoded) > settings.max_image_bytes:
        raise DomainError(413, "image_too_large", "图片处理后超过大小限制")
    # External article images retain only their permanent URL and metadata in SQLite.
    if purpose == "article" and (settings.media_storage == "cos" or settings.cos_upload_url):
        if not settings.cos_upload_url:
            raise DomainError(503, "cos_upload_config", "请先配置图片外部存储上传接口")
        perm_url = upload_png(settings, encoded)
        media = m.Media(organization=identity.organization, purpose=purpose,
                        storage_key="external-" + secrets.token_hex(24), perm_url=perm_url,
                        sha256=hashlib.sha256(encoded).hexdigest(), media_type="image/png",
                        width=width, height=height, created_by=identity.subject)
        db.add(media)
        db.flush()
        return media
    return store_bytes(db, settings, identity, encoded, purpose, "image/png", width, height)


def store_bytes(db, settings, identity, encoded, purpose, media_type, width, height, perm_url=None):
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(24) + (".mp4" if media_type == "video/mp4" else ".png")
    temporary = settings.media_dir / (key + ".tmp")
    with temporary.open("xb") as file:
        file.write(encoded)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, settings.media_dir / key)
    if os.name != "nt":
        descriptor = os.open(settings.media_dir, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    media = m.Media(organization=identity.organization, purpose=purpose, storage_key=key, perm_url=perm_url,
                    sha256=hashlib.sha256(encoded).hexdigest(), media_type=media_type,
                    width=width, height=height, created_by=identity.subject)
    db.add(media)
    db.flush()
    return media


def grant(db, settings, media_id, organization, resource_type, resource_id, revision, lifetime=None):
    token = secrets.token_urlsafe(32)
    expires = now() + (lifetime if lifetime is not None else settings.grant_seconds)
    db.add(m.FileGrant(digest=hashlib.sha256(token.encode()).hexdigest(), organization=organization,
                       media_id=media_id, resource_type=resource_type, resource_id=resource_id,
                       revision=revision, expires_at=expires))
    return settings.public_origin.rstrip("/") + "/api/fire/files/" + token, iso(expires)


def article_html(db, settings, article, html):
    revision = db.get(m.ArticleRevision, (article.id, article.published_revision))
    replacements = {}
    image_expiry = None
    for media_id in json.loads(revision.media_ids):
        item = db.get(m.Media, media_id)
        if item and item.perm_url:
            continue
        lifetime = max(settings.grant_seconds, 3600) if item and item.media_type == "video/mp4" else None
        url, expires = grant(db, settings, media_id, article.organization, "article", article.id, article.published_revision, lifetime)
        if item and item.media_type == "image/png":
            image_expiry = expires
        replacements["/api/fire/media/" + media_id] = url
    html = re.sub(r'src="(/api/fire/media/[a-f0-9]{32})"', lambda match: 'src="' + replacements[match.group(1)] + '"', html)
    return html, image_expiry


def article_image_preview(db, settings, article, source, published=False):
    revision = article.published_revision if published else article.revision
    if revision is None or (published and article.withdrawn):
        not_found()
    version = db.get(m.ArticleRevision, (article.id, revision))
    source_grant = None
    match = re.fullmatch(re.escape(settings.public_origin.rstrip("/")) + r"/api/fire/files/([A-Za-z0-9_-]{43})", source)
    if match:
        source_grant = db.get(m.FileGrant, hashlib.sha256(match[1].encode()).hexdigest())
        if not source_grant or source_grant.resource_type not in {"article", "article-preview"} or (source_grant.organization, source_grant.resource_id, source_grant.revision) != (article.organization, article.id, revision):
            not_found()
    for media_id in json.loads(version.media_ids):
        item = db.get(m.Media, media_id)
        if not item or item.organization != article.organization or item.purpose != "article" or item.media_type != "image/png":
            continue
        sources = {"/api/fire/media/" + media_id, "/api/fire/admin/v1/article-media/" + media_id, item.perm_url}
        if source not in sources and not (source_grant and source_grant.media_id == media_id):
            continue
        if item.perm_url:
            return {"previewUrl": item.perm_url, "expiresAt": None}
        if not (settings.media_dir / item.storage_key).is_file():
            raise DomainError(503, "file_unavailable", "服务器原图缺失，请维护人员核对媒体目录或恢复备份")
        # 只给当前获准读取的文章修订签发随机短时地址，不开放上传目录，也不修改正文。
        kind = "article" if published else "article-preview"
        url, expires = grant(db, settings, media_id, article.organization, kind, article.id, revision)
        return {"previewUrl": url, "expiresAt": expires}
    not_found()


def resolve_grant(db, token):
    item = db.get(m.FileGrant, hashlib.sha256(token.encode()).hexdigest())
    if not item or item.expires_at <= now():
        raise DomainError(403, "file_grant_expired", "图片授权已失效，请重新查询")
    if item.resource_type == "article":
        article = db.get(m.Article, item.resource_id)
        valid = article and article.organization == item.organization and not article.withdrawn and article.published_revision == item.revision
    elif item.resource_type == "article-preview":
        article = db.get(m.Article, item.resource_id)
        valid = article and article.organization == item.organization and article.revision == item.revision
    elif item.resource_type == "media-preview":
        # 上传阶段授权仅用于未入稿视频；保存后改用文章修订授权，避免绕过撤回/移除。
        referenced = db.scalar(select(m.ArticleRevision.article_id).where(
            m.ArticleRevision.media_ids.contains('"' + item.media_id + '"', autoescape=True)).limit(1))
        valid = item.resource_id == item.media_id and not referenced
    else:
        version = db.get(m.FloorMap, item.resource_id)
        current = db.get(m.FloorCurrent, (item.organization, version.floor_id)) if version else None
        valid = current and current.map_id == item.resource_id and current.revision == item.revision
    if not valid:
        raise DomainError(403, "file_grant_revoked", "图片版本已变更，请重新查询")
    media = db.get(m.Media, item.media_id)
    if not media or media.organization != item.organization:
        not_found()
    if item.resource_type == "media-preview" and (media.purpose != "article" or media.media_type != "video/mp4"):
        not_found()
    return media


def upload_floor(db, settings, identity, floor_id, revision, operation_id, data):
    if floor_id not in FLOORS:
        not_found()
    duplicate = db.scalar(select(m.FloorMap).where(m.FloorMap.organization == identity.organization,
                          m.FloorMap.floor_id == floor_id, m.FloorMap.operation_id == operation_id))
    if duplicate:
        if duplicate.request_digest != hashlib.sha256(data).hexdigest():
            conflict()
        return duplicate
    current = db.get(m.FloorCurrent, (identity.organization, floor_id))
    if (current.revision if current else 0) != revision:
        conflict()
    media = store(db, settings, identity, data, "floor")
    version = (db.scalar(select(m.FloorMap.version).where(m.FloorMap.organization == identity.organization,
                          m.FloorMap.floor_id == floor_id).order_by(m.FloorMap.version.desc()).limit(1)) or 0) + 1
    item = m.FloorMap(organization=identity.organization, floor_id=floor_id, version=version,
                      media_id=media.id, operation_id=operation_id, request_digest=hashlib.sha256(data).hexdigest(), created_by=identity.subject)
    db.add(item)
    db.flush()
    if current:
        result = db.execute(update(m.FloorCurrent).where(m.FloorCurrent.organization == identity.organization,
                            m.FloorCurrent.floor_id == floor_id, m.FloorCurrent.revision == revision)
                            .values(map_id=item.id, revision=revision + 1))
        if not result.rowcount:
            conflict()
    else:
        db.add(m.FloorCurrent(organization=identity.organization, floor_id=floor_id, map_id=item.id, revision=1))
    record(db, identity, "floor.upload", item.id)
    db.flush()
    return item


def floor_view(db, settings, item, history=False):
    current = db.get(m.FloorCurrent, (item.organization, item.floor_id))
    if history:
        url = "/api/fire/admin/v1/floor-maps/" + item.floor_id + "/versions/" + item.id + "/image"
        expires = iso(now() + settings.grant_seconds)
    else:
        url, expires = grant(db, settings, item.media_id, item.organization, "floor", item.id, current.revision)
    return {"id": item.id, "floorId": item.floor_id, "version": str(item.version),
            "revision": current.revision if current else 0, "imageUrl": url, "expiresAt": expires,
            "isCurrent": bool(current and current.map_id == item.id), "uploadedBy": item.created_by, "uploadedAt": iso(item.created_at)}


def activate_floor(db, identity, floor_id, map_id, revision):
    item = db.get(m.FloorMap, map_id)
    if not item or item.organization != identity.organization or item.floor_id != floor_id:
        not_found()
    result = db.execute(update(m.FloorCurrent).where(m.FloorCurrent.organization == identity.organization,
                         m.FloorCurrent.floor_id == floor_id, m.FloorCurrent.revision == revision)
                         .values(map_id=map_id, revision=revision + 1))
    if not result.rowcount:
        conflict()
    record(db, identity, "floor.activate", map_id)
    db.flush()
    return item
