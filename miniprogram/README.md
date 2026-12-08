# 消防小程序接入包

本目录不是完整、可直接上传的微信小程序；应合并到现有宿主，保留宿主原 AppID、原登录和其他业务。

## 包含内容

- packageFire：四个消防页面与公共样式。
- utils/fireApi.js、fireDisplay.js、fireNavigation.js、fireLog.js、fireDevicePreview.js：消防请求、展示、固定目标导航及开发版只读预览授权。
- config.js：仅含关闭的 Config.fire 示例，不可覆盖宿主的完整配置。
- app.subpackage.json：将此对象追加到宿主 app.json 的 subPackages 数组，不替换其他分包。
- host-fragments：从当前宿主抽出的消防首页/登录回跳逻辑与展示片段，不是完整首页或登录页。
- tests：隔离回归；宿主测试显式读取 host-fragments，不证明原宿主其他业务。

## 合并顺序 → 验证

1. 复制 packageFire 和上述五个 utils 文件到宿主对应位置，追加分包注册。→ 开发者工具可找到四个消防页面。
2. 仅合并 Config.fire 字段；默认 baseURL 与 sessionExchange 留空。→ 未配置时不请求消防服务，不回落发送业务 token。
3. 按 host-fragments/pages/index 合并消防卡片及逻辑，在已有 onShow 调用 this.loadFireCard()，将片段的 onHide/onUnload 逻辑并入既有生命周期。→ 不覆盖宿主生命周期、原首页功能或登录。WXML 片段沿用宿主的 home-command 布局与 van-icon；需使用宿主现有组件注册/共享样式。
4. 按 host-fragments/pages/login 合并消防回跳字段和分支，在原业务登录成功后进入；非消防分支继续原逻辑。→ 冷启动及返回资讯/图纸的固定目标正确，不接受任意跳转。
5. 根据数管/原业务后端实际协议实现可信服务端会话获取，通过 setFireSessionProvider(provider) 注册，返回 {origin, accessToken, expiresAt}。→ 消防专用令牌不等于原业务 token，单位/权限由消防服务端复核；换账号不能复用。仅填写 sessionExchange 不会自动实现。
6. 将 host-fragments/project.pack-options.json 中的忽略项逐条合并到宿主已有 packOptions.ignore，不替换完整项目配置，不排除 packageFire 或 utils。→ 测试截图、文档、后端与本地工具不进入小程序包。
7. 确认正式 HTTPS、微信合法域名与手机可达，再配置 baseURL 并联调。→ 图文/MP4/图纸、撤回、授权到期及越权全部真机验证。

## 已发布文章在白大菜不可见时

宿主首页应在已有 `onShow` 中调用一次 `loadFireCard()`。进入消防专区时，在微信开发者工具的 Network 中筛选 `/api/fire/v1/`。首页资讯、全部资讯和固定宣导分别读 `daily-news`、`news`、`notices`。请使用与发布人同单位、具备 `fire.read` 的员工账号。

白大菜体验版换取阅读会话时若返回 `503 employee_reader_unconfigured`，按[员工阅读配置](../docs/employee-reader-setup.md)在实际 API 容器内检查映射路径及文件挂载。员工阅读使用短期随机会话，不需要独立签名密钥；升级后由后端执行会话表迁移，小程序响应结构不变。小程序会明确显示员工授权配置缺失；返回 `employee_unmapped` 则提示当前员工尚未关联。仅更新小程序不补齐服务器配置。

| 实际表现 | 核对位置 |
| --- | --- |
| 旧版显示“内容准备中”，没有发出员工请求 | 检查宿主发布环境的 `Config.fire.baseURL` 和启动时的 `setFireSessionProvider` 注册；新版会分别提示服务地址或员工授权缺失。仅首页卡片停在初始文字时，再核对首页生命周期。 |
| 请求返回 401 或 403 | 核对员工消防会话与读取权限。后台管理员登录与员工会话独立。 |
| 200 且业务成功，但资讯为空 | 核对服务环境、员工所属单位，以及文章是否已发布。“固定宣导”显示在专区的“日常消防注意事项”。 |

发布验收时，先发一条带图片的测试资讯，再发另一条资讯。首页应显示后一条；从“全部资讯”重开前一条，图片应仍可读取。图片授权到期后，从详情页刷新正文可取得新地址。消防数据库模型在 `backend/app/models.py`，版本化迁移在 `backend/migrations/versions/`；员工小程序通过 API 读取，不需要复制后台数据库。

fireLocalTestSession 仅为既有开发者工具 loopback 门禁，不提供任何真实会话，不允许用作正式接入。宿主完整首页样式/登录、项目配置、其他业务工具及全部原仓库历史不在本仓库。

运行隔离测试：node --test tests/*.test.cjs。WXML_COMPILER 可指定官方原生编译器；真实身份、手机和完整宿主验收另做。


## 消防诊断日志

`utils/fireLog.js` 与 `fireApi.js` 一起合并到宿主；不加载微信调试面板、不替换全局 console。默认只输出 `[fire]` 的 warn/error，正常请求仅进入最多100条的内存环形记录。同类告警30秒内只输出一次，后续次数记为 suppressed。退出小程序后不保证保留，也不会自动上传。

在受控调试代码中可调用 `setFireLogLevel('debug')` 临时查看正常请求，使用 `getFireLogs()` 获取脱敏记录、`clearFireLogs()` 清空。仅记录固定操作名、HTTP/错误码、服务端请求编号及耗时；不记录令牌、完整URL/查询、文章内容、定位坐标或原始错误对象。

业务请求保留原有错误提示与授权机制；有服务端响应时错误对象附带 requestId，没有响应时不生成伪造编号。平台生命周期和路由信息不属于消防业务日志，本模块不屏蔽微信工具自身输出。


## 开发版真机只读预览（2026.12.03）

`fireDevicePreview.js` 只在 develop 环境接收显式 `firePreviewOrigin` 和一次性 `firePreviewCode`；入口位于消防专区首页或资讯列表 onLoad。无参数时不自动连接本机服务，trial/release 忽略预览会话。服务端测试入口及启动条件见 [预览说明](../docs/device-preview.md)。

预览授权与宿主微信登录不是一套凭证。邀请码已使用/到期、会话失效时显示“需要重新扫码预览”，不再显示无效的微信登录按钮；真实业务401/403保持原登录/权限提示。相应错误码 `FIRE_PREVIEW_AUTH_REQUIRED` 进入脱敏消防日志。每个账号/设备单独生成新二维码，历史二维码不随版本交付。
