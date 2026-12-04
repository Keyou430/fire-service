"""Local manual-send HTTP contracts; these are not upstream API fields."""
from datetime import datetime
from typing import Literal
from pydantic import Field, model_validator, field_validator
from .schemas import Contract


class YiyiCapabilities(Contract):
    available: bool
    reason: str
    recipientPolicy: Literal['configured', 'scoped'] = 'configured'
    immediateOnly: bool = True


class YiyiMember(Contract):
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    organization: str = Field(min_length=1, max_length=128)
    active: bool
    bound: bool


class YiyiMemberPage(Contract):
    items: list[YiyiMember]
    hasMore: bool
    nextCursor: str | None = None
    scopeLabel: str = Field(min_length=1, max_length=200)


class YiyiAudience(Contract):
    scopeVersion: str = Field(min_length=1, max_length=128)
    scopeLabel: str = Field(min_length=1, max_length=200)
    members: list[YiyiMember]


class YiyiPreviewInput(Contract):
    publishedRevision: int = Field(ge=1)
    publicationVersion: int = Field(ge=1)
    scope: Literal['selected', 'all', 'configured']
    memberIds: list[str] = Field(default_factory=list, max_length=500)
    scheduledAt: datetime | None = None

    @field_validator('scheduledAt')
    @classmethod
    def minute_with_timezone(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None or value.second or value.microsecond):
            raise ValueError('预约发送须带时区并精确到分钟')
        return value

    @model_validator(mode='after')
    def valid_selection(self):
        if self.scope == 'configured' and (self.memberIds or self.scheduledAt is not None):
            raise ValueError('最新接口仅允许后端配置接收人并立即发送，不接受名单或预约时间')
        if self.scope == 'all' and self.memberIds or self.scope == 'selected' and not self.memberIds:
            raise ValueError('全员不提交自定义名单；指定成员不能为空')
        if len(set(self.memberIds)) != len(self.memberIds) or any(not x.strip() or len(x) > 128 for x in self.memberIds):
            raise ValueError('成员ID重复或不合法')
        return self


class YiyiPreviewView(Contract):
    id: str
    articleId: str
    title: str
    publishedRevision: int
    publicationVersion: int
    scope: Literal['selected', 'all', 'configured']
    scopeLabel: str
    totalCount: int | None
    eligibleCount: int | None
    unboundCount: int | None
    expiresAt: str
    textCodePoints: int | None = None
    notificationText: str | None = None
    attachmentType: Literal["image", "video"] | None = None
    messageCount: int | None = None
    deliveryFormat: Literal["video_link"] | None = None
    scheduledAt: str | None = None


class YiyiConfirmInput(Contract):
    requestKey: str = Field(min_length=16, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')
    confirm: Literal[True]


class YiyiReceipt(Contract):
    status: Literal['accepted', 'partial', 'failed', 'unknown']
    acceptedCount: int = Field(ge=0)
    failedCount: int = Field(ge=0)
    unknownCount: int = Field(ge=0)
    providerTaskId: str | None = Field(default=None, min_length=1, max_length=200)


class YiyiDiagnostic(Contract):
    source: Literal["send", "query", "local"]
    stage: str
    code: str
    message: str
    httpStatus: int | None = None
    businessCode: int | None = None
    upstreamCode: str | None = None
    upstreamMessage: str | None = None
    upstreamRequestId: str | None = None


class YiyiTaskView(Contract):
    id: str
    articleId: str
    publishedRevision: int
    publicationVersion: int
    title: str
    scopeLabel: str
    totalCount: int | None
    eligibleCount: int | None
    unboundCount: int | None
    status: Literal['scheduled', 'cancelled', 'submitting', 'accepted', 'partial', 'failed', 'unknown', 'blocked']
    scheduledAt: str | None = None
    startedAt: str | None = None
    acceptedCount: int
    failedCount: int
    unknownCount: int
    reason: str
    createdAt: str
    providerTaskId: str | None = None
    notifyAccounts: list[str] | None = None
    notifyOk: list[str] | None = None
    notifyFail: list[str] | None = None
    deliveryMayBePartial: bool = False
    upstreamQueryAvailable: bool = False
    deliveryFormat: Literal["video_link"] | None = None
    diagnostics: list[YiyiDiagnostic] = Field(default_factory=list)
    lastQueriedAt: str | None = None
    upstreamStatus: str | None = None


class YiyiTaskPage(Contract):
    items: list[YiyiTaskView]
