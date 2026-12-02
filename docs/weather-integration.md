# 管理员定位与外部天气接入

日期：2026-11-24。依据用户“执行”，采用管理员主动获取定位、确认后保存大厦固定监测地点的方案。沿用FastAPI、SQLAlchemy、SQLite和Vue3，不修改原小程序。

## 实施与成功标准

1. 管理员主动授权浏览器定位，核对名称和WGS84坐标后明确保存；可手动输入。定位拒绝、超时或未保存，不改变服务器原配置。源权限 fire.weather.configure 控制配置，fire.weather.review 控制读取。
2. 每单位一个固定监测点，配置用版本比较防止覆盖。保存人、时间、定位来源、精度与采集时间留存；任何重新确认使旧配置的待发批准失效，旧预警历史保留。后台不跟踪管理员移动。
3. 实现和风天气当前官方经纬度接口与Ed25519 JWT认证。服务器配置API Host、凭据ID、开发者ID、项目ID、私钥文件；不包含真实凭据，不向未知主机请求。
4. worker按固定点周期获取实况及正式预警。两个请求分别记录成功/故障；失败保留上次数据并标记陈旧。只有完整且校验通过的预警响应才处理缺失、更新、取消；按源ID、源时间、内容摘要与本地版本去重，不用轮询时间产生新版本。
5. 初始关注中国内地明确火险类别1025、1026、1041、1077、1084；其他类别必须由维护人员通过服务端配置扩展，不以湿度或高温阈值自行宣布火灾。归因信息随实况及预警显示。
6. 预警只进入管理员列表和数管通知outbox，不创建资讯或全员任务；全员仍须源权限、明确批准及当前地点/新鲜预警数据复核。数管真实协议未提供，outbox不等于通知送达。
7. 统一验证：定位/手动输入与失败保留、权限/CSRF/单位隔离/并发配置、供应方契约和故障/生命周期/去重、切点在途结果丢弃与旧任务阻断、迁移/备份、前端类型/构建和定位交互测试；核对原业务文件指纹。无真实账号时只能验证隔离HTTP契约，真实天气与数管联调仍待资料。

## 官方契约（2026-11-24读取）

- 实况：GET /weather/v1/current/{latitude}/{longitude}，validTime、condition、temperature、humidity、wind，metadata.attributions必须同数据显示。
- 正式预警：GET /weatheralert/v1/current/{latitude}/{longitude}，metadata.zeroResult、alerts、id、issuedTime、messageType.code/supersedes、eventType、effectiveTime、expireTime。按查询坐标适配，无需从发布机构名称猜影响区。
- 预警alert/update/cancel及supersedes对应独立消息ID。有效完整响应不再返回的预警失效；故障与不完整响应不作此推断。已失效同ID不因滞后响应复活。
- 坐标路径经纬度保留两位，原定位保留最多六位；界面显示查询网格并提示定位精度。浏览器定位须HTTPS或受信任本机环境；手填必须为WGS84。
- JWT：alg=EdDSA、kid=凭据ID，iss=开发者ID、sub=项目ID，iat向前30秒、exp短效。私钥仅服务器受控文件。

参考：
- https://dev.qweather.com/docs/api/weather/weather-current/
- https://dev.qweather.com/docs/api/warning/weather-alert/
- https://dev.qweather.com/docs/api/warning/alert-guide/
- https://dev.qweather.com/docs/api/warning/alert-changes/
- https://dev.qweather.com/docs/api/warning/alert-events/
- https://dev.qweather.com/docs/configuration/authentication/
- https://www.w3.org/TR/geolocation/

## 本轮验证结果

- 后端60项通过；最终相关复核35项通过。保留一条既有Starlette TestClient/httpx弃用提示。
- 管理端9项测试、vue-tsc类型检查及生产构建通过。
- 浏览器6步隔离烟测通过：不自动定位、拒绝/超时保留、成功定位取消不保存、手填确认保存、浏览器精度/时间保存、无权限隐藏入口。没有启动前端开发服务或连接真实数管/天气账号。
- 原业务1390个文件指纹一致；旧0001迁移、原始Word及历史性能报告校验不变。证据见verification.json及weather-location-scope-audit.json。
- 真实天气账号、数管通知/权限、现场坐标、目标服务器及原有性能超标仍待联调验收。

## 当前配置来源变更（2026-11-24）

天气配置已统一迁往后台，本文早期FIRE_QWEATHER环境变量配置步骤由[天气后台配置说明](weather-admin-settings.md)替代。新版本迁移至0003后默认关闭；由授权维护人员在后台核对录入账号/私钥，再保存规则并启用。真实账号与数管联调的待办边界不变。
