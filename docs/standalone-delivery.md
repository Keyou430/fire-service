# 消防前后端独立交付说明

2026-12-03 当前版本为 `2026.12.03-shuguan.2`，迁移目标为 `0009_yiyi_publications`。接入契约、数管需提供的资料和验收顺序见[当前数管接入清单](shuguan-integration-2026-12-03.md)。本说明保留部署细节；11月记录不作为最新完成声明。

原交付记录日期：2026-11-25。2026-11-27已完成六项我方缺口整改；当前状态以`pre-integration-handover-2026-11-27.md`（原工作区历史资料，未纳入公开仓库）与`owned-gap-fix-verification-2026-11-27.json`（原工作区历史资料，未纳入公开仓库）为准。用户已明确前后端独立，后续插入数管入口并对接单点登录。数管后台源码不再是本轮交付依赖。本说明覆盖独立模块和接入边界；真实SSO、生产部署和真机联调留待后续。

## 2026-12-01：部署目标为数管系统环境

用户已明确：`fire-service` 需要部署到数管系统。交付按“数管环境内独立运行的消防模块”组织，保留既有消防前后端及接口契约；数管提供菜单入口、真实身份与权限接入。不要求先在本机移动文件夹，也不因服务器部署而切回灰度内容库。

| 部分 | 数管环境中的落点 | 必须核验 |
| --- | --- | --- |
| 管理前端 | `admin-web/dist` 静态资源，由现有网关或Nginx提供 | `/admin/`及资源加载，避免与数管原管理路径冲突 |
| 后端API | `backend/app`与迁移，在独立Python环境运行 | `/healthz`、`/readyz`、权限与CSRF；配置实际 `FIRE_PUBLIC_ORIGIN` |
| 后台调度 | 单独运行 `python -m app.worker` | 与API共用 `FIRE_DATA_DIR`，观察publication心跳及预约发布执行审计 |
| 内容和媒体 | 数管服务器上的独立持久化目录 | 当前实现使用单主机本地SQLite，不配置跨主机共享库或多主机副本 |
| 数管入口与登录 | 数管菜单指向消防管理入口，后端完成真实SSO适配 | 身份、单位、权限、撤权及回调；未授权读写仍拒绝 |
| 白大菜只读 | 配置正式消防HTTPS地址及可信消防会话获取链路 | 白名单、员工只读、文章与图片实际访问；保持原业务登录 |

优先复用现有消防独立站点的同源结构。可以使用数管维护的消防子域名；若要求直接挂在数管既有域名下，需先核对 `/admin/`、`/auth/` 与现有路由是否冲突，再确定实际挂载方式，不能直接覆盖现有站点配置。

部署包仅包含必要源码、前端构建、迁移、依赖锁文件和适配后的部署配置。不要将本机 `.venv`、`node_modules`、日志、`backend/var/manual-session`、本机身份/固定两人发送工具或测试凭据作为正式服务启动入口。既有本机测试内容与正式内容是否迁移须明确；不能把测试会话或测试单位直接当成数管身份。

当前源码核对结果：正式 `configured_providers()` 的身份仍默认 `MissingIdentity`，SSO边界尚未实现真实适配。服务器能够启动、页面能够打开，均不代表用户已经可以通过数管登录。固定两账号C09测试也不代表正式成员选择或全员发送已接通。

执行目标部署前仍缺以下资料：

1. 可明确识别的数管目标环境和部署通道、操作系统/运行方式、现有反向代理与持久化位置。
2. 实际消防HTTPS域名或数管挂载路径、证书及回调登记方式。
3. 数管SSO/会话验证和权限映射协议、隔离联调账号；若验收正式邑邑发送，还需成员/绑定/接收范围及独立文章跳转协议。

现有 `deploy/*.example` 是待替换占位参数的模板，尚未在数管目标服务器应用。本次仅核对本地源码并补充部署目标，未连接或修改不明归属的服务器、未执行生产迁移或投递通知。接入资料齐全后，按下文顺序完成构建、环境部署、身份适配及目标验收。

## 交付内容

| 部分 | 源码或产物 | 运行方式 |
| --- | --- | --- |
| 管理前端 | admin-web/src，构建产物admin-web/dist | Nginx直接提供/admin/静态资源 |
| API | backend/app及requirements.lock、migrations | 独立Python环境运行FastAPI，绑定本机端口供Nginx代理 |
| 预约及既有调度 | backend/app/worker.py | 单独worker进程，使用与API相同FIRE_DATA_DIR |
| 数据 | FIRE_DATA_DIR内数据库、media、weather-secrets | 独立持久化，不在静态目录公开 |
| 数管接入 | /auth/shuguan/start、/auth/shuguan/callback及IdentityProvider | 已保留边界，真实协议稍后实现 |

