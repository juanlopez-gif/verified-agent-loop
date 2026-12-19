#!/usr/bin/env python3
"""verified-agent-loop — the contract is tested before the implementer starts.

Everything here answers one question: can this contract be met as written? It holds the static lint of
the commands a contract carries, the dry run of its mechanical checks on the base state, the rules for
adopting the branch of an aborted task, the measurement of a change against scope and budget, and the
post-merge check. The same validation is available to the decider as a command:

    python3 checks.py --config project.json <contract.json> [--dry-run]

Standard library only.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import contract as C  # noqa: E402
from project import TIMEOUT_RC, Project, git, load_config, now, read_json, run, write_json  # noqa: E402

# A command whose exit status is decided by its last words, whatever happened before them.
FORCED = re.compile(r"(\|\|\s*(true|:|exit\s+0)|;\s*(true|:|exit\s+0))\s*['\")]*\s*$")
NOT_FOUND = re.compile(r"(?:^|: )([^\s:]+): (?:command )?not found", re.M)
PGREP_F = re.compile(r"\bpgrep\b[^|;&]*\s-[a-zA-Z]*f")   # matches full command lines, its own shell included
NEW_FLAG = re.compile(r"(?<![\w-])--[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
STALE_PRECONDITION = (
    "A precondition of the contract held before cycle 1 and fails before cycle {n}: {err}. Preconditions run "
    "before every implementer launch, with the repository as the previous cycle left it (on the task branch, "
    "with the task's commits), so the task's own work or the passing of time made it false and no answer can "
    "make it true again. Redesign with preconditions that stay true in every cycle (never 'the file this task "
    "creates does not exist'). If the cause is the environment and not the contract, reissue the task "
    "unchanged with adopt_from.")


def form_summary() -> str:
    """The closed lists and field shapes the controller enforces, generated from the validator's own
    constants so that the text given to the decider cannot drift from the code."""
    return ("CONTRACT FORM (enforced; anything else is NOT_READY):\n"
            f"- task_type: one of {', '.join(C.TASK_TYPES)}\n"
            f"- risk_level: one of {', '.join(C.RISK_LEVELS)}\n"
            f"- complexity: one of {', '.join(C.COMPLEXITIES)} (no other word, e.g. not 'medium')\n"
            f"- readiness.<key> for {', '.join(C.READINESS_KEYS)}: {{\"status\": \"MET\"|\"NOT_APPLICABLE\", "
            "\"evidence\": \"<text>\"}\n"
            "- mechanical_checks and preconditions: a list of objects {\"cmd\": \"<shell command>\", "
            "\"expect_exit\": <integer>} (never a list of strings). Mechanical checks run with /bin/sh from "
            "the root of a clean worktree of the commit\n"
            f"- preconditions run with /bin/sh from the controller's home directory ({Path.home()}), NOT from "
            "the repository: absolute paths and `git -C <repo>`. They run now (a contract whose precondition "
            "fails now is NOT_READY) and again before EVERY implementer launch, cycle 2 and 3 included, with "
            "the repository on the task branch: they must stay true after the task's own commits. A "
            "precondition that waits for an external process to end declares \"wait_s\": <seconds>; the "
            "controller polls it instead of asking and does not run it now. `pgrep -f <text>` finds the "
            "shell that runs it: use a PID file, or a pattern with a bracket (`pgrep -f '[r]un_x.py'`)\n"
            "- a mechanical check may declare what it does on the base state: \"on_base\": \"pass\", or "
            "\"on_base\": \"fail\" with \"base_output\": \"<regex found in its output there>\" (the reason "
            "it fails before the task is done). The controller runs it and rejects a contract whose check "
            "behaves otherwise; DECLARE-BASE in the header says when the declaration is mandatory\n"
            "- check_self_tests (optional): [{\"cmd\", \"expect_exit\"}] that prove the checks themselves, "
            "run on the base state (e.g. the oracle rejects a deliberately wrong input: expect_exit 1)\n"
            "- acceptance_criteria: a list of {\"id\", \"statement\", \"check\"}\n"
            f"- complexity_budget: non-negative integers for {', '.join(C.BUDGET_KEYS)}. How they are "
            "measured, on the diff from the merge-base with main: max_new_dependencies = every non-empty, "
            "non-comment line ADDED to a dependency file of the project (any line, not only a dependency); "
            "max_new_cli_flags / max_new_config_fields = added lines that match the project's regular "
            "expressions. "
            "Read each budget against your own required_changes: a zero budget for something the contract "
            "asks to add can never be met\n"
            "- resource_limits.max_cycles: 1..3; revision: integer >= 1 (revision_reason when > 1)\n"
            "- type blocks: BUGFIX bugfix.reproduction + regression_test; REFACTOR behavior_equivalence.method; "
            "CLEANUP preservation.unique_material_check; PERFORMANCE/SCIENTIFIC protocol.frozen_config/seeds/"
            "budget/metric (+ hypothesis for SCIENTIFIC); OPERATIONS non-empty mechanical_checks; ROLLBACK "
            "regression.introduced_by/discovered_by/affected_behavior; CRITICAL critical_controls + preconditions\n"
            "- adopt_from (optional): the id of an ABORTED task whose branch this task continues\n")


# --------------------------------------------------------------------------- static lint
def commands(c: dict) -> list[tuple[str, dict]]:
    return [(f"{k}[{i}]", m) for k in ("preconditions", "mechanical_checks", "check_self_tests")
            for i, m in enumerate(c.get(k) or []) if isinstance(m, dict) and isinstance(m.get("cmd"), str)]


def lint(c: dict, cfg: dict | None = None, repo=None) -> list[str]:
    """Defects that can be seen without running anything."""
    e = []
    for i, m in enumerate(c.get("preconditions") or []):
        cmd = m.get("cmd", "") if isinstance(m, dict) else ""
        if PGREP_F.search(cmd) and "[" not in cmd:
            e.append(f"preconditions[{i}] uses `pgrep -f`, which matches the shell that runs the precondition "
                     "(its command line contains the pattern), so it finds a process whatever the state: use a "
                     "PID file, or a pattern that cannot match itself (`pgrep -f '[r]un_x.py'`)")
    e += budget_lint(c, cfg, repo) if cfg else []
    for label, m in commands(c):
        rc, out = run(["sh", "-n", "-c", m["cmd"]], timeout=30)
        if rc:
            e.append(f"{label} cannot be parsed by /bin/sh, so it would fail whatever the state: {out[:160]}")
        elif FORCED.search(m["cmd"]):
            e.append(f"{label} forces its own exit status (ends in `|| true`, `; exit 0` or similar), so it "
                     "passes whatever the state: remove the forced ending")
    sc = c.get("scope") or {}
    both = [a for a in sc.get("allowed_files", []) if C.match_any(a, sc.get("forbidden_paths", []))]
    if both:
        e.append(f"scope contradiction: {both} are in allowed_files and also covered by forbidden_paths")
    both = [a for a in sc.get("allowed_files", []) if a in sc.get("read_only_files", [])]
    if both:
        e.append(f"scope contradiction: {both} are in allowed_files and also in read_only_files (a file the "
                 "task may change is not read-only; to protect a tree and change one file in it, list the "
                 "tree in read_only_files and the file, by its exact path, in allowed_files)")
    return e


def budget_lint(c: dict, cfg: dict, repo=None) -> list[str]:
    """A budget read against the rest of the same contract (docs/contract-defects.md, D8 and D20)."""
    e, b, sc = [], c.get("complexity_budget") or {}, c.get("scope") or {}
    dep = [f for f in cfg["dependency_files"] if C.match_any(f, sc.get("allowed_files", []))]
    if dep and b.get("max_new_dependencies") == 0:
        e.append(f"complexity_budget.max_new_dependencies is 0 but allowed_files includes {dep}: every non-empty "
                 "line added to a dependency file counts as one, whatever it is (a packaging line too). Set the "
                 "budget to the number of lines the task may add there, or take the file out of allowed_files")
    text = " ".join(x for x in c.get("required_changes", []) if isinstance(x, str))
    if cfg.get("cli_flag_regex") and b.get("max_new_cli_flags") == 0 and repo:
        new = sorted({f for f in NEW_FLAG.findall(text) if git(repo, "grep", "-q", "-F", "-e", f, "main")[0] == 1})
        if new:
            e.append(f"complexity_budget.max_new_cli_flags is 0 but required_changes name {new}, which exist "
                     "nowhere in main: if the task adds them as options, the budget must cover them (if they "
                     "are not new options of this project, say so in required_changes without the `--` form)")
    return e


def run_preconditions(pcs: list[dict], log: Path | None = None) -> tuple[dict, int, str] | None:
    """Run preconditions exactly as the controller does before an implementer launch: /bin/sh, the
    controller's environment, its home directory as working directory. Returns the first that fails."""
    for pc in pcs:
        rc, out = run(pc["cmd"], cwd=Path.home(), timeout=900)
        if log:
            with log.open("a") as fh:
                fh.write(f"{now()} $ {pc['cmd']} -> {rc}\n{out[-2000:]}\n")
        if rc != pc.get("expect_exit", 0):
            return pc, rc, out
    return None


