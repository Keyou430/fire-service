# 消防安全专区交接与数管系统接入说明

> 2026-12-03 接入契约及当前验收边界请优先参考 [数管接入契约核对](shuguan-integration-2026-12-03.md)；本文保留历史交接背景。

> 2026-12-02 公开仓库整理补充：代码已按独立目录整理，小程序只交付消防分包和接入片段。下文 2026-12-01 状态保留原日期；未公开的本机证据不作为仓库附件。

- 日期：2026-12-01（北京时间）
- 适用对象：消防模块维护人员、数管接入人员、白大菜小程序维护人员、部署运维及业务验收人员。
- 仓库根目录即独立服务目录；小程序接入包位于 `miniprogram`。目标服务器目录、域名和端口尚未确认。

本文是当前交接总入口，汇总既有实现与待接入事项，不构成上线批准。接口字段以[当前 OpenAPI](openapi.json)及对应后端实现为准；旧文档按其日期理解，不恢复已取消的灰度内容源。本次只编写、核对文档，未部署生产、重新执行业务测试或发送通知。

## 1. 先看结论

- 采用“数管环境内独立运行的消防模块”：消防管理前端、后端 API、调度 worker 和内容库独立维护；数管提供入口、可信身份及权威权限，不要求把消防页面迁入数管源码。
- 已有内容编辑、发布及预约、图纸版本、受控图片/MP4、天气配置及预警转资讯草稿、关联固定宣导等实现和本地验证。当前数据库迁移目标为 `0009_yiyi_publications`。
- 正式数管 SSO、白大菜可信消防会话、真实成员目录/指定成员与全员投递、管理员通知提供器仍待对接；目前不能仅改域名或配置就声称接入完成。
- 内容库是运行数据，不是代码附件。部署代码不会自动携带本机文章、媒体和天气凭据；首次数据迁移需单独确认，后续更新不得用本机数据库覆盖生产数据。
- 本机测试身份、固定两账号发送、本机 HTTPS 和微信模拟器结果不能代替正式身份、正式渠道及手机验收。

交接可以先完成；正式开放管理须通过下文 G1—G3，员工阅读须另通过 G4。消息发送和天气管理员通知分别通过 G5、G6 后才可启用，不得用其他模块通过来替代。

## 2. 模块关系与职责

```text
数管用户 → 数管消防入口 → 消防 /admin/ 管理页
                           ↓ 同一消防 Origin
                        /api/fire/ ← 消防后端验证身份/单位/权限
                           ↓
              同一单主机持久化目录（数据库、媒体、天气凭据）
                           ↑
                独立 worker（预约发布/预约发送/天气/通知）

白大菜原业务登录 → 待接入的可信服务端换票 → 消防专用会话
                                               ↓
                          消防 /api/fire/v1/ 只读内容及图纸

天气授权数据源 → 消防天气采集 → 管理员审核/资讯草稿
                          → 独立的指定管理员通知适配（待接入）
已发布文章 → 人工选人/核对/确认 → 邑邑投递适配（待接入）
```

`Origin` 是浏览器所见的“协议 + 域名 + 非默认端口”，不包含页面路径；独立维护不等于管理页与 API 必须跨域。

| 责任方 | 交接职责 | 不能替代的边界 |
| --- | --- | --- |
| 消防模块维护方 | 独立源码、内部契约、迁移、发布状态机、媒体授权、worker、适配实现及回归 | 不自行猜测数管协议，不签发假数管身份 |
| 数管接入方 | 菜单入口、可信登录/会话验证、用户与单位标识、权威权限及撤权、回调登记 | 菜单可见不等于有编辑、发布、发送权限 |
| 小程序维护方 | 保留原登录和 AppID，接入消防专用会话，配置正式地址与微信域名，真机验收 | 原业务 token 不直接作为消防 Bearer |
| 消息接口提供方 | 真实成员、绑定、授权范围、幂等投递及原任务查询、文章跳转协议 | 固定两测试账号接口不能冒充指定成员/全员能力 |
| 部署运维方 | 主机、HTTPS、独立进程、持久化、备份恢复、监控、版本及回滚 | 不将数据目录公开，不以进程存活替代业务验收 |
| 业务验收方 | 内容保留范围、正式图纸、管理员名单、发送范围及上线批准 | 测试图片/样刊不得直接当作正式安全资料 |

消防检查提醒及检查整改台账不在本服务范围；不新增飞书台账同步，不建立第二套同步文章库。首页实时天气提示条不属于首期交付。

## 3. 交付物与能力现状

### 3.1 交付清单

下列相对链接以本文所在目录为基准，交付时应保持目录结构。

