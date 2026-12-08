import json
import argparse
import sqlite3
from pathlib import Path
from .config import Settings
from .db import migrate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["migrate", "openapi", "backup", "backup-full", "verify-backup", "restore-isolated", "copy-article-image", "check-employee-reader", "check-yiyi", "check-content-db"])
    parser.add_argument("--article-id")
    parser.add_argument("--output")
    parser.add_argument("--source")
    args = parser.parse_args()
    settings = Settings()
    if args.command == "check-content-db":
        from .backup import references, safe_file, digest
        try:
            refs = references(settings.data_dir / "fire.db")
            for name, expected_sha in refs.items():
                file = safe_file(settings.data_dir.resolve(), name)
                if expected_sha and digest(file) != expected_sha:
                    raise ValueError("content_media_checksum_failed")
        except ValueError as error:
            print(json.dumps({"verified": False, "reason": str(error)}))
            parser.exit(1)
        except (OSError, sqlite3.Error):
            print(json.dumps({"verified": False, "reason": "content_database_unavailable"}))
            parser.exit(1)
        print(json.dumps({"verified": True, "scope": "content_references_and_local_files", "files": len(refs)}))
    elif args.command == "check-yiyi":
        from .yiyi_fixed import configured_yiyi
        provider = configured_yiyi(settings)
        if not getattr(provider, "configuration_valid", False):
            print(json.dumps({"configured": False, "errorKey": "yiyi_configuration_invalid", "reason": provider.config_error}))
            parser.exit(1)
        # 仅校验配置；管理员登录凭据只在实际请求中验证和绑定，不要求静态环境 JWT。
        print(json.dumps({"configured": True, "bindingCount": len(provider.bindings), "scope": "configuration_only",
                          "credentialSource": "current_session"}))
    elif args.command == "check-employee-reader":
        from .employee_reader import configured, ReaderConfigurationError
        try:
            _, bindings = configured()
            if not bindings:
                raise ReaderConfigurationError("bindings_empty")
        except ReaderConfigurationError as error:
            print(json.dumps({"configured": False, "errorKey": error.key, "reason": error.reason}))
            parser.exit(1)
        # 只检查当前进程的配置，不连接数据库、访问员工接口或签发阅读会话。
        print(json.dumps({"configured": True, "bindingCount": len(bindings), "scope": "configuration_only"}))
    elif args.command == "migrate":
        migrate(settings)
    elif args.command == "copy-article-image":
        from .db import connect
        from .errors import DomainError
        from .media import copy_published_images
        if not args.article_id or not settings.cos_upload_url:
            parser.error("请指定 --article-id 并配置 FIRE_COS_UPLOAD_URL")
        database = connect(settings)
        try:
            with database() as db:
                print(json.dumps(copy_published_images(db, settings, args.article_id), ensure_ascii=False))
        except DomainError as error:
            parser.exit(1, error.message + "\n")
        finally:
            database.dispose()
    elif args.command == "openapi":
        from .main import create_app
        app = create_app(settings)
        output = json.dumps(app.openapi(), ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(output, encoding="utf-8")
        else:
            print(output)
        app.state.database.dispose()
    elif args.command in {"backup-full", "verify-backup", "restore-isolated"}:
        from .backup import full_backup, verify_backup, restore_isolated
        if args.command != "backup-full" and not args.source:
            parser.error("command requires --source")
        if args.command != "verify-backup" and not args.output:
            parser.error("command requires --output (new isolated directory)")
        try:
            if args.command == "backup-full":
                result = full_backup(settings, args.output)
            elif args.command == "verify-backup":
                result = {"verified": True, "files": len(verify_backup(args.source)["files"])}
            else:
                result = restore_isolated(settings, args.source, args.output)
            print(json.dumps(result, ensure_ascii=False))
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            parser.exit(1, "备份或恢复校验失败；检查目录是否为新隔离路径、文件清单及数据库引用完整性；未覆盖原数据\n")
    else:
        if not args.output:
            parser.error("backup requires --output (new database file)")
        destination = Path(args.output)
        if destination.exists():
            parser.error("destination must not already exist")
        source = settings.data_dir.resolve() / "fire.db"
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as database:
            with sqlite3.connect(destination) as backup:
                database.backup(backup)
        print("数据库快照已保存；须在维护窗口按同一快照备份媒体及weather-secrets凭据目录，不代表完整恢复验收")


if __name__ == "__main__":
    main()
