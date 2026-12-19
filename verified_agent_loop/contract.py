"""verified-agent-loop — local structural and semantic validation of contracts, reports and plans.

Asking a model for JSON is not validating it. Every artefact the controller acts on
(task contract, role report, generated plan) is validated here with the standard
library only. Unknown schema versions are rejected.
"""
from __future__ import annotations

import fnmatch
import re
from typing import Any

CONTRACT_SCHEMA_VERSION = 1
REPORT_SCHEMA_VERSION = 1
PLAN_SCHEMA_VERSION = 1

TASK_TYPES = ("BUGFIX", "FEATURE", "REFACTOR", "CLEANUP", "PERFORMANCE",
              "SCIENTIFIC", "DOCUMENTATION", "OPERATIONS", "ROLLBACK")
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
COMPLEXITIES = ("routine", "hard", "critical")
READINESS_KEYS = ("problem_reproduced", "evidence_available", "scope_bounded",
                  "acceptance_measurable", "mandatory_tests_defined",
                  "dependencies_satisfied", "oracle_defined")
READINESS_STATUS = ("MET", "NOT_APPLICABLE")
SCIENTIFIC_RESULTS = ("POSITIVE", "NEGATIVE", "INCONCLUSIVE", "NOT_APPLICABLE")
SCOPE_DRIFT = ("NONE", "JUSTIFIED", "UNAUTHORIZED")
FAIL_CAUSES = ("NONE", "CRITERIA", "REGRESSION", "SCOPE", "ENVIRONMENT", "OTHER")
BUDGET_KEYS = ("max_files_changed", "max_new_dependencies", "max_new_cli_flags",
               "max_new_config_fields", "max_net_loc")
TASK_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-[A-Z0-9][A-Za-z0-9-]*$")
VAGUE = re.compile(r"^\s*(make it |be )?(better|improve[sd]?|more robust|robust|optimi[sz]e[sd]?|clean( up)?|"
                   r"mejorar|más robusto|optimizar|limpiar)\b.*$", re.IGNORECASE)
# Types whose current behaviour must be reproducible (problem_reproduced cannot be N/A).
MUST_REPRODUCE = ("BUGFIX", "PERFORMANCE", "SCIENTIFIC")


def _is_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _is_str(x: Any) -> bool:
    return isinstance(x, str) and x.strip() != ""


def _str_list(x: Any, allow_empty: bool = True) -> bool:
    return isinstance(x, list) and all(_is_str(i) for i in x) and (allow_empty or len(x) > 0)


def match_any(path: str, globs: list[str]) -> bool:
    """Glob match where '**' spans directories and a trailing '/' or '/**' means 'under'."""
    for g in globs:
        if g.endswith("/**") and (path == g[:-3] or path.startswith(g[:-2])):
            return True
        if g.endswith("/") and path.startswith(g):
            return True
        if fnmatch.fnmatchcase(path, g) or fnmatch.fnmatchcase(path, g.replace("**/", "")):
            return True
    return False


# --------------------------------------------------------------------------- contract
def validate_contract(c: Any, *, known_invariants: set[str], code_globs: list[str],
                      doc_globs: list[str]) -> list[str]:
    """Structural + type-specific validation. Returns a list of errors (empty = valid). A field of the
    wrong shape is an error of the contract, never an exception of the controller."""
    try:
        return _validate(c, known_invariants, code_globs, doc_globs)
    except (TypeError, KeyError, AttributeError, ValueError, IndexError) as exc:
        return [f"contract has a field of the wrong shape ({type(exc).__name__}: {str(exc)[:160]})"]