| 交付项 | 位置 | 说明 |
| --- | --- | --- |
| 管理前端 | [admin-web](../admin-web/)；产物 `admin-web/dist` | Vue 3 / Element Plus，生产提供静态产物，不启动 Vite 开发服务 |
| API 与适配边界 | [backend/app](../backend/app/) | FastAPI / SQLAlchemy，生产默认不提供本地管理员登录 |
| 迁移 | [backend/migrations](../backend/migrations/) | 当前目标 `0009_yiyi_publications`，代码升级与数据导入不是同一件事 |
| 独立调度 | [worker.py](../backend/app/worker.py) | 与 API 分进程，使用相同数据目录及提供器配置 |
| 小程序消防读取 | [fireApi.js](../miniprogram/utils/fireApi.js)、[packageFire](../miniprogram/packageFire/) | 只读专区，可信会话仍待实际接入 |
| 接口契约 | [openapi.json](openapi.json) | 内部 HTTP 字段、类型、方法及路径的核对入口 |
| 部署模板 | [Nginx](../deploy/nginx.conf.example)、[API 服务](../deploy/fire-api.service.example)、[worker 服务](../deploy/fire-worker.service.example) | 全部为示例，须替换并核验，不代表已在目标服务器启用 |
| 运维与恢复 | [operations.md](operations.md)、[独立交付说明](standalone-delivery.md) | 持久化、备份、隔离恢复及部署约束 |
| 专项说明 | [天气联动](weather-content-linkage.md)、[视频](video-upload.md)、[人工发送](manual-yiyi-send-implementation.md) | 细节及按日期保留的专项验证 |

生产源码/产物包不携带本机 `backend/var`、会话、私钥、数据库、日志、`.test-runs`、依赖缓存或 `node_modules`。生产 Python 依赖按 `backend/requirements.lock` 安装；前端按 `admin-web/pnpm-lock.yaml` 构建。私有数据备份通过受控渠道单独交接，不能附在普通文档或公开发布包中。

### 3.2 当前状态与证据边界

| 能力 | 当前实现/已有证据 | 尚未完成的正式验收 |
| --- | --- | --- |
| 内容库与发布 | `news` 资讯、`notice` 固定宣导；草稿/待发布/已发布；撤回到可编辑草稿；版本冲突保护 | 数管真实编辑/发布身份、正式组织数据及目标 worker |
| 媒体与图纸 | PNG/JPEG、受控 MP4、楼层历史与切换、授权文件及撤回失效；有隔离测试和本机界面记录 | 正式图纸、HTTPS 域名、手机图片与视频播放、越权/撤回验收 |
| 小程序只读 | 既有微信模拟器曾读到 8 篇已发布资讯、详情关联请求和 28F 图纸 | 该数量是当时快照；正式换票、合法域名及手机闭环未验通 |
| 天气及联动 | 凭据只写、现场定位确认、采集状态、预警生成幂等草稿、关联已发布宣导、发布/发送前复核 | 真实预警采集和来源到读端完整闭环仍未通过；见第 8 节 |
| 人工邑邑流程 | 选人/全员、预览确认、立即/预约、查询与未执行预约取消已实现 | 默认 `MissingManualYiyi`，真实成员/授权范围/投递未接通 |
| 固定两账号测试 | 本机另有显式启用的真实回执与独立预约调度记录 | 仅测试账号路径；渠道报告成功不是人工收件或已读 |
| 身份与管理员通知 | 身份/通知接口边界已保留，缺失时明确拒绝 | 默认 `MissingIdentity`、`MissingNotifications`；正式适配未实现 |
| 生产部署 | 有部署模板、迁移及备份恢复工具 | 目标主机/域名/目录/端口与实际部署均未核验 |
| 天气页面滚动 | 已修复小高度下列表/详情被压缩；隔离浏览器回归 7 种视口通过 | 属于布局验证，不证明真实预警/通知成功 |

已有验证记录不是本次文档任务重新运行的结果，也不是可叠加的测试数量。天气联动记录：后端 295 通过、管理端 123 通过，类型与构建通过；小程序 86 通过、1 跳过，另外完成 4 页原生 WXML 编译。视频专项较早记录过原生播放事件和结束；后续天气联动运行未再次稳定验证视频，正式手机仍须重验。未配置独立 lint 脚本，不声明 lint 通过。

## 4. 数管身份、权限与会话接入

### 4.1 当前入口与待实施时序

现有 `GET /auth/shuguan/start` 和 `GET /auth/shuguan/callback` 仍为返回 503 的未接入占位；不能只登记地址便认为 SSO 已完成。

以下是接入目标，不是已实现的外部换票协议：

1. 数管用户经入口访问消防管理页，消防侧按数管确认的可信协议发起登录。
2. 消防后端验证票据/会话真实性、有效期及适用范围，读取稳定用户、单位及权威权限，再建立消防会话。
3. 管理页请求 `GET /api/fire/admin/v1/session`，取得 `subjectId`、`organization`、`permissions`、`permissionsVersion`、`csrfToken`。
4. 后续请求均先验会话，再复核当前授权；写操作同时校验来源和 CSRF。退出、过期、撤权、切换单位的行为须与数管共同验收。

