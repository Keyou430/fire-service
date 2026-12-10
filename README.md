# 消防安全专区独立服务

本仓库从既有白大菜工程中按消防边界提取，包含独立管理前端、后端、worker、数据库迁移、部署模板和小程序接入包。整理日期：2026-12-03（北京时间）。不包含原工程 Git 历史及其他业务模块。

**当前数管接入候选版：2026.12.03-shuguan.2**（见 `VERSION`）。[邑邑接口契约](docs/contracts/yiyi-notification-2026-12-02.md) · [文字与图片排版](docs/yiyi-two-message-format.md) · [视频普通网址通知](docs/yiyi-video-text-link.md)。[最新修复说明](docs/release-2026-12-04.md) · [12月3日交付快照](docs/release-2026-12-03.md) · [变更记录](CHANGELOG.md)。此版本是代码交付候选，不代表正式部署或微信真机验收；Git 提交/推送需另行执行。

## 目录

| 目录 | 内容 |
| --- | --- |
| [admin-web](admin-web/) | Vue 3 管理前端及组件测试，构建产物为 dist |
| [backend](backend/) | FastAPI API、SQLAlchemy/Alembic、worker 和隔离测试 |
| [deploy](deploy/) | CI 运行参数、Nginx 与 systemd 示例，目标域名、端口、目录均须确认 |
| [miniprogram](miniprogram/README.md) | 消防分包、专用工具函数、关闭配置示例及宿主接入片段；不是完整小程序 |
| [docs](docs/) | 接口、交接、部署、内容库和天气/发送说明 |
| [tools](tools/README.md) | 保留回归所需的测试辅助器和布局验证工具，非生产身份/渠道 |

数管接入入口：[当前接入契约与验收清单](docs/shuguan-integration-2026-12-03.md)。数管所需资料：[独立前后端接入资料、资源与验收清单](docs/shuguan-system-requirements-2026-12-04.md)。白大菜体验版读取授权及容器检查见[员工阅读配置](docs/employee-reader-setup.md)。历史交接背景：[消防安全专区交接说明](docs/fire-safety-handover-and-shuguan-integration-2026-12-01.md)。公开整理边界和差异见[代码整理说明](docs/repository-extraction.md)。

内容库的并发发布、版本和媒体引用完整性检查见[内容数据库设计排查](docs/content-database-audit-2026-12-08.md)。新版后端可运行 `python -m app.cli check-content-db` 进行只读检查，不会创建空库或修改内容。

员工阅读使用五分钟随机会话，不需要独立签名密钥；邑邑使用上游已有业务 JWT，也不要求新增签名密钥。升级到随机会话版须先备份原数据，执行 `python -m app.cli migrate` 至 `0011_reader_sessions`，再启动新版 API；仅新增会话表，不替换既有内容和发送历史。员工阅读与邑邑各自的 Compose 覆盖模板见 `deploy/compose.employee-reader.override.yaml.example` 和 `deploy/compose.yiyi.override.yaml.example`。

邑邑灰度配置文件已提供：[yiyi-config.grayscale.json](deploy/yiyi-config.grayscale.json)。新版每次使用已通过原身份校验的当前管理员登录 Token，不再要求把会过期的 JWT 配置为 `FIRE_YIYI_TOKEN`；单位默认取当前已验证身份，凭据不写入配置或数据库。登录恢复/续期后下次请求自动使用新凭据，发送请求不自动重试。

## 能力与正式接入边界

- 文章草稿、资讯/固定宣导、立即/预约发布、取消/撤回；发布正文须有可见文字或一个图片/MP4附件（二选一），允许纯文字，空白正文仅能保存草稿；楼层图纸历史不受附件数量限制。
- API 启动后每 5 秒执行文章预约，使用同一套权威身份适配和数据库；独立 worker 通过同一数据库租约协作。重启会复核补执行已到期预约，不依赖浏览器在线。排查和上线核验见[预约发布与邑邑检查](docs/scheduled-publication-2026-12-08.md)。
- 操作审计按本单位和当前权限过滤；拥有发布或天气审阅入口权限且具备图纸管理权限时，可查询图纸上传和切换当前图的记录。
- 天气凭据配置、定位确认、监测、预警生成资讯草稿及关联已发布宣导；不自动发布或向全员发送。
- 邑邑通知按最新文档使用上游后端配置接收人、人工核对后立即发送；界面不再选人/全员或预约发送。服务端JWT和授权单位缺失时关闭发送；核对时自动同步并核验上游正式版，无需逐篇配置绑定。2026-12-03图片两条消息已有用户收件确认，数管目标环境与视频仍待验收。
- 数管负责可信身份和权威权限；当前默认 MissingIdentity/MissingNotifications/MissingManualYiyi，SSO 占位路由返回 503。这是安全门禁，不提供默认管理员。
- 当前迁移目标为 **0011_reader_sessions**。API 与单实例 worker 共用同一 FIRE_DATA_DIR；目前仅支持单主机本地 SQLite。

