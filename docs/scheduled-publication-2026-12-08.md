# 预约发布与邑邑发送检查

## 现象与源码定位

预约接口 `POST /api/fire/admin/v1/articles/{id}/schedule` 只写入文章预约状态和 `publication_jobs`；200 表示预约已保存，不表示已经发布。旧版 API 没有启动预约执行循环，执行依赖单独的 `python -m app.worker`。默认 `configured_providers` 未接入真实身份；如果部署仅在 API 的 `create_app(..., Providers(identity=adapter))` 注入真实适配器，独立 worker 不会继承它，到点检查会得到 `publication_identity_unavailable`。

身份接口调用失败会保留预约并标记 `publication_identity_unavailable`，恢复后复核补执行。不能仅凭 401／403／404 判断预约人撤权，因为也可能是适配器自身凭据或服务故障；只有成功获取的身份不再属于原用户／单位或缺少发布权限，才按 `publication_permission_revoked` 终结预约。

这些是源码与隔离用例的结论。2026-12-07 附件仅证明当时 API、worker 容器均已运行，没有本次预约的到点任务状态，不能据此断言线上 worker 未启动，也不能证明当前两个进程实际使用同一身份实现或数据目录。

## 修复机制与边界

`backend/app/publication_loop.py` 随 `create_app` 的 ASGI 生命周期启动专用后台线程：立即开始首轮，以后每轮结束等待 5 秒；首轮身份请求不阻塞 API 启动或事件循环。停止 API 时发出停止信号并最多等待 5 秒；即使身份调用卡住，返回后也先检查停止信号，不能继续发布。专用线程是 daemon，不通过退出时必须等待所有任务的默认线程池运行；适配器自身仍必须设置网络超时。

循环只调用文章 `worker.run_once`，直接使用 `application.state.providers`、`settings` 和 `database`，因此与 API 使用同一个身份适配。到点仍重新检查当前用户、单位、`fire.content.publish` 权限、文章修订、预约版本与媒体。与独立 worker、多 API 进程通过现有 SQLite 租约和条件更新协作，不重复发布。使用默认 `MissingIdentity` 的进程直接跳过发布处理，不抢占租约或改写预约原因；已接入身份但暂时故障的进程仍按原逻辑记录原因并等待恢复。后台异常只记录稳定错误标识，不输出凭据或异常正文；下一轮继续尝试。

选择 API 内运行文章预约，是为了让已能登录和创建预约的 API 自带执行路径，无需另外传入管理员 Token、重新指定适配器模块或部署新的签名密钥。独立 worker 继续承担天气、管理员通知等原有职责。保存创建时权限快照、把管理员 JWT 固定在环境或后台缓存等做法无法可靠处理撤权及过期，未采用。

真实身份适配器仍须支持无浏览器请求时调用 `current_identity(subject, organization)`，并有明确的网络超时；不能依赖已过期的管理员 JWT，也不能用测试身份替代。默认 `MissingIdentity` 继续阻止未接入的操作。

## 邑邑检查结果

- 当前接口只支持上游固定接收人、人工核对后立即发送；携带 `scheduledAt` 的新预约请求返回 422，不会保存一个永远不执行的邑邑预约。
- 文章预约发布只改变文章可见性，不创建邑邑任务；实际发布后才可人工核对和确认发送。
- 核对及确认使用本次已验证的管理员登录凭据；正常续期后自动使用新 Token。核对记录有效期 5 分钟，过期需重新核对；已发送或结果未知的任务继续查原记录，不自动重发。
- 旧邑邑预约只保留兼容处理和审计；当前按请求绑定的渠道没有后台登录凭据，不为恢复旧任务缓存 Token 或安装测试发送提供器。

## 部署与核验

本次修复没有新增数据库迁移或环境变量。使用原部署流程更新 API 和 worker 的代码／镜像并重新创建相应进程，保留内容库、媒体、绑定和发送历史。若当前数据库尚未到 `0011_reader_sessions`，升级前先备份，再执行 `python -m app.cli migrate`。ASGI 服务必须启用 lifespan；Uvicorn 默认支持，不可设置 `--lifespan off`。

1. 授权管理员访问 `GET /api/fire/admin/v1/runtime`：API 启动后 `publication` 应有心跳；`recent` 仅证明循环运行，不能代替身份及任务检查。
2. 建立一条经过确认可发布的文章，预约未来的北京时间整分钟。到期前员工不可见，到期后下一轮应变为 published；队列积压或身份接口耗时会增加延迟。核对 `publishedAt` 是实际执行时刻，以及审计 `article.scheduled_publish` 只有一次。
3. 查询 `GET /api/fire/admin/v1/articles/{id}` 的 `publicationReason`：`publication_identity_unavailable` 需检查实际身份适配；`publication_permission_revoked` 需恢复合法权限后重新预约；媒体错误需修正媒体再预约。取消过的预约不能因重启重新执行。
4. 文章实际发布后打开邑邑核对，使用当前登录凭据；人工确认后核对原任务的账号回执。未确认不通知，刷新查询不发送。

本地回归在隔离 SQLite 和假邑邑上游运行，不创建线上文章或发送真实通知。服务器升级后的实际到点发布和真实送达需要按上述步骤核验。
