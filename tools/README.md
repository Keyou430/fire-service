# 测试辅助工具边界

本目录仅保留现有回归所需辅助代码，生产 app.main 和 app.worker 不安装这些本机身份/测试发送路由。

- localFixedYiyiTest.py / localFixedYiyiSchedule.py：固定两成员流程的隔离测试辅助器；公开版本已替换为 test-member-a / test-member-b 与 https://upstream.example.invalid，不含真实账号或真实渠道。backend/tests 使用 MockTransport，不发送消息。
- localPublicationWorker.py / localWeatherWorker.py：本机生命周期测试辅助器，不替代生产 worker。
- weatherScrollSmoke.mjs：天气页面 7 种视口的隔离接口布局测试；默认静态页面取自 https://127.0.0.1:8766，所有管理接口被本地 fixture 接管，非 GET/HEAD 请求拒绝。它依赖已运行的本机静态页面和单独可用的 Playwright，不会自动启动服务。

布局测试可用 FIRE_PERF_PLAYWRIGHT 指定 Playwright 模块位置、FIRE_CHROME_EXECUTABLE 指定浏览器路径、FIRE_SCROLL_OUTPUT 指定全新证据目录；不提供浏览器路径时使用 Playwright 自带 Chromium。按明确安排在受控本机运行，不连接生产。

原有真实灰度联调、登录取票、浏览器会话启动、固定真实账号发送和微信连接脚本不纳入公开交付。公开工具不能作为正式 SSO 或真实渠道适配。
