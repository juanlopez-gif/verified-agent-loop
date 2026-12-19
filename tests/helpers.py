"""Test environment: a throw-away git repo + bare 'GitHub' remote + project config + fake tools."""
import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "verified_agent_loop"
STUBS = ROOT / "tests" / "stubs"

TASK_FILES = {"orders.py": "def parse(q):\n    q = int(q)\n    if q <= 0:\n        raise ValueError(q)\n    return q\n",
              "tests/test_orders.py": "import unittest\nfrom orders import parse\n\n\nclass T(unittest.TestCase):\n"
                                      "    def test_negative(self):\n        self.assertRaises(ValueError, parse, '-3')\n"}
GATE = {"gate": True, "contract": {"task_type": "OPERATIONS", "scope": {"allowed_files": ["docs/gate.md"]},
                                   "mechanical_checks": [{"cmd": "true", "expect_exit": 0}]}}


def sh(*a, cwd=None):
    return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Env:
    def __init__(self, **cfg_over):
        self.tmp = Path(tempfile.mkdtemp(prefix="val-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "repo"
        self.remote = self.tmp / "remote.git"
        sh("git", "init", "-q", "--bare", "-b", "main", str(self.remote))
        sh("git", "init", "-q", "-b", "main", str(self.repo))
        for k, v in (("user.email", "t@t"), ("user.name", "t"),
                     (f"url.{self.remote}.insteadOf", "https://github.com/test/demo.git")):
            sh("git", "config", k, v, cwd=self.repo)
        files = {"RULES.md": "# rules\n", "INVARIANTS.md": "INV-001 determinism\nINV-002 status honesty\n",
                 "docs/P1.md": "# phase 1 plan\n", "orders.py": "def parse(q):\n    return int(q)\n",
                 "tests/__init__.py": "", "tests/test_ok.py": "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                                             "    def test_ok(self):\n        pass\n"}
        for rel, txt in files.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(txt)
        sh("git", "add", "-A", cwd=self.repo)
        sh("git", "commit", "-q", "-m", "init", cwd=self.repo)
        sh("git", "remote", "add", "origin", "https://github.com/test/demo.git", cwd=self.repo)
        sh("git", "push", "-q", "origin", "main", cwd=self.repo)
        self.cfg = {
            "config_schema_version": 1, "project_name": "demo", "state_dir": str(self.tmp / "state"),
            "rules_candidates": [str(self.repo / "RULES.md")], "repo_candidates": [str(self.repo)],
            "plan": {"source": "static", "phases": [{"id": "P1", "plan_file": "docs/P1.md", "gate_task": "P1-GATE"}]},
            "doc_globs": ["*.md", "docs/**"], "code_globs": ["**/*.py"],
            "full_test_command": "python3 -m unittest -q",
            "remote": {"mode": "github_private", "name": "origin", "scanner_cmd": [str(STUBS / "fake_gitleaks")],
                       "allow_url_rewrite": True},   # the tests reach a local bare repository through insteadOf
            "gh_executable": str(STUBS / "fake_gh"),
            "foreign_processes": {"watch_roots": [str(self.repo)], "exe": ["sleep"], "python_modules": ["pytest"],
                                  "python_scripts": ["qualification_runs*.py"]},
            "provider": {"executable": str(STUBS / "fake_claude.py"), "fallback": {"fable": "opus"}},
            "on_phase_close": "continue", "stop_after_phase": "P1", "max_answer_wait_s": 1, "min_free_gb": 0,
            "dry_run": {"require_failing_check_for": []}}
        for k, v in cfg_over.items():
            if isinstance(v, dict) and isinstance(self.cfg.get(k), dict):
                self.cfg[k].update(v)
            else:
                self.cfg[k] = v
        self.write_cfg()
        self.env = {**os.environ, "HOME": str(self.home), "FAKE_STATE": str(self.tmp / "fake"),
                    "FAKE_SCENARIO": str(self.tmp / "scenario.json")}

    def write_cfg(self):
        (self.tmp / "project.json").write_text(json.dumps(self.cfg, indent=1))

    def scenario(self, **roles):
        base = {"decider": [{}, GATE], "implementer": [{"files": TASK_FILES}, {"files": {"docs/gate.md": "ok\n"}}],
                "verifier": [{}], "documenter": [{}]}
        base.update(roles)
        (self.tmp / "scenario.json").write_text(json.dumps(base))

    def run(self, *args, timeout=240, extra_env=None):
        p = subprocess.run([sys.executable, str(CORE / "loop.py"), "--config", str(self.tmp / "project.json"), *args],
                           capture_output=True, text=True, timeout=timeout, env={**self.env, **(extra_env or {})})
        return p.returncode, p.stdout + p.stderr

    def answer(self, text="continue"):
        """Answer the question the controller left pending (it asks it again when it starts)."""
        (self.tmp / "state" / "control" / "ANSWER.md").write_text(text + "\n")

    def state(self, tid):
        return json.loads((self.tmp / "state" / "tasks" / tid / "state.json").read_text())

    def metrics(self):
        f = self.tmp / "state" / "process_metrics.csv"
        if not f.exists():
            return []
        with f.open() as fh:
            return list(csv.DictReader(fh))

    def calls(self):
        f = self.tmp / "fake" / "calls.log"
        return f.read_text().splitlines() if f.exists() else []

    def contexts(self):
        f = self.tmp / "fake" / "context.log"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def git(self, *a, cwd=None):
        return sh("git", *a, cwd=cwd or self.repo)
