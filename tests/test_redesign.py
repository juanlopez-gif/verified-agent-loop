"""1.6.1 — a task that cannot start goes back to the decider; preconditions are tested like checks
(docs/contract-defects.md, D20-D25)."""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, TASK_FILES, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import checks as K  # noqa: E402
import contract as C  # noqa: E402


def pre(*pcs):
    return {"contract": {"preconditions": [p if isinstance(p, dict) else {"cmd": p, "expect_exit": 0} for p in pcs]}}


def impl_sessions(e):
    return sum(c.startswith("implementer") for c in e.calls())


class PreconditionsAtIssue(unittest.TestCase):
    def test_D23_a_precondition_written_for_the_repository_is_rejected_before_any_session(self):
        """The controller runs preconditions from its home directory: `git` without a repository fails."""
        e = Env()
        e.scenario(decider=[pre("git cat-file -e HEAD^{commit}"), {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertIn("preconditions[0] exits 128", out)
        self.assertIn("not the repository", out)
        self.assertEqual((st["status"], st["not_ready_count"], st["impl_attempts"]), ("DONE", 1, 1), out)

    def test_D23_the_same_precondition_with_the_repository_named_is_accepted(self):
        e = Env()
        e.scenario(decider=[pre(f"git -C {e.repo} cat-file -e HEAD^{{commit}}"), GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual((e.state("P1-T01")["status"], e.state("P1-T01")["not_ready_count"]), ("DONE", 0), out)

    def test_D21_pgrep_f_that_matches_its_own_shell_is_rejected_by_lint(self):
        for cmd in ("! pgrep -f run_evaluation.py", "test -z \"$(pgrep -af run_x.py)\""):
            self.assertTrue(K.lint({"preconditions": [{"cmd": cmd}]}), cmd)
        for cmd in ("! pgrep -f '[r]un_evaluation.py'", "! pgrep -x sleep", "! kill -0 \"$(cat /tmp/x.pid)\" 2>/dev/null"):
            self.assertEqual(K.lint({"preconditions": [{"cmd": cmd}]}), [], cmd)

    def test_the_decider_command_runs_the_preconditions_too(self):
        e = Env()
        e.scenario(decider=[pre("test -f relative/file")])
        e.run("run", "--max-tasks", "1")
        import subprocess
        p = subprocess.run([sys.executable, str(CORE / "checks.py"), "--config", str(e.tmp / "project.json"),
                            str(e.tmp / "state/tasks/P1-T01/contract.json")], capture_output=True, text=True, env=e.env)
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("NOT_READY: preconditions[0] exits 1", p.stdout)

    def test_the_contract_form_says_where_and_when_preconditions_run(self):
        form = K.form_summary()
        self.assertIn("NOT from the repository", form)
        self.assertIn("before EVERY implementer launch", form)
        self.assertIn("every non-empty, non-comment line ADDED to a dependency file", form)

    def test_wait_s_must_be_a_positive_integer(self):
        base = {"task_type": "FEATURE", "adversarial_cases": ["x"]}
        ok = C._type_rules({**base, "preconditions": [{"cmd": "true", "expect_exit": 0, "wait_s": 60}]}, {}, [], [])
        bad = C._type_rules({**base, "preconditions": [{"cmd": "true", "expect_exit": 0, "wait_s": "1h"}]}, {}, [], [])
        self.assertEqual(ok, [])
        self.assertIn("wait_s", " ".join(bad))


class StalePrecondition(unittest.TestCase):
    def test_D24_a_contract_precondition_true_only_before_cycle_1_aborts_as_a_contract_defect(self):
        """The precondition says the file the task creates does not exist. Cycle 1 is rejected mechanically
        (budget), the repository stays on the task branch with the file, and cycle 2 could never start."""
        e = Env()
        e.scenario(decider=[{"contract": {"preconditions": [{"cmd": f"test ! -e {e.repo}/tests/test_orders.py", "expect_exit": 0}],
                                          "complexity_budget": {"max_net_loc": 1}}},
                            {"task_id": "P1-T01b"}, GATE],
                   implementer=[{"files": TASK_FILES}])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["impl_attempts"], st.get("abort_cause")), ("ABORTED", 1, "CONTRACT_DEFECT"), out)
        self.assertEqual(impl_sessions(e), 1, e.calls())
        self.assertNotIn("WAITING FOR YOUR ANSWER", out)
        report = Path(st["last_fail"]).read_text()
        self.assertIn("The controller reported a contract defect in cycle 1", report)
        self.assertIn("held before cycle 1 and fails before cycle 2", report)
        self.assertTrue(st["last_commit"]["commit"])                        # the work can be adopted
        defects = (e.tmp / "state" / "contract_defects.jsonl").read_text()
        self.assertIn('"task_id": "P1-T01"', defects)

    def test_a_project_precondition_that_fails_later_is_still_a_question(self):
        """Its cause is the environment (a backup that went stale), not the contract."""
        marker = "$HOME/first_launch_done"
        e = Env(required_preconditions=[{"task_regex": "^P1-T01$", "why": "fresh backup",
                                         "cmd": f"test ! -e {marker} && touch {marker}", "expect_exit": 0}])
        e.scenario(decider=[{"contract": {"complexity_budget": {"max_net_loc": 1}}}], implementer=[{"files": TASK_FILES}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "IMPLEMENTING", out)
        self.assertIn("WAITING FOR YOUR ANSWER: P1-T01: precondition failed", out)
        self.assertIn("REDESIGN <why>", out)


class OperatorRedesign(unittest.TestCase):
    def _blocked(self):
        e = Env(required_preconditions=[{"task_regex": "^P1-T01$", "cmd": "test -f /nonexistent/backup-verified",
                                         "expect_exit": 0, "why": "verified backup"}])
        e.scenario(decider=[{}, {"task_id": "P1-T01b"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("no answer to: P1-T01: precondition failed", out)
        return e

    def test_REDESIGN_sends_the_task_back_to_the_decider_without_a_manual_edit(self):
        e = self._blocked()
        e.answer("REDESIGN the backup folder was retired; this task must not require it")
        rc, out = e.run("run", "--max-tasks", "2")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["abort_cause"], st["impl_attempts"]), ("ABORTED", "CONTRACT_DEFECT", 0), out)
        report = Path(st["last_fail"]).read_text()
        self.assertIn("The operator reported a contract defect", report)
        self.assertIn("the backup folder was retired", report)
        self.assertEqual(e.state("P1-T01b")["status"], "DONE", out)          # the redesign runs normally
        prompts = (e.tmp / "fake" / "prompts.log").read_text()
        self.assertIn("P1-T01 was ABORTED because a CONTRACT DEFECT was reported", prompts)
        self.assertIn("the backup folder was retired", (e.tmp / "state/control/INSTRUCTIONS.md").read_text())
        self.assertEqual((e.tmp / "state" / "controller.json").read_text().count("precondition failed"), 0)

    def test_any_other_answer_retries_the_same_task(self):
        e = self._blocked()
        e.answer("continue")
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "READY", out)
        self.assertEqual(impl_sessions(e), 0)

    def test_REDESIGN_about_nothing_open_is_plain_text(self):
        e = Env()
        e.scenario(decider=[{"action": "BLOCKED", "reason": "Which folder?"}, {"task_id": "P1-T01"}, GATE])
        e.run("run", "--max-tasks", "1")
        e.answer("REDESIGN whatever")
        rc, out = e.run("run", "--max-tasks", "2")
        self.assertNotIn("CRASHED", out)
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)


class Waiting(unittest.TestCase):
    def test_D25_a_waiting_precondition_is_polled_and_then_the_task_runs(self):
        e = Env(precondition_poll_s=1)
        flag = e.home / "campaign_finished"
        e.scenario(decider=[pre({"cmd": f"test -e {flag}", "expect_exit": 0, "wait_s": 60}), GATE])
        threading.Timer(4, flag.write_text, args=("done",)).start()
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["not_ready_count"], st["impl_attempts"]), ("DONE", 0, 1), out)
        self.assertIn("waiting up to 60 s for a precondition", out)
        self.assertNotIn("WAITING FOR YOUR ANSWER", out)

    def test_a_waiting_precondition_that_never_holds_becomes_a_question(self):
        e = Env(precondition_poll_s=1)
        e.scenario(decider=[pre({"cmd": "test -e /nonexistent/never", "expect_exit": 0, "wait_s": 2})])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("after waiting 2 s", out)
        self.assertEqual(impl_sessions(e), 0)

    def test_WAIT_decisions_are_not_failed_attempts(self):
        e = Env(decider_wait_s=0)
        wait = {"action": "WAIT", "reason": "the measurement run is still alive"}
        e.scenario(decider=[wait, wait, wait, wait, wait, {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertNotIn("no READY contract in 3 attempts", out)
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)

    def test_a_long_WAIT_asks_the_user(self):
        e = Env(decider_wait_s=1, max_decider_wait_s=2)
        e.scenario(decider=[{"action": "WAIT", "reason": "the measurement run is still alive"}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("The decider has answered WAIT for", out)
        self.assertIn("the measurement run is still alive", out)


class Budget(unittest.TestCase):
    def test_D20_zero_dependency_budget_with_a_dependency_file_in_scope_is_rejected(self):
        e = Env(dependency_files=["requirements.txt"])
        scope = {"allowed_files": ["orders.py", "tests/test_orders.py", "requirements.txt"]}
        e.scenario(decider=[{"contract": {"scope": scope}},
                            {"task_id": "P1-T01", "contract": {"scope": scope, "complexity_budget": {"max_new_dependencies": 2}}}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertIn("max_new_dependencies is 0 but allowed_files includes ['requirements.txt']", out)
        self.assertEqual((st["status"], st["not_ready_count"]), ("DONE", 1), out)

    def test_D20_zero_flag_budget_against_an_option_that_exists_nowhere(self):
        e = Env()
        cfg = {"dependency_files": [], "cli_flag_regex": r"add_argument\("}
        c = {"complexity_budget": {"max_new_cli_flags": 0}, "scope": {"allowed_files": []},
             "required_changes": ["the new tool accepts --root <dir>", "it calls int() as orders.py does"]}
        self.assertIn("['--root']", " ".join(K.budget_lint(c, cfg, e.repo)))
        c["complexity_budget"]["max_new_cli_flags"] = 1
        self.assertEqual(K.budget_lint(c, cfg, e.repo), [])
        c["complexity_budget"]["max_new_cli_flags"] = 0
        (e.repo / "tool.py").write_text("p.add_argument('--root')\n")
        e.git("add", "-A")
        e.git("commit", "-q", "-m", "tool")
        self.assertEqual(K.budget_lint(c, cfg, e.repo), [])                  # the option already exists: not new


if __name__ == "__main__":
    unittest.main()