前后端独立于数管，也有各自的构建／运行边界。对浏览器仍使用同一消防站点Origin，保持现有相对API路径和Cookie／CSRF机制；不额外引入跨域鉴权配置。

## 页面与代理路径

- 数管后续入口指向消防站点/admin/，例如确认域名后的https://CONFIRMED_FIRE_DOMAIN/admin/。
- Nginx的/admin/读取admin-web/dist；/api/fire/和/auth/代理到独立API。保持这些路径即可复用现有构建，不需要数管前端框架或富文本组件。
- /api/fire/及/auth/均保留外部Host和HTTPS协议信息，便于后续SSO按真实域名处理回调。入口及回调白名单由数管方登记。
- FIRE_PUBLIC_ORIGIN必须等于实际消防Origin，包含协议和非默认端口（如有），不含/admin/路径。前端写操作的Origin与后端配置须一致。
- 当前API可选托管/admin/，适合已有集成方式；独立交付使用Nginx直接提供静态资源，后端没有dist也可运行。

### 正文图片使用 COS 永久链接

1. 在消防后端的进程环境中设置 `FIRE_COS_UPLOAD_URL=https://grayscale.wygzc.cn/v1/api/cosTest/uploadImg`。该地址用于灰度环境。通过服务的凭据配置注入 `FIRE_COS_UPLOAD_TOKEN`。灰度网关不带凭据时实测返回 HTTP 200、业务码 401。前端无需填写桶名、密钥或 token。
2. 备份现有数据后，在 `backend` 目录执行 `python -m app.cli migrate`，确认 `/readyz` 就绪，重启已更新的后端及 worker，并部署本次管理前端构建。如果站点配置了图片来源限制，请允许从 `https://media.wygzc.cn` 加载图片。
3. 上传一张测试图，在浏览器 Network 中检查 `POST /api/fire/admin/v1/article-media` 的响应。`data.previewUrl` 应为网关返回的 `data.permUrl`。发布后重新打开旧文章，核对图片请求确实返回图片，并在员工端用同一篇文章复核。业务鉴权失败、HTML、缺少永久链接都会提示上传失败。

启用后，新上传的正文图片保留本地副本供备份及邑邑接口使用，员工阅读和管理后台预览使用 COS 永久地址。撤回文章会关闭文章入口，已经复制的永久图片网址仍由 COS 控制。未设置上传地址的环境继续使用本地存储。部署时保留原 `FIRE_DATA_DIR`。

已有文章可按篇补存。在使用同一数据目录与上传配置的后端环境中，执行 `python -m app.cli copy-article-image --article-id 文章编号`。命令校验已发布修订引用的本地图片，成功后输出 `copied`，再次运行会输出 `already_copied`，无需重新发布。若原文件已丢失，先从备份恢复对应图片。

### 服务器直跑时排查保存返回 HTML、图片读取 401

草稿新建、修改或关联保存失败时，管理端会在浏览器 Console 输出一条 `[fire-api]` 诊断，包含 `method`、`requestUrl`、`responseUrl`、`redirected`、`status`、`contentType`、`startedAt`、`clientRequestId`、`requestId` 和 `errorKey`。`requestUrl` 为本次请求的完整源和路径，`responseUrl` 为浏览器收到响应的最终源和路径；两者均去掉 URL 凭据、查询串和片段。没有收到响应时，`responseUrl` 留空。诊断不打印正文、Cookie、Authorization、CSRF 或响应原文。

管理端统一的 `json()` 请求序列化会将 `<`、`>`、`&` 写为标准 JSON Unicode 转义 `\u003c`、`\u003e`、`\u0026`，避免入口将富文本标签误判为请求语法。后端 JSON 解析器自动还原原字符，再执行原有长度、身份、CSRF、权限、HTML 清洗及附件归属检查。图片地址、链接参数、中文、Emoji、原有实体和字面转义序列在解析后保持一致；无需改接口、数据库或增加解码逻辑。

这项修复须重新构建并部署管理端静态文件后生效。若目标环境有额外登录适配，请在该构建源中合并 `admin-web/src/api.ts` 的序列化改动，保留适配。升级后先核对请求中正文使用 JSON 转义；带图片或链接的未登录测试请求应返回 API 的 `401 application/json`，授权保存须返回 `200 JSON`，重新打开内容一致，修改后修订号递增。

若更新后的请求仍收到拦截页，再按相同接口、方法和请求编号核对入口的正文检查规则，针对合法富文本做定向调整。API 日志只记录已经到达应用的请求；导出时须同时查成功和失败记录，不能仅凭“失败记录中没有”判断请求未到达。

