# GitLab CI/CD 镜像与部署

本项目按公司 `test/cicd` 的 `examples/python-hello/.gitlab-ci.yml` 默认消费示例配置：`deploy_strategy: compose`、`enable_release_notes: true`，业务变量只保留 `APP_NAME: "fire-service"`。组件固定为已核实的发布版本 `python-service@1.1.61`；示例文件中的旧版本号不用于降级。分支映射使用组件默认值：测试环境为 `dev`，正式环境为 `main`。

## 1. 打包内容和执行顺序

项目同时引用 `sonar-scan@1.1.61`，使用 `rules: when: never` 关闭服务组件中的 `test` 作业。开发者仍可手动运行后端和管理端测试。

1. `sonar-scan` 在 `main` 和 `dev` 构建前扫描后端、管理端和小程序业务源码。GitLab CI/CD Variables 需提供 `SONAR_HOST_URL` 和 `SONAR_TOKEN`。组件按服务名和 GitLab 项目 ID 使用 Sonar 项目 `fire-service-54`，首次自动建项需要创建项目权限。质量门禁使用 `.cicd/sonar-gate.json` 的平台示例阈值，扫描失败会阻止该流水线构建镜像。
   小程序样式另由并行的 `wxss-lint` 校验：仅认可 WXSS 的 `rpx` 单位和 `page` 选择器，其他未知单位或选择器仍报错。Sonar 只对 OpenAPI 自动生成的 `admin-web/src/api.generated.ts` 不计算重复率，不排除其代码分析，也不更改门禁阈值。
2. 共享组件校验根目录 `Dockerfile` / `justfile`，使用 Buildx 构建 Linux amd64 镜像。
3. Docker 的 Python builder 阶段创建虚拟环境并安装锁定依赖；Node builder 阶段读取 `packageManager` 指定的 pnpm 版本，运行 `pnpm install --frozen-lockfile` 和 `pnpm build`。
4. pip 从阿里云 PyPI 安装锁定版本；pnpm 和 Corepack 使用 npmmirror，不关闭 TLS 校验。最终 Python runtime 仅复制运行依赖、后端应用/迁移和管理端 dist；管理端由已有 FastAPI 静态托管能力提供，地址为 `/admin/`。
5. 平台将镜像推送为 `$REGISTRY/fire-service:sha-$CI_COMMIT_SHORT_SHA`。标签对应提交短哈希，不是 VERSION 文件中的业务版本。
6. 组件将镜像传到对应主机：`dev` 自动执行 `transfer-staging` 和 `deploy-staging`；`main` 自动执行 `transfer-production`，随后等待手动执行 `deploy-production`。传输任务会向目标机加载镜像，因此提交前需具备对应环境的 SSH 配置。
7. 正式部署成功后执行 `prepare-release-notes`、`generate-release-child-config` 和 `trigger-release-child-pipeline`，生成发布说明并进入组件的发布流程。

仅有合并请求或其他分支时，共享组件不会执行上述打包任务；请使用实际的 `main` / `dev` 分支。当前本地分支 `gitlab-main` 对应远端 `main`，不是配置中的发布分支名。

小程序是供宿主集成的分包，不进入服务器镜像，仍按宿主小程序的发布流程处理。镜像构建不需要运行时业务凭据；`.dockerignore` 限制构建上下文，排除本机数据库、密钥、环境文件、依赖目录和历史运行材料。

## 2. GitLab 和 Harbor 必备条件

在业务项目 Settings → CI/CD → Variables 设置以下变量；同名组变量可继承，不重复覆盖。`REGISTRY` 是实际 Harbor 项目路径，不能默认使用 GitLab Container Registry。

| 变量 | 类型 | 用途 |
| --- | --- | --- |
| REGISTRY | Variable | Harbor 前缀，例如 `harbor.wygzc.cn/<实际Harbor项目>`，不含应用名和标签 |
| HARBOR_USER | Variable | 有基础镜像及 helper functions 拉取权限、目标业务仓库推送权限的账号 |
| HARBOR_PASS | Variable，Masked | Harbor 密码或机器人凭据 |

仓库内仅保留项目变量 `APP_NAME: fire-service`。不要在 YAML 中写账号密码或重复定义平台变量。若变量标记为 Protected，运行流水线的分支也必须受保护，否则任务读不到变量。

2026-12-10 的流水线 `#2529` 已取得上述三个变量，但在组件的 `buildx_prepare` 执行 Harbor 登录时返回 `unauthorized`，尚未进入 Dockerfile 构建。按默认示例调整不会修复该认证错误；需由有权限的人员核对实际生效的账号、凭据和变量设置，无需把凭据提交到仓库。