def _validate(c: Any, known_invariants: set[str], code_globs: list[str], doc_globs: list[str]) -> list[str]:
    if not isinstance(c, dict):
        return ["contract is not a JSON object"]
    e: list[str] = []
    v = c.get("contract_schema_version")
    if v != CONTRACT_SCHEMA_VERSION:
        return [f"unknown contract_schema_version {v!r} (supported: {CONTRACT_SCHEMA_VERSION})"]
    for k in ("task_id", "title", "phase"):
        if not _is_str(c.get(k)):
            e.append(f"{k} missing or empty")
    if _is_str(c.get("task_id")) and not TASK_ID_RE.match(c["task_id"]):
        e.append(f"task_id {c['task_id']!r} has an invalid format")
    if c.get("task_type") not in TASK_TYPES:
        e.append(f"task_type {c.get('task_type')!r} not in {TASK_TYPES}")
    if c.get("risk_level") not in RISK_LEVELS:
        e.append(f"risk_level {c.get('risk_level')!r} not in {RISK_LEVELS}")
    if c.get("complexity") not in COMPLEXITIES:
        e.append(f"complexity {c.get('complexity')!r} not in {COMPLEXITIES}")
    if not isinstance(c.get("reversible"), bool):
        e.append("reversible must be a boolean")
    if not isinstance(c.get("revision"), int) or c["revision"] < 1:
        e.append("revision must be an integer >= 1")
    elif c["revision"] > 1 and not _is_str(c.get("revision_reason")):
        e.append("revision > 1 requires revision_reason (criteria may not change silently)")
    for k in ("depends_on", "blocks", "required_changes", "non_goals", "adversarial_cases",
              "regression_requirements", "affected_invariants"):
        if not _str_list(c.get(k)):
            e.append(f"{k} must be a list of strings")
    if not _str_list(c.get("mandatory_tests"), allow_empty=False):
        e.append("mandatory_tests must be a non-empty list of commands/checks")
    if not _str_list(c.get("stop_conditions"), allow_empty=False):
        e.append("stop_conditions must be a non-empty list")
    if not _str_list(c.get("deliverables"), allow_empty=False):
        e.append("deliverables must be a non-empty list")

    # readiness: objects with status + evidence; a bare boolean does not count.
    r = c.get("readiness")
    if not isinstance(r, dict):
        e.append("readiness missing")
    else:
        for k in READINESS_KEYS:
            item = r.get(k)
            if not isinstance(item, dict) or item.get("status") not in READINESS_STATUS \
                    or not _is_str(item.get("evidence")):
                e.append(f"readiness.{k} must be {{status: MET|NOT_APPLICABLE, evidence: <text>}}")
        if isinstance(r.get("problem_reproduced"), dict) and c.get("task_type") in MUST_REPRODUCE \
                and r["problem_reproduced"].get("status") != "MET":
            e.append(f"{c.get('task_type')} requires readiness.problem_reproduced MET with evidence")

    p = c.get("problem")
    if not isinstance(p, dict) or not all(_is_str(p.get(k)) for k in
                                          ("description", "current_behavior", "desired_behavior")):
        e.append("problem.description/current_behavior/desired_behavior required")
    elif not _str_list(p.get("evidence"), allow_empty=False):
        e.append("problem.evidence must list at least one test/command/file:line/finding/benchmark")

    s = c.get("scope")
    if not isinstance(s, dict) or not all(_str_list(s.get(k)) for k in
                                          ("allowed_files", "read_only_files", "forbidden_paths")):
        e.append("scope.allowed_files/read_only_files/forbidden_paths must be lists")
        s = {"allowed_files": [], "forbidden_paths": []}
    elif not s["allowed_files"] and not _is_str(s.get("discovery_justification")):
        e.append("scope.allowed_files empty without scope.discovery_justification")

    ac = c.get("acceptance_criteria")
    if not isinstance(ac, list) or not ac:
        e.append("acceptance_criteria must be a non-empty list")
    else:
        for i, a in enumerate(ac):
            if not isinstance(a, dict) or not all(_is_str(a.get(k)) for k in ("id", "statement", "check")):
                e.append(f"acceptance_criteria[{i}] needs id, statement and a concrete check")
            elif VAGUE.match(a["statement"]) and len(a["check"].split()) < 3:
                e.append(f"acceptance_criteria[{i}] is vague ({a['statement']!r}) without a measurable check")

    b = c.get("complexity_budget")
    if not isinstance(b, dict) or not all(isinstance(b.get(k), int) and b[k] >= 0 for k in BUDGET_KEYS):
        e.append(f"complexity_budget needs non-negative integers for {BUDGET_KEYS}")
    rl = c.get("resource_limits")
    if not isinstance(rl, dict) or not _is_int(rl.get("max_cycles")) or not 1 <= rl["max_cycles"] <= 3:
        e.append("resource_limits.max_cycles must be 1..3")
    elif "wall_clock_s" in rl and not (_is_int(rl["wall_clock_s"]) and rl["wall_clock_s"] > 0):
        e.append("resource_limits.wall_clock_s must be a positive integer number of seconds")
    cr = c.get("covers_requirements")
    if cr is not None and not (isinstance(cr, list) and all(_is_str(x) for x in cr)):
        e.append("covers_requirements must be a list of requirement ids (strings)")
    for name in ("preconditions", "mechanical_checks", "check_self_tests"):
        for i, m in enumerate(c.get(name) if isinstance(c.get(name), list) else []):
            if isinstance(m, dict) and "expect_exit" in m and not (_is_int(m["expect_exit"]) and 0 <= m["expect_exit"] <= 255):
                e.append(f"{name}[{i}].expect_exit must be an integer exit status, 0..255 (not a string or a boolean)")
    rec = c.get("recovery")
    if not isinstance(rec, dict) or not all(_is_str(rec.get(k)) for k in ("on_interruption", "rollback")):
        e.append("recovery.on_interruption and recovery.rollback required")

    unknown = [i for i in c.get("affected_invariants", []) if isinstance(i, str) and i not in known_invariants]
    if unknown:
        e.append(f"affected_invariants not in the invariants file: {unknown}")
    if c.get("risk_level") in ("HIGH", "CRITICAL") and not c.get("affected_invariants") \
            and not _is_str(c.get("invariants_justification")):
        e.append("HIGH/CRITICAL task with no affected_invariants needs invariants_justification")
    if c.get("risk_level") == "CRITICAL":
        cc = c.get("critical_controls")
        if not isinstance(cc, dict) or not all(_is_str(cc.get(k)) for k in
                                               ("independent_evidence", "backup_precondition", "fresh_environment")):
            e.append("CRITICAL needs critical_controls.independent_evidence/backup_precondition/fresh_environment "
                     "(use 'NOT_APPLICABLE: <reason>' where it does not apply)")
        elif not str(cc["backup_precondition"]).startswith("NOT_APPLICABLE") and not c.get("preconditions"):
            e.append("critical_controls.backup_precondition must be backed by executable `preconditions` "
                     "[{cmd, expect_exit}] that the controller runs before the implementer starts")
    e += _type_rules(c, s, code_globs, doc_globs)
    return e


