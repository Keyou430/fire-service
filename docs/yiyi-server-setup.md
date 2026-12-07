# 邑邑服务端配置与登录适配

管理页先调用 `GET /api/fire/admin/v1/manual-yiyi/capabilities` 检查渠道是否启用。提示配置缺失时，尚未调用真正的邑邑发送接口，不能据此判断业务 JWT 已过期或上游拒绝。

## 启动修复

`create_app(settings, Providers(identity=adapter))` 现在保留传入的登录适配器，并为未指定的邑邑渠道加载服务端配置。此前只注入身份会使邑邑渠道退回未配置状态。

明确传入的自定义邑邑提供器保持原样。若环境有意禁用发送，使用 `Providers(identity=adapter, manual_yiyi=MissingConfiguredYiyi())`；本地内网发布测试与手机只读预览工具已明确禁用，避免继承宿主机的生产凭据。

此修复不自动转发浏览器登录 token，不修改接收人或触发通知。服务端仍以 `FIRE_YIYI_TOKEN` 作为上游请求头 `token`，与业务接口文档一致。

## 配置文件与环境变量

API 容器进程需要：

```text
FIRE_YIYI_CONFIG_FILE=/run/secrets/fire-yiyi-config.json
FIRE_YIYI_TOKEN=<由部署凭据系统注入的业务JWT>
```

JSON 文件结构见 `deploy/yiyi-config.json.example`：

```json
{
  "origin": "https://实际上游域名",
  "organization": "实际消防单位编号",
  "bindings": []
}
```

`origin` 仅填协议、域名及可选端口，不带 `/v1/api`、结尾斜杠、查询或 URL 凭据。`organization` 须与管理员身份及文章所属的消防单位一致。`bindings` 允许为空：管理页核对内容时自动同步并核验正式版，不必人工逐篇填写。JSON 中不允许 `token` 或 `tokenFile`。

Compose 可在现有 API 服务中合并以下片段，保留已有镜像、数据卷、登录适配及其他配置：

```yaml
services:
  api:
    environment:
      FIRE_YIYI_CONFIG_FILE: /run/secrets/fire-yiyi-config.json
      FIRE_YIYI_TOKEN: ${FIRE_YIYI_TOKEN:?请注入邑邑业务JWT}
    volumes:
      - ${FIRE_YIYI_CONFIG_HOST:?请指定主机配置文件}:/run/secrets/fire-yiyi-config.json:ro
```

`FIRE_YIYI_CONFIG_HOST` 是主机上的真实文件绝对路径，`FIRE_YIYI_CONFIG_FILE` 是容器内路径。Compose `.env` 中写变量并不等于已传入容器；需由 `environment` 或实际 `env_file` 注入。修改后重建镜像并重新创建 API 容器；只执行 `restart` 不会更新容器环境。签名及权限由上游系统验证，本地格式检查不能证明 JWT 的权限或有效期。

## 容器内只读检查

更新包含本次修复的 API 镜像后，按日志中的容器名执行：

```sh
docker exec fire-service-api-1 python -m app.cli check-yiyi
```

检查不读取业务数据库、不访问上游、不发送消息，也不输出 JWT、配置文件路径、单位值或凭据指纹。成功退出 0，输出 `configured: true` 和历史绑定数量；失败退出 1，输出以下 `reason` 之一：

| reason | 处理 |
| --- | --- |
| config_path_missing | 在 API 容器设置 `FIRE_YIYI_CONFIG_FILE` |
| config_unreadable | 核对文件挂载、容器内路径和读取权限 |
| config_invalid_json | 修正 UTF-8 JSON 格式 |
| config_invalid_schema | 仅保留 `origin`、`organization`、`bindings` 三个字段 |
| token_missing | 注入 `FIRE_YIYI_TOKEN` |
| token_invalid | 修正 token 类型、非 ASCII 字符、首尾空白或换行 |
| origin_invalid | 修正 HTTPS 源地址 |
| bindings_invalid | 核对单位、绑定数组和历史条目的版本、重复项及单位一致性 |

成功只代表当前进程配置可加载，`scope` 为 `configuration_only`。若检查成功但管理页仍显示旧的未配置提示，确认 API 已重建和重新创建，部署入口调用的是新 `create_app`；若适配器主动传入禁用提供器，需要维护方确认后调整这处明确的禁用配置。

## 验收

1. 有 `fire.content.send` 权限的管理员打开邑邑弹窗，capabilities 返回 `available: true`。无发送权限的账号仍不可发送。
2. 点击“同步并核对发送内容”，核对当前正式版。同步本身不通知；若上游拒绝认证，按返回的 HTTP/业务码及脱敏诊断核对 JWT 的权限、有效期。
3. 人工核对内容和上游配置的接收名单后，才确认立即发送。发送结果应核对 `notifyOk`、`notifyFail`；超时或部分成功不自动重试，不换幂等键重发。

不需要数据库迁移。更新前保留数据目录、既有同步绑定和发送幂等历史。本地回归使用假上游，不代表目标环境真实通知已经送达。