## CI/CD 镜像与部署

已按公司 `test/cicd` 的默认消费示例接入 `python-service@1.1.61`，启用 Compose 部署和发布说明。`main` / `dev` 分支先执行 Sonar 静态扫描，通过质量门禁后将管理端与后端打为同一镜像并推送 Harbor；`dev` 自动部署测试环境，`main` 的正式部署需手动执行，成功后生成发布说明。Harbor、SSH 和业务运行参数通过 GitLab CI/CD Variables 提供，完整清单、持久化和验证步骤见 [GitLab CI/CD 部署说明](docs/gitlab-cicd.md)。

## 构建与验证

后端要求 Python 3.12+，按锁文件创建自己的环境。以下命令在 backend 目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pytest
```

管理端在 admin-web 目录执行（版本以 package.json/pnpm-lock.yaml 为准）：

```powershell
pnpm install --frozen-lockfile
pnpm test
pnpm build
```

小程序隔离回归在 miniprogram 目录执行：

```powershell
node --test tests/*.test.cjs
```

原生 WXML 编译可通过 WXML_COMPILER 显式指定官方开发者工具的编译器；未提供时该项跳过，不代表真机通过。宿主页面相关测试仅执行本仓库提取的消防片段，不代表完整原小程序已回归。

## 部署与数据

在受控进程环境注入 FIRE_DATA_DIR 和 FIRE_PUBLIC_ORIGIN；后端不自动加载 .env。确认配置并先执行 python -m app.cli migrate，再独立运行 API 与 python -m app.worker。管理前端部署 admin-web/dist，不启动 Vite 开发服务。完整步骤见[部署说明](docs/standalone-delivery.md)与[运行恢复](docs/operations.md)。

**代码提交不包含内容库，也不自动迁移本机文章。** 数据库、media 和 weather-secrets 须受控备份/迁移，后续代码升级不得覆盖生产数据。首次真实组织映射、SSO、微信域名/可信会话、手机验收和真实消息渠道仍须另行完成。

公开仓库不携带数据库、密钥、API Key、会话、真实测试账号、内部联调地址、发送防重库、原始回执、截图、日志或个人电脑启动器。测试辅助器使用虚构账号及不可路由的 example.invalid 地址，不可作为真实发送适配。

邑邑核对已接入自动同步：新文章创建上游内容，重新发布复用已知上游ID，核验后的绑定与阶段记录保存在内容库，不再逐篇修改配置。升级先备份，再执行 `python -m app.cli migrate`；详见 [自动同步与核验](docs/yiyi-automatic-publication.md)。同步不触发通知，仍须另行确认发送。

发布与邑邑发送均不要求附件：无附件时发送一条完整文字，有一个图片或视频附件时发送两条消息；原媒体位置显示（如图）/（见视频），多附件仍拒绝。详见 [文字与可选单附件排版](docs/yiyi-two-message-format.md)。原文章富文本保持不变。

## 数管交付

先按[接入契约与验收清单](docs/shuguan-integration-2026-12-03.md)确认身份、组织、权限、网关和小程序会话；最新回归结果见[交付验证记录](docs/shuguan-release-verification-2026-12-03.json)。在管理端生产构建后，可运行 `python tools/prepareShuguanRelease.py --output "D:/消安小程序/交付/消防安全专区-数管接入-全新批次"`，生成当前工作区源码包、静态包和 SHA-256 清单。输出目录须不存在；[工具说明](tools/README.md)列出边界。