def preconditions_dry(c: dict) -> list[str]:
    """Preconditions are executable contract text: run them when the contract is issued, as they will run
    before the implementer starts. One that fails now would leave a task that can never start (D21, D23).
    A precondition with `wait_s` waits for something that has not happened yet and is not run here."""
    e = []
    for i, pc in enumerate(c.get("preconditions") or []):
        if isinstance(pc, dict) and not pc.get("wait_s") and (bad := run_preconditions([pc])):
            out = bad[2]
            e.append(f"preconditions[{i}] exits {bad[1]} (expected {pc.get('expect_exit', 0)}) when run now as the "
                     f"controller will run it — /bin/sh, working directory {Path.home()}, not the repository — so "
                     f"the implementer could never start (output ends: {out[-300:]!r}). Use absolute paths and "
                     "`git -C <repo>`; if it waits for an external process to end, declare `wait_s`")
    return e


# --------------------------------------------------------------------------- measurement
def measure(cfg: dict, repo, base: str, head: str, c: dict, doc_exempt: bool = False, doc_owned: tuple = ()) -> dict:
    """Files, net LOC and budget measurements of base..head; drift NONE or UNAUTHORIZED. With doc_exempt
    (content left by the documenter) documentation files are authorised by the role and not counted.
    doc_owned: documents the documenter of this task must be able to write (the health report of a phase
    gate, the project's `documenter_owned_docs`); like the findings file, a contract cannot forbid them to
    the documenter."""
    def is_doc(path: str) -> bool:   # documentation = doc_globs and NOT code_globs (code takes priority)
        return C.match_any(path, cfg["doc_globs"]) and not C.match_any(path, cfg["code_globs"])
    # --no-renames: a moved file is a deletion and an addition, and both paths are measured (a source file
    # moved into documentation is a deleted source file). A range git cannot diff is out of scope, not empty.
    rc, names = git(repo, "diff", "--no-renames", "--name-only", "-z", f"{base}..{head}")
    all_files = [f for f in names.split("\0") if f] if rc == 0 else [f"(git could not diff {base}..{head})"]
    files = [f for f in all_files if not (doc_exempt and is_doc(f))]
    # core.quotePath=false: a path with non-ASCII characters is printed as it is, so it matches `files`.
    _, num = git(repo, "-c", "core.quotePath=false", "diff", "--no-renames", "--numstat", f"{base}..{head}")
    net = sum(int(a) - int(d) for a, d, path in (ln.split("\t", 2) for ln in num.splitlines())
              if a != "-" and path in files)
    _, patch = git(repo, "-c", "core.quotePath=false", "diff", "--no-renames", "-U0", f"{base}..{head}")
    added, cur = {}, None
    for ln in patch.splitlines():
        if ln.startswith("+++ b/"):
            cur = ln[6:].rstrip("\t")   # git ends the header of a path with spaces with a tab
        elif ln.startswith("+") and not ln.startswith("+++") and cur in files:
            added.setdefault(cur, []).append(ln[1:])
    deps = sum(1 for f in cfg["dependency_files"] for ln in added.get(f, [])
               if ln.strip() and not ln.strip().startswith("#"))
    rx = cfg.get("cli_flag_regex")
    flags = sum(1 for f, ls in added.items() for ln in ls if rx and re.search(rx, ln))
    crx = cfg.get("config_field_regex")
    cfields = sum(1 for f, ls in added.items() for ln in ls if crx and re.search(crx, ln)) if crx else None
    sc = c["scope"]
    # Prohibitions apply to every changed file, documentation included; the doc exemption only waives
    # allowed_files and the budget for genuine documentation (never for code).
    # The findings file has its own rule and no other: nobody but the documenter may touch it, and the
    # documenter always may (its role requires it), even when a contract lists it under forbidden_paths
    # to keep the implementer away. It must still be genuine documentation.
    findings = cfg["findings_file"]
    own = {f for f in (findings, *doc_owned) if doc_exempt and is_doc(f)}
    # The task type and the read-only list are rules about the paths that really changed, not about the
    # patterns of allowed_files: `docs/**` in a DOCUMENTATION task does not allow docs/tool.py. Contracts
    # commonly protect a tree (`tests/**` read-only) and name the files the task may change in it: a path
    # named literally in allowed_files is the exception to a read-only pattern, a pattern is not.
    t, ro = c.get("task_type"), [g for g in sc.get("read_only_files") or []]
    literal = set(sc["allowed_files"])
    bad = [f for f in all_files
           if (f == findings and f not in own)
           or (f != findings and f not in own and C.match_any(f, sc["forbidden_paths"]))
           or (f not in own and C.match_any(f, ro) and f not in literal)
           or (f in files and (not C.match_any(f, sc["allowed_files"])
                               or (t == "DOCUMENTATION" and not is_doc(f))
                               or (t == "OPERATIONS" and C.match_any(f, cfg["code_globs"]))))]
    b, over = c["complexity_budget"], []
    meas = {"max_files_changed": len(files), "max_net_loc": net, "max_new_dependencies": deps,
            "max_new_cli_flags": flags if rx else None, "max_new_config_fields": cfields}
    for k, val in meas.items():
        if val is not None and val > b[k]:
            over.append(f"{k}: {val} > {b[k]}")
    return {"files": all_files, "net_loc": net, "measured": meas, "drift": "UNAUTHORIZED" if bad else "NONE",
            "out_of_scope": bad, "over_budget": over}