def _type_rules(c: dict, s: dict, code_globs: list[str], doc_globs: list[str]) -> list[str]:
    t, e = c.get("task_type"), []
    allowed = s.get("allowed_files", []) if isinstance(s, dict) else []
    if t == "BUGFIX":
        bf = c.get("bugfix")
        if not isinstance(bf, dict) or not _is_str(bf.get("reproduction")) or not (
                _is_str(bf.get("regression_test")) or _is_str(bf.get("no_test_justification"))):
            e.append("BUGFIX needs bugfix.reproduction and bugfix.regression_test (or no_test_justification)")
    elif t == "FEATURE":
        if not c.get("adversarial_cases"):
            e.append("FEATURE needs at least one negative/edge case in adversarial_cases")
    elif t == "REFACTOR":
        if not _is_str((c.get("behavior_equivalence") or {}).get("method")):
            e.append("REFACTOR needs behavior_equivalence.method (before/after comparison)")
    elif t == "CLEANUP":
        if not _is_str((c.get("preservation") or {}).get("unique_material_check")):
            e.append("CLEANUP needs preservation.unique_material_check")
    elif t in ("PERFORMANCE", "SCIENTIFIC"):
        pr = c.get("protocol")
        keys = ("frozen_config", "seeds", "budget", "metric")
        if not isinstance(pr, dict) or not all(_is_str(pr.get(k)) for k in keys):
            e.append(f"{t} needs protocol.{'/'.join(keys)}")
        if t == "SCIENTIFIC" and not _is_str((pr or {}).get("hypothesis")):
            e.append("SCIENTIFIC needs protocol.hypothesis")
    elif t == "DOCUMENTATION":
        bad = [f for f in allowed if not match_any(f, doc_globs) or match_any(f, code_globs)]
        if bad:
            e.append(f"DOCUMENTATION may only touch documentation; non-doc paths in scope: {bad}")
    elif t == "OPERATIONS":
        mc = c.get("mechanical_checks")
        if not isinstance(mc, list) or not mc or not all(
                isinstance(m, dict) and _is_str(m.get("cmd")) and isinstance(m.get("expect_exit", 0), int) for m in mc):
            e.append("OPERATIONS needs mechanical_checks [{cmd, expect_exit}] run by the controller")
        code = [f for f in allowed if match_any(f, code_globs)]
        if code:
            e.append(f"OPERATIONS cannot change code (use a code task type); code paths in scope: {code}")
    elif t == "ROLLBACK":
        rg = c.get("regression")
        if not isinstance(rg, dict) or not all(_is_str(rg.get(k)) for k in
                                               ("introduced_by", "discovered_by", "affected_behavior")):
            e.append("ROLLBACK needs regression.introduced_by/discovered_by/affected_behavior")
    pre = c.get("preconditions")
    if pre is not None and not (isinstance(pre, list) and all(
            isinstance(m, dict) and _is_str(m.get("cmd")) and isinstance(m.get("expect_exit", 0), int) for m in pre)):
        e.append("preconditions must be a list of {cmd, expect_exit}")
    elif any("wait_s" in m and not (isinstance(m["wait_s"], int) and 0 < m["wait_s"] <= 604800) for m in pre or []):
        e.append("preconditions[].wait_s must be an integer number of seconds, 1..604800")
    mc = c.get("mechanical_checks")
    if mc is not None and t != "OPERATIONS" and not (isinstance(mc, list) and all(
            isinstance(m, dict) and _is_str(m.get("cmd")) for m in mc)):
        e.append("mechanical_checks must be a list of {cmd, expect_exit}")
    for i, m in enumerate(mc if isinstance(mc, list) else []):
        if not isinstance(m, dict) or m.get("on_base") is None:
            continue
        if m["on_base"] not in ("pass", "fail"):
            e.append(f"mechanical_checks[{i}].on_base must be \"pass\" or \"fail\"")
        elif m["on_base"] == "fail":
            try:
                ok = _is_str(m.get("base_output")) and bool(re.compile(m["base_output"]))
            except re.error:
                ok = False
            if not ok:
                e.append(f"mechanical_checks[{i}]: on_base \"fail\" needs base_output, a valid regex found in "
                         "the check's output on the base state (why it fails before the task is done)")
    st = c.get("check_self_tests")
    if st is not None and not (isinstance(st, list) and all(
            isinstance(m, dict) and _is_str(m.get("cmd")) and isinstance(m.get("expect_exit", 0), int) for m in st)):
        e.append("check_self_tests must be a list of {cmd, expect_exit}")
    return e


