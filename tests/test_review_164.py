"""1.7.0 — the state of a task never runs ahead of the evidence for it (docs/review-1.6.4.md).

One test per case the independent review of v1.6.4 reproduced, each asserting the opposite outcome. The
number in a test's name is the number of the finding in that review."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, STUBS, TASK_FILES, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import contract as C  # noqa: E402
import guards as G  # noqa: E402
from project import TIMEOUT_RC, Project, load_config, run  # noqa: E402

T = "P1-T01"
BLOCKED, CRASH = 1, 70
DOCS = {"task_type": "DOCUMENTATION", "scope": {"allowed_files": ["docs/**"], "read_only_files": []}}


def dec(**fields):
    return [{"task_id": fields.pop("task_id", T), "contract": fields}]


def remote_main(e):
    return e.git("rev-parse", "main", cwd=e.remote)


def control(e):
    return json.loads((e.tmp / "state" / "controller.json").read_text())


class ApprovedContent(unittest.TestCase):
    def test_01_documentation_cannot_invalidate_an_approved_check(self):
        e = Env()
        before = remote_main(e)
        check = "grep -q '^correct$' docs/manual.md"
        e.scenario(decider=dec(mechanical_checks=[{"cmd": check}], **DOCS),
                   implementer=[{"files": {"docs/manual.md": "correct\n"}}],
                   documenter=[{"files": {"docs/manual.md": "wrong\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual((rc, st["status"]), (BLOCKED, "VERIFIED"), log)
        self.assertIn("fails on the documentation commit", log)
        self.assertEqual((e.git("rev-parse", "main"), remote_main(e)), (before, before))
        self.assertEqual(e.git("show", f"{st['verified_commit']}:docs/manual.md"), "correct")

    def test_02_a_merge_respects_the_scope_after_a_rename_on_main(self):
        e = Env()
        before = remote_main(e)
        e.scenario(decider=dec(scope={"allowed_files": ["orders.py", "tests/**"], "forbidden_paths": ["protected.py"],
                                      "read_only_files": []}),
                   implementer=[{"files": TASK_FILES, "main_rename": ["orders.py", "protected.py"]}, {"files": TASK_FILES}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("main moved during session", log)
        e.answer("continue")   # the operator takes the rename as their own; the task is then merged onto it
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "INTEGRATING"), log)
        self.assertIn("protected.py", log)
        self.assertIn("outside the contract", log)
        self.assertEqual(remote_main(e), before)
        self.assertEqual(e.git("show", "main:protected.py"), "def parse(q):\n    return int(q)")   # as the rename left it

    def test_15_read_only_files_bind_the_documenter_too(self):
        e = Env()
        (e.repo / "README.md").write_text("read me\n")
        e.git("add", "-A")
        e.git("commit", "-qm", "readme")
        e.git("push", "-q", "origin", "main")
        e.scenario(decider=dec(scope={"read_only_files": ["README.md"]}), documenter=[{"files": {"README.md": "changed\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "VERIFIED"), log)
        self.assertIn("README.md", log)
        self.assertEqual(e.git("show", "main:README.md", cwd=e.remote), "read me")

    def test_14_the_documenter_cannot_delete_the_rules_file(self):
        e = Env()
        e.scenario(decider=dec(), documenter=[{"drop": ["RULES.md"]}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "VERIFIED"), log)
        self.assertIn("govern the loop", log)
        self.assertEqual(e.git("show", "main:RULES.md", cwd=e.remote), "# rules")

    def test_19_a_documenter_that_says_blocked_does_not_finish_the_task(self):
        for over in ({"status": "BLOCKED", "reason": ""}, {"report_path": "/nonexistent"}):
            with self.subTest(over):
                e = Env()
                e.scenario(decider=dec(), documenter=[{"no_commit": True, "override": over}])
                rc, log = e.run("run", "--max-tasks", "1")
                self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "VERIFIED"), log)
                self.assertIn("documentation not accepted", log)

    def test_24_a_short_commit_id_from_the_verifier_is_the_same_commit(self):
        e = Env()
        e.scenario(decider=dec(), verifier=[{"short": True}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "DONE", log)
        self.assertEqual(e.state(T)["impl_attempts"], 1)

    def test_31_a_later_verdict_does_not_overwrite_the_report_of_the_accepted_pass(self):
        e = Env()
        e.scenario(decider=dec(), verifier=[{}, {"verdict": "FAIL", "cause": "REGRESSION"}],
                   documenter=[{"files": {"orders.py": "def parse(q):\n    return 1\n"}}])
        e.run("run", "--max-tasks", "1")
        st, tdir = e.state(T), e.tmp / "state" / "tasks" / T
        self.assertTrue(st["verified_report"].endswith("verify_c1.md"))
        self.assertTrue((tdir / "verify_c1.md").is_file() and (tdir / "verify_c1.2.md").is_file())


class OperatorDecisions(unittest.TestCase):
    def _moved(self):
        e = Env()
        e.scenario(decider=dec() + [GATE])
        e.run("run", "--max-tasks", "1")
        (e.repo / "notes.md").write_text("B\n")
        e.git("add", "-A")
        e.git("commit", "-qm", "B, not the controller's")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("main moved while no session was running", log)
        return e

    def test_03_an_answer_about_one_commit_does_not_accept_another(self):
        e = self._moved()
        before, calls = remote_main(e), len(e.calls())
        e.answer("continue")
        (e.repo / "notes.md").write_text("C\n")
        e.git("commit", "-qam", "C, after the question was asked")
        c = e.git("rev-parse", "main")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn(c, (e.tmp / "state" / "control" / "QUESTION.md").read_text())
        self.assertEqual((remote_main(e), len(e.calls())), (before, calls))   # nothing published, no session started

    def test_03_a_no_is_not_a_continue(self):
        e = self._moved()
        before, calls = remote_main(e), len(e.calls())
        e.answer("No, I have not authorised that change.")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertEqual((remote_main(e), len(e.calls())), (before, calls))
        e.answer("continue")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", log)

    def test_07_an_override_named_in_a_question_with_headings_is_not_granted(self):
        e = Env()
        why = "## Options\n\nOVERRIDE-DEPENDENCY: P1-T99\n\n## What do you choose?"
        e.scenario(decider=[{"action": "BLOCKED", "reason": why}, *dec(depends_on=["P1-T99"])])
        e.run("run", "--max-tasks", "1")
        e.answer("No. Wait for the dependency.")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("dependencies not DONE", log)
        self.assertNotEqual(e.state(T).get("status"), "DONE")
        self.assertEqual(G.overrides((e.tmp / "state" / "control" / "INSTRUCTIONS.md").read_text()), set())

    def test_28_an_answer_is_read_once_and_redesign_is_a_whole_word(self):
        e = Env(required_preconditions=[{"task_regex": ".*", "cmd": "false", "why": "held before it starts"}])
        e.scenario(decider=dec())
        e.run("run", "--max-tasks", "1")
        e.answer("REDESIGNATED the owner; try again")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertNotEqual(e.state(T)["status"], "ABORTED", log)   # not taken as the order REDESIGN
        self.assertFalse((e.tmp / "state" / "control" / "ANSWER.md").exists())


class StateAndRecovery(unittest.TestCase):
    def test_06_a_gate_id_of_another_phase_is_not_a_task_of_this_one(self):
        e = Env(plan={"source": "static", "phases": [{"id": "P1", "plan_file": "docs/P1.md", "gate_task": "P1-GATE"},
                                                     {"id": "P2", "plan_file": "docs/P1.md", "gate_task": "P2-GATE"}]},
                stop_after_phase="P2")
        e.scenario(decider=[{"task_id": "P2-GATE"}, GATE], implementer=[{"files": {"docs/gate.md": "ok\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("is the gate of phase P2", log)
        self.assertEqual(e.state("P2-GATE")["status"], "NOT_READY")
        self.assertNotIn("All phases closed", log)
        pj = Project(load_config(str(e.tmp / "project.json")))
        self.assertEqual(pj.active_phase()[0]["id"], "P2", log)   # P1's own gate closed P1, and only P1

    def test_08_a_state_that_skips_stages_is_not_finished(self):
        e = Env(required_preconditions=[{"task_regex": ".*", "cmd": "false", "why": "held before it starts"}])
        e.scenario(decider=dec())
        e.run("run", "--max-tasks", "1")
        f = e.tmp / "state" / "tasks" / T / "state.json"
        st = json.loads(f.read_text())
        self.assertEqual(st["status"], "READY")
        f.write_text(json.dumps({**st, "status": "PUBLISHING"}))
        e.answer("continue")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "PUBLISHING"), log)
        self.assertIn("cannot be trusted", log)
        self.assertEqual(e.calls().count("implementer sonnet"), 0)

    def test_09_23_the_check_a_merge_owes_survives_a_crash_after_done(self):
        e = Env()
        marker = e.home / "checked"
        e.cfg["post_merge_check"] = {"cmd": f'touch "{marker}"'}
        e.write_cfg()
        e.scenario(decider=dec())
        (e.tmp / "state").mkdir()
        (e.tmp / "state" / "process_metrics.csv").mkdir()   # the write that follows DONE fails: a controller defect
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual((rc, st["status"]), (CRASH, "DONE"), log)   # 70: a supervisor restarts it; 1 is a stop
        self.assertEqual(control(e)["post_merge"], [T, st["merge_sha"]])
        self.assertFalse(marker.exists())
        (e.tmp / "state" / "process_metrics.csv").rmdir()
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertTrue(marker.exists(), log)   # the check that was owed ran on start
        self.assertIsNone(control(e)["post_merge"])

    def test_11_a_check_without_a_result_is_not_an_answer_when_the_project_says_so(self):
        e = Env(post_merge_check={"cmd": "exit 3", "on_unknown": "ask"})
        e.scenario(decider=[GATE], implementer=[{"files": {"docs/gate.md": "ok\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn("gave no result", log)
        self.assertNotIn("PHASE CLOSED", log)
        self.assertEqual(control(e)["post_merge"][0], "P1-GATE")
        e.answer("skip")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIsNone(control(e)["post_merge"])

    def test_11_a_stop_point_reached_with_main_red_is_not_a_clean_end(self):
        e = Env(post_merge_check={"cmd": "exit 1"})
        e.scenario(decider=[GATE], implementer=[{"files": {"docs/gate.md": "ok\n"}}])
        rc, log = e.run("run")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn("main is RED", log)

    def test_12_a_stale_tracking_ref_does_not_confirm_a_publication(self):
        e = Env()
        before = remote_main(e)
        e.scenario(decider=dec())
        rc, log = e.run("run", "--max-tasks", "1", extra_env={"FAKE_GITLEAKS_EXIT": "3"})
        st = e.state(T)
        self.assertEqual((st["status"], remote_main(e)), ("PUBLISHING", before), log)
        e.git("update-ref", "refs/remotes/origin/main", st["merge_sha"])   # says "published"; the remote does not
        e.git("config", "remote.origin.fetch", "+refs/heads/none:refs/remotes/origin/none")
        e.answer("continue")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((e.state(T)["status"], remote_main(e)), ("DONE", st["merge_sha"]), log)

    def test_16_a_timeout_never_satisfies_an_expected_exit_status(self):
        self.assertEqual(run("sleep 2", timeout=1)[0], TIMEOUT_RC)
        e = Env()
        e.scenario(decider=dec(mechanical_checks=[{"cmd": "test -e tests/test_orders.py || exit 124; sleep 3", "expect_exit": 124}],
                               resource_limits={"max_cycles": 1, "wall_clock_s": 1}))
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "ABORTED", log)

    def test_17_a_controller_record_that_cannot_be_read_stops_the_controller(self):
        e = Env()
        e.scenario(decider=dec())
        (e.tmp / "state").mkdir()
        (e.tmp / "state" / "controller.json").write_text('{"main": "abc", "pending_que')
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("not readable as a JSON object", log)
        self.assertEqual(e.calls(), [])
        self.assertEqual((e.tmp / "state" / "controller.json").read_text(), '{"main": "abc", "pending_que')

    def test_22_a_cli_that_answers_and_then_fails_did_not_answer(self):
        e = Env()
        e.scenario(decider=dec(resource_limits={"max_cycles": 1}), verifier=[{"exit": 17}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertNotEqual(e.state(T)["status"], "DONE", log)
        self.assertIn("exited 17", log)

    def test_36_output_that_is_not_utf8_does_not_stop_the_controller(self):
        rc, out = run("printf 'a\\377b'")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("a") and out.endswith("b"))


class Measuring(unittest.TestCase):
    def test_25_paths_with_non_ascii_characters_and_spaces_are_measured(self):
        for name in ("niño.py", "two words.py"):
            with self.subTest(name):
                e = Env()
                e.scenario(decider=dec(scope={"allowed_files": ["*.py"]}, resource_limits={"max_cycles": 1},
                                       complexity_budget={"max_net_loc": 1}),
                           implementer=[{"files": {name: "a = 1\nb = 2\nc = 3\n"}}])
                rc, log = e.run("run", "--max-tasks", "1")
                self.assertEqual(e.state(T)["status"], "ABORTED", log)
                self.assertIn("max_net_loc: 3 > 1", log)

    def test_26_badly_typed_fields_are_refused_at_issue(self):
        base = json.loads((CORE / "templates" / "contract.example.json").read_text())
        kw = dict(known_invariants={"INV-001", "INV-002"}, code_globs=["**/*.py"], doc_globs=["*.md", "docs/**"])
        self.assertEqual(C.validate_contract(base, **kw), [])
        for change, said in (({"mechanical_checks": [{"cmd": "true", "expect_exit": "0"}]}, "expect_exit"),
                             ({"mechanical_checks": [{"cmd": "true", "expect_exit": True}]}, "expect_exit"),
                             ({"resource_limits": {**base["resource_limits"], "wall_clock_s": "30"}}, "wall_clock_s"),
                             ({"covers_requirements": 7}, "covers_requirements")):
            with self.subTest(change):
                self.assertIn(said, " ".join(C.validate_contract({**base, **change}, **kw)))

    def test_32_a_pass_with_an_invariant_reported_fail_is_not_a_pass(self):
        v = {"verified_commit": "a", "scientific_result": "NOT_APPLICABLE", "verdict": "PASS", "engineering_verdict": "PASS",
             "definition_of_done_met": True, "cause": "NONE", "scope_drift": "NONE",
             "invariants": [{"id": "INV-001", "result": "PASS"}, {"id": "INV-002", "result": "FAIL"}]}
        c = {"task_type": "BUGFIX", "affected_invariants": ["INV-001"]}
        self.assertIn("INV-002", " ".join(C.verifier_consistency(v, c, "a", "NONE")))

    def test_20_the_repository_checked_is_the_one_that_receives_the_push(self):
        e = Env(remote={"allow_url_rewrite": False})
        before = remote_main(e)
        e.scenario(decider=dec())
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"], remote_main(e)), (BLOCKED, "PUBLISHING", before), log)
        self.assertIn("insteadOf", log)

    def test_a_public_remote_is_a_mode_of_its_own(self):
        for mode, status in (("github_public", "DONE"), ("github_private", "PUBLISHING"), ("github", "PUBLISHING")):
            with self.subTest(mode):
                e = Env(remote={"mode": mode})
                e.scenario(decider=dec())
                rc, log = e.run("run", "--max-tasks", "1", extra_env={"FAKE_GH_VIS": "PUBLIC"})
                self.assertEqual(e.state(T)["status"], status, log)


class HostedCi(unittest.TestCase):
    """ci_github.py against a `gh` that answers what each case says (one JSON list per call, the last repeats)."""
    def ci(self, answers, *args):
        e = Env()
        (e.tmp / "gh.json").write_text(json.dumps(answers))
        p = subprocess.run([sys.executable, str(CORE / "ci_github.py"), "--sha", "abc", "--gh", str(STUBS / "fake_gh_runs.py"),
                            "--poll-s", "1", "--appear-s", "2", "--settle-s", "2", "--timeout-s", "6", *args],
                           capture_output=True, text=True, env={**e.env, "FAKE_GH_RUNS": str(e.tmp / "gh.json")}, timeout=60)
        return p.returncode, p.stdout

    @staticmethod
    def r(name, conclusion="success", status="completed"):
        return {"workflowName": name, "status": status, "conclusion": conclusion, "url": f"u/{name}"}

    def test_10_the_plain_cases(self):
        r = self.r
        for answers, want in (([[]], 3), ([[r("ci", "failure")]], 1), ([[r("ci", "cancelled")]], 1), ([[r("ci")]], 0),
                              ([[r("ci", "", "in_progress")]], 4), ([None], 4)):
            with self.subTest(answers):
                self.assertEqual(self.ci(answers)[0], want)

    def test_10_a_quick_green_workflow_is_not_the_verdict_while_another_has_not_appeared(self):
        r = self.r
        late = [[r("notify")], [r("notify"), r("ci", "", "in_progress")], [r("notify"), r("ci", "failure")]]
        self.assertEqual(self.ci(late)[0], 1)

    def test_10_named_workflows_must_all_run_and_only_they_are_judged(self):
        r = self.r
        self.assertEqual(self.ci([[r("notify")]], "--workflow", "ci")[0], 3)             # the one that matters never ran
        self.assertEqual(self.ci([[r("notify", "failure"), r("ci")]], "--workflow", "ci")[0], 0)
        self.assertEqual(self.ci([[r("notify"), r("ci", "failure")]], "--workflow", "ci")[0], 1)


if __name__ == "__main__":
    unittest.main()
