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

FLOORS = {"28F", "7F", "6F_STORAGE"}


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
    return store_bytes(db, settings, identity, encoded, purpose, "image/png", width, height)


def store_bytes(db, settings, identity, encoded, purpose, media_type, width, height):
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
    media = m.Media(organization=identity.organization, purpose=purpose, storage_key=key,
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
    for media_id in json.loads(revision.media_ids):
        item = db.get(m.Media, media_id)
        lifetime = max(settings.grant_seconds, 3600) if item and item.media_type == "video/mp4" else None
        url, _ = grant(db, settings, media_id, article.organization, "article", article.id, article.published_revision, lifetime)
        replacements["/api/fire/media/" + media_id] = url
    html = re.sub(r'src="(/api/fire/media/[a-f0-9]{32})"', lambda match: 'src="' + replacements[match.group(1)] + '"', html)
    return html


def resolve_grant(db, token):
    item = db.get(m.FileGrant, hashlib.sha256(token.encode()).hexdigest())
    if not item or item.expires_at <= now():
        raise DomainError(403, "file_grant_expired", "图片授权已失效，请重新查询")
    if item.resource_type == "article":
        article = db.get(m.Article, item.resource_id)
        valid = article and article.organization == item.organization and not article.withdrawn and article.published_revision == item.revision
    else:
        version = db.get(m.FloorMap, item.resource_id)
        current = db.get(m.FloorCurrent, (item.organization, version.floor_id)) if version else None
        valid = current and current.map_id == item.resource_id and current.revision == item.revision
    if not valid:
        raise DomainError(403, "file_grant_revoked", "图片版本已变更，请重新查询")
    media = db.get(m.Media, item.media_id)
    if not media or media.organization != item.organization:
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
