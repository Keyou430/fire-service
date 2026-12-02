# 消防小程序接入包

本目录不是完整、可直接上传的微信小程序；应合并到现有宿主，保留宿主原 AppID、原登录和其他业务。

## 包含内容

- packageFire：四个消防页面与公共样式。
- utils/fireApi.js、fireDisplay.js、fireNavigation.js：消防请求、展示及固定目标导航。
- config.js：仅含关闭的 Config.fire 示例，不可覆盖宿主的完整配置。
- app.subpackage.json：将此对象追加到宿主 app.json 的 subPackages 数组，不替换其他分包。
- host-fragments：从当前宿主抽出的消防首页/登录回跳逻辑与展示片段，不是完整首页或登录页。
- tests：隔离回归；宿主测试显式读取 host-fragments，不证明原宿主其他业务。

## 合并顺序 → 验证

1. 复制 packageFire 和三个 utils 文件到宿主对应位置，追加分包注册。→ 开发者工具可找到四个消防页面。
2. 仅合并 Config.fire 字段；默认 baseURL 与 sessionExchange 留空。→ 未配置时不请求消防服务，不回落发送业务 token。
3. 按 host-fragments/pages/index 合并消防卡片及逻辑，在已有 onShow 调用 this.loadFireCard()，将片段的 onHide/onUnload 逻辑并入既有生命周期。→ 不覆盖宿主生命周期、原首页功能或登录。WXML 片段沿用宿主的 home-command 布局与 van-icon；需使用宿主现有组件注册/共享样式。
4. 按 host-fragments/pages/login 合并消防回跳字段和分支，在原业务登录成功后进入；非消防分支继续原逻辑。→ 冷启动及返回资讯/图纸的固定目标正确，不接受任意跳转。
5. 根据数管/原业务后端实际协议实现可信服务端会话获取，通过 setFireSessionProvider(provider) 注册，返回 {origin, accessToken, expiresAt}。→ 消防专用令牌不等于原业务 token，单位/权限由消防服务端复核；换账号不能复用。仅填写 sessionExchange 不会自动实现。
6. 确认正式 HTTPS、微信合法域名与手机可达，再配置 baseURL 并联调。→ 图文/MP4/图纸、撤回、授权到期及越权全部真机验证。

fireLocalTestSession 仅为既有开发者工具 loopback 门禁，不提供任何真实会话，不允许用作正式接入。宿主完整首页样式/登录、项目配置、其他业务工具及全部原仓库历史不在本仓库。

运行隔离测试：node --test tests/*.test.cjs。WXML_COMPILER 可指定官方原生编译器；真实身份、手机和完整宿主验收另做。
