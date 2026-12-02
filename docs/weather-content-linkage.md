# 天气预警与资讯、固定宣导联动

实施依据：2026-12-01 实施计划 P1—P6；首页实时提示条不在首期。

## 新增契约（实施前核对）

所有接口保留现有 Envelope、CSRF 和单位隔离。

- POST /api/fire/admin/v1/weather-alerts/{alert_id}/article-draft：输入 revision；同时要求 fire.weather.review、fire.content.edit。返回 article、created。按单位、预警、来源版本唯一；只创建 news 草稿，不发布、不发送。
- GET /api/fire/admin/v1/articles/{article_id}/links：按已有内容管理权限读取来源快照及宣导状态。
- PUT /api/fire/admin/v1/articles/{article_id}/links：输入 revision、publicationVersion、noticeIds（最多20项，不重复）。仅内容编辑权限、仅草稿；成功推进 publicationVersion，不修改正文。
- GET /api/fire/admin/v1/notice-options：编辑权限；只列当前单位已发布固定宣导。
- GET /api/fire/v1/news/{article_id}/links：仅 fire.read；文章必须已发布。只给来源公开信息和已发布宣导入口；失效关联不给可跳转入口。

来源有效性错误统一为 weather_source_changed / weather_source_inactive / weather_source_unavailable；宣导失效为 weather_notice_unavailable。失败原因返回可见提示，预约执行时持久化 blocked，不自动重试。历史资讯保留，读端显示来源状态和适用时间。

## 数据与兼容

0008 增加 weather_article_links、article_notice_links；原文章表、分类及 revision/publicationVersion 不删除不重命名。关联的来源快照、配置版本、监测地点版本与操作者持久化，来源变动不自动覆盖文章。天气凭据增加 auth_type，默认 jwt，兼容 API Key；密钥仅存运行数据的私有文件，不回显。

## 验证记录

2026-12-01 状态补充：下列结构化记录保留当时快照；用户随后已完成本机地点确认，不能继续将“待定位”当作当前阻断。真实正式预警采集仍待验，最近现场错误及正式交接边界见[当前交接总说明](fire-safety-handover-and-shuguan-integration-2026-12-01.md#8-天气与地点交接)。

自动化与本机界面验证已完成，详见 weather-content-verification-2026-12-01.json：后端295项、管理端123项通过，类型检查与构建通过；小程序86项通过，另有4页原生WXML编译通过。实际微信开发者工具已读到8篇已发布资讯，详情关联请求与28F图纸正常。真实天气来源展示仍待定位授权及采集，视频播放本轮未完成真实验收。本文不声称真实天气采集、定位授权或外部投递成功。

## 本机启用与真实定位

1. 先执行一致性备份（数据库、已引用媒体、weather-secrets、固定两账号防重库），确认未执行预约，维护窗口升级至 0008_weather_content。
2. 本机启动器只在显式 -EnableWeather 时授予本机编辑身份天气查看、配置、密钥维护权限，并运行 weather-only 生命周期；不启动通知提供器。生产身份仍由可信接入授予。
3. 在已有“天气预警设置”选择 JWT 或 API Key，密钥只写、后端保存。API Key 通过 X-QW-Api-Key 请求头发送，不出现在 URL；JWT 路径继续保留。和风官方认证文档提示自 2027-01-01 起 API Key 每日请求数将受到限制，长期正式运行宜安排 JWT 凭据。
4. 管理员必须在现场点击“设置监测地点 → 获取当前位置”，由浏览器请求授权；核对候选坐标、精度和地点名称，再确认保存。只定位一次并保存为单位固定监测点，不根据 IP 猜位置，不模拟定位，不追踪人员移动。
5. 启用规则后检查真实采集状态及 weather 心跳；未配置、未定位、失败、陈旧分别展示，不把空列表解释为“无风险”。

启动命令（在现有 tools 目录执行）：

    .\startManualPreview.ps1 -EnableWeather -EnableFixedTwoSend -SkipBuild

仅在已有固定两账号本机测试入口需要保留时带 -EnableFixedTwoSend；它不等于授权本轮发送消息。本轮不创建或投递真实外部通知。

## 备份与恢复

完整目录备份支持当前 0008 及升级前 0007 格式，清单必须与实际数据库版本一致。新增关联表由 SQLite 一致性备份覆盖，API Key 私有 .key 文件按当前凭据引用进入清单。隔离恢复仍将待执行发送阻断、sending 标为 unknown、发布预约取消、天气采集关闭，不自动重放。固定两账号防重库单独一致性备份并随运行资料保存；本轮没有自动恢复或重建历史外部任务。

## 验证工具

- backend/tests/test_weather_content.py：来源版本、权限、幂等、宣导可读性、备份、正式/本机预约和临界区防重。
- backend/tests/test_local_weather_worker.py：本机限定、首轮采集、关闭后停止。
- admin-web/src/components/content/ArticleLinks.test.ts：来源状态、显式保存、失败保留。
- 项目 tests/fireWeatherContent.test.cjs：可信只读会话、参数验证、原生详情与晚到响应。
- tools/weatherContentSmoke.mjs：实际本机页面 GET-only 验证；另开隔离上下文验证生成草稿、工作台和未保存离开。隔离交互不作为真实预警或投递验收。

## 当前人工验收阻塞

2026-12-01：内置浏览器打开本机 HTTPS 页面时拒绝自签名证书（ERR_CERT_AUTHORITY_INVALID），没有自动绕过安全拦截。需用户在自己的浏览器确认本机服务证书与定位授权，再确认监测点；当前没有保存猜测坐标。天气采集显示 location_required，因此真实认证、实况与预警结果仍不能宣称通过。真实视频播放本轮未取得稳定 ready 证据，不替代既有历史验收。