当前读取 `fire_session` Cookie，未提供 Cookie 时才读取 `Authorization: Bearer ...`。写请求必须满足 `Origin == FIRE_PUBLIC_ORIGIN.rstrip('/')`，并带与当前身份匹配的 `X-CSRF-Token`。Cookie 的安全属性、票据防重放及注销协议由实际接入实现落实，不能视为占位路由已提供。

### 4.2 服务端适配契约

真实适配需要实现 [integrations.py](../backend/app/integrations.py) 的 `IdentityProvider`：

```python
Identity(subject, organization, permissions, permissions_version, csrf)
verify_session(token) -> Identity
current_identity(subject, organization) -> Identity
```

- `subject`、`organization` 是权威稳定标识，不使用浏览器自报用户/单位；`permissions` 是可信映射后的消防能力集合；`permissions_version` 用于权限版本表达；`csrf` 是写操作安全校验值。
- [security.py](../backend/app/security.py) 在每个受保护请求中先 `verify_session`，再 `current_identity`。后者也供 worker 到期执行时复核，不能仅依赖当初保存的权限快照。
- 接入代码须接入 `configured_providers(settings)`，使 API 与 worker 使用一致实现；并完成登录入口/回调。当前没有“配置一个 SSO URL 就自动接通”的适配器。
- 数管须提供实际协议、验签/在线校验与授权获取方式、超时及错误约定、撤权/失效机制。JWT 的算法、签发方及字段不得自行推测；只解码不验签、凭菜单授权、复用本机身份均不接受。

### 4.3 权限映射

数管可复用既有权威权限码，再映射为下表能力，不要求新建同名权限或在消防侧另设分配界面。

| 消防能力 | 对应操作 | 关键约束 |
| --- | --- | --- |
| `fire.read` | 员工资讯、固定宣导、当前图纸及已发布关联读取 | 只读本单位已发布内容；不授权管理接口 |
| `fire.content.edit` | 草稿创建/保存、图片/视频上传、关联宣导 | 不能因有编辑权限就发布或发送 |
| `fire.content.publish` | 发布、预约发布、取消预约、撤回及发布运行监测 | 不自动获得编辑或发送权限 |
| `fire.content.send` | 人工邑邑能力/成员/预览确认/本人任务查询与取消 | 只发送角色不读取草稿/撤回正文；渠道另有门禁 |
| `fire.map.manage` | 楼层图纸上传、历史查看、切换 | 员工只看当前授权图纸 |
| `fire.weather.review` | 预警/实况监测、审核、管理员通知及天气运行监测 | 不自动获得天气配置或密钥权限 |
| `fire.weather.configure` | 规则/频率及监测地点配置 | 不自动获得密钥维护权限 |
| `fire.weather.credentials.manage` | 天气凭据状态及只写更新 | 密钥不回显，不纳入普通日志 |

管理文章列表/详情/预览允许编辑、发布、发送能力之一，数据范围按角色限制；运行监测允许发布或天气审核能力之一，返回内容分别按权限筛选。预警生成资讯草稿同时要求 `fire.weather.review` 与 `fire.content.edit`。单一“管理员”标签不能未经确认直接映射为所有权限。

## 5. 消防内部 HTTP 契约

以下均为已经存在的消防内部接口，不是数管上游承诺的地址。占位参数保持 OpenAPI 的实际名称。完整请求/响应类型见 [openapi.json](openapi.json)，不要凭下表省略鉴权、版本或字段校验。

| 用途 | 方法与路径 |
| --- | --- |
| 身份与集成状态 | `GET /api/fire/admin/v1/session`；`GET /api/fire/admin/v1/integrations` |
| 文章列表/创建 | `GET /api/fire/admin/v1/articles`；`POST /api/fire/admin/v1/articles` |
| 文章读取/保存 | `GET /api/fire/admin/v1/articles/{article_id}`；`PUT /api/fire/admin/v1/articles/{article_id}` |
| 预览/立即发布 | `POST /api/fire/admin/v1/articles/{article_id}/preview`；`POST /api/fire/admin/v1/articles/{article_id}/publish` |
| 预约/取消/撤回 | `POST /api/fire/admin/v1/articles/{article_id}/schedule`；`POST /api/fire/admin/v1/articles/{article_id}/cancel-publication`；`POST /api/fire/admin/v1/articles/{article_id}/withdraw` |
| 图片/视频上传 | `POST /api/fire/admin/v1/article-media`；`POST /api/fire/admin/v1/article-videos` |
| 管理媒体预览 | `GET /api/fire/admin/v1/article-media/{media_id}` |
| 图纸历史/上传 | `GET /api/fire/admin/v1/floor-maps/{floor_id}`；`POST /api/fire/admin/v1/floor-maps/{floor_id}` |
| 历史图/切换 | `GET /api/fire/admin/v1/floor-maps/{floor_id}/versions/{map_id}/image`；`POST /api/fire/admin/v1/floor-maps/{floor_id}/versions/{map_id}/activate` |
| 天气监测/预警/审核 | `GET /api/fire/admin/v1/weather-monitor`；`GET /api/fire/admin/v1/weather-alerts`；`POST /api/fire/admin/v1/weather-alerts/{alert_id}/decisions` |
| 地点/规则/凭据 | `PUT /api/fire/admin/v1/weather-location`；`GET /api/fire/admin/v1/weather-settings`；`PUT /api/fire/admin/v1/weather-settings`；`GET /api/fire/admin/v1/weather-credentials`；`PUT /api/fire/admin/v1/weather-credentials` |
| 预警转草稿 | `POST /api/fire/admin/v1/weather-alerts/{alert_id}/article-draft` |
| 宣导候选/文章关联 | `GET /api/fire/admin/v1/notice-options`；`GET /api/fire/admin/v1/articles/{article_id}/links`；`PUT /api/fire/admin/v1/articles/{article_id}/links` |
| 员工资讯/详情 | `GET /api/fire/v1/news`；`GET /api/fire/v1/news/{article_id}` |
| 首页资讯/固定宣导 | `GET /api/fire/v1/daily-news`；`GET /api/fire/v1/notices` |
| 员工关联/当前图纸 | `GET /api/fire/v1/news/{article_id}/links`；`GET /api/fire/v1/floors/{floor_id}/map` |
| 授权文件 | `GET /api/fire/files/{token}` |
| 运行/通知/尝试记录 | `GET /api/fire/admin/v1/runtime`；`GET /api/fire/admin/v1/admin-notifications`；`GET /api/fire/admin/v1/admin-notifications/{notification_id}/attempts` |

