"""1.6.3 — what reaches main is what was approved (docs/review-1.6.2.md).

One test per case the independent review of v1.6.2 reproduced, each asserting the opposite outcome: the
commit that got FAIL is not published, a commit a role made on main stops the loop, a task that owes a
commit does not pass without one. The scenarios are the reviewer's own, with the simulated provider."""
import hashlib
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, TASK_FILES, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import guards as G  # noqa: E402

T = "P1-T01"
REQUIRE = {"require_failing_check_for": ["BUGFIX", "FEATURE"]}
HIGH = {"risk_level": "HIGH", "affected_invariants": ["INV-001"]}
PROBE = """python3 -c 'from orders import parse
try: parse("-3")
except ValueError: exit(0)
exit(1)'"""
LIMIT = {"error": "You've hit your weekly limit · resets Dec 10, 7am"}
BLOCKED = 1


def env(**kw):
    return Env(dry_run={**REQUIRE, **kw.pop("dry_run", {})}, **kw)


def dec(cmd=PROBE, **fields):
    return [{"task_id": fields.pop("task_id", T), "contract": dict(mechanical_checks=[{"cmd": cmd}], **fields)}]


def probe(e, cmd=PROBE, ref="main"):
    """Exit status of a contract check on a clean export of `ref` (never on the working tree)."""
    out = e.tmp / f"export-{time.time_ns()}"
    out.mkdir()
    arc = subprocess.run(["git", "-C", str(e.repo), "archive", ref], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(out)], input=arc, check=True)
    return subprocess.run(["/bin/sh", "-c", cmd], cwd=out, capture_output=True).returncode


