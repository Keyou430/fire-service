# 邑邑错误诊断与原任务查询

## 为什么此前没有具体原因

错误存在两层：HTTP接口是否成功返回，以及渠道的每条消息是否成功执行。发送接口可能HTTP200、业务code200，但data.status为failed；200不能当作送达成功。现有上游C10接口只返回“邑邑通知失败:账号”的汇总，没有逐消息错误码，无法凭空恢复sendText/sendUrl哪一步失败。

旧本地实现另有三个诊断缺口：上游HTTP、业务及通信错误合并为通用DomainError；发送异常被捕获后只存unknown；正常回执只保留状态、计数和名单，查询按钮还只读取本地记录。当前修复保留上述安全边界，同时补齐错误证据，不通过重发验证问题。

## 处理链路与字段

- `backend/app/yiyi_upstream.py`：区分连接、连接池、读写超时、HTTP拒绝、业务错误及协议错误；保留HTTP状态、业务码、上游错误码和关联号。没有自动重试，不跟随重定向，不使用系统代理。
- `backend/app/yiyi_diagnostics.py`：统一稳定的本地诊断码和脱敏白名单。只保存错误元数据与最多400字的脱敏摘要；JWT、业务凭据、签名URL、Data URL、手机号及未知英文载荷不原样入库或返回浏览器。
- `backend/app/yiyi_configured_service.py`：发送回执存入既有ManualYiyiPreview.result JSON，不修改数据库结构。历史记录无诊断时返回明确的缺失原因码，不补造历史错误。
- `backend/app/request_log.py`：HTTP失败日志关联本地请求号，并保存脱敏的协议元数据，不保存上游正文或错误原文。HTTP200内的渠道失败以任务诊断为准，不能只查HTTP错误日志。
- `admin-web/src/components/ManualYiyiSend.vue`：以普通文本展示诊断码、阶段、HTTP、业务码、上游错误码、脱敏摘要、关联号、上游状态和查询时间。不会将错误文本作为HTML执行。

任务新增可选字段`diagnostics`、`lastQueriedAt`、`upstreamStatus`；HTTP错误可附带`diagnostic`。接口原有errorKey保留兼容，diagnostic.code提供更具体的分类。OpenAPI及前端生成类型已同步。

## 主要诊断码

| 诊断码 | 含义与处理 |
| --- | --- |
| `yiyi_auth_rejected` | HTTP或业务401，检查业务凭据及过期时间 |
| `yiyi_permission_rejected` | HTTP或业务403，检查上游权限 |
| `yiyi_request_rejected` | 参数、版本、状态或限制导致上游明确拒绝 |
| `yiyi_business_error` | HTTP成功但业务code不为200，查看业务码和脱敏摘要 |
| `yiyi_http_error` | 上游HTTP非成功响应 |
| `yiyi_protocol_error` | 非JSON、缺字段、错误类型或非法任务数据 |
| `yiyi_connect_timeout` / `yiyi_connect_error` | 上游连接或证书问题 |
| `yiyi_write_timeout` / `yiyi_read_timeout` / `yiyi_pool_timeout` | 写入、等响应或等连接资源超时；不能据此认定未执行 |
| `yiyi_transport_error` | 其他HTTP通信失败 |
| `yiyi_delivery_failed` | 上游返回具体错误码或可识别的错误摘要 |
| `yiyi_delivery_failed_detail_missing` | 上游只报告账号失败，没有逐消息错误码或环节；需上游渠道日志 |
| `yiyi_receipt_incomplete` | 缺少完整一致的目标、成功和失败账号分区；不能标为全部成功 |
| `yiyi_query_task_id_missing` | 未得到上游任务号，不能精确匹配；不得换键重发 |
| `yiyi_query_not_found` | 有界查询中未找到任务；不等于未发送 |
| `yiyi_query_mismatch` | 任务、内容、正式版本或终态账号分区冲突；不覆盖原回执 |
| `yiyi_query_audience_mismatch` | 列表人数和原发送名单不一致；保留原名单和计数 |
| `yiyi_query_credential_changed` | 新记录保存的凭据指纹与当前不同，查询停止，维护人员核查 |
| `yiyi_query_legacy_context` | 历史任务无认证指纹，查询仅补充诊断，不据此改写原回执 |

这些是本地诊断分类，不伪称邑邑底层错误码。`upstreamCode`只展示上游真实返回的错误码；上游未提供时保持null。

## 查询与防重发边界

本地`POST /api/fire/admin/v1/manual-yiyi/tasks/{id}/refresh`需要当前发送权限、同组织、原操作人、Origin和CSRF。内部仅调用文档C10：

```http
GET /v1/api/fire/content/send/tasks?contentId=<原绑定内容>&status=all&page=<页码>&pageSize=100
```

最多500条，并防止同页循环。只按原任务ID匹配，进一步校验原内容ID与上游正式版本。查询不会调用POST send/confirm、创建发送任务、更换幂等键或增加DeliveryAttempt。

- 上游只有done/failed汇总而无完整账号分区，不改变原完整计数，也不会把unknown变为accepted。
- 完整终态回执的成功/失败分区不可被冲突的查询结果擦除；仅未确认且具有同一认证上下文的记录，可被完整一致回执解析。
- 查询失败保留原发送结果，并单独保存查询诊断。并发查询或确认期间结果已变化时，旧查询不覆盖新结果。
- 新核对记录保存上游origin和凭据SHA256指纹，不保存明文凭据。凭据轮换后即使是同账号也按不确定处理，由维护人员核验。历史记录缺字段时不伪造该上下文。
- 本地内网临时管理会话随API重载失效，且历史记录继续受原操作人限制；不能为查日志而放宽生产的任务所有权。

## 视频发送本身的上游验收条件

当前工作区不包含真正执行sendText/sendUrl的上游实现。仅完善本地错误显示不能宣称视频已修复。上游需要为每个目标、每条消息记录脱敏的阶段、实际错误码、摘要和回执是否获得，并将可公开的错误详情传回；不得只用“通知失败:账号”覆盖所有异常。

本次两个任务可作为上游复现定位键：

- `snd_411e9c955ee5`，2026-12-04 10:58:19–10:58:20（+08:00）。
- `snd_9bc9b1d4642c`，2026-12-04 11:24:31（+08:00）。

必须先查明sendText、sendUrl分别是否执行、何处失败及已有部分送达情况。取得真正上游源码和日志后修复对应分支，再由用户明确确认受控验收；不能直接重发原任务或通过新版本/新幂等键绕过。

## 验证

后端专项覆盖协议、诊断脱敏、持久化、查询归属、内容和版本匹配、不重发、终态不可擦除及旧回执兼容；前端覆盖安全文本显示、POST刷新、查询失败保留记录、权限和会话切换保护。完整共享模块回归、类型检查、构建及运行验证结果单独记录于运行目录，不把Mock发送通过当作真实邑邑送达通过。