关键规则：

- 创建文章使用 `title`、`content`、`summary`、`kind=news|notice`；保存草稿及发布状态操作携带 `revision`、`publicationVersion`，冲突须刷新核对，不能静默覆盖。
- 发布/待发布文章不能直接编辑，须先撤回/取消；预约发布控制员工可见时间，预约发送控制消息出站时间，两者不是同一任务。预约时间须携带时区并符合整分钟等模型校验。
- 管理文章列表支持 `pageSize/cursor/status`；员工资讯支持 `pageSize/cursor/keyword`，搜索已发布标题。游标失效刷新快照，不拼接伪造游标。
- 生成草稿提交预警 `revision`；按来源版本幂等生成 `news`，不自动发布/发送。保存关联提交 `revision/publicationVersion/noticeIds`，最多 20 个、不重复，且仅草稿可改。
- 发布及发送前重新核查天气来源、有效时间和关联宣导；失效关联不提供读端跳转。错误包括 `weather_source_changed`、`weather_source_inactive`、`weather_source_unavailable`、`weather_notice_unavailable`，不得改版本绕过复核。
- 常规成功为 `{code: 200, data: ...}`；业务失败返回 `code/msg/errorKey`，部分带 `requestId`。401/403/404/409/422/503 分别按登录、权限/CSRF、不可见、冲突、参数和依赖未就绪处理，不能都当作空列表。
- 文件不是静态公开目录；授权链接有期限且受当前可见性校验。不得将临时文件地址当永久内容链接或写入普通日志。

旧上游文档的 `/v1/api/fire/content`、`bodyHtml`、`draftRevision/articleRevision`、`fixedPromo` 和 `revoked` 语义不能原样替换本契约。若网关必须兼容，须逐项明确映射，内容与预约仍只落本独立库，不建立双写同步。

## 6. 白大菜小程序接入

位置：[utils/fireApi.js](../miniprogram/utils/fireApi.js)、`../miniprogram/config.js`（原工作区历史资料，未纳入公开仓库） 和 [packageFire](../miniprogram/packageFire/)。当前 `Config.fire.baseURL`、`sessionExchange` 为空；填写 `sessionExchange` 本身不会实现换票。

接入步骤 → 验证方式：

1. 确认员工可访问的正式消防 HTTPS Origin，配置 `Config.fire.baseURL`，不带 API 或页面路径。→ 微信后台按实际请求、下载及媒体使用配置合法域名，手机网络可达且证书可信。
2. 根据实际可信服务端协议实现会话获取，通过现有 `setFireSessionProvider(provider)` 注册。提供者接收 `{origin}`，返回 `{origin, accessToken, expiresAt}`。→ `origin` 与配置严格一致，令牌不是原业务 token，且有足够有效期。
3. 服务端把原业务用户映射到消防的稳定用户、单位、`fire.read`，每次仍由消防后端验会话/当前授权。→ 切换账号、退出、过期、撤权后不可复用旧会话，不跨账号缓存。
4. 按正式阅读链路验证资讯、宣导、图纸及媒体刷新。→ 草稿/预约前内容不可见，撤回立即不可读，跨单位和管理接口拒绝；手机完成图文、视频、图纸和消息跳转验证。

不改变原 AppID 或业务登录，不把原业务 token 发给独立消防内容接口。开发者工具中的 `fireLocalTestSession` 只在显式本机开发模式及固定 loopback Origin 生效，不能写入生产配置、发行包或正式手机流程。手机不能通过 `127.0.0.1` 访问开发电脑的后端。