class ApprovedTree(unittest.TestCase):
    def test_01_a_retry_after_a_failed_reverification_publishes_the_approved_commit_not_the_failed_one(self):
        e = env()
        e.scenario(decider=dec(), verifier=[{}, {"verdict": "FAIL", "cause": "REGRESSION"}],
                   documenter=[{"files": {"orders.py": "def parse(q):\n    return 1\n"}}, {"no_commit": True}])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual((rc, st["status"]), (BLOCKED, "VERIFIED"), log)
        self.assertIn("re-verification after documentation changes failed", log)
        self.assertEqual(st["impl"]["commit"], st["verified_commit"])   # the approval still names what was approved
        e.answer("retry")
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual(st["status"], "DONE", log)
        self.assertEqual(e.git("rev-parse", "main^2"), st["verified_commit"])
        self.assertEqual(e.git("rev-parse", "main", cwd=e.remote), st["merge_sha"])
        self.assertEqual(probe(e), 0)   # the contract's check passes on what was published

    def test_01_a_commit_that_is_not_the_verified_one_is_never_merged_whatever_the_state_says(self):
        e = env()
        e.scenario(decider=dec())
        e.run("run", "--max-tasks", "1")
        st = e.state(T)
        e.git("checkout", "-q", "-b", "stray", st["verified_commit"])
        (e.repo / "orders.py").write_text("def parse(q):\n    return 1\n")
        e.git("commit", "-qam", "never verified")
        stray = e.git("rev-parse", "HEAD")
        e.git("checkout", "-q", "main")
        self.assertIn("without a PASS", G.approved(e.repo, st, stray, lambda f: f.endswith(".md")))
        self.assertIsNone(G.approved(e.repo, st, st["verified_commit"], lambda f: f.endswith(".md")))
        self.assertIn("does not contain the verified commit",
                      G.approved(e.repo, st, e.git("rev-parse", "main~1"), lambda f: f.endswith(".md")))

    def test_02_a_commit_a_role_makes_on_main_stops_the_loop_and_is_not_published(self):
        e = env()
        was = e.git("rev-parse", "main")
        e.scenario(decider=dec(), implementer=[{"branch": "main", "files": {"outside.py": "not_reviewed = True\n"}},
                                               {"files": TASK_FILES}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn("main moved during session 002_implementer", log)
        self.assertNotIn("verifier opus", e.calls())
        self.assertEqual(e.git("rev-parse", "main", cwd=e.remote), was)
        e.git("reset", "-q", "--hard", was)   # the operator puts main back and says so
        e.answer("continue")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "DONE", log)
        self.assertNotIn("outside.py", e.git("ls-tree", "-r", "--name-only", "main", cwd=e.remote).splitlines())

    def test_02_main_moved_while_the_controller_was_stopped_is_asked_about_and_accepted_on_continue(self):
        e = env()
        e.scenario(decider=dec() + [GATE])
        e.run("run", "--max-tasks", "1")
        (e.repo / "notes.md").write_text("by the user\n")
        e.git("add", "-A")
        e.git("commit", "-qm", "the user's own commit on main")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn("main moved while no session was running", log)
        e.answer("continue")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", log)

    def test_03_a_task_that_may_change_files_does_not_pass_without_a_commit_of_its_own(self):
        e = env(full_test_command="false")
        e.git("checkout", "-qb", "task/P1-EARLIER-work")
        (e.repo / "orders.py").write_text(TASK_FILES["orders.py"])
        e.git("commit", "-qam", "earlier work, never integrated, left checked out")
        e.scenario(decider=dec(**HIGH), implementer=[{}])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual(st["status"], "ABORTED", log)
        self.assertIn("must deliver a commit", log)
        self.assertNotIn("verifier opus", e.calls())
        self.assertEqual(probe(e), 1)   # and nothing claims the defect is fixed

    def test_03_a_commit_already_in_main_is_not_an_implementation(self):
        e = env()
        e.scenario(decider=dec(resource_limits={"max_cycles": 1}),
                   implementer=[{"files": TASK_FILES, "lie_commit": e.git("rev-parse", "main")}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "ABORTED", log)

    def test_04_moving_code_into_documentation_is_a_deleted_source_file_and_is_reverified(self):
        e = env()
        e.scenario(decider=dec(), documenter=[{"drop": ["orders.py"], "files": {"docs/orders.md": TASK_FILES["orders.py"]}}])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertNotEqual(st["status"], "DONE", log)
        self.assertIn("re-verifying", log)
        self.assertIn("orders.py", e.git("ls-tree", "--name-only", "main").splitlines())
        self.assertEqual(G.names(e.repo, f"{st['verified_commit']}..task/{T}-work")[1].count("orders.py"), 1)

    def test_05_the_contract_checks_run_on_the_merged_tree_when_main_has_moved(self):
        e = env()
        cmd = "test ! -e other.txt && " + PROBE
        e.scenario(decider=dec(cmd), implementer=[{"files": TASK_FILES, "advance_main": True}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("main moved during session 002_implementer", log)   # first: nobody but the controller moves main
        e.answer("continue")   # the operator takes the commit on main as their own
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "INTEGRATING"), log)
        self.assertIn("check failed on the merged tree", log)
        self.assertNotIn("orders.py", e.git("diff", "--name-only", "main", "origin/main"))

    def test_06_the_documenter_cannot_change_the_plan_the_rules_or_the_invariants(self):
        for rel in ("docs/P1.md", "RULES.md", "INVARIANTS.md"):
            with self.subTest(rel):
                e = env()
                before = e.git("show", f"main:{rel}")
                e.scenario(decider=dec(), documenter=[{"files": {rel: "\n"}}])
                rc, log = e.run("run", "--max-tasks", "1")
                self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "VERIFIED"), log)
                self.assertIn("govern the loop", log)
                self.assertEqual(e.git("show", f"main:{rel}"), before)

    def test_06_a_generated_plan_emptied_after_its_task_does_not_close_the_project(self):
        ex = CORE.parent / "examples" / "minimal"
        s = json.loads((ex / "simulated_scenario.json").read_text())
        e = env(plan=json.loads((ex / "project.json").read_text())["plan"], brief_file=str(ex / "BRIEF.md"),
                doc_globs=["*.md", "docs/**", "PLAN.json"])
        e.scenario(decider=s["decider"][:1], implementer=s["implementer"][:1], documenter=[{"files": {"PLAN.json": "{}\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("govern the loop", log)   # the documenter's commit is refused
        self.assertNotIn("All phases closed", log)
        st = e.state("PLAN-T01")
        self.assertEqual(len(json.loads(e.git("show", st["verified_commit"] + ":PLAN.json"))["requirements"]), 3)
        self.assertNotEqual(st["status"], "DONE")


class Evidence(unittest.TestCase):
    def test_08_a_verifier_report_with_two_results_for_one_invariant_or_at_another_path_is_not_a_pass(self):
        for over, said in (({"invariants": [{"id": "INV-001", "result": x} for x in ("FAIL", "PASS")]}, "more than once"),
                           ({"report_path": "IMPL"}, "must be written to")):
            with self.subTest(said):
                e = env()
                if over.get("report_path"):
                    over = {"report_path": str(e.tmp / "state" / "tasks" / T / "impl_c1.md")}
                e.scenario(decider=dec(resource_limits={"max_cycles": 1}, **HIGH), verifier=[{"override": over}])
                rc, log = e.run("run", "--max-tasks", "1")
                self.assertEqual(e.state(T)["status"], "ABORTED", log)
                self.assertIn(said, (e.tmp / "state" / "tasks" / T / "controller_verify_c1.md").read_text())

    def test_09_a_check_that_times_out_on_the_base_state_does_not_prove_the_defect(self):
        e = env(dry_run={"declare_base": "never", "timeout_s": 1})
        e.scenario(decider=dec("sleep 2"), implementer=[{"files": TASK_FILES}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("NOT_READY", log)
        self.assertIn("times out proves nothing", json.dumps(e.state(T)["history"]))
        self.assertFalse([c for c in e.calls() if c.startswith("implementer")])

    def test_09_self_tests_of_the_checks_run_even_without_mechanical_checks(self):
        e = Env()
        e.scenario(decider=[{"task_id": T, "contract": {"check_self_tests": [{"cmd": "false", "expect_exit": 0}]}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("check_self_tests[0] exits 1", json.dumps(e.state(T)["history"]))

    def test_10_a_contract_file_changed_after_it_was_issued_stops_the_task(self):
        e = env(precondition_poll_s=1)
        flag = e.home / "ready"
        e.scenario(decider=dec(preconditions=[{"cmd": f'test -f "{flag}"', "wait_s": 1}]),
                   implementer=[{"files": {"orders.py": "def parse(q):\n    return 1\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        p = Path(st["contract_file"])
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), st["contract_sha256"])
        p.write_text(json.dumps({**json.loads(p.read_text()), "mechanical_checks": [{"cmd": "true"}]}))
        flag.touch()
        e.answer()
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn("state cannot be trusted", log)
        self.assertNotEqual(e.state(T)["status"], "DONE")


class ScopeAndAuthority(unittest.TestCase):
    def test_11_the_task_type_and_the_read_only_list_apply_to_the_paths_that_really_changed(self):
        e = env()
        c = {"task_type": "DOCUMENTATION", "scope": {"allowed_files": ["docs/**"], "read_only_files": []},
             "resource_limits": {"max_cycles": 1}}
        e.scenario(decider=[{"contract": c}], implementer=[{"files": {"docs/tool.py": "x = 1\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "ABORTED", log)
        self.assertIn("docs/tool.py", log)
        e = env()
        c = {"scope": {"allowed_files": ["*.py", "tests/**"], "read_only_files": ["orders.py"]}, "resource_limits": {"max_cycles": 1}}
        e.scenario(decider=dec(**c))
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "ABORTED", log)

    def test_11_a_file_both_allowed_and_read_only_is_a_contradiction_seen_at_issue(self):
        e = env()
        e.scenario(decider=dec(scope={"allowed_files": ["orders.py"], "read_only_files": ["orders.py"]}))
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("also in read_only_files", json.dumps(e.state(T)["history"]))

    def test_12_a_question_that_names_an_override_does_not_grant_it(self):
        e = env()
        e.scenario(decider=[{"action": "BLOCKED", "reason": "Do you authorise OVERRIDE-DEPENDENCY: P1-T99 to go on?"},
                            *dec(depends_on=["P1-T99"])])
        rc, log = e.run("run", "--max-tasks", "1")
        e.answer("No. Wait for the dependency.")
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("dependencies not DONE", log)
        self.assertNotEqual(e.state(T).get("status"), "DONE")
        text = ("## a\n**Question:** allow OVERRIDE-DEPENDENCY: P1-A?\n\n**User answer:** no, never OVERRIDE-DEPENDENCY: P1-B here\n"
                "## b\n**Question:** q\n\n**User answer:** OVERRIDE-DEPENDENCY: P1-C\n\n4. as agreed\n   OVERRIDE-DEPENDENCY: P1-D\n")
        self.assertEqual(G.overrides(text), {"P1-C", "P1-D"})


class Closing(unittest.TestCase):
    def test_14_a_project_whose_last_merge_left_main_red_is_not_closed(self):
        e = env(post_merge_check={"cmd": "exit 1"})
        e.scenario(decider=[GATE], implementer=[{"files": {"docs/gate.md": "ok\n"}}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertIn("main is RED: the next task must repair it", log)
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(rc, BLOCKED, log)
        self.assertIn("the project is not closed", log)
        self.assertNotIn("All phases closed", log)

    def test_14_a_post_merge_check_cut_by_a_stop_is_repeated_on_start(self):
        e = env()
        marker = e.home / "checking"
        e.cfg["post_merge_check"] = {"cmd": f'touch "{marker}" && sleep 2 && exit 1'}
        e.write_cfg()
        e.scenario(decider=[GATE], implementer=[{"files": {"docs/gate.md": "ok\n"}}])
        p = subprocess.Popen([sys.executable, str(CORE / "loop.py"), "--config", str(e.tmp / "project.json"), "run"],
                             env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(600):
                if marker.exists():
                    break
                time.sleep(0.05)
            self.assertTrue(marker.exists() and p.poll() is None)
        finally:
            p.terminate()
            p.wait(timeout=10)
        time.sleep(2.2)
        marker.unlink()
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertTrue(marker.exists(), log)   # the check that was owed ran again
        self.assertTrue((e.tmp / "state" / "control" / "MAIN_RED.md").exists())
        self.assertNotIn("All phases closed", log)

    def test_15_a_push_address_other_than_the_checked_one_blocks_publication(self):
        e = env()
        other = e.tmp / "other.git"
        e.git("init", "-q", "--bare", "-b", "main", str(other))
        e.git("remote", "set-url", "--push", "origin", str(other))
        e.scenario(decider=dec())
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual((rc, e.state(T)["status"]), (BLOCKED, "PUBLISHING"), log)
        self.assertIn("one destination only", log)
        self.assertEqual(subprocess.run(["git", "-C", str(other), "rev-parse", "-q", "--verify", "main"],
                                        capture_output=True).returncode, 1)   # nothing was sent there

    def test_15_a_short_commit_id_from_a_role_is_the_same_commit(self):   # seen in production, 2026-12-16
        e = env()
        e.scenario(decider=dec(), implementer=[{"files": TASK_FILES, "short": True}], documenter=[{"short": True}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "DONE", log)
        self.assertNotIn("not the head", log)

    def test_16_a_contract_defect_claimed_for_another_contract_is_an_ordinary_rejection(self):
        e = env()
        e.scenario(decider=dec(resource_limits={"max_cycles": 1}), implementer=[
            {"status": "CONTRACT_DEFECT", "override": {"reason": "incomplete", "contract_sha256": "0" * 64}}])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual((st["status"], st.get("abort_cause")), ("ABORTED", None), log)

    def test_16_an_aborted_task_still_marks_the_point_after_which_the_remote_is_owed(self):
        e = env(remote={"required_after_task": "P1-PUB"})
        e.git("remote", "remove", "origin")
        e.scenario(decider=dec(task_id="P1-PUB", resource_limits={"max_cycles": 1}) + dec(task_id="P1-NEXT"),
                   implementer=[{"files": {"elsewhere.py": "x = 1\n"}}, {"files": TASK_FILES}])
        rc, log = e.run("run", "--max-tasks", "2")
        self.assertEqual(e.state("P1-PUB")["status"], "ABORTED", log)
        self.assertEqual((rc, e.state("P1-NEXT")["status"]), (BLOCKED, "PUBLISHING"), log)
        self.assertIn("is required but not configured", log)


class Recovery(unittest.TestCase):
    def test_17_a_state_with_an_unknown_status_or_an_unreadable_file_is_never_done(self):
        for body in ('{"task_id": "P1-T01", "status": "VERIFYNG", "impl_attempts": 0}', '{"task_id": "P1-T01", "stat'):
            with self.subTest(body):
                e = env()
                e.scenario(decider=dec())
                d = e.tmp / "state" / "tasks" / T
                d.mkdir(parents=True)
                (d / "state.json").write_text(body)
                rc, log = e.run("run", "--max-tasks", "1")
                self.assertEqual(rc, BLOCKED, log)
                self.assertIn("cannot be trusted", log)
                self.assertEqual((d / "state.json").read_text(), body)
                self.assertFalse(e.calls())

    def test_18_a_contract_without_a_task_id_or_with_a_field_of_the_wrong_shape_is_not_ready_not_a_crash(self):
        tpl = json.loads((CORE / "templates" / "contract.example.json").read_text())
        for bad in ({k: v for k, v in tpl.items() if k != "task_id"}, {**tpl, "task_id": T, "phase": "P1", "scope": {
                "allowed_files": 3, "read_only_files": [], "forbidden_paths": []}, "affected_invariants": 7}):
            with self.subTest(sorted(bad)[:1]):
                e = env()
                (e.tmp / "bad.json").write_text(json.dumps(bad))
                e.scenario(decider=[{"override": {"contract_path": str(e.tmp / "bad.json")}}])
                rc, log = e.run("run", "--max-tasks", "1")
                self.assertNotIn("CRASHED", log)
                self.assertNotIn("Traceback", log)
                self.assertEqual(e.calls().count("decider opus"), 3, log)   # three proposals, then a question

    def test_19_a_session_is_not_launched_again_when_its_preconditions_no_longer_hold(self):
        e = env(provider={"fallback": {"sonnet": "haiku"}})
        pc = {"cmd": f'test ! -e "{e.repo}/tests/test_orders.py"'}
        e.scenario(decider=dec(preconditions=[pc]), implementer=[{"files": TASK_FILES, "error": LIMIT["error"]}, {"files": TASK_FILES}])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertNotIn("implementer haiku", e.calls())
        self.assertIn("not launched again after a refused session", log)
        self.assertEqual(e.state(T)["abort_cause"], "CONTRACT_DEFECT", log)   # a precondition its own work made false

    def test_20_one_fallback_hop_per_launch_and_the_refused_attempt_is_on_record(self):
        e = env(provider={"fallback": {"opus": "sonnet", "sonnet": "haiku"}, "limit_wait_s": 1, "max_limit_wait_s": 60})
        e.scenario(decider=[LIMIT, LIMIT, *dec()])
        rc, log = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state(T)["status"], "DONE", log)
        self.assertEqual(e.calls()[:3], ["decider opus", "decider sonnet", "decider opus"])
        self.assertNotIn("decider haiku", e.calls())
        rows = [json.loads(x) for x in (e.tmp / "state" / "sessions.jsonl").read_text().splitlines()]
        self.assertEqual([(r["model"], r["ok"]) for r in rows if r["role"] == "decider"], [("opus", False), ("opus", True)])

    def test_20_an_error_that_only_mentions_the_word_model_is_not_a_missing_model(self):
        self.assertTrue(G.MODEL_GONE.search("error_during_execution: model not available for this account: fable"))
        self.assertTrue(G.MODEL_GONE.search("invalid model name"))
        self.assertFalse(G.MODEL_GONE.search("the test suite of the cost model failed with exit 1"))

    def test_21_a_usage_limit_that_outlasts_the_wait_asks_and_costs_no_cycle(self):
        e = env(provider={"limit_wait_s": 1, "max_limit_wait_s": 1})
        e.scenario(decider=dec(), implementer=[LIMIT])
        rc, log = e.run("run", "--max-tasks", "1")
        st = e.state(T)
        self.assertEqual((rc, st["status"], st["impl_attempts"]), (BLOCKED, "IMPLEMENTING", 0), log)
        self.assertIn("The usage limit has lasted", log)

    def test_22_the_rules_file_is_the_one_inside_the_project_repository(self):
        e = Env()
        stale = e.tmp / "legacy"
        (stale / "sub").mkdir(parents=True)
        (stale / ".git").mkdir()   # a marker, not a repository
        (stale / "sub" / "RULES.md").write_text("# stale\n")
        sys.path.insert(0, str(CORE))
        from project import Project, load_config
        e.cfg["rules_candidates"] = [str(stale / "sub" / "RULES.md"), str(e.repo / "RULES.md")]
        e.write_cfg()
        self.assertEqual(Project(load_config(str(e.tmp / "project.json"))).rules_file(), e.repo / "RULES.md")


if __name__ == "__main__":
    unittest.main()
