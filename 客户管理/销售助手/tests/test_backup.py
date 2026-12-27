"""只用新建临时库，绝不读写正在运行的演示目录。"""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import backup
import support


ROOT = Path(__file__).resolve().parents[1]


class BackupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="试用 空格 # ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "var"
        self.folder.mkdir()
        self.live = self.folder / "demo.sqlite3"
        self.backups = self.folder / "backups"
        self.restored = self.folder / "restored"

    def start_db(self):
        db = sqlite3.connect(self.live)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript((ROOT / "schema.sql").read_text())
        support.init(db)
        db.execute("INSERT INTO options VALUES('sample','first')")
        db.commit()
        return db

    def command(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = backup.main(list(args), self.root)
        self.assertEqual(result, code, out.getvalue())
        return out.getvalue()

    def sample(self, path):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT v FROM options WHERE k='sample'").fetchone()[0]

    def test_backup_with_active_wal_and_restore_to_separate_copy(self):
        db = self.start_db()
        self.assertTrue(Path(str(self.live) + "-wal").is_file())
        db.execute("UPDATE options SET v='uncommitted' WHERE k='sample'")
        self.command()
        first = next(self.backups.glob("*.sqlite3"))
        self.assertEqual(self.sample(first), "first")
        self.assertEqual(stat.S_IMODE(first.stat().st_mode), 0o600)
        self.assertEqual(list(self.backups.iterdir()), [first])
        db.execute("UPDATE options SET v='second' WHERE k='sample'")
        db.commit()
        self.command("backup")
        self.assertEqual(len(list(self.backups.glob("*.sqlite3"))), 2)
        self.assertEqual(self.sample(first), "first")
        self.command("check", str(first))
        self.command("restore", str(first))
        copy = next(self.restored.glob("*.sqlite3"))
        self.assertEqual(self.sample(copy), "first")
        self.assertFalse(copy.samefile(self.live))
        self.assertFalse(copy.samefile(first))
        self.assertEqual(self.sample(self.live), "second")
        self.command("restore")
        self.assertEqual(len(list(self.restored.glob("*.sqlite3"))), 2)

    def test_missing_database_does_not_create_live_file(self):
        self.command("backup", code=1)
        self.command("check", code=1)
        self.command("restore", code=1)
        self.assertFalse(self.live.exists())
        self.assertFalse(self.backups.exists())

    def test_rejects_unrelated_and_damaged_databases(self):
        with closing(sqlite3.connect(self.live)) as db:
            db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE unrelated(x)")
        self.command("backup", code=1)
        self.assertFalse(self.backups.exists())
        self.backups.mkdir()
        broken = self.backups / "demo-damaged.sqlite3"
        broken.write_bytes(b"not a database")
        self.command("restore", code=1)
        self.command("check", str(broken), code=1)
        self.assertFalse(self.restored.exists())

    def test_name_collision_leaves_old_backup_and_no_partial_copy(self):
        self.start_db()
        with patch.object(backup, "datetime") as clock, patch.object(backup, "uuid") as names:
            clock.now.return_value.strftime.return_value = "20260101-100001"
            names.uuid4.return_value.hex = "aaaabbbbcc"
            self.command("backup")
            first = next(self.backups.iterdir())
            before = first.read_bytes()
            self.command("backup", code=1)
            self.assertEqual(first.read_bytes(), before)
            self.assertEqual(list(self.backups.iterdir()), [first])

    def test_restore_refuses_live_file_and_symlink(self):
        self.start_db()
        self.command("restore", str(self.live), code=1)
        self.backups.mkdir()
        alias = self.backups / "demo-link.sqlite3"
        alias.symlink_to(self.live)
        self.command("restore", str(alias), code=1)
        self.command("check", code=1)
        self.assertEqual(self.sample(self.live), "first")
        self.assertFalse(self.restored.exists())

    @unittest.skipUnless(os.path.exists("/bin/zsh"), "Mac 双击脚本需 zsh")
    def test_double_click_script_from_other_directory(self):
        self.start_db()
        for name in ("backup.py", "双击备份.command"):
            shutil.copy2(ROOT / name, self.root / name)
        result = subprocess.run([str(self.root / "双击备份.command")], cwd=self.folder, timeout=10,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.sample(next(self.backups.iterdir())), "first")
