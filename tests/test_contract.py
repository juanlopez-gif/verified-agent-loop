"""Unit tests: contract, report and plan validation (no processes, no git)."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "verified_agent_loop"))
import contract as C  # noqa: E402

TEMPLATE = json.loads((ROOT / "verified_agent_loop" / "templates" / "contract.example.json").read_text())
KW = dict(known_invariants={"INV-001", "INV-002"}, code_globs=["**/*.py", "src/**"], doc_globs=["*.md", "docs/**"])


def errs(**over):
    c = copy.deepcopy(TEMPLATE)
    for k, v in over.items():
        if v is None:
            c.pop(k, None)
        else:
            c[k] = v
    return C.validate_contract(c, **KW)


class Contract(unittest.TestCase):
    def test_template_is_valid(self):
        self.assertEqual(errs(), [])

    def test_unknown_schema_version_rejected(self):
        self.assertIn("unknown contract_schema_version", errs(contract_schema_version=2)[0])

    def test_unknown_type_and_risk_rejected(self):
        self.assertTrue(any("task_type" in e for e in errs(task_type="HOTFIX")))
        self.assertTrue(any("risk_level" in e for e in errs(risk_level="EXTREME")))

    def test_missing_or_boolean_readiness_rejected(self):
        r = copy.deepcopy(TEMPLATE["readiness"])
        del r["oracle_defined"]
        self.assertTrue(any("oracle_defined" in e for e in errs(readiness=r)))
        r = copy.deepcopy(TEMPLATE["readiness"])
        r["scope_bounded"] = True
        self.assertTrue(any("scope_bounded" in e for e in errs(readiness=r)))

    def test_bugfix_must_reproduce_and_have_regression_test(self):
        r = copy.deepcopy(TEMPLATE["readiness"])
        r["problem_reproduced"] = {"status": "NOT_APPLICABLE", "evidence": "n/a"}
        self.assertTrue(any("problem_reproduced MET" in e for e in errs(readiness=r)))
        self.assertTrue(any("regression_test" in e for e in errs(bugfix={"reproduction": "cmd"})))

    def test_vague_criterion_without_check_rejected(self):
        ac = [{"id": "AC1", "statement": "improve robustness", "check": "looks ok"}]
        self.assertTrue(any("vague" in e for e in errs(acceptance_criteria=ac)))

    def test_operations_cannot_change_code_and_needs_mechanical_checks(self):
        e = errs(task_type="OPERATIONS", mechanical_checks=[])
        self.assertTrue(any("mechanical_checks" in x for x in e))
        self.assertTrue(any("cannot change code" in x for x in e))

    def test_documentation_only_docs(self):
        self.assertTrue(any("only touch documentation" in x for x in errs(task_type="DOCUMENTATION")))

    def test_high_risk_without_invariants_needs_justification(self):
        self.assertTrue(any("invariants_justification" in x for x in errs(risk_level="HIGH")))
        self.assertEqual(errs(risk_level="HIGH", invariants_justification="pure refactor of logging"), [])

    def test_unknown_invariant_rejected(self):
        self.assertTrue(any("not in the invariants file" in x for x in errs(affected_invariants=["INV-999"])))

    def test_critical_needs_controls(self):
        self.assertTrue(any("critical_controls" in x for x in errs(risk_level="CRITICAL", affected_invariants=["INV-001"])))

    def test_R5_backup_precondition_must_be_executable(self):
        crit = dict(risk_level="CRITICAL", affected_invariants=["INV-001"],
                    critical_controls={"independent_evidence": "x", "backup_precondition": "verified copy on the NAS",
                                       "fresh_environment": "NOT_APPLICABLE: none"})
        self.assertTrue(any("preconditions" in e for e in errs(**crit)))
        self.assertEqual(errs(**crit, preconditions=[{"cmd": "backup status --label salvage", "expect_exit": 0}]), [])
        na = dict(crit, critical_controls=dict(crit["critical_controls"], backup_precondition="NOT_APPLICABLE: additive"))
        self.assertEqual(errs(**na), [])

    def test_revision_needs_reason(self):
        self.assertTrue(any("revision_reason" in x for x in errs(revision=2)))

    def test_budget_and_cycles(self):
        self.assertTrue(any("complexity_budget" in x for x in errs(complexity_budget={"max_files_changed": 1})))
        self.assertTrue(any("max_cycles" in x for x in errs(resource_limits={"max_cycles": 5})))

    def test_scientific_needs_protocol(self):
        self.assertTrue(any("protocol" in x for x in errs(task_type="SCIENTIFIC")))

    def test_rollback_target_must_be_done(self):
        c = copy.deepcopy(TEMPLATE)
        c.update(task_type="ROLLBACK", regression={"introduced_by": "P1-T03", "discovered_by": "P1-T07",
                                                   "affected_behavior": "totals"})
        self.assertEqual(C.validate_contract(c, **KW), [])
        self.assertTrue(C.readiness_gate(c, done_tasks=set(), dependency_overrides=set()))
        self.assertFalse(C.readiness_gate(c, done_tasks={"P1-T03"}, dependency_overrides=set()))

    def test_dependencies(self):
        c = copy.deepcopy(TEMPLATE)
        c["depends_on"] = ["P1-T00"]
        self.assertTrue(C.readiness_gate(c, done_tasks=set(), dependency_overrides=set()))
        self.assertFalse(C.readiness_gate(c, done_tasks={"P1-T00"}, dependency_overrides=set()))
        self.assertFalse(C.readiness_gate(c, done_tasks=set(), dependency_overrides={"P1-T00"}))


class Reports(unittest.TestCase):
    def ok_verifier(self, **over):
        v = {"report_schema_version": 1, "contract_sha256": "x", "verified_commit": "abc", "verdict": "PASS",
             "cause": "NONE", "engineering_verdict": "PASS", "scientific_result": "NOT_APPLICABLE",
             "scope_drift": "NONE", "definition_of_done_met": True, "invariants": [], "new_findings": 0,
             "report_path": "/r", "reason": ""}
        v.update(over)
        return v

    def test_report_schema_version_rejected(self):
        self.assertTrue(C.validate_report("verifier", self.ok_verifier(report_schema_version=2)))
        self.assertEqual(C.validate_report("verifier", self.ok_verifier()), [])
        self.assertTrue(C.validate_report("verifier", {**self.ok_verifier(), "extra": 1}))

    def test_scientific_separation(self):
        c = {**TEMPLATE, "task_type": "SCIENTIFIC"}
        self.assertEqual(C.verifier_consistency(self.ok_verifier(scientific_result="NEGATIVE"), c, "abc", "NONE"), [])
        self.assertTrue(C.verifier_consistency(self.ok_verifier(), c, "abc", "NONE"))

    def test_pass_needs_invariants_scope_and_commit(self):
        c = {**TEMPLATE, "affected_invariants": ["INV-001"]}
        self.assertTrue(C.verifier_consistency(self.ok_verifier(), c, "abc", "NONE"))
        good = self.ok_verifier(invariants=[{"id": "INV-001", "result": "PASS"}])
        self.assertEqual(C.verifier_consistency(good, c, "abc", "NONE"), [])
        self.assertTrue(C.verifier_consistency(good, c, "abc", "UNAUTHORIZED"))
        self.assertTrue(C.verifier_consistency(good, c, "zzz", "NONE"))


class Plan(unittest.TestCase):
    BRIEF = "Build a tool that adds two integers. It must reject bad input with exit code 2."

    def plan(self, **over):
        p = {"plan_schema_version": 1, "assumptions": [],
             "requirements": [{"id": "R1", "statement": "sum", "source_quote": "adds two integers", "acceptance": "cmd"},
                              {"id": "R2", "statement": "reject", "source_quote": "reject bad input with exit code 2",
                               "acceptance": "cmd"}],
             "phases": [{"id": "F1", "goal": "g", "gate_task": "F1-GATE", "gate_criteria": "c", "covers": ["R1", "R2"]}]}
        p.update(over)
        return p

    def test_valid_plan(self):
        self.assertEqual(C.validate_plan(self.plan(), self.BRIEF), [])

    def test_quote_must_be_literal_and_all_covered(self):
        bad = self.plan()
        bad["requirements"][0]["source_quote"] = "multiplies numbers"
        self.assertTrue(any("literal quote" in e for e in C.validate_plan(bad, self.BRIEF)))
        un = self.plan()
        un["phases"][0]["covers"] = ["R1"]
        self.assertTrue(any("not covered" in e for e in C.validate_plan(un, self.BRIEF)))

    def test_last_gate_covers_whole_brief(self):
        gate = {"covers_requirements": ["R1"]}
        self.assertTrue(C.gate_coverage(gate, self.plan(), "F1", True))
        self.assertEqual(C.gate_coverage({"covers_requirements": ["R1", "R2"]}, self.plan(), "F1", True), [])


if __name__ == "__main__":
    unittest.main()
