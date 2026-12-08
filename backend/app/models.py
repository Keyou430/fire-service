"""Local persistence only. No equipment ledger or inspection-entry model."""
import uuid
from sqlalchemy import Float, String, Text, Integer, ForeignKey, UniqueConstraint, CheckConstraint, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from .time import now


def uid():
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class EmployeeReaderSession(Base):
    __tablename__ = "employee_reader_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    origin: Mapped[str] = mapped_column(String(512))
    subject: Mapped[str] = mapped_column(String(128))
    organization: Mapped[str] = mapped_column(String(128))
    unit: Mapped[str] = mapped_column(String(128))
    employee: Mapped[str] = mapped_column(String(128))
    issued_at: Mapped[int]
    expires_at: Mapped[int] = mapped_column(index=True)


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    revision: Mapped[int] = mapped_column(default=1)
    publication_version: Mapped[int] = mapped_column(default=1)
    scheduled_at: Mapped[int | None] = mapped_column(nullable=True)
    scheduled_revision: Mapped[int | None] = mapped_column(nullable=True)
    publication_reason: Mapped[str] = mapped_column(String(128), default="")
    published_revision: Mapped[int | None] = mapped_column(nullable=True)
    published_at: Mapped[int | None] = mapped_column(nullable=True)
    publication_order: Mapped[int | None] = mapped_column(nullable=True, unique=True)
    publication_batch: Mapped[str] = mapped_column(String(32), default=uid)
    kind: Mapped[str] = mapped_column(String(16), default="news")
    withdrawn: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[int] = mapped_column(default=now)


class ArticleRevision(Base):
    __tablename__ = "article_revisions"
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text)
    media_ids: Mapped[str] = mapped_column(Text, default="[]")
    author: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[int] = mapped_column(default=now)


class Media(Base):
    __tablename__ = "media"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    purpose: Mapped[str] = mapped_column(String(16))
    storage_key: Mapped[str] = mapped_column(String(100), unique=True)
    perm_url: Mapped[str | None] = mapped_column(String(2048), index=True)
    sha256: Mapped[str] = mapped_column(String(64))
    media_type: Mapped[str] = mapped_column(String(32))
    width: Mapped[int]
    height: Mapped[int]
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[int] = mapped_column(default=now)


