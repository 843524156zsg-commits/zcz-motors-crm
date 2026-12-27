"""本机演示数据的只读备份和恢复演练。永不替换当前数据库。"""
import argparse
import contextlib
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent
# 使用试用系统特有的表及字段组合，拒绝无关、未初始化或版本不兼容的数据库。
REQUIRED = {
    "conversations": {"id", "lang", "owner", "mode", "version", "batch"},
    "messages": {"id", "cid", "original", "zh", "side", "source", "at"},
    "tasks": {"cid", "priority", "status", "assignee", "escalated"},
    "drafts": {"id", "cid", "quote", "approved", "status"},
    "outbox": {"did", "cid", "version", "status"},
    "options": {"k", "v"},
    "audit": {"seq", "at", "actor", "op"},
    "support_stock": {"sku", "brand", "model", "visible"},
    "support_batches": {"batch", "created_at", "rolled_back"},
    "support_archive": {"mid", "cid", "batch", "fingerprint"},
}


def _validate(connection):
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version != 1:
        raise ValueError("数据库版本不匹配，需要销售助手试用版第 1 版")
    tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, fields in REQUIRED.items():
        if table not in tables or not fields <= {r[1] for r in connection.execute(f"PRAGMA table_info({table})")}:
            raise ValueError("未识别到完整的销售助手试用库，请核对文件")
    if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise ValueError("数据库完整性检查未通过")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("数据库关联检查未通过")


@contextlib.contextmanager
def _read_source(path):
    source = Path(path)
    if not source.is_file() or source.is_symlink():
        raise ValueError("找不到普通数据库文件，请先启动一次本机试用，或检查备份路径")
    uri = source.resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        _validate(connection)
        yield connection


def check(path):
    with _read_source(path):
        pass


def _copy(source, directory, prefix):
    """在同目录写临时文件，校验成功后以不覆盖的方式发布独立副本。"""
    directory = Path(directory)
    with _read_source(source) as origin:
        if directory.is_symlink():
            raise ValueError("不能写入链接目录，请使用本机试用目录")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        result = directory / f"{prefix}-{stamp}-{uuid.uuid4().hex[:10]}.sqlite3"
        # 临时目录和文件分别限制为当前用户可访问的 0700 和 0600。
        with tempfile.TemporaryDirectory(prefix=".writing-", dir=directory) as work:
            temp = Path(work) / "copy.sqlite3"
            temp.touch(mode=0o600, exist_ok=False)
            deadline = time.monotonic() + 60

            def progress(_status, _remaining, _total):
                if time.monotonic() > deadline:
                    raise TimeoutError("数据库持续繁忙，请稍后重试")

            with contextlib.closing(sqlite3.connect(temp)) as target:
                target.execute("PRAGMA trusted_schema=OFF")
                origin.backup(target, pages=256, progress=progress, sleep=0.1)
                # 将活动库 WAL 中已提交的变更包含在单一文件里。
                if target.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise ValueError("无法创建独立副本")
            check(temp)
            # link 遇同名目标必定失败，清理临时文件后仅保留验证过的副本。
            os.link(temp, result)
    return result


def _choose_backup(directory, filename):
    if filename:
        source = Path(filename)
        if source.is_symlink() or source.resolve().parent != directory.resolve():
            raise ValueError("请指定 var/backups 里的本机备份")
        return source
    choices = [p for p in directory.glob("demo-*.sqlite3") if p.is_file() and not p.is_symlink()]
    if not choices:
        raise ValueError("尚未找到备份，请先运行备份")
    return max(choices, key=lambda p: (p.stat().st_mtime_ns, p.name))


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description="备份销售助手本机试用库、检查备份或恢复到单独的新文件")
    actions = parser.add_subparsers(dest="action")
    actions.add_parser("backup", help="新建备份，默认操作")
    for name, help_text in (("check", "检查备份"), ("restore", "恢复演练，创建独立副本")):
        action = actions.add_parser(name, help=help_text)
        action.add_argument("filename", nargs="?", help="var/backups 中的备份路径，省略时选最近修改的备份")
    args = parser.parse_args(argv)
    folder = Path(root) / "var"
    backups = folder / "backups"
    try:
        if folder.is_symlink() or backups.is_symlink():
            raise ValueError("请使用本机试用目录，不支持链接目录")
        if args.action in (None, "backup"):
            result = _copy(folder / "demo.sqlite3", backups, "demo")
            print(f"备份已保存，完整性检查通过。\n{result}")
        else:
            source = _choose_backup(backups, args.filename)
            if args.action == "check":
                check(source)
                print(f"备份完整性检查通过。\n{source}")
            else:
                result = _copy(source, folder / "restored", "demo-restored")
                print(f"恢复演练通过，当前试用库不变。\n来源文件　{source}\n演练副本　{result}")
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"操作未完成，当前试用库未被替换。{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