若采用 FastAPI 同时提供页面和接口，先构建 `admin-web/dist`，再启动或重启 API，从该服务的 `/admin/` 进入。已有独立静态站点时，让浏览器从同一协议、主机和端口访问页面与 `/api/fire/`。API 进程的 `FIRE_PUBLIC_ORIGIN` 填浏览器地址栏的源，包含非默认端口。身份接入和各权限的配置责任见[权限映射表](shuguan-integration-2026-12-03.md)。

| 在同一标签页的 Network 中核对 | 结果与处理 |
| --- | --- |
| 保存接口返回 HTTP 200、Content-Type 为 text/html，Response 为网页 | 当前响应无法确认草稿是否写入。先按请求时间、方法及请求编号对照网关日志与 API 的 requests.jsonl，再从内容列表核对文章或修订号，避免重复新建。 |
| `GET /api/fire/admin/v1/session` | 正常返回 200 和当前单位、权限。401 表示该请求的会话未获认可。保留编辑页，从原授权入口另开标签页登录同一账号和单位，再点保存。若返回 `503 identity_not_connected`，检查真实身份提供器的接入。 |
| 新建 `POST /api/fire/admin/v1/articles` 或修改 `PUT /api/fire/admin/v1/articles/{id}` | 401 时对比该请求与 session 请求的目标站点、是否携带会话，以及响应的 `errorKey`。403 的 `permission_denied` 需要核对 `fire.content.edit`；`csrf_failed` 需要核对浏览器 Origin 和当前会话的 CSRF。409 表示状态或修订冲突，先保留修改、重新核对文章版本。 |
| `POST /api/fire/admin/v1/article-media` 成功，随后访问返回的 `previewUrl` | 正常是 200 和 `image/png`。GET 返回 401 时，核对原生图片请求能否携带同源会话。若统一登录使用 `fire_session` Cookie，其 Domain、Path、Secure、SameSite 须覆盖实际请求；若由可信网关认证，须同时处理 JSON 接口和媒体 GET。仅给 JavaScript 请求加 Bearer 不会让原生图片请求带上该头。 |
| 浏览器收到 401，但响应没有消防 API 的 JSON | 对照请求时间、请求编号与 `FIRE_DATA_DIR/logs/requests.jsonl`。先确认请求到了哪个服务，以及网关是否先返回了 401；无需复制 Cookie 或令牌值。 |

正文图片通过表单上传，草稿只保存媒体引用。编辑人员可预览本单位上传的文章附件，发布人员可审阅本单位文章当前修订引用的附件，仅有发送权限的账号通过已发布版本的限时地址看图。这样在另一台浏览器打开文章时仍能读取图片，撤回后已签发的发布地址也会失效。

历史图片加载失败时，新版管理端会在复核当前账号和单位后调用 `POST /api/fire/admin/v1/articles/{article_id}/image-preview`，以 `{ "source": "原图片地址" }` 申请本单位文章对应图片的短时备用地址。它可读取服务器保留的原图，兼容图片 GET 缺少会话及 COS 图片无法读取的情况；服务端仍验证权限、文章修订、媒体归属和原文件是否存在。备用地址五分钟后失效，仅用于浏览器显示，不写回正文；重新加载会重新申请，切换文章后的旧响应不会应用。原图缺失返回 `503 file_unavailable`，需从备份恢复，不能通过重新加载补造文件。该修复需要同时更新 API 与管理端生产构建，没有新增环境变量或数据库迁移。

视频预览采用相同的鉴权边界：新版本管理端先调用 `POST /api/fire/admin/v1/article-media/{media_id}/playback`，在核对当前会话和文章引用后取得一小时内失效的同源播放地址，随后由浏览器原生播放器发起支持 Range 的 MP4 请求。备用地址不写回正文；发布文章撤回/修订改变后立即失效。新上传视频还要求 PyAV 解码为8位 YUV420，以避免服务器能解析但常见浏览器不支持的 H.264 High 10、10位HDR或4:4:4 编码。播放器发生读取或解码错误时，管理页显示具体错误并提供重新加载；如果本地视频原文件已丢失，需恢复备份，不能仅靠重试修复。

**网关修正与验收。** 若 HTML 是管理首页，核对外部站点对 POST、PUT 的路由：原样转发 `/api/fire/` 路径、请求方法和请求体到消防 API，静态首页回退仅用于页面路径。若 HTML 是登录页，核对跳转链和会话传递，让 API 路径保留认证并返回 JSON 401；交互式登录走页面入口。若消防日志已记录该 POST 而浏览器仍收到 HTML，继续核对网关的上游地址、响应状态改写和自定义错误页。只改 Content-Type 不能修正响应体。