Runner 必须支持公司组件使用的 GitLab Functions / `run:` steps，以及 Docker Buildx；能够访问 GitLab、Harbor、内部 Python/npm 镜像源。基础镜像及工具镜像由平台提供，Python builder/runtime 必须使用兼容的 Python ABI；额外的管理端构建阶段默认使用公司 `harbor.wygzc.cn/builder/node:22-alpine`。

2026-12-09 实查 Harbor 镜像配置：Python builder/runtime 虽标记为 `3.12-slim`，实际均为 Python `3.13.14`；Node builder 为 `22.23.1`。目前 builder/runtime 的解释器一致，但标签不是实际版本的可靠证据。后续升级需重新检查；本机后端回归使用 Python `3.14.5`，不替代目标 Linux 容器验收。

若跨项目获取 helper package 或组件被拒绝，由平台管理员检查 `test/cicd` 对业务项目的 CI_JOB_TOKEN 授权及组件访问权限。优先运行 GitLab Pipeline editor 的 Validate，再提交到发布分支。

## 3. 服务器部署和发布说明配置

Compose 和发布说明已在 CI 入口启用。首次运行前在 GitLab 配齐下表变量；测试环境自动部署，正式环境的 `deploy-production` 由组件保留手动执行。

| 变量 | 类型/作用域 | 用途 |
| --- | --- | --- |
| DEPLOY_USER | Variable | 可通过 SSH 操作目标机 Docker 的部署账号 |
| STAGING_HOST / PROD_HOST | Variable | 实际测试/正式主机 |
| STAGING_SSH_PORT / PROD_SSH_PORT | Variable，可选 | 默认 22；按实际 SSH 端口填写 |
| SSH_PRIVATE_KEY_STAGING / SSH_PRIVATE_KEY_PRODUCTION | File | 各环境部署私钥，正式环境限制到受保护分支 |
| SSH_KNOWN_HOSTS_STAGING / SSH_KNOWN_HOSTS_PRODUCTION | File | 经独立核对的主机指纹；非 22 端口使用对应 host:port 指纹 |
| FIRE_APP_ENV_FILE | File，分别设置 staging / production 作用域 | 以 `deploy/fire-app.env.example` 为模板填写实际业务环境变量；图片需启用 COS 外部存储 |

默认示例启用了发布说明，还需由平台在 GitLab CI/CD Settings 中提供以下变量；沿用已有有效配置，不在消费仓库重复定义：

| 变量 | 类型 | 用途 |
| --- | --- | --- |
| CICD_RELEASE_NOTES_PROVIDER | Variable | 平台支持的发布说明模型提供方 |
| CICD_RELEASE_NOTES_BASE_URL | Variable | 提供方 API 地址 |
| CICD_RELEASE_NOTES_API_KEY | Variable，Masked | 提供方 API 凭据 |
| CICD_RELEASE_NOTES_MODEL | Variable | 平台选定的模型 |

目标机要求 Docker Engine、Docker Compose >= 2.30.0，以及 Linux amd64 环境。本项目使用本地 SQLite，API 和一个 worker 必须运行在同一主机，共享同一个持久化卷，不能多机共享 SQLite 或水平扩展副本。

`.cicd/runtime.yml` 已预留正式 `8080 -> 8080`、测试 `18080 -> 8080`；这是待确认值。首次部署前检查端口占用、入口网关和防火墙。平台会发布宿主机端口，真实 HTTPS、域名、51 MiB 视频上传限额和邑邑核对接口的 190 秒等待仍应由入口网关配置，参考 `deploy/nginx.conf.example`。不要将该示例当成可直接使用的证书配置。

## 4. Compose 服务、数据及运行文件

消费方式遵循默认示例；Dockerfile 和 Compose 保留消防服务必需的管理端构建、后台 worker 和数据库持久化卷。文章图片通过 `POST /v1/api/cosTest/uploadImg` 保存到 COS；`FIRE_MEDIA_STORAGE=cos` 时网关未配置或上传失败会拒绝上传，不会回退到本机图片目录。视频上传接口尚未提供，视频仍使用服务器持久化卷。运行 manifest 使用组件默认路径 `.cicd/runtime.yml`；其中 `FIRE_APP_ENV_FILE` 是本项目选择的 File 变量名，符合组件允许自定义 `gitlab_key` 的契约。未使用的 `secret_files` / `config_files` 保留空数组，不引入示例中的占位文件依赖。`FIRE_APP_ENV_FILE` 至少配置 `FIRE_DATA_DIR`、真实测试访问域名、`FIRE_MEDIA_STORAGE=cos` 和 COS 上传接口地址；Token 仅在网关要求时配置。健康检查使用本项目实际存在的 `/readyz` 和 `/admin/`。

