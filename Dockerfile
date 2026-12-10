# 公司组件要求首个阶段使用 Python builder，最后阶段使用 Python runtime。
ARG CICD_BUILDER_IMAGE=harbor.wygzc.cn/builder/python:3.12-slim
ARG CICD_RUNTIME_IMAGE=harbor.wygzc.cn/runtime/python:3.12-slim
ARG FIRE_NODE_BUILDER_IMAGE=harbor.wygzc.cn/builder/node:22-alpine

FROM ${CICD_BUILDER_IMAGE} AS backend-builder
WORKDIR /build
RUN python -m venv /opt/venv
COPY backend/requirements.lock ./requirements.lock
RUN /opt/venv/bin/python -m pip install --no-cache-dir -r requirements.lock \
    && /opt/venv/bin/python -m pip check

FROM ${FIRE_NODE_BUILDER_IMAGE} AS admin-builder
WORKDIR /build/admin-web
COPY admin-web/package.json admin-web/pnpm-lock.yaml admin-web/pnpm-workspace.yaml ./
ENV COREPACK_NPM_REGISTRY=https://registry.npmmirror.com
RUN corepack enable && pnpm install --frozen-lockfile
COPY admin-web/ ./
RUN pnpm build

FROM ${CICD_RUNTIME_IMAGE} AS runtime
USER root
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FIRE_DATA_DIR=/var/lib/bdc-fire
WORKDIR /app/backend
COPY --from=backend-builder /opt/venv /opt/venv
COPY --chown=app:app backend/app ./app
COPY --chown=app:app backend/migrations ./migrations
COPY --chown=app:app backend/alembic.ini ./alembic.ini
# 保留现有静态文件查找路径 /app/admin-web/dist，前后端使用同一来源。
COPY --from=admin-builder --chown=app:app /build/admin-web/dist /app/admin-web/dist
RUN mkdir -p /var/lib/bdc-fire && chown app:app /var/lib/bdc-fire
USER app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz', timeout=3); urllib.request.urlopen('http://127.0.0.1:8080/admin/', timeout=3)"
# 迁移失败时停止启动；只启一个 API 进程，worker 使用同一镜像单独运行。
CMD ["sh", "-c", "python -m app.cli migrate && exec uvicorn app.main:app --host 0.0.0.0 --port 8080 --workers 1 --no-access-log"]
