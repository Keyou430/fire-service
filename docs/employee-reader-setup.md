# 白大菜体验版员工阅读授权配置

体验版先通过 `POST /api/fire/v1/employee-session` 换取五分钟的只读消防会话，再读取资讯、宣导和图纸。这个接口返回 `503 employee_reader_unconfigured` 时，请求尚未通过服务配置检查；仅重新上传小程序不能修复。

员工换票复用现有白大菜登录校验，不需要 `FIRE_BDC_READER_SIGNING_KEY`，也不生成另一份自签 JWT。服务端使用安全随机会话，现有 SQLite 仅保存其 SHA-256 摘要、有效期和身份范围，不保存业务 token 或可直接使用的会话原文。API 重启或多个进程共用同一数据目录时，会话仍可核验；每次读取继续复核真实单位和权限。

## 1. 在实际 API 容器检查

更新包含检查命令的后端代码并重建 API 镜像后执行：

```sh
docker exec fire-service-api-1 python -m app.cli check-employee-reader
```

容器名取自本次日志；若部署已改名，请替换成实际名称。若提示命令不存在，说明容器仍运行旧镜像。此命令不读取数据库、不访问员工资料接口，不签发会话，也不显示密钥、员工编号或文件路径。

| reason | 需要修正 |
| --- | --- |
| config_path_missing | 设置 API 进程的 `FIRE_BDC_READER_CONFIG` |
| config_unreadable | 确认文件挂载到容器内、路径正确且 API 用户可读 |
| config_invalid_json | 修正 UTF-8 JSON 编码、括号或引号等格式 |
| config_invalid_schema | 修正字段路径、映射条目结构和重复员工/单位组合 |
| bindings_empty | 填写至少一个已核对的真实员工映射 |

成功输出 `{"configured":true,"bindingCount":1,"scope":"configuration_only"}`，退出码为 0。失败退出码为 1；一次修正后重新检查，可能显示下一个缺项。成功只表示配置结构可用，真实员工登录及权威权限仍需按第 4 节验收。

## 2. 准备真实映射

以 `deploy/employee-reader.json.example` 为结构，在仓库外的受控位置建立配置文件。示例默认没有任何绑定，不能直接启用阅读。

```json
{
  "subjectPath": ["真实员工编号字段"],
  "organizationPath": ["真实单位编号字段"],
  "bindings": [
    {
      "unit": "白大菜员工资料里的真实单位编号",
      "employee": "白大菜员工资料里的真实人员编号",
      "subject": "消防权限系统中的真实人员编号",
      "organization": "文章所属的消防单位编号"
    }
  ]
}
```

字段路径相对于白大菜本人资料接口响应的 `data`，嵌套字段逐级填写数组。应核对真实返回结构，不能把测试中的 `employeeId`、`unitId`、`tester`、`org-a` 当成生产值。映射后的人员必须能通过当前生产身份提供器的 `current_identity(subject, organization)`，并具有该单位的 `fire.read` 权限。不能为读到内容而给全部员工共用管理员身份，或从文章作者自动推定单位授权。

路径里的字符串表示对象字段，非负整数表示数组下标。例如已采集的白大菜资料中存在 `id`，`departmentId` 为 `null`，部门编号位于 `departments` 数组。若已核实该部门就是消防隔离所用的单位，且员工只有一个部门，可配置：

```json
{
  "subjectPath": ["id"],
  "organizationPath": ["departments", 0, "id"]
}
```

这是字段路径片段，仍需合并到含真实 `bindings` 的完整配置。下标必须写成 JSON 整数 `0`，不能写为字符串 `"0"`、布尔值或负数。部门为空、下标越界或编号缺失时，接口返回 `403 employee_identity_missing`。多个部门且顺序不稳定时，应先确认权威的当前单位字段，不能固定使用第一个部门或自动选择可读到内容的部门。

本仓库默认的 `configured_providers()` 仍使用 `MissingIdentity` 占位实现。部署时应保留并接入现有的真实身份提供器；仅补齐映射文件和签名密钥，不能代替 `current_identity()` 的权威权限检查。本地测试提供器只验证代码行为，不能用于生产放行。

## 3. 注入容器环境及挂载

以下为合并到现有 Compose 的片段，服务名和文件位置按实际部署确认。保留已有镜像、端口、数据卷、登录适配及其他环境变量。

```yaml
services:
  api:
    environment:
      FIRE_BDC_READER_CONFIG: /run/secrets/fire-employee-reader.json
    volumes:
      - ${FIRE_BDC_READER_CONFIG_HOST:?请指定主机映射文件}:/run/secrets/fire-employee-reader.json:ro
```

`FIRE_BDC_READER_CONFIG_HOST` 仅供 Compose 解析，为主机上实际文件的绝对路径；`FIRE_BDC_READER_CONFIG` 是 API 容器内路径。完整的独立覆盖模板见 `deploy/compose.employee-reader.override.yaml.example`，不依赖邑邑凭据或配置。旧的签名密钥环境变量不再读取，可以从部署配置中移除。

Compose 的 `.env` 只用于变量替换，必须通过 `environment` 或已有 `env_file` 明确传入 API 容器。只把变量写进宿主机 `.env` 而没有传入容器，不会生效。修改环境变量后，在现有 Compose 项目目录运行 `docker compose up -d --no-deps --force-recreate api`；单纯 `restart` 不会更新容器环境。随后再次运行第 1 节的检查命令。

此次升级需要新增会话表的 `0011_reader_sessions` 增量迁移。在原有数据目录完成受控备份后，按既有部署流程暂停服务更新，在实际后端环境执行 `python -m app.cli migrate`，再启动新版 API，确认 `/readyz` 就绪。迁移只新增会话表，不替换文章、媒体、发送记录或管理员身份适配。

旧版自签会话升级后失效，员工重新进入会自动换取新的随机会话。新版会话五分钟后失效，后续换票会清理过期记录；隔离恢复会清除会话，防止旧快照复用访问凭据。小程序的换票响应结构未变，无需因本次会话格式调整修改宿主或重新上传体验版。

## 4. 验收

1. 使用真实体验版的已授权员工登录。换会话接口返回 `200`，再访问 `daily-news`、`news`、`notices`，返回本单位已发布内容。后台“发布”和员工读取不需要复制数据库或重传文章。
2. 再发布一篇资讯，返回首页或重新进入专区后应显示新文章；旧文章仍可在全部资讯中打开。固定宣导显示在“日常消防注意事项”。
3. 未绑定员工返回 `403 employee_unmapped`；其他单位文章和草稿不可读；撤回后内容不可读；只读消防会话不能访问管理接口。
4. 配置、权限或会话失效时，小程序显示相应原因，不把读取失败展示成“没有已发布内容”。

若配置检查成功但返回 `identity_not_connected`，需把部署原有的权威身份适配正确注入 API；不能替换为本地测试提供器。`permission_denied` 要核对 `fire.read`；`employee_identity_missing` 要核对字段路径；`employee_profile_unavailable` 要核对 API 到灰度员工资料接口的连接和真实响应。

本机源码不包含真实员工授权映射或服务器管理会话。本说明和本地回归不能代替目标容器配置后的真实员工验收。
