"""Export the current Git working tree and built admin UI; never read runtime data."""
import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

SOURCE_ROOTS = {"admin-web", "backend", "deploy", "docs", "miniprogram", "tools"}
ROOT_FILES = {".gitattributes", ".gitignore", "README.md", "CHANGELOG.md", "VERSION"}
EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "dist", "__pycache__",
    ".pytest_cache", ".runtime", "var", "weather-secrets", "manual-session", ".test-runs",
    ".ecc", "coverage", "playwright-report", "test-results"}
SOURCE_SUFFIXES = {".py", ".ts", ".vue", ".js", ".mjs", ".cjs", ".css", ".html",
    ".wxml", ".wxss", ".wxs", ".scss", ".json", ".md", ".toml", ".yaml", ".yml", ".ini", ".txt", ".in", ".lock", ".example"}


def source_allowed(name):
    item = PurePosixPath(name)
    if item.is_absolute() or ".." in item.parts or not item.parts:
        return False
    if any(part in EXCLUDED_DIRS for part in item.parts):
        return False
    if len(item.parts) == 1:
        return name in ROOT_FILES
    if item.parts[0] not in SOURCE_ROOTS:
        return False
    filename = item.name.lower()
    if filename.startswith(".env") and filename != ".env.example":
        return False
    if filename == "yiyi-config.json" or filename.startswith("yiyi-token"):
        return False
    if item.suffix.lower() == ".mp4":
        return item.parts[:3] == ("backend", "tests", "fixtures")
    return item.suffix.lower() in SOURCE_SUFFIXES


def checked_file(root, name):
    file = root / name
    # 同时检查父目录链接，防止打包时通过链接把仓库外的私有文件带入交付物。
    if not file.resolve().is_relative_to(root) or any(value.is_symlink() for value in (file, *file.parents)):
        raise ValueError("交付文件不能是符号链接或位于仓库外: " + name)
    if not file.is_file():
        raise ValueError("交付文件不存在: " + name)
    return file


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], encoding="utf-8")


