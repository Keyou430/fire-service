set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

python := env("PYTHON", "python3")

# 保留组件要求的 lint 和 test 入口，供本地按需运行。
lint:
    {{python}} -m pip install --disable-pip-version-check -r backend/requirements.lock
    {{python}} -m pip check
    {{python}} -m compileall -q backend/app backend/migrations

test:
    cd backend && {{python}} -m pytest
