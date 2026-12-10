"""Authoritative HTTP contracts; OpenAPI and browser types are derived here."""
from datetime import datetime
from typing import Generic, Literal, TypeVar
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator, field_validator

T = TypeVar("T")
FloorId = Literal["28F", "7F", "6F_STORAGE"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Envelope(Contract, Generic[T]):
    code: int = 200
    data: T


class ArticleInput(Contract):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=100_000)
    summary: str = Field(default="", max_length=1000)
    kind: Literal["news", "notice"] = "news"

    @field_validator("title")
    @classmethod
    def nonblank_title(cls, value):
        if not value.strip():
            raise ValueError("标题不可为空")
        return value.strip()


class ArticleUpdate(ArticleInput):
    revision: int = Field(ge=1)
    publicationVersion: int = Field(ge=1)


class RevisionInput(Contract):
    revision: int = Field(ge=1)


class PublicationInput(Contract):
    revision: int = Field(ge=1)
    publicationVersion: int = Field(ge=1)


class PublicationScheduleInput(PublicationInput):
    scheduledAt: datetime

    @field_validator("scheduledAt")
    @classmethod
    def minute_with_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None or value.second or value.microsecond:
            raise ValueError("预约发布须带时区并精确到分钟")
        return value


class ArticleView(Contract):
    id: str
    title: str
    content: str
    summary: str
    kind: Literal["news", "notice"]
    revision: int
    publishedRevision: int | None
    publishedAt: str | None
    publicationBatch: str
    mediaExpiresAt: str | None = None
    publicationVersion: int
    scheduledAt: str | None = None
    publicationReason: str = ""
    status: Literal["draft", "scheduled", "published"]


class ArticlePage(Contract):
    items: list[ArticleView]
    hasMore: bool
    nextCursor: str | None = None


class ImagePreviewInput(Contract):
    source: str = Field(min_length=1, max_length=2048)


class ImagePreviewView(Contract):
    previewUrl: str
    expiresAt: str | None


class DailyNews(Contract):
    businessDate: str
    article: ArticleView | None


class MediaView(Contract):
    id: str
    previewUrl: str
    width: int
    height: int


class VideoPlaybackView(Contract):
    previewUrl: str
    expiresAt: str


class VideoPlaybackInput(Contract):
    source: str = Field(min_length=1, max_length=2048)
    articleId: str | None = Field(default=None, min_length=1, max_length=128)


class FloorMapView(Contract):
    id: str
    floorId: FloorId
    version: str
    revision: int
    imageUrl: str
    expiresAt: str
    isCurrent: bool
    uploadedBy: str
    uploadedAt: str


class FloorHistory(Contract):
    items: list[FloorMapView]
    revision: int


class AlertView(Contract):
    id: str
    revision: int
    title: str
    description: str
    category: str
    region: str
    source: str
    status: str
    validFrom: str
    expiresAt: str
    observedAt: str
    attributions: list[str] = Field(default_factory=list)


class AlertPage(Contract):
    items: list[AlertView]
    externalWeather: str
    shuguanNotifications: str


class DecisionInput(Contract):
    revision: int = Field(ge=1)
    action: Literal["ignore", "defer"]


class DecisionView(Contract):
    id: str
    action: str


class IdentityView(Contract):
    subjectId: str
    organization: str
    permissions: list[str]
    permissionsVersion: str
    csrfToken: str


class IntegrationView(Contract):
    identity: str
    externalWeather: str
    shuguanNotifications: str


class WeatherLocationInput(Contract):
    revision: int = Field(ge=0)
    label: str = Field(min_length=1, max_length=100)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    source: Literal["browser", "manual"]
    accuracy: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    locatedAt: datetime | None = None
    confirmed: Literal[True]

    @model_validator(mode="after")
    def validate_location(self):
        from .time import now
        self.label = self.label.strip()
        if not self.label:
            raise ValueError("地点名称不可为空")
        if self.source == "browser":
            if self.accuracy is None or self.locatedAt is None or self.locatedAt.tzinfo is None:
                raise ValueError("浏览器定位须包含精度与采集时间")
            if not now() - 600 <= self.locatedAt.timestamp() <= now() + 60:
                raise ValueError("请重新获取定位")
        elif self.accuracy is not None or self.locatedAt is not None:
            raise ValueError("手动坐标不可带浏览器采集信息")
        return self


class WeatherLocationView(Contract):
    revision: int
    label: str
    latitude: float
    longitude: float
    queryLatitude: float
    queryLongitude: float
    source: str
    accuracy: float | None
    locatedAt: str | None
    confirmedBy: str
    confirmedAt: str


class WeatherObservationView(Contract):
    condition: str
    temperature: float
    temperatureUnit: str
    humidity: float
    windSpeed: float
    windUnit: str
    observedAt: str
    attributions: list[str]


class WeatherMonitorView(Contract):
    providerStatus: str
    pollSeconds: int
    location: WeatherLocationView | None
    observation: WeatherObservationView | None
    observationStatus: str
    observationError: str
    alertsStatus: str
    alertsError: str
    alertsCheckedAt: str | None
    lastAttemptAt: str | None