## 7. 消息接入：两条链路分别交付

### 7.1 已发布文章的人工邑邑发送

[ManualYiyiProvider](../backend/app/yiyi_provider.py) 当前默认为未接入；实际 HTTP 协议由提供方交付，不推测 URL。需实现：

| 适配方法 | 必须提供的能力 |
| --- | --- |
| `members(identity, keyword, cursor, limit)` | 当前操作者授权单位内成员分页、搜索、启用/绑定状态及范围说明 |
| `resolve(identity, scope, member_ids)` | 权威计算 `selected` 或授权范围 `all`，返回范围版本、范围名及成员快照；禁止越权扩大 |
| `submit(identity, payload, idempotency_key)` | 严格按最终合格成员 ID 投递并透传持久幂等键，返回受理/失败/未知计数及原任务标识 |
| `query(identity, idempotency_key, provider_task_id)` | 只查原任务，不创建、不重发；超时/未知不能变为新提交 |

内部流程为“已发布版本 → 预览范围及人数 → 明确二次确认 → 立即一次提交或独立 worker 到期一次提交”。确认/执行均复核权限、文章状态版本、媒体和范围；全员是操作者获授权范围内的成员，不是系统所有用户。

| 用途 | 方法与路径 |
| --- | --- |
| 能力/成员 | `GET /api/fire/admin/v1/manual-yiyi/capabilities`；`GET /api/fire/admin/v1/manual-yiyi/members` |
| 预览/确认 | `POST /api/fire/admin/v1/articles/{article_id}/yiyi/previews`；`POST /api/fire/admin/v1/manual-yiyi/previews/{preview_id}/confirm` |
| 本人任务/文章历史 | `GET /api/fire/admin/v1/manual-yiyi/tasks`；`GET /api/fire/admin/v1/articles/{article_id}/yiyi/tasks` |
| 原任务/刷新/取消 | `GET /api/fire/admin/v1/manual-yiyi/tasks/{task_id}`；`POST /api/fire/admin/v1/manual-yiyi/tasks/{task_id}/refresh`；`POST /api/fire/admin/v1/manual-yiyi/tasks/{task_id}/cancel` |

预览使用 `publishedRevision/publicationVersion/scope/memberIds` 和可选 `scheduledAt`；确认使用 `requestKey`、`confirm=true`。文章本地 ID 与上游内容 ID 不等价；提供方须约定独立正文链接/小程序路径、正式 AppID 和身份跳转，不能把本地 ID 直接传给旧内容查询接口冒充可访问文章。

固定两账号 C09/C10/C11 是本机单独测试路径；旧 C09 忽略接收范围，不能承接上述真实选人契约。最新本机预约已改为独立后端持久化，到期才调上游 immediate；旧上游预约的取消/防重记录须保留，详见`independent-fixed-two-scheduling.md`（原工作区历史资料，未纳入公开仓库）。这些测试状态不得导入生产当正式发送任务。

### 7.2 天气指定管理员通知

这是 `Providers.notifications`，不是 `manual_yiyi`。当前默认 `MissingNotifications`，需提供：

- `recipients(organization)`：返回匹配的 `organization`、权威指定管理员 `subjectIds` 和 `version`，消防侧再验证当前单位及 `fire.weather.review`。
- `send(payload, idempotency_key)`：按同一幂等键提交，返回明确受理/失败/未知及渠道标识；具体内部格式和超时边界见 [operations.md](operations.md) 及 [notifications.py](../backend/app/notifications.py)。

天气采集不自动向全员发送；生成资讯、发布文章和人工邑邑发送也是不同步骤。`pending`、`accepted`、渠道报告成功或 worker 心跳均不能证明用户收到/已读。已出站或未知任务不自动重放，不能删任务/改版本绕过防重。

## 8. 天气与地点交接

- 用户要求使用定位：管理员现场点击获取当前位置，浏览器授权后核对名称、精度和坐标，再明确保存为单位监测点。不是 IP 猜测、模拟定位或持续人员跟踪。
- 本机已由用户后续确认地点；早先`weather-content-verification-2026-12-01.json`（原工作区历史资料，未纳入公开仓库）中的“待定位”仅描述当时状态，不应继续当成当前阻断。
- 最近用户提供的现场画面曾显示“实况陈旧、正式预警采集 `weather_invalid_response`”。本次文档任务未重新触发采集、未诊断提供方响应；因此真实预警采集仍列待验，不能将实况存在、空预警列表或凭据已存解释为预警链路成功。
- 天气凭据经管理端只写并保存在运行数据私有文件中，文档不包含实际 API Key/私钥、精确位置或会话。正式环境须确认账号归属、API Host、项目、产品权限/额度、出口网络和轮换责任；不要在前端保存密钥。
- 正式验收分别检查凭据可用、规则启用、地点确认、实况时效、预警成功采集/可信空结果，以及预警变化/解除/过期。来源变化须阻断旧发布/发送，不自动覆盖历史资讯。