def readiness_gate(c: dict, *, done_tasks: set[str], dependency_overrides: set[str]) -> list[str]:
    """Definition of Ready evaluated mechanically (not from the decider's booleans).
    Returns NOT_READY reasons (empty = READY)."""
    reasons = []
    missing = [d for d in c.get("depends_on", []) if d not in done_tasks and d not in dependency_overrides]
    if missing:
        reasons.append(f"dependencies not DONE: {missing}")
    if c.get("task_type") == "ROLLBACK":
        tgt = (c.get("regression") or {}).get("introduced_by")
        if tgt and tgt not in done_tasks:
            reasons.append(f"ROLLBACK target {tgt} is not a DONE task")
    return reasons


# --------------------------------------------------------------------------- reports
def _schema(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


S = {"type": "string"}
VER = {"type": "integer", "enum": [REPORT_SCHEMA_VERSION]}
REPORT_SCHEMAS = {
    "decider": _schema({"report_schema_version": VER,
                        "action": {"type": "string", "enum": ["TASK", "BLOCKED", "WAIT"]},
                        "task_id": S, "contract_path": S, "reason": S}),
    "implementer": _schema({"report_schema_version": VER, "contract_sha256": S,
                            "status": {"type": "string", "enum": ["DONE", "BLOCKED", "CONTRACT_DEFECT"]},
                            "report_path": S, "repo_path": S, "branch": S, "commit": S, "reason": S}),
    "verifier": _schema({"report_schema_version": VER, "contract_sha256": S, "verified_commit": S,
                         "verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
                         "cause": {"type": "string", "enum": list(FAIL_CAUSES)},
                         "engineering_verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
                         "scientific_result": {"type": "string", "enum": list(SCIENTIFIC_RESULTS)},
                         "scope_drift": {"type": "string", "enum": list(SCOPE_DRIFT)},
                         "definition_of_done_met": {"type": "boolean"},
                         "invariants": {"type": "array", "items": _schema(
                             {"id": S, "result": {"type": "string", "enum": ["PASS", "FAIL"]}})},
                         "new_findings": {"type": "integer"},
                         "report_path": S, "reason": S}),
    "documenter": _schema({"report_schema_version": VER, "contract_sha256": S,
                           "status": {"type": "string", "enum": ["DONE", "BLOCKED"]},
                           "report_path": S, "repo_path": S, "branch": S, "doc_commit": S, "reason": S}),
}


def validate_report(role: str, data: Any) -> list[str]:
    """Local validation of a role's JSON against REPORT_SCHEMAS (subset of JSON Schema)."""
    return _check(REPORT_SCHEMAS[role], data, role)


def _check(schema: dict, data: Any, path: str) -> list[str]:
    t = schema.get("type")
    py = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}[t]
    if not isinstance(data, py) or (t == "integer" and isinstance(data, bool)):
        return [f"{path}: expected {t}"]
    if "enum" in schema and data not in schema["enum"]:
        return [f"{path}: {data!r} not in {schema['enum']}"]
    e = []
    if t == "object":
        for k in schema.get("required", []):
            if k not in data:
                e.append(f"{path}.{k}: missing")
        if schema.get("additionalProperties") is False:
            e += [f"{path}.{k}: unexpected field" for k in data if k not in schema["properties"]]
        for k, sub in schema.get("properties", {}).items():
            if k in data:
                e += _check(sub, data[k], f"{path}.{k}")
    elif t == "array":
        for i, item in enumerate(data):
            e += _check(schema["items"], item, f"{path}[{i}]")
    return e


