"""1.6.0 — checks proved on the base state, records that survive a restart, usage, stop between tasks."""
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, TASK_FILES, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import contract as C  # noqa: E402

UNITTEST = "python3 -m unittest tests.test_orders"   # fails on the base (no such module), passes when done
DEFECT = {"files": TASK_FILES, "override": {"status": "CONTRACT_DEFECT", "reason": "AC9 cannot pass"}}


def mc(*checks, **more):
    return {"contract": {"mechanical_checks": [{"expect_exit": 0, **c} for c in checks], **more}}


def dry(e, tid="P1-T01"):
    return json.loads((e.tmp / "state" / "tasks" / tid / "dry_run.json").read_text())


class BaseDeclaration(unittest.TestCase):
    def test_form_of_the_declaration(self):
        c = json.loads((CORE / "templates" / "contract.example.json").read_text())
        kw = {"known_invariants": {"INV-001", "INV-002"}, "code_globs": ["**/*.py"], "doc_globs": ["*.md"]}

        def errs(**check):
            return C.validate_contract({**c, "mechanical_checks": [{"cmd": "true", **check}]}, **kw)
        base = errs()
        self.assertEqual(errs(on_base="pass"), base)
        self.assertEqual(errs(on_base="fail", base_output="No module named"), base)
        self.assertTrue(any("on_base must be" in x for x in errs(on_base="maybe")))
        self.assertTrue(any("needs base_output" in x for x in errs(on_base="fail")))
        self.assertTrue(any("needs base_output" in x for x in errs(on_base="fail", base_output="(unclosed")))
        bad = C.validate_contract({**c, "check_self_tests": ["true"]}, **kw)
        self.assertTrue(any("check_self_tests must be a list" in x for x in bad))

    def test_a_check_that_fails_on_the_base_for_another_reason_is_not_ready(self):
        # D19: the oracle fails before the task is done, but because of its own mistake
        e = Env()
        e.scenario(decider=[mc({"cmd": UNITTEST, "on_base": "fail", "base_output": "sequence changed"}),
                            {"task_id": "P1-T01", **mc({"cmd": UNITTEST, "on_base": "fail",
                                                        "base_output": "No module named|ModuleNotFound"})}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertIn("fails on the base state, but not for the declared reason", out)
        self.assertEqual((st["status"], st["not_ready_count"], st["impl_attempts"]), ("DONE", 1, 1), out)
        self.assertEqual(dry(e)["checks"][0]["declared"], "AS_DECLARED")

    def test_a_declaration_the_base_state_contradicts_is_not_ready(self):
        e = Env()
        e.scenario(decider=[mc({"cmd": UNITTEST, "on_base": "pass"}),
                            {"task_id": "P1-T01", **mc({"cmd": "true", "on_base": "fail", "base_output": "x"})},
                            {"task_id": "P1-T01", **mc({"cmd": "true", "on_base": "pass"})}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("is declared on_base='pass' but it fails on the base state", out)
        self.assertIn("is declared on_base='fail' but it passes on the base state", out)
        self.assertEqual((e.state("P1-T01")["status"], e.state("P1-T01")["not_ready_count"]), ("DONE", 2), out)

    def test_the_declaration_is_mandatory_when_the_project_says_so(self):
        e = Env(dry_run={"declare_base": "always"})
        e.scenario(decider=[mc({"cmd": UNITTEST}),
                            {"task_id": "P1-T01", **mc({"cmd": UNITTEST, "on_base": "fail", "base_output": "orders"})},
                            {"gate": True, "contract": {**GATE["contract"], "mechanical_checks": [
                                {"cmd": "true", "expect_exit": 0, "on_base": "pass"}]}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("does not declare `on_base` (it fails on the base state)", out)
        self.assertEqual((e.state("P1-T01")["status"], e.state("P1-T01")["not_ready_count"]), ("DONE", 1), out)
        self.assertIn("DECLARE-BASE: every mechanical check must declare on_base", (e.tmp / "fake" / "prompts.log").read_text())

    def test_by_default_it_is_mandatory_only_for_a_task_that_adopts_existing_code(self):
        e = Env()
        test = "python3 -m unittest tests.test_orders"
        e.scenario(decider=[mc({"cmd": test}),   # no adoption: no declaration needed
                            {"task_id": "P1-T01b", **mc({"cmd": test}, adopt_from="P1-T01")},
                            {"task_id": "P1-T01b", **mc({"cmd": test, "on_base": "pass"}, adopt_from="P1-T01")}, GATE],
                   implementer=[DEFECT, {"files": {"tests/test_orders.py": TASK_FILES["tests/test_orders.py"] + "# reviewed\n"}},
                                {"files": {"docs/gate.md": "ok\n"}}])
        rc, out = e.run("run", "--max-tasks", "3")
        self.assertIn("P1-T01b: NOT_READY — mechanical_checks[0] does not declare `on_base` (it passes on the base state)", out)
        self.assertEqual((e.state("P1-T01b")["status"], e.state("P1-T01b")["not_ready_count"]), ("DONE", 1), out)
        self.assertEqual(dry(e, "P1-T01b")["base"], e.state("P1-T01")["last_commit"]["commit"])

    def test_a_failing_self_test_of_the_checks_is_not_ready(self):
        e = Env()
        e.scenario(decider=[mc({"cmd": UNITTEST}, check_self_tests=[{"cmd": "test -f no_such_fixture", "expect_exit": 0}]),
                            {"task_id": "P1-T01", **mc({"cmd": UNITTEST}, check_self_tests=[
                                {"cmd": "test -f no_such_fixture", "expect_exit": 1}])}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("check_self_tests[0] exits 1, expected 0", out)
        self.assertEqual((e.state("P1-T01")["status"], e.state("P1-T01")["not_ready_count"]), ("DONE", 1), out)
        self.assertEqual(dry(e)["self_tests"][0]["exit"], 1)


class Restart(unittest.TestCase):
    def test_a_pending_question_is_asked_again_and_an_answer_written_meanwhile_is_used(self):
        e = Env()
        ctl = e.tmp / "state" / "control"
        e.scenario(decider=[{"action": "BLOCKED", "reason": "Which folder?"}, {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run", "--max-tasks", "1")            # nobody answers within max_answer_wait_s
        self.assertEqual(rc, 1, out)
        self.assertEqual(json.loads((e.tmp / "state" / "controller.json").read_text())["pending_question"], "Which folder?")
        (ctl / "ANSWER.md").write_text("the second one\n")    # written while the controller is down
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("a question was pending when the controller stopped: asking it again", out)
        self.assertIn("ANSWER: the second one", out)
        self.assertIn("**User answer:** the second one", (ctl / "INSTRUCTIONS.md").read_text())
        self.assertEqual(json.loads((e.tmp / "state" / "controller.json").read_text())["pending_question"], "")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)

    def test_aborts_in_a_row_are_counted_across_restarts(self):
        e = Env()
        e.scenario(decider=[{}, {"task_id": "P1-T02"}, GATE], implementer=[DEFECT, DEFECT])
        e.run("run", "--max-tasks", "1")
        self.assertEqual(json.loads((e.tmp / "state" / "controller.json").read_text())["aborts"], 1)
        rc, out = e.run("run", "--max-tasks", "1")            # a new controller process
        self.assertIn("Two tasks aborted in a row (last P1-T02", out)
        self.assertEqual(rc, 1, out)


class Records(unittest.TestCase):
    def test_a_contract_defect_and_its_redesign_are_recorded_by_the_controller(self):
        e = Env()
        e.scenario(decider=[{}, {"task_id": "P1-T01b", **mc({"cmd": "true", "on_base": "pass"}, adopt_from="P1-T01")}, GATE],
                   implementer=[DEFECT, {"files": {"tests/test_orders.py": TASK_FILES["tests/test_orders.py"] + "# reviewed\n"}},
                                {"files": {"docs/gate.md": "ok\n"}}])
        rc, out = e.run("run", "--max-tasks", "3")
        rows = [json.loads(x) for x in (e.tmp / "state" / "contract_defects.jsonl").read_text().splitlines()]
        self.assertEqual([r["event"] for r in rows], ["CONTRACT_DEFECT", "REDESIGNED"], out)
        self.assertEqual((rows[0]["task_id"], rows[0]["cycle"], rows[0]["reason"]), ("P1-T01", 1, "AC9 cannot pass"))
        self.assertEqual(rows[0]["commit"], e.state("P1-T01")["last_commit"]["commit"])
        self.assertEqual((rows[1]["task_id"], rows[1]["redesigned_as"], rows[1]["adopted"]), ("P1-T01", "P1-T01b", True))
        rc, out = e.run("status")
        self.assertIn("contract defects recorded: 1", out)
        self.assertIn("Contract defects of this project (log):", (e.tmp / "fake" / "prompts.log").read_text())

    def test_the_decider_is_given_the_known_defect_patterns(self):
        e = Env()
        e.scenario()
        e.run("run", "--max-tasks", "1")
        self.assertIn("Contract-defect checklist", (e.tmp / "fake" / "prompts.log").read_text())
        text = (e.tmp / "state" / "CONTRACT_CHECKLIST.md").read_text()
        for d in ("- D1:", "- D7:", "- D19:"):
            self.assertIn(d, text)
        self.assertIn("Avoid it:", text)
        self.assertNotIn("### C1", text)                      # the pattern table, not the case log

    def test_every_session_is_recorded_and_usage_adds_them_up(self):
        e = Env()
        e.scenario()
        rc, out = e.run("run")
        self.assertEqual(rc, 0, out)
        rows = [json.loads(x) for x in (e.tmp / "state" / "sessions.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), len([c for c in e.calls() if not c.startswith("probe")]))
        self.assertEqual({r["role"] for r in rows}, {"decider", "implementer", "verifier", "documenter"})
        self.assertEqual({r["task_id"] for r in rows if r["role"] == "decider"}, {""})
        self.assertEqual({r["task_id"] for r in rows if r["role"] == "verifier"}, {"P1-T01", "P1-GATE"})
        self.assertTrue(all(r["input_tokens"] == 1000 and r["cost_usd"] == 0.01 and r["phase"] == "P1" for r in rows))
        rc, out = e.run("usage", "--days", "1")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"decider \[opus\]\s+2\s")
        self.assertIn("most expensive tasks", out)
        self.assertRegex(out, r"P1-T01\s+3\s")
        self.assertIn(f"sessions: {len(rows)} recorded", out)

    def test_usage_without_records_says_so(self):
        e = Env()
        self.assertIn("no sessions recorded yet", e.run("usage")[1])


class StopAfterTask(unittest.TestCase):
    def test_the_task_in_progress_is_finished_and_no_other_starts(self):
        e = Env()
        e.scenario(implementer=[{"files": TASK_FILES, "sleep": 4}, {"files": {"docs/gate.md": "ok\n"}}])
        flag = e.tmp / "state" / "control" / "STOP_AFTER_TASK"
        flag.parent.mkdir(parents=True)
        t = threading.Timer(2, lambda: flag.write_text(""))   # asked for while the implementer works
        t.start()
        rc, out = e.run("run")
        t.join()
        self.assertEqual(rc, 0, out)
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertIn("STOPPED: STOP_AFTER_TASK requested", out)
        self.assertFalse((e.tmp / "state" / "tasks" / "P1-GATE").exists(), out)
        self.assertFalse(flag.exists())
        self.assertEqual(sum(c.startswith("decider") for c in e.calls()), 1, e.calls())


if __name__ == "__main__":
    unittest.main(verbosity=2)
