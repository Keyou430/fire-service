# 数管接入契约核对（2026-12-03）

12月4日修复不改变数管SSO待接入边界；最新通知格式、预览会话修复及验收状态见[最新修复说明](release-2026-12-04.md)。

适用仓库版本 `2026.12.03-shuguan.2`（[VERSION](../VERSION)）。这是基于现有代码的接入准备，数管身份、生产部署及真实端到端联通尚未验证。原交接背景见[既有交接文档](fire-safety-handover-and-shuguan-integration-2026-12-01.md)。

本版已纳入5ec43fd修复：空白正文仅可存草稿，立即/预约发布及到点执行统一判空；纯文字或唯一合法图片/视频可发布。图纸审计保留原入口权限和单位隔离，按图纸管理权限开放floor.*查询。

## 1. 身份与权限：交付物 → 实现位置 → 验证

数管需提供正式协议及测试环境：登录入口与回调约定、票据验证和失效规则、服务间通信方式、稳定用户标识、组织权威来源、权限查询与变更撤销规则、会话生命周期及安全要求；还需提供测试账号、组织及权限样例，确认入口、回调地址和网关白名单。当前没有数管身份，不预设协议、签名算法、接口地址或默认管理员。若要使用成员目录和管理员通知，还须提供对应目录、授权范围及通知接口契约。

- [integrations.py](../backend/app/integrations.py) 中 `Identity` 定义 `subject`、`organization`、`permissions`、`permissions_version`、`csrf`；`IdentityProvider` 要求实现 `verify_session(token)` 与 `current_identity(subject, organization)`。`configured_providers(settings)` 当前未注入真实身份实现，默认 `MissingIdentity` 两方法都返回 `identity_not_connected` 503。按数管真实协议实现提供器并在该工厂接入，API 和 worker 都从此工厂取提供器。
- [main.py](../backend/app/main.py) 的 `/auth/shuguan/start` 与 `/auth/shuguan/callback` 均由 `missing_sso` 返回 503；这两个是本服务的占位路由，不是已知数管端点。依据已确认协议实现入口、回调、服务端票据校验及消防会话签发/失效；Cookie 属性及回调安全机制应与数管契约和部署环境共同确定。
- [security.py](../backend/app/security.py) 的 `current_identity` 优先读取 `fire_session` Cookie，缺失时读取 Bearer 令牌；先验会话，再按用户和组织重新获取当前身份。非 GET/HEAD/OPTIONS 请求还要求 `Origin` 等于 `FIRE_PUBLIC_ORIGIN`，且 `X-CSRF-Token` 与当前身份的 `csrf` 一致。`require_permission` / `require_any_permission` 按消防权限字符串检查；会话接口见 [api_operations.py](../backend/app/api_operations.py)。应由服务端将数管权威用户、组织及授权映射到上述字段，明确权限版本更新、撤销和跨组织隔离；不能信任客户端传入的组织或权限。具体权限按各 API 的 `require_permission` 声明逐项对照数管授权清单，不自行假设数管已有同名权限。
- 定时任务也会重新获取身份，例如 [worker.py](../backend/app/worker.py) 与 [yiyi_schedule.py](../backend/app/yiyi_schedule.py)；身份不可用、单位或权限变化时须验证阻断行为。`MissingNotifications` 同样是未接入占位；状态标记只表示提供器配置状态，不构成业务联通证明。


消防权限映射按以下最小能力逐项确认，数管角色名由数管维护方确定：

| 消防权限 | 对应能力 |
| --- | --- |
| `fire.read` | 小程序读取已发布资讯、固定宣导和当前图纸 |
| `fire.content.edit` | 文章编辑、附件上传、宣导关联 |
| `fire.content.publish` | 发布、预约发布、撤回、运行监测及审计读取 |
| `fire.content.send` | 邑邑核对、人工确认发送和本人发送记录 |
| `fire.map.manage` | 楼层图纸上传及版本维护；同时拥有发布或天气审阅的审计入口权限时，可查询图纸操作日志 |
| `fire.weather.review` | 天气监测、预警处理、运行监测及审计读取；转资讯草稿还需 `fire.content.edit` |
| `fire.weather.configure` | 定位确认和天气常规配置 |
| `fire.weather.credentials.manage` | 天气账号凭据维护，不向前端返回私钥 |

验证：在隔离环境使用数管提供的测试身份，核对登录、过期/撤销、权限版本变化、跨组织、无权限、CSRF/来源错误及预约执行时权限撤销；当前尚无条件实测。

## 2. 管理端和小程序边界