def archive(root, names, destination, prefix):
    records = []
    with ZipFile(destination, "x", compression=ZIP_DEFLATED) as output:
        for name in sorted(set(names)):
            content = checked_file(root, name).read_bytes()
            if re.search(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", content):
                raise ValueError("文件含私钥标记，停止打包: " + name)
            # 同一份字节用于入包和计算指纹，避免清单与实际归档不一致。
            archive_path = prefix + name
            output.writestr(archive_path, content)
            records.append({"path": archive_path, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    return {"name": destination.name, "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(), "files": records}


def prepare(root, output):
    root, output = root.resolve(), output.resolve()
    if output.is_relative_to(root):
        raise ValueError("交付目录必须位于仓库外，避免递归打包")
    if output.exists():
        raise ValueError("交付目录已存在，请使用全新目录；不会覆盖旧包")
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,63}", version):
        raise ValueError("VERSION 格式不合法")
    # 使用工作区清单，包含未提交和新建文件，不能用只导出 HEAD 的 git archive。
    names = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    source_names = [name for name in names if name and source_allowed(name)]
    required = {"VERSION", "backend/requirements.lock", "backend/migrations/versions/0010_cos_image_url.py",
        "backend/migrations/versions/0011_reader_sessions.py",
        "deploy/yiyi-config.grayscale.json",
        "docs/openapi.json", "docs/shuguan-integration-2026-12-03.md", "admin-web/pnpm-lock.yaml", "miniprogram/README.md"}
    if not required.issubset(source_names):
        raise ValueError("源码缺少交接必需文件")
    dist = root / "admin-web" / "dist"
    if not (dist / "index.html").is_file() or not (dist / "assets").is_dir():
        raise ValueError("请先在 admin-web 运行 pnpm build")
    static_names = [file.relative_to(root).as_posix() for file in dist.rglob("*") if file.is_file()]
    if any(Path(name).suffix.lower() not in {".html", ".js", ".css", ".svg", ".png", ".jpg", ".webp", ".ico", ".woff", ".woff2"} for name in static_names):
        raise ValueError("静态产物包含非预期文件，请核查 dist（禁止源映射、配置和日志）")
    for name in source_names + static_names:
        checked_file(root, name)
    output.mkdir(parents=True)
    archives = [archive(root, source_names, output / ("fire-service-" + version + "-source.zip"), "fire-service/"),
        archive(root, static_names, output / ("fire-service-" + version + "-admin.zip"), "")]
    manifest = {"version": version, "createdAt": datetime.now(timezone.utc).isoformat(),
        "gitBaseCommit": git(root, "rev-parse", "HEAD").strip(),
        "includesUncommittedChanges": bool(git(root, "status", "--porcelain").strip()),
        "migrationHead": "0011_reader_sessions", "targetAcceptance": "NOT_PERFORMED",
        "dataAndCredentialsIncluded": False, "archives": archives}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "交付说明.md").write_text("# 消防安全专区数管接入交付包\n\n"
        + "版本：" + version + "。先阅读源码包内 docs/shuguan-integration-2026-12-03.md 和 docs/release-2026-12-03.md。\n\n"
        + "- source.zip：当前工作区源码、迁移、锁文件、测试、小程序片段与接入文档，不包含依赖。\n"
        + "- admin.zip：生产构建，解压后为 admin-web/dist，部署在 /admin/。\n"
        + "- manifest.json：逐文件大小和 SHA-256；SHA256SUMS：包和交付清单的指纹。\n\n"
        + "内容库、媒体、天气私钥、业务JWT及本机测试身份不随包交付。数管 SSO、组织权限映射、目标网关和小程序可信会话仍需联调。\n"
        + "本版包含空正文发布拦截与图纸审计查询修复；发布和邑邑发送均允许无附件，纯文字一条，单图片为正文加图片两条，视频为正文加完整HTTPS网址合并一条文字；原文章视频不变，附件最多一个。\n"
        + "邑邑目前仅上游固定名单、人工核对后立即发送；图片两条消息有历史用户反馈，数管环境及视频收件仍待验收。\n\n"
        + "## 接入实施顺序与验收\n\n"
        + "1. 数管提供SSO/会话协议、测试账号、权威组织和8项消防权限映射；在integrations.py接入提供器并实现main.py的登录/回调。验证登录、过期、撤权、CSRF和跨单位隔离。\n"
        + "2. 部署方确认HTTPS域名、回调白名单、端口及持久目录，替换deploy中的占位参数。验证/admin/、/healthz、/readyz和同源API。\n"
        + "3. 宿主按miniprogram/README.md合并消防分包与可信会话提供器，配置微信合法域名。验证原登录、账号切换、资讯、视频和图纸真机链路。\n"
        + "4. 在维护窗口按同一快照备份并迁移fire.db、media和weather-secrets，保留发送幂等及恢复状态。按接入清单完成目标环境验收。\n\n"
        + "先核验 SHA256SUMS，再按部署说明备份、迁移至 0011_reader_sessions，分别部署 API、单实例 worker 和静态页面；员工阅读不需要独立签名密钥，不要安装 tools 中的本机测试入口。\n",
        encoding="utf-8")
    sums = [hashlib.sha256(file.read_bytes()).hexdigest() + "  " + file.name for file in sorted(output.iterdir())]
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return {"version": version, "sourceFiles": len(source_names), "staticFiles": len(static_names), "output": str(output)}


def main():
    parser = argparse.ArgumentParser(description="导出数管接入包；不修改业务数据、不构建、不发送")
    parser.add_argument("--output", required=True, type=Path, help="仓库之外的全新交付目录")
    args = parser.parse_args()
    try:
        result = prepare(Path(__file__).resolve().parents[1], args.output)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, str(error) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
