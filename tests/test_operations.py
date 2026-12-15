"""1.5.0 — operating the loop unattended: notifications, live status, memory, service (docs/operations.md)."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import project  # noqa: E402
import service  # noqa: E402


def meminfo(tmp: Path, mb: int) -> str:
    f = tmp / "meminfo"
    f.write_text(f"MemTotal:       16000000 kB\nMemFree:          100000 kB\nMemAvailable:   {mb * 1024} kB\n")
    return str(f)


class Notifications(unittest.TestCase):
    def test_start_phase_close_and_stop_are_notified_with_the_project_name(self):
        e = Env()
        out = e.tmp / "notified.txt"
        e.cfg["notify_cmd"] = f'printf "%s\\n" "$VAL_MSG" >> {out}'
        e.write_cfg()
        e.scenario()
        rc, log = e.run("run")
        lines = out.read_text().splitlines()
        self.assertEqual(rc, 0, log)
        self.assertIn("demo: controller started", lines[0])
        self.assertIn("demo: phase P1 closed", lines)

    def test_a_stop_request_is_notified(self):
        e = Env()
        out = e.tmp / "notified.txt"
        e.cfg["notify_cmd"] = f'printf "%s\\n" "$VAL_MSG" >> {out}'
        e.write_cfg()
        e.scenario()
        (e.tmp / "state" / "control").mkdir(parents=True)
        (e.tmp / "state" / "control" / "STOP").write_text("")
        rc, log = e.run("run")
        self.assertEqual(rc, 0, log)
        self.assertIn("demo: stopped: STOP requested", out.read_text().splitlines())

    def _critical(self, e, verifier):
        crit = {"risk_level": "CRITICAL", "affected_invariants": ["INV-002"],
                "critical_controls": {"independent_evidence": "enumeration", "backup_precondition": "NOT_APPLICABLE: none",
                                      "fresh_environment": "NOT_APPLICABLE: no packaging change"}}
        e.cfg["provider"]["models"] = {"verifier": {"routine": "opus", "hard": "opus", "critical": "fable"}}
        e.write_cfg()
        e.scenario(decider=[{"contract": crit}, GATE], verifier=verifier)
        rc, log = e.run("run", "--max-tasks", "1", extra_env={"FAKE_FABLE_LIMIT": "1"})
        rows = [json.loads(x) for x in (e.tmp / "state" / "sessions.jsonl").read_text().splitlines()]
        return log, [r for r in rows if r.get("wanted")]

    def test_a_model_out_of_usage_falls_back_at_once_and_the_session_is_on_record(self):
        e = Env(provider={"limit_wait_s": 1, "max_limit_wait_s": 60})
        log, subs = self._critical(e, [{}])
        self.assertEqual(e.state("P1-T01")["status"], "DONE", log)
        self.assertIn("out of usage; fallback opus", log)
        self.assertNotIn("subscription usage limit; waiting", log)
        self.assertEqual([(r["task_id"], r["role"], r["wanted"], r["model"], r["ok"]) for r in subs],
                         [("P1-T01", "verifier", "fable", "opus", True)])
        rc, out = e.run("usage")
        self.assertIn("sessions run by a fallback model (1):", out)
        self.assertIn("wanted fable, ran opus", out)

    def test_when_the_fallback_model_is_out_of_usage_too_the_loop_waits_and_asks_for_the_wanted_model_again(self):
        e = Env(provider={"limit_wait_s": 1, "max_limit_wait_s": 60})
        log, subs = self._critical(e, [{}, {"error": "You've hit your weekly limit · resets Dec 10, 7am"}, {}])   # steps 0 and 2 never run: fable
        self.assertEqual(e.state("P1-T01")["status"], "DONE", log)
        self.assertIn("subscription usage limit; waiting", log)
        self.assertEqual(e.calls().count("verifier fable"), 2, e.calls())
        self.assertEqual([(r["model"], r["ok"]) for r in subs], [("opus", True)], subs)   # waits are not sessions

    def test_a_usage_limit_wait_is_notified_once_and_the_loop_goes_on(self):
        e = Env(provider={"limit_wait_s": 1, "max_limit_wait_s": 60})
        out = e.tmp / "notified.txt"
        e.cfg["notify_cmd"] = f'printf "%s\\n" "$VAL_MSG" >> {out}'
        e.write_cfg()
        limit = {"error": "You've hit your weekly limit · resets Dec 10, 7am"}
        e.scenario(decider=[limit, limit, {}, GATE])
        rc, log = e.run("run")
        said = [x for x in out.read_text().splitlines() if "usage limit reached" in x]
        self.assertEqual(rc, 0, log)
        self.assertEqual(len(said), 1, said)
        self.assertIn("resets Dec 10, 7am", said[0])
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", log)

    def test_a_failing_notify_command_is_logged_and_does_not_stop_the_loop(self):
        e = Env(notify_cmd="exit 7")
        e.scenario()
        rc, log = e.run("run")
        self.assertEqual(rc, 0, log)
        self.assertIn("notify_cmd failed (exit 7)", log)
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", log)

    def test_notify_github_requests_the_workflow_with_the_message(self):
        tmp = Path(tempfile.mkdtemp(prefix="val-test-"))
        gh = tmp / "gh"
        gh.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp / "args"}\n')
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        run = lambda *a, **env: subprocess.run([sys.executable, str(CORE / "notify_github.py"), "--gh", str(gh), *a],
                                               capture_output=True, text=True, env={**os.environ, **env})
        p = run("--repo", "o/r", VAL_MSG="demo: phase  P1\nclosed")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((tmp / "args").read_text().splitlines(),
                         ["workflow", "run", "notify.yml", "-f", "message=demo: phase P1 closed", "-R", "o/r"])
        self.assertEqual(run(VAL_MSG="").returncode, 1)
        self.assertEqual(subprocess.run([sys.executable, str(CORE / "notify_github.py"), "--gh", "/nonexistent/gh",
                                         "--message", "x"], capture_output=True).returncode, 1)


class LiveStatus(unittest.TestCase):
    def test_status_says_whether_a_controller_is_running(self):
        e = Env()
        e.scenario()
        e.run("run")
        rc, out = e.run("status")
        self.assertIn("controller: NOT RUNNING", out)

    def test_last_status_names_the_running_session(self):
        e = Env()
        seen = e.tmp / "seen.txt"
        # the fake provider is slow enough to be observed only through a hook: the notify command of the
        # phase close copies the status file, which by then was rewritten by every session
        e.cfg["notify_cmd"] = f'cat {e.tmp / "state" / "LAST_STATUS.txt"} >> {seen}'
        e.write_cfg()
        e.scenario()
        rc, log = e.run("run")
        self.assertEqual(rc, 0, log)
        self.assertRegex(seen.read_text(), r"RUNNING: session \d+_documenter \[")


class Memory(unittest.TestCase):
    def test_available_memory_is_read_and_absence_is_none(self):
        tmp = Path(tempfile.mkdtemp(prefix="val-test-"))
        self.assertEqual(project.mem_available_mb(meminfo(tmp, 3000)), 3000)
        self.assertIsNone(project.mem_available_mb(str(tmp / "missing")))
        (tmp / "odd").write_text("MemTotal: 1 kB\n")
        self.assertIsNone(project.mem_available_mb(str(tmp / "odd")))

    def test_no_session_starts_without_memory_and_the_user_is_asked(self):
        e = Env(min_free_mem_mb=2000, mem_wait_s=2, mem_poll_s=1)
        e.cfg["meminfo_file"] = meminfo(e.tmp, 500)
        e.write_cfg()
        e.scenario()
        rc, log = e.run("run")
        self.assertEqual(rc, 1, log)
        self.assertIn("500 MB available, 2000 MB required", log)
        self.assertIn("min_free_mem_mb = 2000", log)
        self.assertEqual(e.calls(), [], "no session may start")

    def test_enough_memory_or_no_report_does_not_delay(self):
        for over in ({"meminfo": 5000}, {"meminfo": None}):
            e = Env(min_free_mem_mb=2000)
            e.cfg["meminfo_file"] = meminfo(e.tmp, over["meminfo"]) if over["meminfo"] else str(e.tmp / "none")
            e.write_cfg()
            e.scenario()
            rc, log = e.run("run")
            self.assertEqual(rc, 0, log)
            self.assertNotIn("memory:", log)

    def test_preflight_reports_memory_when_configured(self):
        e = Env(min_free_mem_mb=2000)
        e.cfg["meminfo_file"] = meminfo(e.tmp, 500)
        e.write_cfg()
        rc, out = e.run("preflight")
        self.assertRegex(out, r"\[PENDING\] available memory >= 2000 MB: 500 MB")


class Independence(unittest.TestCase):
    def test_role_sessions_do_not_use_the_users_memory_unless_configured(self):
        e = Env()
        e.scenario()
        rc, log = e.run("run")
        roles = [c for c in e.contexts() if c["kind"] in ("decider", "implementer", "verifier", "documenter")]
        self.assertEqual(rc, 0, log)
        self.assertEqual({c["kind"] for c in roles}, {"decider", "implementer", "verifier", "documenter"})
        self.assertEqual({c["auto_memory_off"] for c in roles}, {"1"})
        e2 = Env(provider={"user_memory": True})
        e2.scenario()
        e2.run("run", extra_env={"CLAUDE_CODE_DISABLE_AUTO_MEMORY": ""})
        self.assertNotIn("1", {c["auto_memory_off"] for c in e2.contexts() if c["kind"] == "decider"})


class Service(unittest.TestCase):
    def test_unit_restarts_crashes_but_not_the_controllers_own_exits_and_is_not_enabled(self):
        u = service.render("demo", 'python3 loop.py --config "/a b/p.json" run', "/var/log/x.log",
                           {"HOME": "/h", "TOKEN": 'a"b$c%d'})
        self.assertIn('ExecStart=/bin/sh -c "exec python3 loop.py --config \\"/a b/p.json\\" run"', u)
        for line in ("Restart=on-failure", "RestartPreventExitStatus=1 2 3", "StartLimitBurst=5",
                     "KillMode=control-group", "StandardOutput=append:/var/log/x.log",
                     'Environment="TOKEN=a\\"b$$c%%d"'):
            self.assertIn(line, u)
        self.assertNotIn("[Install]", u)

    def test_names_and_commands_are_validated(self):
        self.assertEqual(service.unit_name("my-loop_1"), "val-my-loop_1.service")
        self.assertRaises(SystemExit, service.unit_name, "a/b")
        self.assertRaises(SystemExit, service.render, "x", "a\nb", None, {})

    def test_print_shows_the_unit_and_writes_nothing(self):
        cfg = Path(tempfile.mkdtemp(prefix="val-test-"))
        p = subprocess.run([sys.executable, str(CORE / "service.py"), "install", "--name", "t", "--exec", "true",
                            "--env", "A=1", "--print"], capture_output=True, text=True,
                           env={**os.environ, "XDG_CONFIG_HOME": str(cfg)})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('Environment="A=1"', p.stdout)
        self.assertEqual(list(cfg.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
