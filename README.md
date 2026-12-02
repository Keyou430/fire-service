# 消防安全专区独立服务

本仓库从既有白大菜工程中按消防边界提取，包含独立管理前端、后端、worker、数据库迁移、部署模板和小程序接入包。整理日期：2026-12-02（北京时间）。不包含原工程 Git 历史及其他业务模块。

## 目录

| 目录 | 内容 |
| --- | --- |
| [admin-web](admin-web/) | Vue 3 管理前端及组件测试，构建产物为 dist |
| [backend](backend/) | FastAPI API、SQLAlchemy/Alembic、worker 和隔离测试 |
| [deploy](deploy/) | Nginx 与 systemd 示例，目标域名、端口、目录均须确认 |
| [miniprogram](miniprogram/README.md) | 消防分包、专用工具函数、关闭配置示例及宿主接入片段；不是完整小程序 |
| [docs](docs/) | 接口、交接、部署、内容库和天气/发送说明 |
| [tools](tools/README.md) | 保留回归所需的测试辅助器和布局验证工具，非生产身份/渠道 |

交接总入口：[消防安全专区交接与数管系统接入说明](docs/fire-safety-handover-and-shuguan-integration-2026-12-01.md)。公开整理边界和差异见[代码整理说明](docs/repository-extraction.md)。

## 能力与正式接入边界

- 文章草稿、资讯/固定宣导、立即/预约发布、取消/撤回，图片/MP4 与楼层图纸历史。
- 天气凭据配置、定位确认、监测、预警生成资讯草稿及关联已发布宣导；不自动发布或向全员发送。
- 人工邑邑选人、预览确认、立即/预约及任务记录的内部流程已经实现，但真实身份、成员目录与投递提供器仍待接入。
- 数管负责可信身份和权威权限；当前默认 MissingIdentity/MissingNotifications/MissingManualYiyi，SSO 占位路由返回 503。这是安全门禁，不提供默认管理员。
- 当前迁移目标为 **0008_weather_content**。API 与单实例 worker 共用同一 FIRE_DATA_DIR；目前仅支持单主机本地 SQLite。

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

公开仓库不携带数据库、密钥、API Key、会话、真实测试账号、内部联调地址、发送防重库、原始回执、截图、日志或本机启动器。测试辅助器使用虚构账号及不可路由的 example.invalid 地址，不可作为真实发送适配。