# --------------------------------------------------------------------------- adoption
def adoption(cfg: dict, pj: Project, c: dict) -> tuple[list[str], str]:
    """`adopt_from`: a redesigned task continues the branch of an aborted task instead of redoing its work.
    Returns (NOT_READY reasons, commit to start from). The budget is measured from the merge-base of main
    and the task branch, so everything adopted counts in full: a contract whose budget or scope the adopted
    commit already breaks is rejected here, before any implementer session."""
    src = c.get("adopt_from")
    if not src:
        return [], ""
    if not isinstance(src, str):
        return ["adopt_from must be the id of an ABORTED task"], ""
    prev, repo = pj.task_state(src), pj.repo()
    last = prev.get("last_commit") or {}
    if prev.get("status") != "ABORTED" or not last.get("commit"):
        return [f"adopt_from {src!r}: not an ABORTED task with a recorded commit"], ""
    if not repo or git(repo, "cat-file", "-e", f"{last['commit']}^{{commit}}")[0]:
        return [f"adopt_from {src}: commit {last['commit'][:12]} no longer exists"], ""
    ch = measure(cfg, repo, git(repo, "merge-base", "main", last["commit"])[1], last["commit"], c)
    if ch["out_of_scope"] or ch["over_budget"]:
        return [f"adopt_from {src}: the adopted commit {last['commit'][:12]} already breaks this contract "
                f"(out of scope {ch['out_of_scope']}, over budget {ch['over_budget']}). The budget is measured "
                "from the merge-base of main and the task branch, so adopted commits count in full: size the "
                f"scope and budget for them (measured now: {ch['measured']})"], ""
    return [], last["commit"]


