"""Configured-recipient adapter with durable verified publication bindings."""
import json
from pathlib import Path
from pydantic import Field
from .schemas import Contract
from .errors import DomainError
from .yiyi_content import content_fingerprint
from .yiyi_upstream import YiyiUpstreamClient


class PublishedBinding(Contract):
    localArticleId: str = Field(min_length=1, max_length=128)
    organization: str = Field(min_length=1, max_length=128)
    publishedRevision: int = Field(ge=1, strict=True)
    publicationVersion: int = Field(ge=1, strict=True)
    contentSha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    contentId: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    articleRevision: int = Field(ge=1, strict=True)


class ConfiguredYiyi:
    configured_recipients = True
    connected = True
    reason = ""

    def __init__(self, client, organization, bindings):
        if not isinstance(organization, str) or not organization.strip():
            raise ValueError("Invalid Yiyi organization")
        self.client, self.organization = client, organization
        self.bindings = [PublishedBinding.model_validate(value) for value in bindings]
        keys = [(value.localArticleId, value.publicationVersion) for value in self.bindings]
        if len(keys) != len(set(keys)) or any(value.organization != organization for value in self.bindings):
            raise ValueError("Invalid Yiyi published bindings")

    def binding(self, identity, item, version, db=None):
        # 绑定必须同时匹配单位、正式版和完整正文指纹，不能凭同名标题猜测上游内容。
        if identity.organization != self.organization:
            raise DomainError(403, "yiyi_organization_denied", "当前单位未配置该邑邑渠道")
        if db is not None:
            from .yiyi_publication import stored_binding
            stored = stored_binding(db, self, identity, item, version)
            if stored:
                return stored
        fingerprint = content_fingerprint(version.title, version.summary, version.content)
        for value in self.bindings:
            if (value.localArticleId == item.id and value.publishedRevision == item.published_revision
                    and value.publicationVersion == item.publication_version and value.contentSha256 == fingerprint):
                return value.model_dump()
        raise DomainError(409, "yiyi_publication_unbound", "当前正式版需要同步核验，请点击同步并核对发送内容")

    def send(self, identity, binding, key):
        value = PublishedBinding.model_validate(binding)
        if value.organization != identity.organization or value.organization != self.organization:
            raise DomainError(403, "yiyi_organization_denied", "邑邑渠道单位不匹配")
        return self.client.send(value.contentId, article_revision=value.articleRevision, idempotency_key=key)


    def query_task(self, identity, binding, task_id):
        value = PublishedBinding.model_validate(binding)
        if value.organization != identity.organization or value.organization != self.organization:
            raise DomainError(403, "yiyi_organization_denied", "邑邑渠道单位不匹配")
        from .yiyi_diagnostics import diagnostic, YiyiRequestError
        if not callable(getattr(self.client, "find_task", None)):
            raise YiyiRequestError("yiyi_query_unavailable", "当前渠道未接入任务查询",
                                   diagnostic("yiyi_query_unavailable", source="query", stage="query"))
        return self.client.find_task(value.contentId, task_id)


class MissingConfiguredYiyi:
    configured_recipients = True
    connected = False
    reason = "邑邑接口未配置：需要服务端业务JWT和单位配置；接收人由上游后端配置"

    def __init__(self, config_error="not_initialized"):
        self.config_error = config_error
        reasons = {
            "config_path_missing": "邑邑服务端未设置 FIRE_YIYI_CONFIG_FILE，请在 API 进程中配置单位文件路径",
            "config_unreadable": "邑邑服务端无法读取单位配置，请核对容器内文件挂载和读取权限",
            "config_invalid_json": "邑邑服务端单位配置不是有效的 UTF-8 JSON，请维护人员修正",
            "config_invalid_schema": "邑邑服务端单位配置结构无效，仅允许 origin、organization、bindings 字段",
            "token_missing": "邑邑服务端未设置 FIRE_YIYI_TOKEN，浏览器登录令牌不会自动转交上游",
            "token_invalid": "邑邑服务端 FIRE_YIYI_TOKEN 格式无效，请核对凭据注入及多余空白或换行",
            "origin_invalid": "邑邑上游地址无效，origin 必须是无路径、查询或凭据的 HTTPS 源地址",
            "bindings_invalid": "邑邑单位或历史绑定无效，请核对 organization、bindings 的格式、版本和单位一致性",
        }
        if config_error in reasons:
            self.reason = reasons[config_error] + "；发送已关闭，接收人仍由上游后端配置"