class FloorMap(Base):
    __tablename__ = "floor_maps"
    __table_args__ = (UniqueConstraint("organization", "floor_id", "version"),
                      UniqueConstraint("organization", "floor_id", "operation_id"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    floor_id: Mapped[str] = mapped_column(String(16))
    version: Mapped[int]
    media_id: Mapped[str] = mapped_column(ForeignKey("media.id"))
    operation_id: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[int] = mapped_column(default=now)


class FloorCurrent(Base):
    __tablename__ = "floor_current"
    organization: Mapped[str] = mapped_column(String(128), primary_key=True)
    floor_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    map_id: Mapped[str] = mapped_column(ForeignKey("floor_maps.id"))
    revision: Mapped[int]


class FileGrant(Base):
    __tablename__ = "file_grants"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization: Mapped[str] = mapped_column(String(128))
    media_id: Mapped[str] = mapped_column(ForeignKey("media.id"))
    resource_type: Mapped[str] = mapped_column(String(16))
    resource_id: Mapped[str] = mapped_column(String(32))
    revision: Mapped[int]
    expires_at: Mapped[int] = mapped_column(index=True)


class Dispatch(Base):
    __tablename__ = "dispatches"
    __table_args__ = (UniqueConstraint("organization", "request_key"), UniqueConstraint("business_key"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"))
    article_revision: Mapped[int]
    business_key: Mapped[str] = mapped_column(String(256))
    request_key: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[str] = mapped_column(String(64))
    audience_key: Mapped[str] = mapped_column(String(128))
    audience_version: Mapped[str] = mapped_column(String(128))
    mode: Mapped[str] = mapped_column(String(16))
    scheduled_at: Mapped[int]
    status: Mapped[str] = mapped_column(String(32), index=True)
    reason: Mapped[str] = mapped_column(String(128), default="")
    revision: Mapped[int] = mapped_column(default=1)
    created_by: Mapped[str] = mapped_column(String(128))
    decision_id: Mapped[str | None] = mapped_column(ForeignKey("alert_decisions.id"), nullable=True)
    send_started_at: Mapped[int | None] = mapped_column(nullable=True)
    submitted_at: Mapped[int | None] = mapped_column(nullable=True)
    created_at: Mapped[int] = mapped_column(default=now)


class PublicationJob(Base):
    __tablename__ = "publication_jobs"
    __table_args__ = (UniqueConstraint("article_id", "publication_version"),
                      Index("ix_publication_jobs_status", "status", "scheduled_at"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"))
    article_revision: Mapped[int]
    publication_version: Mapped[int]
    scheduled_at: Mapped[int]
    created_by: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[int] = mapped_column(default=now)
    finished_at: Mapped[int | None] = mapped_column(nullable=True)


class WeatherAlert(Base):
    __tablename__ = "weather_alerts"
    __table_args__ = (UniqueConstraint("organization", "source", "source_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    source: Mapped[str] = mapped_column(String(128))
    source_id: Mapped[str] = mapped_column(String(128))
    revision: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(64))
    region: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16))
    valid_from: Mapped[int]
    expires_at: Mapped[int]
    observed_at: Mapped[int]
    location_revision: Mapped[int | None] = mapped_column(nullable=True)
    source_digest: Mapped[str] = mapped_column(String(64), default="")
    attributions: Mapped[str] = mapped_column(Text, default="[]")


class AlertDecision(Base):
    __tablename__ = "alert_decisions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    alert_id: Mapped[str] = mapped_column(ForeignKey("weather_alerts.id"))
    alert_revision: Mapped[int]
    action: Mapped[str] = mapped_column(String(16))
    actor: Mapped[str] = mapped_column(String(128))
    permissions_version: Mapped[str] = mapped_column(String(128))
    article_id: Mapped[str | None] = mapped_column(ForeignKey("articles.id"), nullable=True)
    article_revision: Mapped[int | None] = mapped_column(nullable=True)
    audience_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[int] = mapped_column(default=now)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128))
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[int] = mapped_column(default=now)


class AdminNotification(Base):
    __tablename__ = "admin_notifications"
    __table_args__ = (Index("ix_admin_notifications_status", "status", "created_at"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128))
    alert_id: Mapped[str] = mapped_column(ForeignKey("weather_alerts.id"))
    alert_revision: Mapped[int]
    event_key: Mapped[str] = mapped_column(String(256), unique=True)
    status: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[int] = mapped_column(default=now)
    send_started_at: Mapped[int | None] = mapped_column(nullable=True)
    submitted_at: Mapped[int | None] = mapped_column(nullable=True)


class NotificationAttempt(Base):
    __tablename__ = "notification_attempts"
    __table_args__ = (UniqueConstraint("notification_id", "attempt_no"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    notification_id: Mapped[str] = mapped_column(ForeignKey("admin_notifications.id"))
    attempt_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(32))
    recipient_count: Mapped[int]
    recipients_version: Mapped[str] = mapped_column(String(128))
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    started_at: Mapped[int] = mapped_column(default=now)
    finished_at: Mapped[int | None] = mapped_column(nullable=True)


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (UniqueConstraint("dispatch_id", "attempt_no"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    dispatch_id: Mapped[str] = mapped_column(ForeignKey("dispatches.id"))
    attempt_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(32))
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    started_at: Mapped[int] = mapped_column(default=now)
    finished_at: Mapped[int | None] = mapped_column(nullable=True)


class WorkerState(Base):
    __tablename__ = "worker_state"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64))
    lease_until: Mapped[int]
    heartbeat_at: Mapped[int]
    last_result: Mapped[str] = mapped_column(Text, default="{}")


class NewsCursor(Base):
    __tablename__ = "news_cursors"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization: Mapped[str] = mapped_column(String(128))
    upper_time: Mapped[int]
    upper_order: Mapped[int]
    upper_id: Mapped[str] = mapped_column(String(32))
    after_time: Mapped[int]
    after_id: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[int] = mapped_column(index=True)


class WeatherLocation(Base):
    __tablename__ = "weather_locations"
    organization: Mapped[str] = mapped_column(String(128), primary_key=True)
    revision: Mapped[int] = mapped_column(default=1)
    label: Mapped[str] = mapped_column(String(100))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16))
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    located_at: Mapped[int | None] = mapped_column(nullable=True)
    confirmed_by: Mapped[str] = mapped_column(String(128))
    confirmed_at: Mapped[int]
    poll_after: Mapped[int] = mapped_column(default=0)
    last_attempt_at: Mapped[int | None] = mapped_column(nullable=True)
    observation: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation_error: Mapped[str] = mapped_column(String(64), default="")
    alerts_checked_at: Mapped[int | None] = mapped_column(nullable=True)
    alerts_error: Mapped[str] = mapped_column(String(64), default="")


class WeatherSettings(Base):
    __tablename__ = "weather_settings"
    organization: Mapped[str] = mapped_column(String(128), primary_key=True)
    revision: Mapped[int] = mapped_column(default=1)
    enabled: Mapped[bool] = mapped_column(default=False)
    poll_seconds: Mapped[int]
    fresh_seconds: Mapped[int]
    event_codes: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[int] = mapped_column(default=now)


class WeatherCredentials(Base):
    __tablename__ = "weather_credentials"
    auth_type: Mapped[str] = mapped_column(String(16), default="jwt")
    organization: Mapped[str] = mapped_column(String(128), primary_key=True)
    revision: Mapped[int] = mapped_column(default=1)
    api_host: Mapped[str] = mapped_column(String(253))
    credential_id: Mapped[str] = mapped_column(String(128))
    developer_id: Mapped[str] = mapped_column(String(128))
    project_id: Mapped[str] = mapped_column(String(128))
    key_storage_key: Mapped[str] = mapped_column(String(36))
    key_updated_at: Mapped[int]
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[int] = mapped_column(default=now)


class ManualYiyiPreview(Base):
    __tablename__ = "manual_yiyi_previews"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    actor: Mapped[str] = mapped_column(String(128))
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"))
    published_revision: Mapped[int]
    publication_version: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    scope: Mapped[str] = mapped_column(String(16))
    member_ids: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(Text)
    audience_digest: Mapped[str] = mapped_column(String(64))
    scheduled_at: Mapped[int | None] = mapped_column(nullable=True)
    expires_at: Mapped[int]
    dispatch_id: Mapped[str | None] = mapped_column(ForeignKey("dispatches.id"), nullable=True, unique=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(default=now)


class WeatherArticleLink(Base):
    __tablename__ = "weather_article_links"
    __table_args__ = (UniqueConstraint("organization", "alert_id", "alert_revision"),)
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    organization: Mapped[str] = mapped_column(String(128), index=True)
    alert_id: Mapped[str] = mapped_column(ForeignKey("weather_alerts.id"))
    alert_revision: Mapped[int]
    source_digest: Mapped[str] = mapped_column(String(64))
    location_revision: Mapped[int]
    settings_revision: Mapped[int]
    credentials_revision: Mapped[int]
    snapshot: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[int] = mapped_column(default=now)


class ArticleNoticeLink(Base):
    __tablename__ = "article_notice_links"
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    notice_id: Mapped[str] = mapped_column(ForeignKey("articles.id"), primary_key=True)


class YiyiPublication(Base):
    """单文章的上游映射与可恢复同步状态；不保存JWT或Base64媒体。"""
    __tablename__ = "yiyi_publications"
    __table_args__ = (UniqueConstraint("organization", "article_id", "origin"),
                      UniqueConstraint("organization", "origin", "content_id"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    organization: Mapped[str] = mapped_column(String(128))
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id"))
    origin: Mapped[str] = mapped_column(String(512))
    published_revision: Mapped[int]
    publication_version: Mapped[int]
    content_sha256: Mapped[str] = mapped_column(String(64))
    content_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    draft_revision: Mapped[int | None] = mapped_column(nullable=True)
    article_revision: Mapped[int | None] = mapped_column(nullable=True)
    prior_article_revision: Mapped[int | None] = mapped_column(nullable=True)
    phase: Mapped[str] = mapped_column(String(32), default="new")
    owner: Mapped[str] = mapped_column(String(32), default="")
    lease_until: Mapped[int] = mapped_column(default=0)
    snapshot: Mapped[str] = mapped_column(Text, default="")
    error_code: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[int] = mapped_column(default=now)
