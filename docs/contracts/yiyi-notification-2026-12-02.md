# 消防邑邑通知发送接口

更新日期：2026-12-02。

## 最新发送规则

本节覆盖下文旧版展示和拆分规则：通知统一先发一条标题及全部正文文本，再集中发送去重后的图片，最后发送文章卡片和视频链接卡片。正文图片与 `images` 数组合并去重；视频地址去重。正文文本包含标题和标签，超过 1000 个 Unicode 码点时发布及发送校验失败，不自动拆分。

目前图片仍逐张调用 `sendImage2`，不是原生合并图集；视频调用 `sendUrl` 发送链接卡片，不是原生视频消息。文章外链调用 `sendUrl`，尚未接入 `forwardUrl` 原生文章转发。原生视频及合并图集需确认邑邑实际接口协议后接入。

## 1. 发送通知

**请求方式：** `POST`

**请求地址：** `{服务地址}/v1/api/fire/content/{id}/send`

`id` 为已发布的消防资讯 ID。

请求头：

```http
token: <业务JWT>
Content-Type: application/json
```

请求体：

```json
{
  "articleRevision": 1,
  "sendMode": "immediate",
  "channel": "yiyi",
  "idempotencyKey": "fire-notice-20261202-001"
}
```

参数说明：

- `articleRevision`：必填整数，当前已发布版本号。
- `sendMode`：必填字符串，立即发送固定传 `immediate`。
- `channel`：字符串，固定传 `yiyi`，省略时默认 `yiyi`。
- `idempotencyKey`：可选字符串，最长 128 字符，建议传入。同一次发送操作重试时复用，新的发送操作使用新的唯一值。

接收人由后端 `fire.module.yiyi-accts` 配置；当前不支持通过请求指定接收人。

**发送接口读取已发布内容，不直接接收正文、图片、视频或 Base64。** 媒体需提前保存到草稿并发布；内容更新后，需要重新发布，再传入新的 `articleRevision`。

## 2. 图片与视频传输

### 2.1 通过正文提交媒体

图片和视频写入保存草稿接口的 `bodyHtml` 字段：

`PUT /v1/api/fire/content/{id}/draft`

以下为完整保存请求示例；`draftRevision` 使用当前草稿版本：

```json
{
  "draftRevision": 1,
  "title": "消防安全提醒",
  "summary": "请保持消防通道畅通，并观看消防演示。",
  "coverUrl": "",
  "bodyHtml": "<p>请保持消防通道畅通。</p><img src=\"https://实际域名/com/fire/img/notice.png\"><video controls src=\"https://实际域名/com/fire/video/demo.mp4\"></video>",
  "linkUrl": "",
  "images": [],
  "fixedPromo": false
}
```

- 图片使用 `<img src="图片地址">`。
- 视频使用 `<video src="视频地址"></video>`，也支持 `<video><source src="视频地址"></video>`。
- 媒体 URL 必须为可访问的 HTTP(S) 地址。当前正文 `src` 校验要求地址包含配置的消防 COS 前缀（默认 `com/fire/`）或 `/fire/`。
- 仅填写 `images` 数组不会自动发送正文图片；需要在 `bodyHtml` 中加入对应的 `img`。

### 2.2 Base64 方式

支持在上述媒体标签的 `src` 中传入带 MIME 类型的 Data URL。

Data URL 格式由三部分组成：`data:` + MIME 类型 + `;base64,` + 完整标准 Base64 编码。例如视频前缀为 `data:video/mp4;base64,`；PNG 图片的 MIME 类型为 `image/png`。

请求示例中的占位符需替换为完整 Data URL：

```json
{
  "draftRevision": 1,
  "title": "消防安全提醒",
  "summary": "消防图文与视频演示",
  "coverUrl": "",
  "bodyHtml": "<p>请保持消防通道畅通。</p><img src=\"{图片DataURL}\"><video controls><source src=\"{视频DataURL}\" type=\"video/mp4\"></video>",
  "linkUrl": "",
  "images": [],
  "fixedPromo": false
}
```

支持类型与大小：