def verifier_consistency(v: dict, c: dict, impl_commit: str, mech_drift: str) -> list[str]:
    """Semantic checks on a verifier PASS. Any error turns the PASS into an invalid report."""
    e = []
    if v["verified_commit"] != impl_commit:
        e.append(f"verified_commit {v['verified_commit'][:12]} != implementer commit {impl_commit[:12]}")
    sci = c["task_type"] in ("SCIENTIFIC", "PERFORMANCE")
    if sci and v["scientific_result"] == "NOT_APPLICABLE":
        e.append("SCIENTIFIC/PERFORMANCE task needs scientific_result POSITIVE|NEGATIVE|INCONCLUSIVE")
    if not sci and v["scientific_result"] != "NOT_APPLICABLE":
        e.append("non-scientific task must report scientific_result NOT_APPLICABLE")
    if v["verdict"] == "PASS":
        if v["engineering_verdict"] != "PASS" or not v["definition_of_done_met"] or v["cause"] != "NONE":
            e.append("PASS requires engineering_verdict PASS, definition_of_done_met and cause NONE")
        if v["scope_drift"] == "UNAUTHORIZED" or mech_drift == "UNAUTHORIZED":
            e.append("PASS with unauthorized scope drift")
        got = {i["id"]: i["result"] for i in v["invariants"]}
        if len(got) != len(v["invariants"]):
            e.append("an invariant is reported more than once (one result per invariant)")
        if (broken := sorted(k for k, r in got.items() if r == "FAIL")):   # listed in the contract or not
            e.append(f"PASS with invariants reported FAIL: {broken}")
        for inv in c.get("affected_invariants", []):
            if got.get(inv) != "PASS":
                e.append(f"affected invariant {inv} not reported PASS")
    return e


