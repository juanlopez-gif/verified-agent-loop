"""1.4.0 — the contract is tested before the implementer starts (docs/contract-defects.md, D2-D12)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, TASK_FILES, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import checks as K  # noqa: E402

UNITTEST = {"cmd": "python3 -m unittest tests.test_orders", "expect_exit": 0}   # fails on the base, passes when done


def mc(*cmds):
    return {"contract": {"mechanical_checks": [c if isinstance(c, dict) else {"cmd": c, "expect_exit": 0} for c in cmds]}}


def impl_sessions(e):
    return sum(c.startswith("implementer") for c in e.calls())


class Lint(unittest.TestCase):
    def test_forced_exit_status_is_recognised(self):
        for cmd in ("pytest -q || true", "make test; exit 0", "bash -c 'run_x; exit 0'", "x || :", "(a && b) || exit 0"):
            self.assertTrue(K.lint({"mechanical_checks": [{"cmd": cmd}]}), cmd)
        for cmd in ("pytest -q", "test -f a || test -f b", "grep -q true file", "sh -c 'exit 0 && run'"):
            self.assertEqual(K.lint({"mechanical_checks": [{"cmd": cmd}]}), [], cmd)

    def test_D2_a_check_that_cannot_be_parsed_never_reaches_the_implementer(self):
        e = Env()
        e.scenario(decider=[mc('echo "unterminated'), {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertIn("cannot be parsed by /bin/sh", out)
        self.assertEqual((st["status"], st["not_ready_count"], st["impl_attempts"]), ("DONE", 1, 1), out)

    def test_D3_a_check_with_a_forced_exit_status_is_rejected(self):
        e = Env()
        e.scenario(decider=[mc("python3 -m unittest -q || true"), {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("forces its own exit status", out)
        self.assertEqual(e.state("P1-T01")["not_ready_count"], 1, out)

    def test_D4_a_file_both_allowed_and_forbidden_is_a_contradiction(self):
        e = Env()
        bad = {"contract": {"scope": {"allowed_files": ["orders.py", "tests/test_orders.py"], "forbidden_paths": ["tests/**"]}}}
        e.scenario(decider=[bad, {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("scope contradiction: ['tests/test_orders.py']", out)
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)


class DryRun(unittest.TestCase):
    def test_D7_no_check_that_tells_done_from_not_done_is_not_ready(self):
        """A BUGFIX whose checks all pass before any work has no test of its own outcome. The contract goes
        back to the decider twice (no check; a check that already passes) and costs no implementer session."""
        e = Env(dry_run={"require_failing_check_for": ["BUGFIX"]})
        e.scenario(decider=[{}, {"task_id": "P1-T01", **mc("true")}, {"task_id": "P1-T01", **mc(UNITTEST)}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertIn("needs at least one entry in mechanical_checks that fails on the base state", out)
        self.assertIn("no mechanical check was seen to fail on the base state", out)
        self.assertEqual((st["status"], st["not_ready_count"], st["impl_attempts"]), ("DONE", 2, 1), out)
        self.assertEqual(impl_sessions(e), 1)
        dr = json.loads((e.tmp / "state/tasks/P1-T01/dry_run.json").read_text())
        self.assertEqual((dr["accepted"], dr["checks"][0]["class"]), (True, "FAILS_ON_BASE"))
        self.assertEqual(e.git("worktree", "list").count("\n"), 0)            # the temporary worktree is gone

    def test_D7_a_command_that_does_not_exist_cannot_run_but_a_script_the_task_creates_may_be_missing(self):
        e = Env()
        e.scenario(decider=[mc("no_such_tool_val_xyz --check"), {"task_id": "P1-T01", **mc("./tools/check.sh")},
                            {"task_id": "P1-T01b"}],
                   implementer=[{"files": {**TASK_FILES, "x.md": "y\n"}}, {"files": TASK_FILES}],
                   verifier=[{}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("mechanical_checks[0] cannot run", out)
        dr = json.loads((e.tmp / "state/tasks/P1-T01/dry_run.json").read_text())
        self.assertEqual((dr["accepted"], dr["checks"][0]["class"], dr["checks"][0]["exit"]), (True, "FAILS_ON_BASE", 127))

    def test_dry_run_record_is_named_to_the_implementer_and_gates_are_not_asked_to_fail(self):
        e = Env(dry_run={"require_failing_check_for": ["BUGFIX", "OPERATIONS"], "skip_task_types": ["OPERATIONS"]})
        e.scenario(decider=[mc(UNITTEST), GATE])
        rc, out = e.run("run")
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", out)
        self.assertFalse((e.tmp / "state/tasks/P1-GATE/dry_run.json").exists())


class Adoption(unittest.TestCase):
    def scenario(self, e, second):
        e.scenario(decider=[{}, *second, GATE],
                   implementer=[{"files": TASK_FILES, "override": {"status": "CONTRACT_DEFECT", "reason": "AC9 cannot pass"}},
                                {"files": {"tests/test_orders.py": TASK_FILES["tests/test_orders.py"] + "# reviewed\n"}},
                                {"files": {"docs/gate.md": "ok\n"}}])

    def test_D6_a_redesigned_task_continues_the_branch_of_the_aborted_one(self):
        e = Env()
        self.scenario(e, [{"task_id": "P1-T01b", "contract": {"adopt_from": "P1-T01"}}])
        rc, out = e.run("run", "--max-tasks", "3")
        self.assertEqual(e.state("P1-T01")["status"], "ABORTED", out)
        self.assertEqual(e.state("P1-T01b")["status"], "DONE", out)
        self.assertEqual(e.state("P1-T01b")["adopt_commit"], e.state("P1-T01")["last_commit"]["commit"])
        self.assertEqual(e.git("show", "main:orders.py"), TASK_FILES["orders.py"].strip())   # written only by P1-T01
        self.assertIn("# reviewed", e.git("show", "main:tests/test_orders.py"))

    def test_D8_adopted_commits_count_in_full_and_a_budget_they_already_break_is_not_ready(self):
        e = Env()
        self.scenario(e, [{"task_id": "P1-T01b", "contract": {"adopt_from": "P1-T01", "complexity_budget": {"max_files_changed": 0}}},
                          {"task_id": "P1-T01b", "contract": {"adopt_from": "P1-T01"}}])
        rc, out = e.run("run", "--max-tasks", "3")
        self.assertIn("already breaks this contract", out)
        self.assertIn("measured from the merge-base of main and the task branch", out)
        self.assertEqual((e.state("P1-T01b")["status"], e.state("P1-T01b")["not_ready_count"]), ("DONE", 1), out)

    def test_adopt_from_must_name_an_aborted_task_with_a_commit(self):
        e = Env()
        e.scenario(decider=[{"contract": {"adopt_from": "P1-T77"}}, {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("adopt_from 'P1-T77': not an ABORTED task with a recorded commit", out)


class DocumenterOwned(unittest.TestCase):
    FORBID = {"contract": {"scope": {"forbidden_paths": ["CHANGELOG.md"]}}}

    def test_D9_a_document_the_project_gives_to_the_documenter_cannot_be_forbidden_to_it(self):
        e = Env(documenter_owned_docs=["CHANGELOG.md"])
        e.scenario(decider=[self.FORBID])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertIn("P1-T01", e.git("show", "main:CHANGELOG.md"))

    def test_D9_without_that_setting_the_prohibition_still_binds_the_documenter(self):
        e = Env()
        e.scenario(decider=[self.FORBID])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertNotEqual(e.state("P1-T01")["status"], "DONE", out)

    def test_D9_the_implementer_is_still_bound_by_the_prohibition(self):
        e = Env(documenter_owned_docs=["CHANGELOG.md"])
        e.scenario(decider=[{"contract": {"scope": {"allowed_files": ["orders.py", "tests/test_orders.py", "CHANGELOG.md"],
                                                    "forbidden_paths": ["docs/**"]}, "complexity_budget": {"max_files_changed": 3}}}],
                   implementer=[{"files": {**TASK_FILES, "docs/x.md": "no\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "ABORTED", out)


class DeciderForm(unittest.TestCase):
    def test_D11_the_decider_is_given_the_enforced_form_and_a_command_to_validate_with(self):
        e = Env()
        e.scenario()
        e.run("run", "--max-tasks", "1")
        prompt = (e.tmp / "fake" / "prompts.log").read_text()
        self.assertIn("CONTRACT FORM", prompt)
        self.assertIn("complexity: one of routine, hard, critical", prompt)
        self.assertIn('{"cmd": "<shell command>", "expect_exit": <integer>}', prompt)
        self.assertRegex(prompt, r"VALIDATE-CMD: \S+ \S+checks\.py --config \S+project\.json")

    def test_D11_the_validation_command_reports_what_the_controller_would_reject(self):
        e = Env(dry_run={"require_failing_check_for": ["BUGFIX"]})
        c = json.loads((CORE / "templates" / "contract.example.json").read_text())
        f = e.tmp / "c.json"

        def check(*extra, **over):
            f.write_text(json.dumps({**c, **over}))
            p = subprocess.run([sys.executable, str(CORE / "checks.py"), "--config", str(e.tmp / "project.json"), str(f), *extra],
                               capture_output=True, text=True, env=e.env)
            return p.returncode, p.stdout + p.stderr
        self.assertEqual(check()[0], 0)
        rc, out = check(complexity="medium", mechanical_checks=["python3 -m unittest"])
        self.assertEqual(rc, 1)
        self.assertIn("complexity 'medium' not in", out)
        self.assertIn("mechanical_checks must be a list of {cmd, expect_exit}", out)
        rc, out = check(mechanical_checks=[])             # seen without running anything
        self.assertEqual(rc, 1)
        self.assertIn("needs at least one entry in mechanical_checks", out)
        rc, out = check("--dry-run")                      # the template's own check fails on the base: accepted
        self.assertEqual(rc, 0, out)
        self.assertIn("FAILS_ON_BASE", out)
        rc, out = check("--dry-run", mechanical_checks=[{"cmd": "true", "expect_exit": 0}])
        self.assertEqual(rc, 1)
        self.assertIn("no mechanical check was seen to fail on the base state", out)


class PostMerge(unittest.TestCase):
    def test_D12_a_red_post_merge_check_makes_repairing_main_the_next_task_and_closes_the_gate(self):
        e = Env()
        green = e.home / "ci_green"
        e.cfg["post_merge_check"] = {"cmd": f'test -n "$VAL_MERGE_SHA" && test -f {green}', "red_exit": 1}
        e.write_cfg()
        fix = {"task_id": "P1-FIX", "contract": {"scope": {"allowed_files": ["fix.txt"]}}}
        e.scenario(decider=[{}, GATE, GATE, GATE, fix, GATE],
                   implementer=[{"files": TASK_FILES}, {"files": {"fix.txt": "repaired\n"}}, {"files": {"docs/gate.md": "ok\n"}}])
        flag = e.tmp / "state" / "control" / "MAIN_RED.md"
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)             # the merge itself stands
        self.assertIn("post-merge check RED", out)
        self.assertIn(e.state("P1-T01")["merge_sha"], flag.read_text())
        rc, out = e.run("run", "--max-tasks", "1")                              # the decider tries the gate
        self.assertIn("main is red", out)
        self.assertIn("MAIN IS RED", (e.tmp / "fake" / "prompts.log").read_text())
        self.assertFalse((e.tmp / "state/tasks/P1-GATE/contract.v1.json").exists())
        green.write_text("")                                                    # the repair makes the check pass
        e.answer()
        rc, out = e.run("run")
        self.assertEqual(e.state("P1-FIX")["status"], "DONE", out)
        self.assertFalse(flag.exists())
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", out)

    def test_D12_an_undetermined_result_is_logged_and_does_not_mark_main_red(self):
        e = Env()
        e.cfg["post_merge_check"] = {"cmd": "exit 4", "red_exit": 1}
        e.write_cfg()
        e.scenario()
        rc, out = e.run("run")
        self.assertIn("post-merge check UNKNOWN", out)
        self.assertFalse((e.tmp / "state" / "control" / "MAIN_RED.md").exists())
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", out)


if __name__ == "__main__":
    unittest.main()
