"""End-to-end controller tests with a real git repository, a bare remote and fake tools."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CORE, GATE, TASK_FILES, Env  # noqa: E402

sys.path.insert(0, str(CORE))
import project  # noqa: E402


class HappyPath(unittest.TestCase):
    def test_task_and_gate_integrated_published_and_measured(self):
        e = Env()
        e.scenario()
        rc, out = e.run("run")
        self.assertEqual(rc, 0, out)
        self.assertEqual(e.state("P1-T01")["status"], "DONE")
        self.assertEqual(e.state("P1-GATE")["status"], "DONE")
        self.assertEqual(e.git("rev-parse", "main"), e.git("rev-parse", "main", cwd=e.remote))
        self.assertEqual(e.git("branch", "--list", "task/*"), "")          # task branches removed
        rows = e.metrics()
        self.assertEqual([r["result"] for r in rows], ["DONE", "DONE"])   # one row per task
        self.assertEqual(rows[0]["cycles"], "1")
        self.assertEqual(rows[0]["input_tokens"], "3000")                  # measured, from the CLI
        self.assertIn("configured stop point", (e.tmp / "state" / "LAST_STATUS.txt").read_text())
        self.assertTrue((e.repo / "docs/phase_reports/P1_HEALTH.md").exists())
        self.assertTrue((e.tmp / "state/tasks/P1-T01/contract.v1.json").exists())   # versioned contract


class Readiness(unittest.TestCase):
    def test_not_ready_returns_to_decider_without_consuming_an_attempt(self):
        e = Env()
        e.scenario(decider=[{"task_id": "P1-T01", "contract": {"depends_on": ["P1-T99"]}},
                            {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run")
        st = e.state("P1-T01")
        self.assertEqual(st["status"], "DONE", out)
        self.assertEqual(st["not_ready_count"], 1)
        self.assertEqual(st["impl_attempts"], 1)
        self.assertIn("dependencies not DONE", out)

    def test_boolean_readiness_is_not_evidence(self):
        e = Env()
        e.scenario(decider=[{"task_id": "P1-T01", "contract": {"readiness": {"oracle_defined": True}}},
                            {"task_id": "P1-T01"}, GATE])
        rc, out = e.run("run")
        self.assertIn("readiness.oracle_defined must be", out)
        self.assertEqual(e.state("P1-T01")["impl_attempts"], 1)


class Mechanical(unittest.TestCase):
    def test_wrong_branch_rejected_three_times_then_aborted(self):
        e = Env()
        e.scenario(decider=[{}], implementer=[{"files": TASK_FILES, "branch": "banana"}])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertEqual(st["status"], "ABORTED", out)
        self.assertEqual(st["impl_attempts"], 3)
        self.assertIn("must start with task/P1-T01-", out)
        self.assertEqual([r["result"] for r in e.metrics()], ["ABORTED"])
        self.assertNotIn("verifier", " ".join(e.calls()))                  # never verified

    def test_contract_defect_goes_back_to_the_decider_after_one_cycle(self):
        """1.3.0: an implementer that proves the contract cannot be met as written does not burn the
        remaining cycles; the task is ABORTED at once and the decider is told where the report is."""
        e = Env()
        e.scenario(decider=[{}, {"task_id": "P1-T01b"}, GATE],
                   implementer=[{"status": "CONTRACT_DEFECT", "override": {"reason": "AC2 check cannot exit 0"}},
                                {"files": TASK_FILES}, {"files": {"docs/gate.md": "ok\n"}}])
        rc, out = e.run("run", "--max-tasks", "3")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["impl_attempts"], st["abort_cause"]), ("ABORTED", 1, "CONTRACT_DEFECT"), out)
        self.assertEqual(st["failures"], ["CONTRACT_DEFECT"])
        self.assertIn("AC2 check cannot exit 0", Path(st["last_fail"]).read_text())
        self.assertEqual(e.calls().count("implementer sonnet") + e.calls().count("implementer opus"), 3, e.calls())
        self.assertEqual(e.state("P1-T01b")["status"], "DONE", out)          # the redesign runs normally
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", out)
        self.assertEqual([r["result"] for r in e.metrics()], ["ABORTED", "DONE", "DONE"])
        prompts = (e.tmp / "fake" / "prompts.log").read_text()
        self.assertIn("P1-T01 was ABORTED because a CONTRACT DEFECT was reported by its implementer", prompts)
        self.assertIn("contract_defect.md", prompts)

    def test_contract_defect_without_a_reason_is_an_ordinary_rejection(self):
        e = Env()
        e.scenario(decider=[{}], implementer=[{"status": "CONTRACT_DEFECT"}])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["impl_attempts"]), ("ABORTED", 3), out)
        self.assertNotIn("abort_cause", st)
        self.assertIn("CONTRACT_DEFECT without a reason", out)

    def test_lying_commit_rejected(self):
        e = Env()
        e.scenario(decider=[{}], implementer=[{"files": TASK_FILES, "lie_commit": "deadbeef" * 5}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("does not exist", out)

    def test_out_of_scope_and_budget_fail_mechanically(self):
        e = Env()
        e.scenario(decider=[{}], implementer=[{"files": {**TASK_FILES, "setup.py": "x = 1\n"}},
                                              {"files": {"orders.py": "x = 1\n" * 200}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("Out of scope", (e.tmp / "state/tasks/P1-T01/controller_c1.md").read_text())
        self.assertIn("max_net_loc", (e.tmp / "state/tasks/P1-T01/controller_c2.md").read_text())

    def test_dirty_tree_rejected(self):
        e = Env()
        e.scenario(decider=[{}], implementer=[{"files": TASK_FILES, "dirty": True}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("working tree is not clean", out)


class Verification(unittest.TestCase):
    def test_three_cycle_rule(self):
        e = Env()
        e.scenario(decider=[{}], implementer=[{"files": TASK_FILES}], verifier=[{"verdict": "FAIL"}])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["impl_attempts"]), ("ABORTED", 3))
        self.assertEqual(e.calls().count("verifier opus"), 3)

    def test_environment_failure_does_not_consume_a_cycle(self):
        e = Env()
        e.scenario(verifier=[{"verdict": "FAIL", "cause": "ENVIRONMENT"}, {}])
        rc, out = e.run("run")
        st = e.state("P1-T01")
        self.assertEqual((st["status"], st["impl_attempts"], st["env_retries"]), ("DONE", 1, 1), out)

    def test_scientific_negative_with_engineering_pass_completes(self):
        e = Env()
        sci = {"task_type": "SCIENTIFIC", "protocol": {"frozen_config": "cfg.json", "seeds": "1..10", "budget": "60 s",
                                                       "metric": "makespan", "hypothesis": "H1: A < B"}}
        e.scenario(decider=[{"contract": sci}, GATE], verifier=[{"scientific_result": "NEGATIVE"}, {}])
        rc, out = e.run("run")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertEqual(e.state("P1-T01")["scientific_result"], "NEGATIVE")

    def test_verifier_of_wrong_commit_is_not_accepted(self):
        e = Env()
        e.scenario(decider=[{}], verifier=[{"override": {"verified_commit": "0" * 40}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("verified_commit", out)
        self.assertEqual(e.state("P1-T01")["status"], "ABORTED")

    def test_critical_risk_uses_the_critical_verifier_model_and_falls_back(self):
        e = Env()
        crit = {"risk_level": "CRITICAL", "affected_invariants": ["INV-002"],
                "critical_controls": {"independent_evidence": "enumeration", "backup_precondition": "NOT_APPLICABLE: none",
                                      "fresh_environment": "NOT_APPLICABLE: no packaging change"}}
        e.cfg["provider"]["models"] = {"verifier": {"routine": "opus", "hard": "opus", "critical": "fable"}}
        e.write_cfg()
        e.scenario(decider=[{"contract": crit}, GATE])
        rc, out = e.run("run", "--max-tasks", "1", extra_env={"FAKE_NO_FABLE": "1"})
        self.assertIn("verifier fable", e.calls())
        self.assertIn("fallback opus", out)
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)


class Operations(unittest.TestCase):
    def test_critical_operations_without_commit_use_mechanical_checks_not_the_full_suite(self):
        e = Env(full_test_command="false")
        ops = {"task_type": "OPERATIONS", "risk_level": "CRITICAL", "affected_invariants": ["INV-001"],
               "scope": {"allowed_files": [], "discovery_justification": "copies outside the repository"},
               "critical_controls": {"independent_evidence": "read-back", "backup_precondition": "NOT_APPLICABLE: additive",
                                     "fresh_environment": "NOT_APPLICABLE: none"},
               "mechanical_checks": [{"cmd": "test -d /", "expect_exit": 0}]}
        e.scenario(decider=[{"contract": ops}], implementer=[{}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)

    def test_failing_mechanical_check_fails_the_operations_task(self):
        e = Env()
        ops = {"task_type": "OPERATIONS", "scope": {"allowed_files": [], "discovery_justification": "outside the repo"},
               "mechanical_checks": [{"cmd": "test -f /nonexistent/bundle", "expect_exit": 0}]}
        e.scenario(decider=[{"contract": ops}], implementer=[{}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "ABORTED", out)
        self.assertIn("mechanical check failed", out)


class CiCommands(unittest.TestCase):
    """1.7.1: what the hosted CI runs besides the tests is run by the controller before main moves."""

    def test_failing_ci_command_fails_verification_and_main_does_not_move(self):
        e = Env(ci_commands=[{"cmd": "! grep -rq 'import math' --include=*.py .", "why": "lint: unused import"}])
        bad = {**TASK_FILES, "orders.py": "import math\n" + TASK_FILES["orders.py"]}
        e.scenario(implementer=[{"files": bad}] * 3)
        before = e.git("rev-parse", "main")
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("ci check failed", out)
        self.assertNotEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertEqual(e.git("rev-parse", "main"), before)
        log = (e.tmp / "state/tasks/P1-T01/check_ci.log").read_text()
        self.assertIn("import math", log)

    def test_ci_command_runs_on_the_merged_tree_and_is_in_the_header(self):
        e = Env(ci_commands=[{"cmd": "echo ci-ran-here && test -f orders.py", "why": "lint"}])
        e.scenario()
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertIn("ci-ran-here", (e.tmp / "state/tasks/P1-T01/check_ci.log").read_text())
        self.assertIn("ci-ran-here", (e.tmp / "state/tasks/P1-T01/integration_check.log").read_text())
        self.assertIn("CI-COMMANDS: echo ci-ran-here", (e.tmp / "fake" / "prompts_implementer.log").read_text())

    def test_malformed_ci_commands_are_refused_at_start(self):
        for bad in ([{"cmd": "true"}], "ruff check", [{"cmd": "true", "why": "x", "expect_exit": "0"}]):
            e = Env(ci_commands=bad)
            e.scenario()
            rc, out = e.run("status")
            self.assertNotEqual(rc, 0, bad)
            self.assertIn("ci_commands", out)


class Integration(unittest.TestCase):
    def test_doc_change_to_code_forces_reverification(self):
        e = Env()
        e.scenario(decider=[{}, GATE], documenter=[{"files": {"orders.py": "def parse(q):\n    return 1\n"}}, {}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("re-verifying", out)
        self.assertEqual(e.calls().count("verifier opus"), 2)

    def test_main_advanced_runs_integration_check_on_merged_tree(self):
        e = Env(integration_check_command="touch /tmp/val-int-$$ && echo merged-tree-check")
        e.scenario(implementer=[{"files": TASK_FILES, "advance_main": True}, {"files": TASK_FILES},   # (relaunched)
                                {"files": {"docs/gate.md": "ok\n"}}])
        rc, out = e.run("run")
        self.assertIn("main moved during session", out)   # 1.6.3: only the controller moves main
        e.answer("continue")                              # the operator takes that commit as their own
        rc, out = e.run("run")
        log = (e.tmp / "state/tasks/P1-T01/integration_check.log").read_text()
        self.assertIn("merged-tree-check", log)
        self.assertEqual(e.state("P1-T01")["status"], "DONE")

    def test_missing_scanner_blocks_publication_fail_closed(self):
        e = Env(remote={"scanner_cmd": ["/nonexistent/gitleaks"]})
        e.scenario()
        before = e.git("rev-parse", "main", cwd=e.remote)
        rc, out = e.run("run")
        self.assertIn("failing closed", out)
        self.assertEqual(e.state("P1-T01")["status"], "PUBLISHING")
        self.assertEqual(e.git("rev-parse", "main", cwd=e.remote), before)       # nothing published
        self.assertEqual(e.git("rev-parse", "main"), e.state("P1-T01")["merge_sha"])   # local merge kept, no reset

    def test_scanner_error_and_public_remote_block(self):
        for env_over, msg in (({"FAKE_GITLEAKS_EXIT": "2"}, "did not complete"), ({"FAKE_GH_VIS": "PUBLIC"}, "PRIVATE")):
            e = Env()
            e.scenario()
            rc, out = e.run("run", extra_env=env_over)
            self.assertIn(msg, out)
            self.assertNotEqual(e.state("P1-T01")["status"], "DONE")

    def test_rejected_push_is_reconciled_on_restart_without_reset(self):
        e = Env()
        e.scenario()
        hook = e.remote / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        rc, out = e.run("run")
        st = e.state("P1-T01")
        self.assertEqual(st["status"], "PUBLISHING", out)
        self.assertEqual(e.git("rev-parse", "main"), st["merge_sha"])
        hook.unlink()
        e.answer()
        rc, out = e.run("run")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertEqual(e.git("rev-parse", "main", cwd=e.remote), e.git("rev-parse", "main"))

    def test_remote_required_after_task(self):
        e = Env(remote={"required_after_task": "P1-T00"})
        e.git("remote", "remove", "origin")
        (e.tmp / "state/tasks/P1-T00").mkdir(parents=True)
        (e.tmp / "state/tasks/P1-T00/state.json").write_text(json.dumps({"task_id": "P1-T00", "status": "DONE"}))
        e.scenario()
        rc, out = e.run("run")
        self.assertIn("required but not configured", out)


class Control(unittest.TestCase):
    def test_second_controller_is_excluded(self):
        """A live controller run excludes a second one; see Revision103Lock for the interleavings."""
        e = Env()
        e.scenario(implementer=[{"files": TASK_FILES, "sleep": 8}, {"files": {"docs/gate.md": "x\n"}}])
        first = subprocess.Popen([sys.executable, str(CORE / "loop.py"), "--config", str(e.tmp / "project.json"), "run",
                                  "--max-tasks", "1"], env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            if (e.tmp / "state/tasks/P1-T01/state.json").exists():
                break
            time.sleep(0.2)
        rc, out = e.run("run")
        self.assertEqual(rc, 1)
        self.assertIn("another controller holds the lock", out)
        first.communicate(timeout=120)
        self.assertEqual(first.returncode, 0)

    def test_killed_session_resumes_with_counters_kept(self):
        e = Env()
        e.scenario(implementer=[{"files": TASK_FILES, "sleep": 20}, {"files": TASK_FILES}, {"files": {"docs/gate.md": "x\n"}}])
        p = subprocess.Popen([sys.executable, str(CORE / "loop.py"), "--config", str(e.tmp / "project.json"), "run"],
                             env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            if (e.tmp / "state/tasks/P1-T01/state.json").exists() and e.state("P1-T01").get("in_session") == "implementer":
                break
            time.sleep(0.2)
        (e.tmp / "state/control").mkdir(parents=True, exist_ok=True)
        (e.tmp / "state/control/KILL_SESSION").write_text("")
        out = p.communicate(timeout=60)[0]
        self.assertIn("session terminated (KILL_SESSION)", out)
        st = e.state("P1-T01")
        self.assertEqual((st["in_session"], st["impl_attempts"]), ("implementer", 0))
        rc, out = e.run("run")
        st = e.state("P1-T01")
        self.assertIn("resumed after an interrupted implementer session", out)
        self.assertEqual((st["status"], st["interrupted"], st["impl_attempts"]), ("DONE", 1, 1))

    def test_stop_and_pause_files(self):
        e = Env()
        e.scenario()
        (e.tmp / "state/control").mkdir(parents=True)
        (e.tmp / "state/control/STOP").write_text("")
        rc, out = e.run("run")
        self.assertIn("STOPPED: STOP requested", out)
        self.assertFalse((e.tmp / "state/tasks").exists())

    def test_foreign_processes_by_identity_not_by_argument_text(self):
        e = Env()
        cfg = project.load_config(str(e.tmp / "project.json"))
        innocent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "pytest", "tool.cli"], cwd=e.repo)
        ours = subprocess.Popen(["sleep", "30"], cwd=e.repo, env={**os.environ, "VAL_RUN_ID": "RUN1"})
        foreign = subprocess.Popen(["sleep", "31"], cwd=e.repo)
        fake_tool = e.tmp / "bin" / "sleep.py"                      # an interpreter running a watched program
        fake_tool.parent.mkdir()
        fake_tool.write_text("import time; time.sleep(30)\n")
        via_interp = subprocess.Popen([sys.executable, str(fake_tool)], cwd=e.repo)
        elsewhere = subprocess.Popen(["sleep", "32"], cwd="/tmp")
        try:
            time.sleep(0.3)
            found = {f["pid"] for f in project.foreign_processes(cfg, "RUN1")}
            self.assertIn(foreign.pid, found)
            self.assertIn(via_interp.pid, found)
            self.assertNotIn(innocent.pid, found)
            self.assertNotIn(ours.pid, found)
            self.assertNotIn(elsewhere.pid, found)
        finally:
            for p in (innocent, ours, foreign, elsewhere, via_interp):
                p.kill()
                p.wait()

    def test_unanswered_question_stops_and_answer_is_recorded(self):
        e = Env()
        e.scenario(decider=[{"action": "BLOCKED", "reason": "Which NAS folder?"}])
        rc, out = e.run("run")
        self.assertEqual(rc, 1)
        self.assertIn("no answer to: Which NAS folder?", out)


class Preflight(unittest.TestCase):
    def test_preflight_exit_codes(self):
        e = Env()
        rc, out = e.run("preflight")
        self.assertEqual(rc, 3, out)                       # pending: subscription login not probed
        self.assertIn("RESULT: PENDING", out)
        rc, out = e.run("preflight", extra_env={"FAKE_MISSING_FLAGS": "1"})
        self.assertEqual(rc, 1, out)
        self.assertIn("missing", out)
        rc, out = e.run("preflight", "--probe-models")
        self.assertEqual(rc, 0, out)
        self.assertFalse((e.tmp / "state" / "tasks").exists())   # starts no agents

    def test_missing_git_identity_blocks(self):
        e = Env()
        e.git("config", "--unset", "user.email")
        rc, out = e.run("preflight", extra_env={"GIT_CONFIG_NOSYSTEM": "1"})
        self.assertEqual(rc, 1, out)
        self.assertIn("git identity", out)

    def test_api_key_helper_blocks(self):
        e = Env()
        (e.home / ".claude").mkdir()
        (e.home / ".claude/settings.json").write_text('{"apiKeyHelper": "x"}')
        rc, out = e.run("preflight")
        self.assertEqual(rc, 1)
        self.assertRegex(out, "apiKeyHelper|api_key_helper")

    def test_api_variables_are_removed_from_sessions(self):
        e = Env()
        e.scenario()
        rc, out = e.run("run", "--max-tasks", "1", extra_env={"ANTHROPIC_API_KEY": "sk-test-should-not-leak"})
        self.assertEqual(rc, 0, out)
        self.assertTrue(e.calls())
        self.assertFalse((e.tmp / "fake" / "API_KEY_LEAKED").exists())


if __name__ == "__main__":
    unittest.main()


class Rules(unittest.TestCase):
    def test_rules_inside_the_repository_win_over_a_stale_copy(self):
        e = Env()
        stale = e.tmp / "legacy" / "AGENTS.md"
        stale.parent.mkdir()
        stale.write_text("old rules")
        e.cfg["rules_candidates"] = [str(stale), str(e.repo / "RULES.md")]
        e.write_cfg()
        cfg = project.load_config(str(e.tmp / "project.json"))
        self.assertEqual(project.Project(cfg).rules_file(), e.repo / "RULES.md")


class Revision103(unittest.TestCase):
    """Regressions for the 1.0.2 review (R2-R5)."""

    def test_R3_documenter_file_outside_scope_is_not_integrated_even_with_pass(self):
        e = Env()
        e.scenario(decider=[{}], documenter=[{"files": {"outside_scope.py": "x = 1\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertNotEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertNotIn("outside_scope.py", e.git("ls-tree", "-r", "--name-only", "main"))
        self.assertIn("outside", out)

    def test_documenter_may_update_the_findings_file(self):
        """1.2.1: the documenter role is told to record NEW FINDINGS in the findings file; the final content
        check must accept that file from the documenter (it used to reject every task that had findings)."""
        e = Env()
        e.scenario(decider=[{}], documenter=[{"files": {"docs/BACKLOG.md": "| F1 | DISCOVERED |\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertIn("docs/BACKLOG.md", e.git("ls-tree", "-r", "--name-only", "main"))

    def test_documenter_may_update_the_findings_file_even_if_the_contract_forbids_it(self):
        """1.2.2: deciders list the findings file under forbidden_paths to keep the implementer away; that
        must not stop the documenter, while other documentation under a forbidden path is still rejected
        (test_R3_forbidden_paths_also_apply_to_genuine_documentation)."""
        e = Env()
        e.scenario(decider=[{"contract": {"scope": {"forbidden_paths": ["docs/BACKLOG.md"]}}}],
                   documenter=[{"files": {"docs/BACKLOG.md": "| F1 | DISCOVERED |\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertIn("docs/BACKLOG.md", e.git("ls-tree", "-r", "--name-only", "main"))

    def test_gate_health_report_cannot_be_forbidden_to_the_documenter(self):
        """1.3.1: the controller requires the health report from the documenter of a phase gate, so a gate
        contract that lists its folder under forbidden_paths must not make the gate impossible."""
        e = Env()
        gate = {"gate": True, "contract": {**GATE["contract"], "scope": {
            "allowed_files": ["docs/gate.md"], "forbidden_paths": ["docs/phase_reports/**"]}}}
        e.scenario(decider=[{}, gate])
        rc, out = e.run("run", "--max-tasks", "2")
        self.assertEqual(e.state("P1-GATE")["status"], "DONE", out)
        self.assertIn("docs/phase_reports/P1_HEALTH.md", e.git("ls-tree", "-r", "--name-only", "main"))

    def test_health_report_path_is_still_forbidden_outside_a_gate(self):
        e = Env()
        e.scenario(decider=[{"contract": {"scope": {"forbidden_paths": ["docs/phase_reports/**"]}}}],
                   documenter=[{"files": {"docs/phase_reports/P1_HEALTH.md": "not a gate\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertNotEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertIn("outside the contract", out)

    def test_retried_documenter_is_told_why_its_commit_was_refused(self):
        """1.3.1: after a refused documentation commit the next documenter session gets the reason, and one
        more commit that undoes the refused file is accepted (the net change of the branch is what counts)."""
        e = Env()
        e.scenario(decider=[{"contract": {"scope": {"forbidden_paths": ["CHANGELOG.md"]}}}],
                   documenter=[{}, {"drop": ["CHANGELOG.md"], "files": {"docs/notes.md": "ok\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        st = e.state("P1-T01")
        self.assertEqual(st["status"], "VERIFIED", out)
        self.assertIn("CHANGELOG.md", st["doc_reject"])
        (e.tmp / "state" / "control" / "ANSWER.md").write_text("retry")
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertEqual(e.state("P1-T01")["status"], "DONE", out)
        prompts = (e.tmp / "fake" / "prompts_documenter.log").read_text().split("=====")
        self.assertNotIn("PREVIOUS-REJECTION: ", prompts[0])
        self.assertIn("PREVIOUS-REJECTION: the documentation commit brings content outside the contract", prompts[1])
        self.assertNotIn("CHANGELOG.md", e.git("ls-tree", "-r", "--name-only", "main"))

    def test_R3_documenter_code_inside_scope_is_measured_and_reverified(self):
        e = Env()
        e.scenario(decider=[{}, GATE], documenter=[{"files": {"orders.py": "def parse(q):\n    return 1\n"}}, {}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertIn("re-verifying", out)
        self.assertIn("orders.py", e.state("P1-T01")["changes"]["files"])

    def _auth_env(self, where):
        e = Env()
        e.env["FAKE_STATE"] = str(e.tmp / "fake")
        helper = '{"apiKeyHelper": "/bin/echo not-a-real-key"}'
        extra = {}
        if where == "config_dir":
            d = e.tmp / "cfgdir"
            d.mkdir()
            (d / "settings.json").write_text(helper)
            extra["CLAUDE_CONFIG_DIR"] = str(d)
        elif where == "project":
            (e.repo / ".claude").mkdir()
            (e.repo / ".claude" / "settings.json").write_text(helper)
        elif where == "user":
            (e.home / ".claude").mkdir()
            (e.home / ".claude" / "settings.local.json").write_text(helper)
        elif where == "api_key_mode":
            extra["FAKE_AUTH_METHOD"] = "api_key"
        return e, extra

    def test_R4_any_scope_or_mode_blocks_with_zero_model_calls(self):
        for where in ("config_dir", "project", "user", "api_key_mode"):
            e, extra = self._auth_env(where)
            rc, out = e.run("preflight", "--probe-models", extra_env=extra)
            self.assertEqual(rc, 1, f"{where}: {out}")
            self.assertIn("authentication", out)
            self.assertEqual(e.calls(), [], f"{where}: model calls were made")

    def test_R4_run_with_wrong_auth_starts_no_session(self):
        e, extra = self._auth_env("project")
        e.scenario()
        rc, out = e.run("run", "--max-tasks", "1", extra_env=extra)
        self.assertEqual(rc, 1, out)
        self.assertEqual(e.calls(), [])

    def test_R5_failing_precondition_means_zero_implementer_sessions(self):
        e = Env()
        # 1.6.1: a precondition that fails when the contract is issued is NOT_READY (tests/test_redesign.py);
        # this one holds then and fails at the launch.
        once = "test ! -e $HOME/issued && touch $HOME/issued"
        e.scenario(decider=[{"contract": {"preconditions": [{"cmd": once, "expect_exit": 0}]}}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertNotIn("implementer", " ".join(e.calls()), out)
        self.assertIn("precondition failed, implementer not started", out)

    def test_R5_profile_required_precondition_cannot_be_omitted_by_the_decider(self):
        e = Env(required_preconditions=[{"task_regex": "^P1-T01$", "cmd": "test -f /nonexistent/backup-verified",
                                         "expect_exit": 0, "why": "verified backup required before deleting"}])
        e.scenario(decider=[{}])
        rc, out = e.run("run", "--max-tasks", "1")
        self.assertNotIn("implementer", " ".join(e.calls()), out)
        self.assertIn("verified backup required", out)


class Revision103Lock(unittest.TestCase):
    HOLD = ("import fcntl, os, sys, time; fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600); "
            "fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); time.sleep(60)")

    def test_R2_lock_created_but_not_written_is_never_taken_over(self):
        e = Env()
        e.scenario()
        lock = e.tmp / "state" / "controller.lock"
        lock.parent.mkdir(parents=True)
        holder = subprocess.Popen([sys.executable, "-c", self.HOLD, str(lock)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            self.assertEqual(lock.read_text(), "")                       # created, nothing written yet
            rc, out = e.run("run", "--max-tasks", "1")
            self.assertEqual(rc, 1, out)
            self.assertIn("another controller holds the lock", out)
        finally:
            holder.kill()
            holder.communicate()
        rc, out = e.run("run", "--max-tasks", "1")                       # owner gone: lock is acquired
        self.assertEqual(rc, 0, out)

    def test_R2_two_concurrent_acquirers_exactly_one_wins(self):
        lock = Path(tempfile.mkdtemp()) / "controller.lock"
        code = ("import sys, time; sys.path.insert(0, sys.argv[2]); import project; "
                "l = project.Lock(__import__('pathlib').Path(sys.argv[1])); r = l.acquire(); "
                "print('WON' if r is None else 'LOST', flush=True); time.sleep(3)")
        ps = [subprocess.Popen([sys.executable, "-c", code, str(lock), str(CORE)], stdout=subprocess.PIPE, text=True)
              for _ in range(4)]
        res = [p.communicate(timeout=30)[0].strip() for p in ps]
        self.assertEqual(res.count("WON"), 1, res)


class Revision110(unittest.TestCase):
    """Regressions for the 1.1.0 review: remaining R3/R4 variants."""

    REPRO = {"doc_globs": ["*.md", "docs/"], "code_globs": ["**/*.py"]}

    def _doc_run(self, rel):
        e = Env(**self.REPRO)
        e.scenario(decider=[{"contract": {"scope": {"forbidden_paths": ["docs/protected/"]}}}],
                   documenter=[{"files": {rel: "x = 1\n"}}])
        rc, out = e.run("run", "--max-tasks", "1")
        return e, out

    def test_R3_code_under_a_doc_glob_in_a_forbidden_path_never_reaches_main(self):
        e, out = self._doc_run("docs/protected/outside_scope.py")
        self.assertNotEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertNotIn("docs/protected/outside_scope.py", e.git("ls-tree", "-r", "--name-only", "main"))
        self.assertIn("outside", out)

    def test_R3_forbidden_paths_also_apply_to_genuine_documentation(self):
        e, out = self._doc_run("docs/protected/notes.md")
        self.assertNotEqual(e.state("P1-T01")["status"], "DONE", out)
        self.assertNotIn("docs/protected/notes.md", e.git("ls-tree", "-r", "--name-only", "main"))

    def test_R3_code_classification_wins_over_doc_glob(self):
        cfg = {"doc_globs": ["*.md", "docs/"], "code_globs": ["**/*.py"]}
        sys.path.insert(0, str(CORE))
        import loop  # noqa: E402
        ctl = loop.Controller.__new__(loop.Controller)
        ctl.cfg = cfg
        self.assertFalse(ctl.is_doc("docs/protected/outside_scope.py"))
        self.assertTrue(ctl.is_doc("docs/guide.md"))

    def test_R3_documentation_contract_cannot_list_code_under_doc_globs(self):
        import contract as C  # noqa: E402
        c = json.loads((CORE / "templates" / "contract.example.json").read_text())
        c["task_type"] = "DOCUMENTATION"
        c["scope"]["allowed_files"] = ["docs/tool.py"]
        errs = C.validate_contract(c, known_invariants={"INV-001", "INV-002"}, code_globs=["**/*.py"],
                                   doc_globs=["*.md", "docs/"])
        self.assertTrue(any("DOCUMENTATION may only touch documentation" in x for x in errs), errs)

    def test_R4_nonzero_exit_or_logged_out_rejected_with_zero_model_calls(self):
        cases = {"rc1": {"FAKE_AUTH_RC": "1"},
                 "loggedIn_false": {"FAKE_AUTH_LOGGEDIN": "false"},
                 "loggedIn_missing_null": {"FAKE_AUTH_LOGGEDIN": "null"},
                 "rc1_and_loggedIn_true": {"FAKE_AUTH_RC": "1", "FAKE_AUTH_LOGGEDIN": "true"}}
        for name, extra in cases.items():
            e = Env()
            rc, out = e.run("preflight", "--probe-models", extra_env=extra)
            self.assertEqual(rc, 1, f"{name}: {out}")
            self.assertIn("authentication", out, name)
            self.assertEqual(e.calls(), [], f"{name}: model calls were made")
            e.scenario()
            rc, out = e.run("run", "--max-tasks", "1", extra_env=extra)
            self.assertNotEqual(rc, 0, f"{name}: {out}")
            self.assertEqual(e.calls(), [], f"{name}: a session was started")

    def test_R4_preflight_probes_and_sessions_share_the_auth_check_context(self):
        e = Env()
        billing = {"ANTHROPIC_API_KEY": "placeholder-not-a-key"}  # pragma: allowlist secret
        rc, out = e.run("preflight", "--probe-models", extra_env=billing)
        ctx = e.contexts()
        probes = [x for x in ctx if x["kind"] == "probe"]
        auths = [x for x in ctx if x["kind"] == "auth"]
        self.assertTrue(probes and auths, out)
        self.assertEqual({x["cwd"] for x in probes + auths}, {str(e.repo)})
        self.assertTrue(all(x["api_vars"] == [] for x in probes + auths), ctx)
        e2 = Env()
        e2.scenario()
        e2.run("run", "--max-tasks", "1", extra_env=billing)
        ctx = e2.contexts()
        roles = [x for x in ctx if x["kind"] not in ("auth", "probe")]
        self.assertTrue(roles)
        self.assertEqual({x["cwd"] for x in ctx}, {str(e2.repo)})
        self.assertTrue(all(x["api_vars"] == [] for x in ctx), ctx)