# --------------------------------------------------------------------------- plan from a brief
def validate_plan(plan: Any, brief_text: str) -> list[str]:
    """A generated plan must trace every requirement to the brief and cover it with a phase gate."""
    if not isinstance(plan, dict) or plan.get("plan_schema_version") != PLAN_SCHEMA_VERSION:
        return [f"plan_schema_version must be {PLAN_SCHEMA_VERSION}"]
    e = []
    reqs = plan.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        return ["plan.requirements must be a non-empty list"]
    ids = set()
    norm_brief = " ".join(brief_text.split()).lower()
    for i, r in enumerate(reqs):
        if not isinstance(r, dict) or not all(_is_str(r.get(k)) for k in ("id", "statement", "source_quote", "acceptance")):
            e.append(f"requirements[{i}] needs id, statement, source_quote, acceptance")
            continue
        ids.add(r["id"])
        if " ".join(r["source_quote"].split()).lower() not in norm_brief:
            e.append(f"requirement {r['id']}: source_quote is not a literal quote from the brief")
    if not _str_list(plan.get("assumptions")):
        e.append("plan.assumptions must be a list of strings (may be empty)")
    phases = plan.get("phases")
    if not isinstance(phases, list) or not phases:
        return e + ["plan.phases must be a non-empty list"]
    covered = set()
    for i, ph in enumerate(phases):
        if not isinstance(ph, dict) or not all(_is_str(ph.get(k)) for k in ("id", "goal", "gate_task", "gate_criteria")) \
                or not _str_list(ph.get("covers"), allow_empty=False):
            e.append(f"phases[{i}] needs id, goal, gate_task, gate_criteria and non-empty covers")
            continue
        if not ph["gate_task"].startswith(ph["id"] + "-"):
            e.append(f"phase {ph['id']}: gate_task must start with '{ph['id']}-'")
        bad = [x for x in ph["covers"] if x not in ids]
        if bad:
            e.append(f"phase {ph['id']} covers unknown requirements {bad}")
        covered |= set(ph["covers"])
    if ids - covered:
        e.append(f"requirements not covered by any phase: {sorted(ids - covered)}")
    return e


def gate_coverage(c: dict, plan: dict | None, phase_id: str, is_last_phase: bool) -> list[str]:
    """A phase-gate contract must name the requirements it verifies; the last gate must cover
    every requirement of the brief, so the integrated result is checked against the whole brief."""
    if not plan:
        return []
    need = set()
    for ph in plan.get("phases", []):
        if ph.get("id") == phase_id:
            need |= set(ph.get("covers", []))
    if is_last_phase:
        need |= {r["id"] for r in plan.get("requirements", [])}
    got = set(c.get("covers_requirements") or [])
    return [f"gate contract must list covers_requirements including {sorted(need - got)}"] if need - got else []