class UninitializedYiyi(MissingConfiguredYiyi):
    """An omitted adapter inherits server settings; explicit disabled adapters do not."""


def configured_yiyi(settings):
    name = settings.yiyi_config_file
    if not name:
        return MissingConfiguredYiyi("config_path_missing")
    try:
        value = json.loads(Path(name).read_text(encoding="utf-8-sig"))
    except OSError:
        return MissingConfiguredYiyi("config_unreadable")
    except (ValueError, UnicodeError):
        return MissingConfiguredYiyi("config_invalid_json")
    if not isinstance(value, dict) or set(value) != {"origin", "organization", "bindings"}:
        return MissingConfiguredYiyi("config_invalid_schema")
    # JWT 只从进程环境配置读取，私有绑定文件和浏览器请求均不能提供令牌。
    token = settings.yiyi_business_token
    if not token:
        return MissingConfiguredYiyi("token_missing")
    if not isinstance(token, str) or not token.isascii() or not token.isprintable() or token.strip() != token:
        return MissingConfiguredYiyi("token_invalid")
    try:
        client = YiyiUpstreamClient(value["origin"], token)
    except ValueError:
        return MissingConfiguredYiyi("origin_invalid")
    try:
        if not isinstance(value["bindings"], list):
            raise ValueError("Invalid Yiyi bindings")
        return ConfiguredYiyi(client, value["organization"], value["bindings"])
    except (ValueError, TypeError):
        return MissingConfiguredYiyi("bindings_invalid")


def publish_existing(db, settings, identity, local_article_id, content_id, draft_revision, client):
    """Explicit maintenance operation for a KNOWN upstream ID, never called by send.

    This explicit known-ID maintenance path does not create or query send tasks. A successful
    save/publish returns a binding for operator approval; no configuration file,
    local article or recipient list is silently rewritten.
    """
    from . import content, models as m
    from .yiyi_content import export_draft
    if not {"fire.content.publish", "fire.content.send"}.issubset(identity.permissions):
        raise DomainError(403, "permission_denied", "同步上游正式版需要发布和发送权限")
    item = content.get_article(db, local_article_id, identity.organization)
    if item.withdrawn or item.published_revision is None:
        raise DomainError(409, "yiyi_publication_unbound", "仅可同步本单位已发布的正式版")
    revision, publication_version = item.published_revision, item.publication_version
    version = db.get(m.ArticleRevision, (item.id, revision))
    fingerprint = content_fingerprint(version.title, version.summary, version.content)
    from .yiyi_content import delivery_details
    if delivery_details(version.title, version.content)["attachmentType"] == "video":
        # 旧维护入口没有两阶段上传状态，禁止继续发布会触发视频卡片的旧通知格式。
        raise DomainError(409, "yiyi_video_link_requires_sync", "视频通知请使用管理页同步并核对视频网址；旧维护入口不会发布视频卡片")
    draft = export_draft(db, settings, identity, version)
    draft["fixed_promo"] = item.kind == "notice"
    # 保存、发布、发送是三个独立动作；只有两次上游返回的真实版本都有效才生成绑定。
    saved = client.save_draft(content_id, draft_revision=draft_revision, **draft)
    saved_revision = saved.get("draftRevision")
    if type(saved_revision) is not int or saved_revision < 1:
        raise DomainError(502, "yiyi_sync_unknown", "上游草稿返回不完整，已停止；请维护人员核查，不自动重试")
    db.expire_all()
    item = content.get_article(db, local_article_id, identity.organization)
    if item.withdrawn or item.published_revision != revision or item.publication_version != publication_version:
        raise DomainError(409, "yiyi_sync_changed", "本地正式版已变化，已停止上游发布")
    published = client.publish(content_id, draft_revision=saved_revision)
    article_revision = published.get("articleRevision")
    if type(article_revision) is not int or article_revision < 1:
        raise DomainError(502, "yiyi_sync_unknown", "上游发布返回不完整，未生成绑定；请维护人员核查，不自动重试")
    db.expire_all()
    item = content.get_article(db, local_article_id, identity.organization)
    if item.withdrawn or item.published_revision != revision or item.publication_version != publication_version:
        raise DomainError(409, "yiyi_sync_changed", "同步期间本地正式版已变化，未生成发送绑定")
    return PublishedBinding(localArticleId=local_article_id, organization=identity.organization,
        publishedRevision=revision, publicationVersion=publication_version, contentSha256=fingerprint,
        contentId=content_id, articleRevision=article_revision).model_dump()