- 管理端推荐采用独立消防站点同源部署：`/admin/` 提供 [admin-web](../admin-web/) 构建产物，`/api/fire/` 和 `/auth/` 反向代理消防 API；保留正确的外部 Host 与 HTTPS 协议信息。若复用数管域名，先确认路径冲突和网关规则。`FIRE_PUBLIC_ORIGIN` 配为实际消防站点的协议、域名及必要端口，不含路径；配置由进程管理器注入，[.env.example](../backend/.env.example) 不会自动加载。代理及预览接口较长超时参考 [部署说明](standalone-delivery.md) 和 [代理模板](../deploy/nginx.conf.example)，正式值由双方确认。
- [miniprogram/README.md](../miniprogram/README.md) 的包须合并到现有宿主，保留原登录和其他业务。宿主按真实可信的服务端会话协议实现并注册 `setFireSessionProvider(provider)`，返回 `{origin, accessToken, expiresAt}`；消防专用令牌不复用原业务 token，单位与权限仍由消防服务端核验。仅填写 `sessionExchange` 不会实现换票。确认正式 HTTPS、微信合法域名和设备可达后再配置 `Config.fire.baseURL`；开发预览与 loopback 测试会话不能替代正式身份。须在完整宿主和真机核对图文、视频、图纸、授权到期和越权。

## 3. 数据和运行依赖

[config.py](../backend/app/config.py) 定义 `FIRE_DATA_DIR` 下的 `fire.db`、`media`；天气私钥在 `weather-secrets`，天气账号参数由后台管理并存数据库，详见 [weather_settings.py](../backend/app/weather_settings.py)。API 与单实例 worker 共用同一持久化目录；当前为单主机本地 SQLite。代码发布不携带内容库、媒体或天气私钥，须将数据库、媒体和天气私钥按同一维护快照受控备份和迁移，保留权限并先验证恢复；不得用本地测试库覆盖正式数据。

[0009_yiyi_publications.py](../backend/migrations/versions/0009_yiyi_publications.py) 在 0008 之后增加邑邑正式版持久绑定、阶段及中断恢复记录。部署前确认备份和迁移路径，在受控环境按[部署说明](standalone-delivery.md)执行 `python -m app.cli migrate`；[main.py](../backend/app/main.py) 的 `/readyz` 检查版本为 `0009_yiyi_publications`，通过仅说明数据库版本满足当前检查，不证明身份或外部系统已接通。天气还需由授权管理员在后台配置真实账号和私钥；缺少外部资料时保持未接入。

## 4. 邑邑：同步、人工核对、发送

[configured_yiyi](../backend/app/yiyi_fixed.py) 使用 `FIRE_YIYI_CONFIG_FILE` 加载上游及单位规则，已提供不含凭据的[灰度配置](../deploy/yiyi-config.grayscale.json)。用户于 2026-12-07 确认上游为灰度域名，业务 JWT 为当前管理员登录 Token；新版在身份、权限和 CSRF 校验后按请求绑定当前凭据，不再读取 `FIRE_YIYI_TOKEN`。`organization: null` 使用服务端已核实的当前单位。接收名单继续由上游 `fire.module.yiyi-accts` 固定配置，须由维护方确认覆盖范围。

登录适配、具体配置缺项和容器内 `check-yiyi` 检查见[邑邑服务端配置](yiyi-server-setup.md)。`create_app` 在仅注入身份时会加载未指定的邑邑渠道；显式禁用或自定义渠道保持原样。只有本次通过原身份提供器核验的会话凭据可以转交固定上游，任意请求头不能覆盖它。

[自动同步](yiyi-automatic-publication.md) 在核对时创建或复用上游内容，保存、读回、发布并核验，持久记录绑定；同步本身不发送通知。人工核对内容，并由上游维护方确认固定名单后，仅可确认立即发送；[yiyi_configured_service.py](../backend/app/yiyi_configured_service.py) 明确拒绝选人、全员选择和预约请求。部署切换时须排查并禁用旧的自动发送 worker 及本机测试启动器，防止旧任务重复投递；当前 [worker.py](../backend/app/worker.py) 仍保留 `manual-yiyi` 历史调度入口，[yiyi_schedule.py](../backend/app/yiyi_schedule.py) 会重新核验目录与原确认快照，当前固定名单提供器不提供该目录能力。上线前核查遗留预约，不能为恢复旧预约而接回测试提供器；正常文章预约发布、天气采集和管理员通知按各自授权独立运行。

[文字与可选单附件规则](yiyi-two-message-format.md)：发布与邑邑发送均允许纯文字，无附件时一条标题和完整正文；有附件时第二条为唯一图片或视频附件。原位置使用提示，视频按现有上游协议是链接卡片；多附件仍阻止核对。用户于 2026-12-03 确认本次图片两条消息符合要求；这是用户反馈，本次文档核对未亲眼验收，也不代表视频通过或所有客户端送达已验证。