## 9. 内容库、首次迁移与后续更新

### 9.1 内容库和后端是什么关系

后端是处理请求的程序；内容库是程序长期保存的数据。数据库记录文章正文/版本、单位、发布/预约、媒体引用、图纸历史、天气配置/关联、审计及任务防重；图片/MP4 等文件保存在媒体目录，密钥保存在私有凭据目录。三者必须一起考虑，不是只带一个 `.db` 文件。

| 数据 | 当前本机位置 | 生产处理 |
| --- | --- | --- |
| 独立数据库 | `backend/var/standalone/fire.db` | 正式 `FIRE_DATA_DIR` 中独立持久化，不随代码覆盖 |
| 媒体与历史 | `backend/var/standalone/media` | 迁移保留内容所引用的完整媒体及历史，禁止公开目录直链 |
| 当前天气凭据 | `backend/var/standalone/weather-secrets` | 私密备份/按生产归属重新配置，不混入源码包 |
| 本机会话及固定两账号防重状态 | `backend/var/manual-session` | 仅本机测试留档，不当生产身份/任务迁移；不得丢失防重后重放 |

上述是当前本机布局，不是服务器路径要求。API 和 worker 必须指向同一个实际 `FIRE_DATA_DIR`；当前只支持单主机本地 SQLite，不使用网络共享盘或跨主机共库。

### 9.2 首次迁移必须先作业务决定

1. 确认生产是空库起步还是保留部分本机内容；列清文章、正式图纸、媒体、发布状态和来源，测试样刊/图纸先排除或确认用途。→ 双方确认清单，不靠文件夹名称判断正式数据。
2. 本机 `local-manual` 是测试单位，不是数管正式单位。需确定真实组织/用户映射，以及文章、媒体、图纸、天气、任务和审计的关联处理。→ 当前没有可直接执行的正式组织转换交付工具，需另行实现并审查；禁止全局替换字符串或只改文章表。
3. 完整一致性备份并验证，在隔离目录恢复演练、核查引用和历史。→ 不启动发送、不复活历史预约，保留防重记录。
4. 完成批准的数据转换/导入方案后，在维护窗口执行正式迁移，再按正式身份核验保留内容及媒体。→ 不直接整库拷贝本机测试身份和发送状态到生产。

`python -m app.cli migrate` 只更新数据库结构，不负责自动导入电脑内容，也不自动映射数管组织。代码打包完成不等于数据交接完成。

### 9.3 后续更新原则

代码/前端产物与持久化数据分离；新版本继续挂载原生产数据目录，先备份再迁移结构。禁止删除/重建生产数据目录、覆盖数据库、清空媒体或用测试库“初始化”。发布包记录实际提交/源码快照、依赖锁文件和构建版本；当前工作区有未提交改动，不能仅写分支名就认定交付内容固定。

## 10. 部署、备份与回滚

### 10.1 环境与路径确认

正式部署前共同填写，不用模板值冒充已确认配置：

| 项目 | 待确认值/责任 |
| --- | --- |
| 目标主机、操作系统、运行账号 | 运维填写；现有 systemd 模板适用于经确认的 Linux 环境 |
| 消防 HTTPS Origin、证书、API 端口 | 运维/数管填写，确认员工及管理员网络可达 |
| 代码发布目录、`FIRE_DATA_DIR`、备份目录 | 运维填写；独立持久化、磁盘容量、ACL/加密与保留周期 |
| `/admin/`、`/auth/`、`/api/fire/` 路由 | 数管/运维核查冲突；独立域名或挂载方案待确认 |
| SSO 入口/回调/退出及验证协议 | 数管填写并登记白名单 |
| 微信域名、正式 AppID/跳转路径 | 小程序维护方填写，不修改原业务登录 |
| 天气出口、账号归属、凭据轮换 | 运维/天气维护方填写，私密传递 |
| 日志、健康检查、故障联系人及窗口 | 运维/模块维护方填写，不采集令牌/密钥/签名链接 |

当前前端构建前缀为 `/admin/`，API 固定为 `/api/fire/`、登录预留为 `/auth/`。若占用数管现有 `/admin/` 或 `/auth/`，不能简单改菜单 URL；须确认域名/前缀策略并重新评估构建、代理、Cookie 和回调。iframe、独立页面或内页承载尚未定案；若采用 iframe，还须验浏览器 Cookie 与安全策略。

### 10.2 执行顺序 → 验证方式