- 图片：`image/jpeg`、`image/png`、`image/webp`、`image/gif`，解码后默认最大 **5MB**。
- 视频：`video/mp4`、`video/webm`、`video/quicktime`，分别对应 MP4、WebM、MOV，解码后最大 **50MB**。
- 不支持缺少媒体类型前缀的裸 Base64；使用不含换行的标准 Base64 编码。
- 正文输入最长 80 × 1024 × 1024 字符（含 Base64）；媒体转换后的 HTML 最长 200 × 1024 字符。网关和服务器请求体限制也需允许实际请求大小。

保存时，后端自动解码并上传 COS，将 Base64 替换为媒体 URL 后入库。发送时使用这些 URL，不会把 Base64 原文发给邑邑。

保存后，可通过 `GET /v1/api/fire/content/{id}` 读取 `data.draft.bodyHtml` 获取替换后的媒体地址，后续保存优先复用 URL。

### 2.3 保存后发布

`POST /v1/api/fire/content/{id}/publish`

```json
{
  "draftRevision": 2,
  "confirm": true
}
```

`draftRevision` 使用保存草稿返回的新版本；发布成功后，使用响应中的 `data.articleRevision` 调用发送通知接口。

## 3. 邑邑发送效果

通知示例：

```text
《消防安全提醒》
正文：
请保持消防通道畅通。
（图片消息）

视频：
https://实际媒体地址/demo.mp4
```

- 文字和图片按正文顺序拆成多条消息发送；长文字自动分条。
- 图片调用邑邑 `sendImage2`，作为图片消息发送。
- 视频统一放在正文图文之后，调用 `sendText` 发送可点击的视频链接；没有视频时不显示“视频：”。
- 当前未接入原生视频消息，视频不会以聊天气泡内直接播放的形式发送。
- HTML 字体、颜色、布局不会原样保留。
- 如果已发布内容配置了 `linkUrl`，会额外调用 `sendUrl` 发送带标题、摘要、封面及链接的图文卡片。
- 通知不展示内容编号、修订号或 `[消防资讯通知]` 前缀。API 中仍保留编号和版本字段用于关联及校验。

## 4. 返回结果

以下为发送响应的主要字段示例，服务端还可能返回其他任务信息：

```json
{
  "code": 200,
  "msg": "发送任务已创建",
  "data": {
    "taskId": "snd_0123456789ab",
    "contentId": "cnt_bdf337274c2b",
    "articleRevision": 1,
    "sendMode": "immediate",
    "channel": "yiyi",
    "audienceCount": 2,
    "notifyAccounts": ["接收账号A", "接收账号B"],
    "notifyOk": ["接收账号A"],
    "notifyFail": ["接收账号B"],
    "status": "done"
  }
}
```

- `notifyAccounts`：本次目标账号。
- `notifyOk`：所有消息均获得邑邑成功响应及消息回执的账号。
- `notifyFail`：发送失败、缺少回执、账号不存在或未配置 `wcid` 的账号。
- `status=done`：至少一个账号完整发送成功，也可能有部分账号失败。
- `status=failed`：没有账号完整发送成功。

**`code=200` 和 `status=done` 均不保证全部账号送达，必须同时检查 `notifyFail`。** 某账号中途失败后停止其后续消息，已发送的消息不会撤回；失败也可能已有部分内容送达。

相同幂等键重复请求返回：

```json
{
  "code": 200,
  "msg": "发送任务已存在",
  "data": {
    "taskId": "snd_0123456789ab",
    "deduped": true,
    "status": "done"
  }
}
```

同一幂等键不会自动重发失败消息。接口超时后先核对任务结果，避免使用新键重复发送已送达的部分。

## 5. 常见错误

业务校验失败通常返回：

```json
{
  "code": 500,
  "msg": "资讯未发布或已撤回，不能发送",
  "data": null
}
```

常见原因包括：资讯尚未发布、发布版本已变化、草稿版本过期、Base64 编码无效、媒体类型不支持、媒体超限、COS 上传失败或媒体 URL 不符合消防路径校验。

本文按当前后端实现编写；真实 COS 上传和邑邑送达效果仍需在目标部署环境联调验证。