# --------------------------------------------------------------------------- dry run
def missing_check(cfg: dict, c: dict) -> list[str]:
    """The part of the dry-run rule that needs no run: a task type that must prove its outcome has no
    mechanical check at all."""
    dr = cfg["dry_run"]
    if not dr["enabled"] or c["task_type"] in dr["skip_task_types"] or c.get("mechanical_checks") \
            or c["task_type"] not in dr["require_failing_check_for"]:
        return []
    return [f"{c['task_type']} needs at least one entry in mechanical_checks that fails on the base state "
            "and passes when the task is done (the controller runs it before and after)"]


def base_mismatch(m: dict, cls: str, out: str, required: bool) -> str:
    """Compare what a check did on the base state with what the contract says it does there. A check that
    fails before the task is done must fail for the reason the decider gives (`base_output`): a check that
    fails for another reason is testing something else, usually itself."""
    if cls == "TIMEOUT" and (m.get("on_base") or required):
        return (f"is declared on_base={m.get('on_base')!r} but it timed out on the base state: a timeout shows "
                "neither a pass nor the declared failure. Make the check faster than dry_run.timeout_s")
    if cls not in ("PASSES_ALREADY", "FAILS_ON_BASE"):
        return ""   # could not run or timed out: nothing to compare
    exp, did = m.get("on_base"), "passes" if cls == "PASSES_ALREADY" else "fails"
    if exp is None:
        return (f"does not declare `on_base` (it {did} on the base state): say \"pass\", or \"fail\" with the "
                "`base_output` regex that names why it fails before the task is done") if required else ""
    if exp != did[:4]:
        return f"is declared on_base={exp!r} but it {did} on the base state"
    if exp == "fail" and not re.search(m["base_output"], out, re.M):
        return (f"fails on the base state, but not for the declared reason: its output does not match "
                f"base_output {m['base_output']!r}. Read the output: either the check is defective or the "
                "declaration is")
    return ""