1. 固定批准的源码/产物及依赖；管理端在 `admin-web` 执行 `pnpm install --frozen-lockfile`、`pnpm build`，后端在 `backend` 用 Python 3.12+ 的独立环境执行 `python -m pip install -r requirements.lock`。→ 构建成功；锁文件一致；目标系统确认 PyAV 19.0.2 可安装并加载。
2. 通过进程管理器注入 `FIRE_DATA_DIR`、`FIRE_PUBLIC_ORIGIN`；后端不自动加载 `.env`。→ Origin 等于实际消防 Origin、不含 `/admin/`；API/worker 使用同一数据与提供器配置。
3. 维护窗口停止旧 API/worker，核对未执行/在途任务并完整备份；在 `backend` 执行 `python -m app.cli migrate`。→ 目标为 `0009_yiyi_publications`，旧 worker 不与新结构并行运行。
4. 按确认配置启动 API 与单实例 worker，静态站点提供 `admin-web/dist`，反代 `/api/fire/`、`/auth/`。API 命令形式为 `python -m uvicorn app.main:app --no-access-log --host 127.0.0.1 --port <确认端口>`，worker 为 `python -m app.worker`；占位符不得原样运行。→ 不额外启动 Vite，不影响原数管/白大菜/文书服务。
5. 运维先对实际 Nginx 配置执行 `nginx -t`，通过后按其流程加载。→ `/admin/` 资源正确；媒体目录不可直访；图片默认上限与 MP4 独立上传限制正确；视频 Range/撤回授权正常。
6. 在目标网络/主机检查 `GET /healthz`、`GET /readyz`，再按正式身份执行第 12 节门禁。→ 前者只代表存活，后者只核对迁移版本；均不证明 SSO、渠道或内容读取成功。当前模板未将健康路径对外公开，需按运维健康检查方案配置。

运行监测检查 publication/manual-yiyi/weather/notifications 等各自状态；worker 心跳 `recent` 不代表该链路业务健康。预约发布/发送依赖后台持续运行，关闭浏览器不影响，停止后端/worker 会影响；故障可能延迟，不承诺绝对准点。

### 10.3 备份与隔离恢复命令

以下 PowerShell 示例在实际 `backend` 目录执行；所有占位路径须替换，输出目录必须全新、位于数据目录外且受控。仅用于明确安排的备份/演练，不是本次已执行的操作。

```powershell
$env:PYTHONUTF8 = '1'
$env:FIRE_DATA_DIR = 'D:/实际持久化目录'
python -m app.cli backup-full --output 'D:/受控备份/全新快照目录'
python -m app.cli verify-backup --source 'D:/受控备份/全新快照目录'
python -m app.cli restore-isolated --source 'D:/受控备份/全新快照目录' --output 'D:/隔离演练/全新目录'
```

- SQLite 使用 WAL（写前日志）；不要直接复制正在运行的单个 `.db` 作为完整备份。现有完整备份先固定数据库快照，再复制其引用的不可变媒体与当前凭据，校验清单/哈希、完整性/外键及引用；涉及外部文件清理时先停写/worker。
- 备份包含私密凭据，须限制读取并按企业要求加密、异地保存；校验哈希可发现损坏，不等于证明备份来源可信。只用旧 `backup` 命令得到的数据库文件不是完整内容库备份。
- `restore-isolated` 不覆盖原库、不启动服务，取消未生效发布预约、暂停天气、清除旧租约并阻断/标未知历史发送，生成 `restore-report.json`。它是安全演练工具，不是直接恢复自动发送的开关。
- 回滚先停止受影响进程，保留故障快照；确认旧代码与当前结构兼容后再切回代码。若需数据回退，须另行批准并核对备份时点后的内容和实际出站记录，防止数据丢失及重复通知；不盲目降级结构，不用旧防重库覆盖新记录后重启。

## 11. 请数管及接口提供方回填的最小资料

| 编号 | 提供方 | 资料/确认项 | 验收用途 |
| --- | --- | --- | --- |
| SG-01 | 数管 | 真实登录/票据或会话验证协议、测试地址、脱敏请求响应、有效期、验签/在线验证与防重放 | 实现 SSO，不猜 token 协议 |
| SG-02 | 数管 | 用户/单位稳定字段、现有权威权限与映射、组织切换、撤权/注销生效规则 | 身份一致、单位隔离、到期执行时复核 |
| SG-03 | 数管/运维 | 正式 Origin、路由占用、回调登记、Cookie/承载方式、隔离账号 | 管理入口和写入 CSRF |
| SG-04 | 小程序/数管 | 原业务用户到消防用户的可信服务端换票、正式网络与微信域名、账号切换规则 | 员工手机只读闭环 |
| MSG-01 | 消息接口方 | 成员/绑定分页与搜索、授权全员解析、范围版本、幂等提交和原任务查询、错误/超时 | 实际选人/全员及未知不重发 |
| MSG-02 | 消息/小程序 | 独立文章引用、正式跳转域名/小程序路径/版本、身份获取 | 通知能打开本独立库正文 |
| NT-01 | 数管通知方 | 指定管理员解析、名单版本、幂等通知与回执语义 | 天气管理员通知，独立于成员发送 |
| OPS-01 | 运维 | 主机/目录/端口/证书、账号权限、出站网络、持久化、备份/回滚/监测责任 | 可部署与可恢复 |
| DATA-01 | 业务/维护 | 保留内容/正式图纸清单、真实单位映射、历史任务处理和迁移批准 | 内容不会遗漏或误公开、任务不重放 |
| WX-01 | 天气维护方 | 凭据归属和产品权限、额度、正式地点、当前响应异常排查结果 | 真实预警链路验收 |