- `app`：平台要求的主服务名，运行 API 并提供管理端。启动命令先执行 `python -m app.cli migrate`，成功后运行单进程 Uvicorn。迁移失败时不启动 API。
- `worker`：使用同一提交镜像，API 健康后运行 `python -m app.worker`；负责天气监测、后台清理等任务。API 自身已有预约发布循环。
- `fire-data`：挂载到两服务的 `/var/lib/bdc-fire`，持久化 SQLite、媒体、请求记录和天气私钥。平台按 `fire-service` / `fire-service-staging` 的 Compose project name 隔离两环境的数据。

不要对现有环境使用 `docker compose down -v`。有旧数据时，先安排维护窗口，停止旧 API/worker，使用现有完整备份及校验流程保存数据库、媒体和 weather-secrets 的一致快照，确认恢复方案后再执行迁移。新建命名卷默认是空数据；如需沿用旧主机数据，先由部署负责人完成备份与迁入，不会自动读取其他目录。

公司 1.1.61 的 overlay 仅给 `services.app` 注入运行文件。因此 worker 显式复用首个 env_file 的派生路径 `CICD_RUNTIME_ENV_FILE_0_PATH`，并使用 `format: raw` 保留凭据中的美元符号等字符。`FIRE_APP_ENV_FILE` 必须保持 `.cicd/runtime.yml` 的第 0 项；升级共享组件时须重新验证该内部契约。Compose 的服务级 env_file 不参与 YAML 插值，不要将 `FIRE_PUBLIC_ORIGIN` 等业务参数写成服务 environment 的占位默认值。

员工阅读与邑邑的配置只用于 API，应在启用对应能力时向 manifest 增加文件声明。例如，用以下内容替换两个空数组，并在 GitLab 建立对应 File 变量：

```yaml
secret_files:
  - id: employee_reader_config
    gitlab_key: FIRE_EMPLOYEE_READER_CONFIG
    target: /run/secrets/fire-employee-reader.json
config_files:
  - id: yiyi_config
    gitlab_key: FIRE_YIYI_CONFIG
    target: /run/configs/fire-yiyi-config.json
```

在 `FIRE_APP_ENV_FILE` 中按启用情况设置 `FIRE_BDC_READER_CONFIG=/run/secrets/fire-employee-reader.json` 和 `FIRE_YIYI_CONFIG_FILE=/run/configs/fire-yiyi-config.json`；文件格式分别见 `deploy/employee-reader.json.example`、`deploy/yiyi-config.json.example`。未启用时保留空数组并不设置这些路径，不能直接提交真实配置。平台生成的文件挂载只作用于 app；若以后 worker 增加对这两个文件的依赖，需要同步扩展它的挂载。

现有 `deploy/compose.*.override.yaml.example` 默认使用旧的服务名 `api`；对本项目根 Compose 使用时必须改为 `app`，不要把它们与平台的同目标文件挂载重复叠加。

## 5. 部署前验证和回滚

开发机先执行项目现有的验证，均不需要启动前端开发服务：

```powershell
# backend 目录，Python 3.12+ 的独立环境
python -m pip install -r requirements.lock
python -m pytest

# admin-web 目录
pnpm install --frozen-lockfile
pnpm test
pnpm build
```

已登录 Harbor 且 Docker 引擎运行时，在仓库根目录验证实际镜像：

```sh
docker build --platform linux/amd64 -t fire-service:local .
# CI 构建使用组件注入的 CICD_BUILDER_IMAGE / CICD_RUNTIME_IMAGE；本地默认值与其一致。
```

部署后使用平台实际的 Compose 项目/文件组合检查服务状态，在目标机入口请求 `/healthz`、`/readyz` 和 `/admin/`。镜像健康检查同时检查就绪接口和管理端首页；`/readyz` 预期返回 `status: ready`，当前迁移目标为 `0011_reader_sessions`。首次部署时确认 worker 与 API 均正常，并核对二者挂载的是同一卷。

平台 1.1.61 的 apply 使用 `docker compose up -d`，不会等待完整健康验收。流水线部署任务成功后仍需检查容器健康状态、业务身份接入、员工阅读和通知渠道。缺少数管可信身份适配时，既有鉴权仍会拒绝业务访问；打包成功不表示身份或外部渠道已接通。

回滚选择上一成功提交对应的 `sha-<短哈希>` 镜像，使用相同数据卷和配置；涉及不兼容迁移时必须使用升级前完整备份及匹配代码恢复，不能假设旧镜像能读取新数据库。正式上线前记录实际镜像标签和备份位置。
