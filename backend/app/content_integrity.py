"""Read-only checks for content references that SQLite foreign keys cannot express."""
import json
import re

from .content import MediaParser
from .errors import DomainError


def validate_content_references(db):
    articles = {row[0]: row for row in db.execute(
        "SELECT id, organization, revision, published_revision, scheduled_at, scheduled_revision FROM articles")}
    revisions = set(db.execute("SELECT article_id, revision FROM article_revisions"))
    media = {row[0]: row for row in db.execute("SELECT id, organization, purpose, media_type FROM media")}
    for article_id, organization, revision, published_revision, scheduled_at, scheduled_revision in articles.values():
        if (article_id, revision) not in revisions:
            raise ValueError("content_revision_reference_invalid")
        if published_revision is not None and (article_id, published_revision) not in revisions:
            raise ValueError("content_revision_reference_invalid")
        if scheduled_revision is not None and (scheduled_at is None or (article_id, scheduled_revision) not in revisions):
            raise ValueError("content_revision_reference_invalid")
        if scheduled_at is not None and scheduled_revision is None:
            raise ValueError("content_revision_reference_invalid")
    # media_ids 是 JSON，数据库外键无法校验；必须与正文实际附件和所属单位同时核对。
    # 逐篇读取历史正文，避免把所有富文本同时载入内存。
    for article_id, revision, raw_media_ids, html in db.execute(
            "SELECT article_id, revision, media_ids, content FROM article_revisions"):
        article = articles.get(article_id)
        try:
            media_ids = json.loads(raw_media_ids)
            parser = MediaParser()
            parser.feed(html)
        except (TypeError, ValueError, DomainError):
            raise ValueError("content_media_reference_invalid") from None
        if (not isinstance(media_ids, list)
                or any(not isinstance(media_id, str) or not re.fullmatch(r"[a-f0-9]{32}", media_id) for media_id in media_ids)
                or len(media_ids) != len(set(media_ids)) or set(media_ids) != parser.ids):
            raise ValueError("content_media_reference_invalid")
        for media_id in media_ids:
            item = media.get(media_id)
            if not article or not item or item[1] != article[1] or item[2] != "article":
                raise ValueError("content_media_reference_invalid")
            if any(item[3] != ("video/mp4" if tag == "video" else "image/png") for tag in parser.kinds[media_id]):
                raise ValueError("content_media_reference_invalid")
    for article_id, article_revision, organization, publication_version in db.execute(
            "SELECT article_id, article_revision, organization, publication_version FROM publication_jobs"):
        article = articles.get(article_id)
        if not article or article[1] != organization or (article_id, article_revision) not in revisions or publication_version < 1:
            raise ValueError("content_publication_reference_invalid")