用已授权的测试账号新建带唯一标题的草稿。POST 成功应返回 `application/json`、`code: 200`、`data.id` 和 `status: draft`；修改同一草稿后 PUT 应返回递增的 revision。上传图片后用同一会话 GET 返回的 previewUrl，应为 200、image/png。新版编辑器可在服务端上传成功、读图失败时使用本机所选图片临时预览；保存后重新打开草稿仍须从服务器读图，才能验收跨设备可用性。在正文光标处插入 HTTPS 链接，保存并重新打开后核对链接文字与 href。

部署模板位于deploy/nginx.conf.example、deploy/fire-api.service.example、deploy/fire-worker.service.example。示例中的CONFIRMED域名、证书、端口和路径须按目标环境替换，文件尚未在生产启用。

## 构建和部署顺序

1. 在admin-web按pnpm-lock.yaml安装依赖，运行pnpm build。构建包含vue-tsc --noEmit，产物为dist；只将dist交给静态站点即可，不需要在服务器启动Vite开发服务。
2. 后端使用requirements.lock建立独立Python环境，部署backend代码和完整迁移文件。保留原有数管、白大菜及文书配置。
3. 通过进程管理器注入FIRE_DATA_DIR和FIRE_PUBLIC_ORIGIN；本服务不自动读取.env。API与worker共享同一单主机本地SQLite及不可变媒体目录。
4. 升级前停止旧API和worker、核查在途历史并完整备份；在backend执行python -m app.cli migrate。随后分别启动API与worker，再加载已核验的Nginx配置。
5. 检查/healthz、/readyz和/admin/静态资源。未接SSO时业务数据仍拒绝未授权访问；仅能加载页面不表示已完成登录。

迁移、备份、恢复及历史任务处理见[operations.md](operations.md)。本轮只提供交付物与验证，不操作目标服务器。

## 后续接入数管

按实际协议完成以下链路：数管用户点击消防入口，独立消防登录入口发起SSO，回调在消防后端验证票据并取得数管身份／权限，消防页面读取/api/fire/admin/v1/session后进入管理区。上述链路是后续接入目标，当前SSO两个入口仍返回503未接入，IdentityProvider默认MissingIdentity。

接入方需提供真实授权与兑换／会话验证能力、稳定用户和单位、权限与撤权机制、回调登记方式及隔离账号。不能仅提供JWT字段id／name就视为协议完整；不直接把原业务token冒充消防会话。具体提供器、会话、安全校验和权限映射见[数管接入契约](shuguan-integration-2026-12-03.md)。

数管源码不是本轮前置资料；后续增加入口和配置SSO时，由数管维护方按其工程实施。消防页面继续独立维护，内容、图片和预约仍只保存在本独立后端。

## 功能范围与验收

支持标题、富文本、PNG／JPEG图片、受控MP4视频及发布、预约发布、取消发布、撤回到草稿。2026-12-01增加视频上传与播放（50MiB以内、H.264/AAC、最长30分钟），后端使用Python 3.12+并安装锁定的PyAV；代理仅视频上传路径提高到51m。视频功能沿用既有媒体存储，现有备份包含MP4；当前整体版本须迁移到0009。旧的自动内容发送流程已退役；当前“邑邑发送”只允许上游固定接收名单、人工核对后立即发送，不支持逐次选人或预约发送。核对自动同步上游正式版并持久保存恢复状态，无附件时发送一条完整文字，单图片时发送正文与图片两条消息；视频通知改为正文与完整HTTPS视频网址合并一条文字，不发送视频卡片，原文章和小程序视频不变。发送记录支持原上游任务只读查询，不自动重发。指定管理员天气通知是另一条独立链路。

已有完整测试证据见`publication-verification.md`（原工作区历史资料，未纳入公开仓库）。2026-11-25当次仅修改架构交接文档和登录反向代理请求头，不修改应用源码；核对已验证源码指纹、现有dist资源、无前端挂载时的API及未接入身份行为。当前本地验证见[数管交付验证记录](shuguan-release-verification-2026-12-03.json)。目标机器未提供Nginx，本机未安装Nginx，因此未执行nginx -t；上线前由部署方替换占位参数并验证配置。实际数管SSO尚未联调，不作为本轮通过结果。


## 2026-11-26 内容源切换

活动灰度接入已取消，启动改用 tools/startStandalone.ps1；白大菜只保留独立读取契约，正式地址及可信会话未提供时保持门禁。最新运行方式、验证结果与剩余接入资料见 `independent-source-switch-2026-11-26.md`（原工作区历史资料，未纳入公开仓库）。