## 5. 接入实施顺序 → 验证

1. 数管维护方交付SSO/会话协议、隔离账号、权威组织及8项权限映射；消防侧实现IdentityProvider和登录/回调。→ 正式登录、退出/过期、撤权、CSRF和跨组织隔离通过，未接协议时保持503门禁。
2. 部署方确认域名、端口、网关、回调白名单和持久目录，替换deploy模板参数并共用API/worker环境。→ HTTPS、/admin/及同源API可达，/healthz和迁移后的/readyz通过。
3. 宿主维护方按小程序README合并分包、可信消防会话及域名。→ 原登录和非消防业务保持正常，账号切换、资讯/图纸回跳及Android/iOS媒体读取通过。
4. 部署方在维护窗口迁移内容库同快照、媒体和天气凭据目录，保留发送历史/防重/恢复状态；业务方确认测试接收范围。→ 恢复演练和下表目标环境项目完成，真实通知只向获准测试名单验收。

## 6. 接入验收表

### 灰度站草稿、图片与链接

新建草稿的保存结果无法确认时，管理页会尝试在当前标签页暂存本次提交的标题、摘要、分类和正文（含已上传附件引用）。看到“已暂存本次提交”后，可用同一单位、同一账号在原标签页刷新，点“恢复本地草稿”。关掉标签页可能丢失副本；看到“浏览器暂存失败”时请保留页面并复制正文。已有文章仍按服务器修订号保存。

前后端需一同更新，建议先更新 API 再更新前端静态文件。新版前端为同一新稿的人工重试复用 `Idempotency-Key`。新版 API 对同一账号、单位和创建编号只创建一篇文章；原稿已变动时返回 409，编辑人员可从内容列表打开原稿核对。本地恢复本身不会提交请求或发布文章。

1. 保留灰度站已有的数管登录适配，更新消防管理前端和 API。用本单位具有 `fire.content.edit` 的测试账号新建草稿，插入一张 PNG 和一个 HTTPS 正文链接。保存后从内容列表重开，核对标题、图片和预览链接。修改标题再保存一次，核对修订从 r1 变成 r2。
2. 若提示“网站拦截页”，请编辑人员保留编辑页，点“核对内容列表”查看文章与修订号，再将整条提示发给维护人员。提示含请求开始时间（UTC，北京时间加八小时）、方法、接口和客户端编号。新建请求为 `POST /api/fire/admin/v1/articles`。仅凭 HTTP 200 和拦截页文案无法确定具体防护规则。
3. 维护人员先在消防数据目录的 `logs/requests.jsonl` 中查 `clientRequestId`。有匹配时，用同条记录的 `status`、`errorKey`（如有）和服务端 `requestId` 核对处理结果。没有匹配时，按时间、方法和接口查入口访问或防护事件，确认是否转发、是否命中规则及事件编号。旧版服务、未转发客户端编号或日志缺失也会导致查不到记录。
4. 若收到 JSON `login_required`，保留编辑页，在新标签页从原数管入口登录同一账号、同一单位，再回编辑页保存。若只有图片失败，查看 `GET /api/fire/admin/v1/article-media/{media_id}`；可读 PNG 应返回 HTTP 200 且类型为 `image/png`。

| 项目 | 已有本地覆盖或历史证据 | 尚待实测 |
| --- | --- | --- |
| 身份与权限 | 默认缺失提供器和 SSO 占位拒绝接入；代码包含权限及 CSRF 检查 | 数管真实登录、会话、权限映射、撤销和跨组织隔离 |
| 管理端反代 | 有静态资源、反代和同源部署模板 | 数管网关路由、正式 HTTPS、回调和白名单 |
| 小程序 | 有隔离接入及测试说明 | 完整宿主换票、微信域名、真机媒体及权限 |
| 数据及 0009 | 有迁移脚本、就绪检查和备份说明 | 目标环境迁移、同快照恢复演练及天气外部连接 |
| 邑邑 | [历史记录](yiyi-automatic-publication.md)列有假上游测试和既有测试内容的同步读回；用户确认本次图片两条消息 | 数管环境实际名单、授权后的发送及客户端结果；视频和完整送达未确认 |
| 通知与成员目录 | 缺省通知提供器关闭 | 数管真实目录、接收范围和通知接口 |

历史渠道记录不等同本次重新发送。本轮本地测试、迁移及契约验证见[交付验证记录](shuguan-release-verification-2026-12-03.json)，均使用隔离测试数据；没有启动业务服务、改动现有内容库或触发真实通知。目标数管登录、网关部署和小程序真机链路仍待联调。
