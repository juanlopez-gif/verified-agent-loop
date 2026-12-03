"""SSH backup with a fake ssh that runs locally (no network, no real host)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "verified_agent_loop" / "backup_ssh.py"
STUBS = ROOT / "tests" / "stubs"


class BackupBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="val-bk-"))
        self.dest = self.tmp / "destination_home"
        self.cfg = self.tmp / "backup.json"
        self.cfg.write_text(json.dumps({"backup_schema_version": 1, "ssh_executable": str(STUBS / "fake_ssh.py"),
                                        "host": "backup-host-alias", "user": "someone", "root_name": "example_project",
                                        "status_dir": str(self.tmp / "status")}))
        self.src = self.tmp / "salvage"
        self.src.mkdir()
        repo = self.tmp / "r"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (repo / "a.txt").write_text("a")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a"], check=True)
        subprocess.run(["git", "-C", str(repo), "bundle", "create", str(self.src / "M.bundle"), "--all"],
                       check=True, capture_output=True)
        (self.src / "notes").mkdir()
        (self.src / "notes" / "x.txt").write_text("x" * 5000)
        self.env = {**os.environ, "FAKE_SSH_HOME": str(self.dest)}

    def bk(self, *a, **env):
        p = subprocess.run([sys.executable, str(TOOL), "--config", str(self.cfg), *a], capture_output=True, text=True,
                           env={**self.env, **env}, timeout=120)
        return p.returncode, p.stdout + p.stderr


class Backup(BackupBase):
    def test_check_requires_non_interactive_ssh(self):
        rc, out = self.bk("check", FAKE_SSH_REFUSE="1")
        self.assertEqual(rc, 1)
        self.assertIn("BatchMode=yes", out)
        rc, out = self.bk("check")
        self.assertEqual(rc, 0, out)
        self.assertIn("example_project", out)

    def test_ambiguous_destination_asks_for_parent_dir(self):
        cfg = json.loads(self.cfg.read_text())
        cfg["parent_dir"] = "/nonexistent/share"
        self.cfg.write_text(json.dumps(cfg))
        rc, out = self.bk("check")
        self.assertEqual(rc, 1)
        self.assertIn("not an existing writable folder", out)

    def test_push_verify_status_restore(self):
        self.assertEqual(self.bk("init")[0], 0)
        rc, out = self.bk("push", "--label", "salvage", str(self.src))
        self.assertEqual(rc, 0, out)
        self.assertIn("VERIFIED", out)
        self.assertEqual(self.bk("status", "--label", "salvage")[0], 0)
        self.assertEqual(self.bk("verify", "--label", "salvage")[0], 0)
        dest = self.tmp / "restored"
        rc, out = self.bk("restore", "--label", "salvage", "--to", str(dest))
        self.assertEqual(rc, 0, out)
        self.assertEqual((dest / "salvage" / "notes" / "x.txt").read_text(), "x" * 5000)
        self.assertNotIn("password", self.cfg.read_text().lower())

    def test_incomplete_copy_blocks(self):
        self.bk("init")
        rc, out = self.bk("push", "--label", "salvage", str(self.src), FAKE_SSH_FAIL_UPLOAD_AFTER="1")
        self.assertEqual(rc, 1)
        self.assertIn("INCOMPLETE", out)
        self.assertEqual(self.bk("status", "--label", "salvage")[0], 1)
        rc, out = self.bk("verify", "--label", "salvage")
        self.assertEqual(rc, 1)
        self.assertTrue(list(self.dest.rglob("*.partial")))           # nothing deleted on the destination

    def test_hash_mismatch_blocks(self):
        self.bk("init")
        rc, out = self.bk("push", "--label", "salvage", str(self.src), FAKE_SSH_CORRUPT_READ="x.txt")
        self.assertEqual(rc, 1)
        self.assertIn("HASH_MISMATCH", out)
        self.assertEqual(self.bk("status", "--label", "salvage")[0], 1)

    def test_restore_failure_blocks(self):
        (self.src / "M.bundle").write_bytes(b"not a bundle")
        self.bk("init")
        rc, out = self.bk("push", "--label", "salvage", str(self.src))
        self.assertEqual(rc, 1)
        self.assertIn("RESTORE_FAILED", out)
        self.assertEqual(self.bk("status", "--label", "salvage")[0], 1)

    def test_password_in_config_rejected(self):
        cfg = json.loads(self.cfg.read_text())
        cfg["password"] = "x"
        self.cfg.write_text(json.dumps(cfg))
        rc, out = self.bk("check")
        self.assertNotEqual(rc, 0)
        self.assertIn("must not contain passwords", out)

    def test_shipped_template_never_connects(self):
        tpl = json.loads((ROOT / "verified_agent_loop" / "templates" / "backup.example.json").read_text())
        tpl["status_dir"] = str(self.tmp / "status")
        tpl["ssh_executable"] = str(STUBS / "fake_ssh.py")
        self.cfg.write_text(json.dumps(tpl))
        log = self.tmp / "ssh_calls"
        rc, out = self.bk("check", FAKE_SSH_LOG=str(log))
        self.assertNotEqual(rc, 0)
        self.assertIn("template placeholders", out)
        self.assertFalse(self.dest.exists())        # no connection: the fake destination was never touched
        self.assertFalse(log.exists())


class BackupCollisions(BackupBase):
    """R1: two sources must never land on the same destination path."""

    def test_same_file_name_rejected_before_any_copy(self):
        (self.tmp / "one").mkdir()
        (self.tmp / "two").mkdir()
        (self.tmp / "one" / "data.txt").write_text("FIRST")
        (self.tmp / "two" / "data.txt").write_text("SECOND")
        self.bk("init")
        rc, out = self.bk("push", "--label", "dup", str(self.tmp / "one" / "data.txt"), str(self.tmp / "two" / "data.txt"))
        self.assertEqual(rc, 1, out)
        self.assertIn("collision", out)
        self.assertEqual(self.bk("status", "--label", "dup")[0], 1)
        self.assertFalse(list(self.dest.rglob("*_dup*")))

    def test_same_directory_name_rejected(self):
        for top in ("a", "b"):
            (self.tmp / top / "notes").mkdir(parents=True)
            (self.tmp / top / "notes" / f"{top}.txt").write_text(top)
        self.bk("init")
        rc, out = self.bk("push", "--label", "dirs", str(self.tmp / "a" / "notes"), str(self.tmp / "b" / "notes"))
        self.assertEqual(rc, 1, out)
        self.assertIn("collision", out)


if __name__ == "__main__":
    unittest.main()
