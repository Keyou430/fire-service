set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

python := env("PYTHON", "python3")

# 共享组件先执行 lint，再执行 test；依赖以仓库锁文件为准。
lint:
    {{python}} -m pip install --disable-pip-version-check -r backend/requirements.lock
    {{python}} -m pip check
    {{python}} -m compileall -q backend/app backend/migrations

test:
    cd backend && {{python}} -m pytest