def dry_run(cfg: dict, pj: Project, c: dict, tdir: Path, start: str = "") -> list[str]:
    """Run every mechanical check once on the base state (a clean temporary worktree of main, or of the
    adopted commit), before any implementer session. Recorded in <task>/dry_run.json for the implementer.
    NOT_READY reasons: a check that cannot run at all, and (for the task types configured in
    dry_run.require_failing_check_for) a contract in which no check tells 'done' from 'not done'."""
    dr = cfg["dry_run"]
    checks = [m for m in (c.get("mechanical_checks") or []) if isinstance(m, dict) and m.get("cmd")]
    if not dr["enabled"] or c["task_type"] in dr["skip_task_types"]:
        return []
    need_fail = c["task_type"] in dr["require_failing_check_for"]
    if not checks and not c.get("check_self_tests"):
        return missing_check(cfg, c)
    repo, reasons, rows, tests = pj.repo(), [], [], []
    need_decl = dr["declare_base"] == "always" or (dr["declare_base"] == "adopted" and bool(start))
    tmp = Path(tempfile.mkdtemp(prefix="val-dry-"))
    try:
        cwd = Path.home()
        if repo:
            rc, out = git(repo, "worktree", "add", "--detach", str(tmp / "wt"), start or "main")
            if rc:
                return [f"dry run: cannot create a worktree of the base state: {out[:200]}"]
            cwd = tmp / "wt"
        for i, m in enumerate(checks):
            rc, out = run(m["cmd"], cwd=cwd, timeout=dr["timeout_s"])
            want = m.get("expect_exit", 0)
            miss = NOT_FOUND.search(out) if rc == 127 else None
            if rc == TIMEOUT_RC:
                cls = "TIMEOUT"
            elif rc == 126 or (miss and "/" not in miss[1] and shutil.which(miss[1]) is None):
                cls = "CANNOT_RUN"
                reasons.append(f"mechanical_checks[{i}] cannot run (exit {rc}: {out[-160:]!r}): it would fail "
                               "whatever the implementation")
            else:
                cls = "PASSES_ALREADY" if rc == want else "FAILS_ON_BASE"
            rows.append({"cmd": m["cmd"], "expect_exit": want, "exit": rc, "class": cls, "output_tail": out[-600:]})
            why = base_mismatch(m, cls, out, need_decl)
            if why:
                rows[-1]["declared"] = "MISMATCH"
                reasons.append(f"mechanical_checks[{i}] {why} (exit {rc}; output ends: {out[-300:]!r})")
            elif m.get("on_base") and cls in ("PASSES_ALREADY", "FAILS_ON_BASE"):
                rows[-1]["declared"] = "AS_DECLARED"
        for i, m in enumerate(c.get("check_self_tests") or []):
            rc, out = run(m["cmd"], cwd=cwd, timeout=dr["timeout_s"])
            tests.append({"cmd": m["cmd"], "expect_exit": m.get("expect_exit", 0), "exit": rc, "output_tail": out[-600:]})
            if rc != m.get("expect_exit", 0):
                reasons.append(f"check_self_tests[{i}] exits {rc}, expected {m.get('expect_exit', 0)}: the contract's "
                               f"own proof of its checks fails on the base state (output ends: {out[-300:]!r})")
    finally:
        if repo:
            git(repo, "worktree", "remove", "--force", str(tmp / "wt"))
        shutil.rmtree(tmp, ignore_errors=True)
    reasons += [] if checks else missing_check(cfg, c)
    if need_fail and not reasons and not any(r["class"] == "FAILS_ON_BASE" for r in rows):   # a timeout is not a failure
        reasons.append(f"no mechanical check was seen to fail on the base state ({len(rows)} run; a check that "
                       f"times out proves nothing), so none of them tells a finished {c['task_type']} from an "
                       "unstarted one: add a check that fails now and passes when the task is done")
    write_json(tdir / "dry_run.json", {"at": now(), "base": start or "main", "task_type": c["task_type"],
                                       "accepted": not reasons, "checks": rows, "self_tests": tests})
    return reasons


