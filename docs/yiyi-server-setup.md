# 邑邑服务端配置与登录适配

管理页先调用 `GET /api/fire/admin/v1/manual-yiyi/capabilities` 检查渠道是否启用。提示配置缺失时，尚未调用真正的邑邑发送接口，不能据此判断业务 JWT 已过期或上游拒绝。

## 启动修复

`create_app(settings, Providers(identity=adapter))` 现在保留传入的登录适配器，并为未指定的邑邑渠道加载服务端配置。此前只注入身份会使邑邑渠道退回未配置状态。

明确传入的自定义邑邑提供器保持原样。若环境有意禁用发送，使用 `Providers(identity=adapter, manual_yiyi=MissingConfiguredYiyi())`；本地内网发布测试与手机只读预览工具仍明确禁用。

用户已确认：邑邑业务 JWT 就是当前管理员登录 Token，上游为 `https://grayscale.wygzc.cn`。管理员请求先通过原身份提供器的会话校验、当前权限和写操作 CSRF 检查，再将本次已经验证的 Cookie/Bearer 登录凭据作为上游 `token` 请求头。任意 `token` 请求头不能覆盖该凭据，身份或单位不一致时拒绝转发。

邑邑不需要独立签名密钥，也不再读取或要求 `FIRE_YIYI_TOKEN`。每次请求创建独立客户端，使用当前登录凭据；登录系统续期或重新登录后，下次请求立即使用新的 Token，无需修改环境或重启服务。过期登录由原身份校验拒绝；若请求过程中上游拒绝凭据，显示实际认证诊断，不自动刷新并重发通知。

当前 Token 不写入 JSON、数据库或全局渠道，也不返回给前端。核对与任务查询使用用户、单位和上游范围的稳定上下文指纹，同一用户正常续期后可查询原任务；换账号、单位、撤权及来源变化仍受原有检查约束。没有管理员请求上下文的后台任务不能借此自动发送。

## 配置文件与环境变量

API 容器进程需要：

```text
FIRE_YIYI_CONFIG_FILE=/run/secrets/fire-yiyi-config.json
```

可直接上传的灰度配置文件已提供：`deploy/yiyi-config.grayscale.json`，内容如下：

```json
{
  "origin": "https://grayscale.wygzc.cn",
  "organization": null,
  "bindings": []
}
```

`origin` 仅填协议、域名及可选端口，不带 `/v1/api`、结尾斜杠、查询或 URL 凭据。`organization: null` 表示使用服务端已验证的当前管理员单位，不能由客户端请求指定单位；此模式的 `bindings` 必须为空，正式绑定由正常同步流程在本单位持久保存。若部署必须限制单个单位，可把 `organization` 改为经核实的单位编号字符串，其他单位会被拒绝。JSON 中不允许 `token` 或 `tokenFile`。

独立 Compose 模板为 `deploy/compose.yiyi.override.yaml.example`，只要求挂载配置文件，不依赖员工阅读配置或环境 Token。

Compose 可在现有 API 服务中合并以下片段，保留已有镜像、数据卷、登录适配及其他配置：

```yaml
services:
  api:
    environment:
      FIRE_YIYI_CONFIG_FILE: /run/secrets/fire-yiyi-config.json
    volumes:
      - ${FIRE_YIYI_CONFIG_HOST:?请指定主机配置文件}:/run/secrets/fire-yiyi-config.json:ro
```

`FIRE_YIYI_CONFIG_HOST` 是服务器上所提供灰度配置文件的绝对路径，`FIRE_YIYI_CONFIG_FILE` 是容器内路径。Compose `.env` 中写路径不等于已传入容器；需由 `environment` 或实际 `env_file` 注入。升级代码和修改路径后，按既有部署流程重建镜像并重新创建 API 容器；只执行 `restart` 不会更新容器环境。后续正常登录 Token 更新无需重启或修改部署配置。

## 容器内只读检查

更新包含本次修复的 API 镜像后，按日志中的容器名执行：

```sh
docker exec fire-service-api-1 python -m app.cli check-yiyi
```

检查不读取业务数据库、不访问上游、不发送消息，也不输出 JWT、配置文件路径、单位值或凭据指纹。成功退出 0，输出 `configured: true`、历史绑定数量及 `credentialSource: "current_session"`；不要求运行检查命令时存在管理员登录。失败退出 1，输出以下 `reason` 之一：

| reason | 处理 |
| --- | --- |
| config_path_missing | 在 API 容器设置 `FIRE_YIYI_CONFIG_FILE` |
| config_unreadable | 核对文件挂载、容器内路径和读取权限 |
| config_invalid_json | 修正 UTF-8 JSON 格式 |
| config_invalid_schema | 仅保留 `origin`、`organization`、`bindings` 三个字段 |
| origin_invalid | 修正 HTTPS 源地址 |
| bindings_invalid | 核对单位、绑定数组和历史条目的版本、重复项及单位一致性 |

成功只代表配置可加载，`scope` 为 `configuration_only`；实际管理员会话及上游授权仍须单独验收。若管理页仍提示必须配置 `FIRE_YIYI_TOKEN`，说明该请求仍命中了旧代码或旧进程，应核对实际 API 镜像与部署入口。若适配器主动传入禁用提供器，需确认后调整这处明确的禁用配置。

## 验收

1. 有 `fire.content.send` 权限的管理员打开邑邑弹窗，capabilities 返回 `available: true`。无发送权限的账号仍不可发送。
2. 点击“同步并核对发送内容”，核对当前正式版。同步本身不通知；若上游拒绝认证，按返回的 HTTP/业务码及脱敏诊断核对当前登录的权限和有效期。登录失效时先通过原入口恢复登录；未确认的核对可重新核对，已提交或结果未知的发送必须查询原任务。
3. 人工核对内容和上游配置的接收名单后，才确认立即发送。发送结果应核对 `notifyOk`、`notifyFail`；超时或部分成功不自动重试，不换幂等键重发。
4. 原登录系统正常续期或重新登录后，核对下一次请求使用新凭据；两个不同管理员并发操作时，凭据和单位均应隔离，原任务仍受创建人及单位限制。

邑邑配置本身不需要数据库迁移；若同时升级包含随机员工会话的服务版本，仍须按员工阅读说明执行 `0011_reader_sessions` 增量迁移。更新前保留数据目录、既有同步绑定和发送幂等历史。本地回归使用假上游，不代表目标环境真实通知已经送达。