class WeatherSettingsInput(Contract):
    revision: int = Field(ge=0)
    enabled: bool
    pollSeconds: int = Field(ge=60, le=3600)
    freshSeconds: int = Field(ge=120, le=10800)
    eventCodes: list[str] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_policy(self):
        import re
        if self.freshSeconds < self.pollSeconds * 2:
            raise ValueError("陈旧时限至少为采集间隔的两倍")
        if any(not re.fullmatch(r"[0-9]{4}", value) for value in self.eventCodes):
            raise ValueError("请填写供应方正式事件代码")
        self.eventCodes = sorted(set(self.eventCodes))
        return self


class WeatherSettingsView(Contract):
    revision: int
    enabled: bool
    pollSeconds: int
    freshSeconds: int
    eventCodes: list[str]
    updatedBy: str | None
    updatedAt: str | None


class WeatherCredentialsInput(Contract):
    revision: int = Field(ge=0)
    apiHost: str = Field(min_length=1, max_length=253)
    authType: Literal["jwt", "api_key"] = "jwt"
    credentialId: str = Field(default="", max_length=128)
    developerId: str = Field(default="", max_length=128)
    projectId: str = Field(min_length=1, max_length=128)
    privateKey: SecretStr | None = Field(default=None, max_length=4096)
    apiKey: SecretStr | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_authentication(self):
        if self.authType == "jwt" and (not self.credentialId or not self.developerId or self.apiKey):
            raise ValueError("JWT需填写凭据ID、开发者ID，且不能混用API Key")
        if self.authType == "api_key" and self.privateKey:
            raise ValueError("API Key模式不能混用JWT私钥")
        return self

    @field_validator("apiHost")
    @classmethod
    def validate_host(cls, value):
        from .qweather import valid_api_host
        value = value.strip().lower()
        if not valid_api_host(value):
            raise ValueError("请填写控制台API Host纯主机名")
        return value

    @field_validator("credentialId", "developerId", "projectId")
    @classmethod
    def validate_identifier(cls, value):
        import re
        value = value.strip()
        if value and not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError("请核对天气账号标识")
        return value


class WeatherCredentialsView(Contract):
    authType: Literal["jwt", "api_key"] = "jwt"
    hasApiKey: bool = False
    revision: int
    apiHost: str
    credentialId: str
    developerId: str
    projectId: str
    hasPrivateKey: bool
    keyUpdatedAt: str | None
    updatedBy: str | None
    updatedAt: str | None


class AttemptView(Contract):
    id: str
    attemptNo: int
    status: str
    startedAt: str
    finishedAt: str | None
    providerMessageId: str | None
    recipientCount: int | None = None
    recipientsVersion: str | None = None


class AttemptPage(Contract):
    items: list[AttemptView]


class NotificationView(Contract):
    id: str
    alertId: str
    alertRevision: int
    status: str
    reason: str
    createdAt: str
    submittedAt: str | None


class NotificationPage(Contract):
    items: list[NotificationView]


class WorkerView(Contract):
    key: str
    status: Literal["not_started", "recent", "stale"]
    heartbeatAt: str | None
    leaseUntil: str | None
    lastResult: dict[str, int | str]


class RuntimeView(Contract):
    serverTime: str
    workers: list[WorkerView]
    publicationCounts: dict[str, int]
    notificationCounts: dict[str, int]
    weather: WeatherMonitorView | None


class WeatherDraftInput(Contract):
    revision: int = Field(ge=1)


class WeatherDraftView(Contract):
    article: ArticleView
    created: bool


class NoticeOption(Contract):
    id: str
    title: str


class NoticeOptions(Contract):
    items: list[NoticeOption]


class NoticeLinkView(Contract):
    id: str | None
    title: str
    available: bool
    reason: str = ""


class WeatherSourceView(Contract):
    alertId: str
    revision: int
    source: str
    title: str
    description: str
    category: str
    region: str
    validFrom: str
    expiresAt: str
    observedAt: str
    capturedAt: str
    attributions: list[str]
    status: str
    reason: str


class ArticleLinksView(Contract):
    weather: WeatherSourceView | None = None
    notices: list[NoticeLinkView] = Field(default_factory=list)
    noticeIds: list[str] = Field(default_factory=list)


class ArticleLinksInput(PublicationInput):
    noticeIds: list[str] = Field(max_length=20)

    @field_validator("noticeIds")
    @classmethod
    def unique_notices(cls, value):
        import re
        if len(set(value)) != len(value) or any(not re.fullmatch(r"[a-f0-9]{32}", item) for item in value):
            raise ValueError("宣导标识不得重复且必须有效")
        return value


class AuditView(Contract):
    id: str
    actor: str
    action: str
    target: str
    createdAt: str


class AuditPage(Contract):
    items: list[AuditView]
    hasMore: bool
    nextCursor: str | None = None
