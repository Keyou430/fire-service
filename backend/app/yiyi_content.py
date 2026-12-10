"""Visible notification text limits and explicit draft export; no delivery I/O."""
import base64
import hashlib
import json
import re
from html import escape, unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit
from .errors import DomainError


class NotificationText(HTMLParser):
    def __init__(self, media_markers=False):
        super().__init__(convert_charrefs=True)
        self.media_markers = media_markers
        self.attachments, self.video_nodes = [], []
        self.parts, self.hidden = [], 0
        self.attachment_count = 0
        self.video_sources = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if not self.hidden and tag in {"img", "video"}:
            self.attachment_count += 1
            attachment = {"type": "image" if tag == "img" else "video", "src": dict(attrs).get("src", "")}
            self.attachments.append(attachment)
            if tag == "video":
                self.video_nodes.append(attachment)
            if self.media_markers:
                self.parts.append("（如图）" if tag == "img" else "（见视频）")
        if not self.hidden and tag == "video":
            self.video_sources.append(int(bool(dict(attrs).get("src"))))
        if not self.hidden and tag == "source" and dict(attrs).get("src"):
            # 兼容上游的 video/source 写法，但不允许用多个候选地址夹带额外媒体。
            if not self.video_sources or self.video_sources[-1]:
                self.attachment_count += 1
            if self.video_sources:
                self.video_sources[-1] += 1
            if self.video_nodes and not self.video_nodes[-1]["src"]:
                self.video_nodes[-1]["src"] = dict(attrs)["src"]
        if not self.hidden and tag in {"p", "div", "br", "h1", "h2", "h3", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "video" and self.video_sources:
            self.video_sources.pop()
            self.video_nodes.pop()
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in {"p", "div", "h1", "h2", "h3", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_data(self, value):
        if not self.hidden:
            self.parts.append(value)


def normalize_text(value):
    # 编辑器粘贴可能把空格实体重复转义；只做两轮文本解码，再转义输出，避免变成可执行HTML。
    for _ in range(2):
        decoded = unescape(value)
        if decoded == value:
            break
        value = decoded
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = value.translate({ord("\u200b"): None, ord("\ufeff"): None, ord("\u2060"): None})
    return "\n".join(line for raw in value.split("\n")
        if (line := re.sub(r"[^\S\n]+", " ", raw).strip()))


def notification_text(title, html):
    parser = NotificationText()
    parser.feed(html)
    return "《" + normalize_text(title).replace("\n", " ") + "》\n正文：\n" + normalize_text("".join(parser.parts))


def notification_document(title, html):
    count = validate_single_attachment(html)
    parser = NotificationText(media_markers=True)
    parser.feed(html)
    body = normalize_text("".join(parser.parts))
    clean_title = normalize_text(title).replace("\n", " ")
    text_value = "《" + clean_title + "》\n正文：\n" + body
    if len(text_value) > 1000:
        raise DomainError(422, "yiyi_text_too_long", "标题、标签、正文和附件提示超过1000个Unicode码点，不能发送；不会自动拆分")
    # 纯文字只发送一条；可选附件放在文字之后，原媒体位置保留提示。
    body_html = "<p>" + escape(body, quote=False).replace("\n", "<br>") + "</p>"
    for attachment in parser.attachments:
        if not attachment["src"]:
            raise DomainError(422, "yiyi_media_unavailable", "正文附件缺少可用地址")
        src = escape(attachment["src"], quote=True)
        body_html += '<img src="' + src + '">' if attachment["type"] == "image" else '<video controls src="' + src + '"></video>'
    return {"title": clean_title, "bodyHtml": body_html, "notificationText": text_value,
        "attachmentType": parser.attachments[0]["type"] if parser.attachments else None,
        "messageCount": 1 + count}


def video_link_document(title, html, video_url):
    """仅转换通知副本，网址作为普通正文，不生成video、a或额外卡片字段。"""
    # 仅接受本项目已核实的消防媒体托管域名及视频路径，不能把任意HTTPS读回值变成对外观看网址。
    try:
        url = urlsplit(video_url)
        valid = (isinstance(video_url, str) and len(video_url) <= 4096 and url.scheme == "https"
                 and url.hostname == "media.wygzc.cn" and url.port in (None, 443)
                 and url.path.startswith("/com/fire/video/") and url.path.endswith(".mp4")
                 and not url.username and not url.password and not url.fragment
                 and not any(ord(char) <= 32 or ord(char) == 127 or char in '<>"' for char in video_url))
    except (ValueError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise DomainError(502, "yiyi_video_link_invalid", "上游视频网址无效，已停止发布或发送")
    source = notification_document(title, html)
    if source["attachmentType"] != "video":
        raise DomainError(422, "yiyi_video_link_invalid", "仅视频通知可转换为视频网址")
    parser = NotificationText()
    parser.feed(source["bodyHtml"])
    body = normalize_text("".join(parser.parts)) + "\n视频链接（点击观看）：\n" + video_url
    text_value = "《" + source["title"] + "》\n正文：\n" + body
    if len(text_value) > 1000:
        raise DomainError(422, "yiyi_video_link_too_long", "标题、正文及视频网址合计超过1000个Unicode码点，请精简正文后重新发布；未发送通知")
    return {"title": source["title"], "bodyHtml": "<p>" + escape(body, quote=False).replace("\n", "<br>") + "</p>",
            "notificationText": text_value, "attachmentType": None, "messageCount": 1, "deliveryFormat": "video_link"}


def uploaded_video_url(snapshot):
    parser = NotificationText()
    parser.feed(snapshot["bodyHtml"])
    if len(parser.attachments) != 1 or parser.attachments[0]["type"] != "video":
        raise DomainError(502, "yiyi_video_link_invalid", "上游草稿未返回唯一的视频地址，已停止发布或发送")
    return parser.attachments[0]["src"]


def delivery_details(title, html):
    document = notification_document(title, html)
    return {key: document[key] for key in ("notificationText", "attachmentType", "messageCount")}


def validate_single_attachment(html):
    parser = NotificationText()
    parser.feed(html)
    # 按正文节点计数，而非媒体 ID 去重；同一张图重复插入两次也属于两个附件。
    if parser.attachment_count > 1:
        raise DomainError(422, "article_attachment_limit", "正文最多一个附件，图片和视频二选一；请删除多余附件后再操作")
    return parser.attachment_count


def validate_notification(title, html):
    validate_single_attachment(html)
    count = len(notification_text(title, html))
    if count > 1000:
        raise DomainError(422, "yiyi_text_too_long", "标题、标签及正文文本超过1000个Unicode码点，不能发布或发送；不会自动拆分")
    return count


def content_fingerprint(title, summary, html):
    # 指纹包含发送布局，旧绑定无法证明未携带额外卡片，必须按新规则重新同步发布并核验。
    parser = NotificationText()
    parser.feed(html)
    layout = "video-plain-text-link-v3" if any(item["type"] == "video" for item in parser.attachments) else "two-messages-normalized-text-v2"
    return hashlib.sha256(json.dumps({"title": title, "summary": summary, "bodyHtml": html,
        "deliveryLayout": layout, "coverUrl": "", "linkUrl": "", "images": []}, ensure_ascii=False,
        sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def export_draft(db, settings, identity, version):
    """Prepare the documented draft fields for an EXISTING upstream content ID.

    Never upload short-lived local grants. Return only owned stored media as Data
    URLs; a caller must explicitly save, publish and record the returned revision.
    """
    from . import models as m
    validate_notification(version.title, version.content)
    cache = {}
    # 逐次累计展开后的长度，超过上限立即停止，避免重复视频展开成巨量 Base64。
    projected_length = len(version.content)
    def replace(match):
        nonlocal projected_length
        media_id = match.group(2)
        value = encode(media_id)
        replacement = match.group(1) + value + match.group(3)
        projected_length += len(replacement) - len(match.group(0))
        if projected_length > 80 * 1024 * 1024:
            raise DomainError(422, "yiyi_html_too_large", "Base64正文超过上游输入限制")
        return replacement
    def encode(media_id):
        if media_id in cache:
            return cache[media_id]
        media = db.get(m.Media, media_id)
        if not media or media.organization != identity.organization or media.purpose != "article":
            raise DomainError(422, "yiyi_media_unavailable", "正文媒体不存在或不属于当前单位")
        if media.media_type == "image/png" and media.perm_url:
            cache[media_id] = media.perm_url
            return cache[media_id]
        limit = 5 * 1024 * 1024 if media.media_type == "image/png" else 50 * 1024 * 1024 if media.media_type == "video/mp4" else 0
        file = settings.media_dir / media.storage_key
        if not limit or not file.is_file() or file.stat().st_size > limit:
            raise DomainError(422, "yiyi_media_unavailable", "正文图片须不超过5MB、MP4须不超过50MB且文件可用")
        with file.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit or hashlib.sha256(raw).hexdigest() != media.sha256:
            raise DomainError(422, "yiyi_media_unavailable", "正文媒体大小或指纹已变化")
        cache[media_id] = "data:" + media.media_type + ";base64," + base64.b64encode(raw).decode("ascii")
        return cache[media_id]
    html = re.sub(r'(\bsrc=")/api/fire/(?:media|admin/v1/article-media)/([a-f0-9]{32})(")', replace, version.content)
    if len(html) > 80 * 1024 * 1024:
        raise DomainError(422, "yiyi_html_too_large", "Base64正文超过上游输入限制")
    document = notification_document(version.title, html)
    return {"title": document["title"], "summary": version.summary, "body_html": document["bodyHtml"],
        "cover_url": "", "link_url": "", "images": (), "fixed_promo": False}
