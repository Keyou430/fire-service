# 测试辅助工具边界

本目录仅保留现有回归所需辅助代码，生产 app.main 和 app.worker 不安装这些本机身份/测试发送路由。

- localFixedYiyiTest.py / localFixedYiyiSchedule.py：固定两成员流程的隔离测试辅助器；公开版本已替换为 test-member-a / test-member-b 与 https://upstream.example.invalid，不含真实账号或真实渠道。backend/tests 使用 MockTransport，不发送消息。
- localPublicationWorker.py / localWeatherWorker.py：本机生命周期测试辅助器，不替代生产 worker。
- weatherScrollSmoke.mjs：天气页面 7 种视口的隔离接口布局测试；默认静态页面取自 https://127.0.0.1:8766，所有管理接口被本地 fixture 接管，非 GET/HEAD 请求拒绝。它依赖已运行的本机静态页面和单独可用的 Playwright，不会自动启动服务。

布局测试可用 FIRE_PERF_PLAYWRIGHT 指定 Playwright 模块位置、FIRE_CHROME_EXECUTABLE 指定浏览器路径、FIRE_SCROLL_OUTPUT 指定全新证据目录；不提供浏览器路径时使用 Playwright 自带 Chromium。按明确安排在受控本机运行，不连接生产。

原有真实灰度联调、生产登录取票、浏览器会话启动、固定真实账号发送和个人微信连接脚本不纳入公开交付。公开工具不能作为正式 SSO 或真实渠道适配。

## 顶部导航及工作区交互回归

uiInteractionsSmoke.mjs 直接读取 admin-web/dist，拦截并本地提供全部静态文件和API响应；禁止非读取请求，不启动服务，不需要真实身份或内容库。覆盖顶部标签、属性折叠、手风琴、菜单Esc/焦点、分栏、拖拽/触屏取消、响应式与减少动画。

使用前构建管理端，通过 FIRE_PERF_PLAYWRIGHT 指定可用Playwright模块、FIRE_CHROME_EXECUTABLE 可选指定浏览器、FIRE_INTERACTION_OUTPUT 指定全新证据目录，然后在仓库根目录运行 node tools/uiInteractionsSmoke.mjs。输出 result.json 和截图；仅隔离前端验证，不表示正式SSO/微信手机/渠道验收。


## 内网真实发布测试（不接入正式身份）

`lanPublicationLab.py` + `lanPublicationProxy.mjs` 是必须显式启用的独立测试入口，不由生产 `app.main` 或 worker 装载。它使用用户本机 AppData 下的新测试库、有有效期的随机分享链接和独立浏览器会话；保留业务权限、Origin、CSRF 校验，不提供正式账号，不连接真实消息提供器。支持真实保存、立即发布与撤回；预约发布/发送不在本轮范围。

操作及验证边界见 `docs/lan-publication-test-2026-12-02.md`。实际链接和测试数据仅存在本机运行目录，不得提交。随运行目录生成的防火墙脚本需要管理员批准，且只放行指定 Node 程序、内网地址/子网与测试端口，不会关闭防火墙。


## 日志与审计回归

`loggingSmoke.mjs` 仅允许对显式的独立内网发布测试环境进行写入验收。设置 `FIRE_LAB_CONFIG` 为本机私有测试 config.json，`FIRE_PERF_PLAYWRIGHT` 为已安装 Playwright 路径，`FIRE_CHROME_EXECUTABLE` 可选指定 Chrome，再运行 `node tools/loggingSmoke.mjs`。脚本会在测试库创建、发布并撤回验收文章，检查“运行监测 → 操作审计日志”和失败请求编号；不会访问正式库，不输出分享凭证。详细边界见 `docs/logging-design-2026-12-02.md`。


## 显式开发版真机只读服务

`localDevicePreview.py` 作为开发测试工具交付，不由生产 `app.main` 或 worker 装载。必须明确选择已有测试数据目录、组织、LAN地址、端口和有效期；不会创建空库或自动发布内容。仅本机控制端可生成一次性邀请码；手机只获 `fire.read`，管理/写接口关闭。无持久化会话，重启即失效。使用说明见 [真机预览说明](../docs/device-preview.md)；本仓库不提供个人电脑绝对路径、真实二维码或固定授权凭据。


## 最新邑邑契约的隔离浏览器检查

`yiyiContractSmoke.mjs` 只读取管理端dist，拦截所有浏览器请求并返回虚构数据，不启动API或连接真实渠道。设置 `FIRE_PERF_PLAYWRIGHT`、可选 `FIRE_CHROME_EXECUTABLE` 和全新的 `FIRE_YIYI_SMOKE_OUTPUT` 证据目录后运行 `node tools/yiyiContractSmoke.mjs`。它校验固定接收人、未知人数、精确预览/确认字段、部分成功提示及只读本地查询，任何外部请求或额外发送都会失败。

`localFixedYiyiTest.py` 等旧本机辅助器保留为历史隔离回归输入，不是最新正式适配器，不从当前管理工作区启用。最新接入必须走 `yiyi_fixed.py` 的环境变量JWT和可信已发布版本绑定，说明见 `docs/yiyi-latest-adaptation-2026-12-03.md`。

## 数管交付打包

`prepareShuguanRelease.py` 仅使用 Python 标准库及 Git，不安装依赖、不启动服务、不读取内容库。先完成后端/小程序回归和 `admin-web` 的 `pnpm test`、`pnpm build`，再在仓库根目录运行：

```powershell
python tools/prepareShuguanRelease.py --output "D:/消安小程序/交付/消防安全专区-数管接入-全新批次"
```

输出源码和管理端静态两个 ZIP、逐文件 `manifest.json`、包级 `SHA256SUMS` 及交付说明。源码使用当前 Git 工作区清单（包含未提交及新建文件），排除依赖、构建缓存、运行目录、数据库、私有配置和凭据；静态包仅允许浏览器资源，不含源映射。目标必须是仓库之外的新目录，重复目录报错，失败可能留下部分新包，须核查后另选新目录。打包不代表测试通过或数管已接通，先查看[本次验证](../docs/shuguan-release-verification-2026-12-03.json)与[接入清单](../docs/shuguan-integration-2026-12-03.md)。