密钥、测试密码、会话及服务器私钥另走受控通道；此表只填状态/负责人/资料位置，不填写秘密正文。数管后台全量源码不是独立模块部署的前置资料，但数管维护方仍须实施自己的入口和授权对接。

## 12. 分阶段联调与验收签字表

各行验收必须保存环境、实际版本、操作者/单位、时间和脱敏证据；负责人姓名待双方指定。未勾选表示未完成，不能凭本文预填为通过。

| 门禁 | 牵头责任 | 必须通过的验证 | 结果 |
| --- | --- | --- | --- |
| G1 环境与恢复 | 运维/消防维护 | 路由不冲突；TLS/Origin；静态产物；0008；同目录 API/worker；完整备份校验和隔离恢复；无数据直访/秘密入日志 | [ ] |
| G2 身份与权限 | 数管/消防维护 | 同一用户单位；会话过期/退出/撤权；权限拆分；伪造身份/跨单位拒绝；错误 Origin/CSRF 拒绝；缺依赖不放行 | [ ] |
| G3 内容管理 | 业务/消防维护 | 图文/视频草稿；正式宣导；发布与预约；取消/撤回可编辑；旧版本冲突；worker 权限变化/媒体缺失；正式图纸版本和员工隔离 | [ ] |
| G4 员工阅读 | 小程序/数管 | 正式手机及网络；可信会话；资讯搜索分页/宣导关联/当前图纸；媒体到期刷新、视频播放、撤回不可读；账号切换和越权 | [ ] |
| G5 人工成员发送 | 消息/业务/消防维护 | 先隔离授权小范围；真实选人和授权全员；人数核对；二次确认；立即/预约/取消；撤权/撤回/范围变化阻断；超时/重启未知不重发；正式消息跳转及人工收件 | [ ] |
| G6 天气及管理员通知 | 天气/数管通知/业务 | 现场定位；采集成功及陈旧/失败区分；预警更新/解除/过期；草稿幂等；来源/宣导失效阻断；指定管理员幂等通知；不自动全员发送 | [ ] |

建议顺序：资料确认 → 隔离环境与数据演练 → SSO/权限 → 内容及员工手机阅读 → 消息/天气分别验收 → 运维、业务共同批准上线。允许内容阅读先上线、消息保持关闭，但需明确批准的功能范围；未通过的链路继续保持未接入/阻断。

交接签字（待填写）：消防维护 ______；数管接入 ______；小程序 ______；消息接口 ______；运维 ______；业务验收 ______；实际交付版本 ______；验收日期/时区 ______；批准功能范围 ______。

## 13. 故障判断速查

| 现象 | 优先核查 | 不要这样处理 |
| --- | --- | --- |
| 管理页能开，业务 401/503 | 正式会话及 `IdentityProvider`；当前 SSO 仍未接入 | 把本机测试身份放到正式服 |
| 写入 403 | 权限、实际 Origin 与 CSRF | 关闭校验或只隐藏按钮 |
| 部署后没有本机内容 | 是否迁移批准数据；API/worker 是否使用同一正确目录与单位 | 将本机 DB 覆盖正在使用的生产库 |
| 预约不执行/延迟 | 独立 worker、心跳、当前权限/版本/媒体及阻断原因 | 重复创建任务或同时启动多套 worker |
| 天气为空或陈旧 | 地点/启用/凭据/时效/错误；`weather_invalid_response` 待排查 | 把失败当作“没有预警” |
| 发送不明/仍待处理 | 查原任务和持久幂等记录，与渠道对账 | 新提交、改版本或删除防重记录 |
| 模拟器可看而手机不可看 | 正式可达 HTTPS、微信域名、可信会话及媒体授权 | 把 `127.0.0.1` 作为手机服务地址 |
| 页面下部不可达 | 确认已部署滚动修复后的静态产物，检查实际浏览器视口 | 仅靠数据库或接口健康判断页面通过 |

## 14. 证据与历史文档导航

- 本文是 2026-12-01 交接内容的公开整理版；2026-12-02 仓库抽取边界及本次测试以[代码整理说明](repository-extraction.md)为准。
- 内部接口以[OpenAPI](openapi.json)与[后端代码](../backend/app/)为准；部署与恢复见[部署说明](standalone-delivery.md)、[运维说明](operations.md)。
- 天气、视频和人工发送说明保留当时验证范围；原始回执、截图、日志、数据库、密钥和绝对本机证据路径不进入公开仓库。历史测试数字不能当作本次执行结果。
- 需要原始历史证据时，由维护方受控核对并脱敏提供；正式 SSO、手机和真实渠道仍以目标环境验收为准。