# --------------------------------------------------------------------------- post-merge check
def post_merge(cfg: dict, pj: Project, tid: str, sha: str) -> tuple[str, str]:
    """Run the project's post-merge check (typically: wait for the hosted CI of the merge commit). Returns
    (GREEN | RED | UNKNOWN | OFF, detail) and keeps control/MAIN_RED.md in step: written on RED, removed on
    GREEN, untouched when the result could not be determined."""
    pm = cfg.get("post_merge_check") or {}
    if not pm.get("cmd") or not sha:
        return "OFF", ""
    rc, out = run(pm["cmd"], cwd=pj.repo(), timeout=pm.get("timeout_s", 3600),
                  env={**os.environ, "VAL_MERGE_SHA": sha, "VAL_TASK": tid})
    flag = pj.ctl / "MAIN_RED.md"
    (pj.tasks / tid / "post_merge.log").write_text(f"$ {pm['cmd']}  (VAL_MERGE_SHA={sha}) -> {rc}\n{out}\n")
    if rc == 0:
        flag.unlink(missing_ok=True)
        return "GREEN", ""
    if rc != pm.get("red_exit", 1):
        return "UNKNOWN", f"exit {rc}: {out[-200:]}"
    pj.ctl.mkdir(parents=True, exist_ok=True)
    flag.write_text(f"# main is red ({now()})\n\nThe post-merge check failed for the merge of {tid} ({sha}).\n"
                    f"Command: {pm['cmd']}\nLog: {pj.tasks / tid / 'post_merge.log'}\n\nOutput (tail):\n{out[-1500:]}\n")
    return "RED", out[-300:]


# --------------------------------------------------------------------------- command for the decider
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="validate a contract exactly as the controller will")
    ap.add_argument("--config", required=True)
    ap.add_argument("contract")
    ap.add_argument("--dry-run", action="store_true", help="also run the mechanical checks on the base state")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    pj = Project(cfg)
    c = read_json(Path(a.contract))
    errs = C.validate_contract(c, known_invariants=pj.invariants(), code_globs=cfg["code_globs"],
                               doc_globs=cfg["doc_globs"])
    start = ""
    if not errs:
        errs = lint(c, cfg, pj.repo())
        errs += [] if errs else preconditions_dry(c)
        more, start = adoption(cfg, pj, c)
        errs += more + ([] if a.dry_run else missing_check(cfg, c))
    if not errs and a.dry_run:
        out = Path(tempfile.mkdtemp(prefix="val-dry-out-"))
        errs = dry_run(cfg, pj, c, out, start)
        print((out / "dry_run.json").read_text() if (out / "dry_run.json").exists() else "(no checks to run)")
        shutil.rmtree(out, ignore_errors=True)
    for x in errs:
        print(f"NOT_READY: {x}")
    print("RESULT: " + ("NOT_READY" if errs else "FORM OK (dependencies, phase and revision are checked by the controller)"))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
