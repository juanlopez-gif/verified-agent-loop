#!/usr/bin/env python3
"""verified-agent-loop — what reaches main is what was approved (1.6.3, 1.6.4, 1.7.0).

The role sessions share one repository and one set of permissions with the controller, so their
independence is in the conversation, not in the file system. These guards are the controller's side of
that: they tie an approval to the tree that is integrated, keep the files that govern the loop out of the
documenter's hands, and check the destination of a push. Each one closes a case of the independent review
of v1.6.2 (docs/review-1.6.2.md). Standard library only.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import contract as C  # noqa: E402
from project import git, read_json, run  # noqa: E402

STAGES = ("READY", "IMPLEMENTING", "VERIFYING", "VERIFIED", "DOCUMENTING", "INTEGRATING", "PUBLISHING")
# A model the login cannot use (as opposed to any error that happens to contain the word "model").
MODEL_GONE = re.compile(r"model[^.\n]{0,80}(not available|unavailable|not found|does not exist|invalid|unknown|"
                        r"no access|not have access)|(invalid|unknown|unavailable|unsupported)[^.\n]{0,40}model", re.I)
MAIN_MOVED = (
    "main moved {when}: it was {was} and is now {cur}. Only the controller moves main, after a PASS; a commit "
    "made there by a role session was never verified. If you moved it yourself, answer exactly 'continue': that "
    "accepts {cur} and no other commit. If not, put main back to {was} (the stray commits stay reachable as "
    "{cur}; keep them on another branch if they are wanted), leave the working tree clean and then answer "
    "'continue'. Any other answer, or main moving again, asks this question again.")


def names(repo, rng: str) -> tuple[int, list[str]]:
    """Paths changed in a range, both ends of a rename (a file moved into documentation is a deleted
    source file). NUL-separated, so no path is quoted or split. (rc, paths): callers fail closed on rc."""
    rc, out = git(repo, "diff", "--no-renames", "--name-only", "-z", rng)
    return rc, [f for f in out.split("\0") if f] if rc == 0 else []


def overrides(text: str) -> set[str]:
    """`OVERRIDE-DEPENDENCY: <task>` lines written by the user. The text of a question is not the user's:
    a role that asks whether an override is authorised does not thereby grant it, whatever the answer."""
    text = re.sub(r"\*\*Question:\*\*.*?(?=\*\*User answer:\*\*|\n## |\Z)", "", text, flags=re.S)
    return set(re.findall(r"^[ \t>*-]*(?:\*\*User answer:\*\*[ \t]*)?OVERRIDE-DEPENDENCY: (\S+)[ \t]*$", text, re.M))


def control_files(cfg: dict, pj) -> list[str]:
    """Repository paths that govern the loop: rules, invariants, the plan and the phase plans, plus the
    project's `control_files`. The documenter never changes them; an implementer may, under a contract
    whose scope names them, and the change is verified like any other."""
    repo, root, out = pj.repo(), pj.doc_root(), list(cfg.get("control_files") or [])
    pl = cfg["plan"]
    # Every candidate, existing or not: a file deleted by the commit under check is still a control file.
    cand = [*cfg["rules_candidates"], root / cfg["invariants_file"]]
    cand += [root / p["plan_file"] for p in pl.get("phases", []) if p.get("plan_file")]
    if pl.get("source") == "generated" and pl.get("plan_file") and repo:
        cand.append(repo / pl["plan_file"])
    for p in cand:
        try:
            out.append(str(Path(p).resolve().relative_to(repo.resolve())))
        except (ValueError, TypeError, AttributeError):
            pass   # no such file configured, or it lives outside the repository
    return out


def approved(repo, st: dict, head: str, is_doc) -> str | None:
    """The commit about to be merged is the verified commit, or documentation on top of it. Anything else
    (a commit that got FAIL, a branch head nobody verified) never reaches main, whatever the state says."""
    vc = st.get("verified_commit") or ""
    if head == vc:
        return None
    if vc and git(repo, "merge-base", "--is-ancestor", vc, head)[0]:
        return f"the commit to integrate ({head[:12]}) does not contain the verified commit ({vc[:12]})"
    rc, fs = names(repo, f"{vc or git(repo, 'merge-base', 'main', head)[1]}..{head}")
    extra = [f for f in fs if not is_doc(f)]
    if rc or extra:
        return (f"the commit to integrate ({head[:12]}) is not the verified commit ({vc[:12] or 'none'}): it "
                f"changes {extra or 'something git could not list'} without a PASS")
    return None


def merged_checks(cfg: dict, c: dict, wt: Path, moved: bool, code: bool, log: Path) -> str | None:
    """Checks on the tree that will become main. If main has commits the verified head lacks, the PASS was
    given to another tree: the integration command runs and so do the contract's own mechanical checks.
    A HIGH/CRITICAL change of code always gets the full suite, whatever the integration command is. The
    project's `ci_commands` run on any merge that changes code or lands on a moved main."""
    high = c["risk_level"] in ("HIGH", "CRITICAL") and code
    ci = [(m["cmd"], m.get("expect_exit", 0)) for m in (cfg.get("ci_commands") or [])] if (moved or code) else []
    if not (moved or high or ci):
        return None
    ic, full = cfg.get("integration_check_command"), cfg.get("full_test_command")
    if moved and not (ic or full):
        return "main has commits the verified head lacks and no integration_check_command is configured (fail closed)"
    lim, text = c["resource_limits"].get("wall_clock_s", 3600), ""
    todo = [(x, 0) for x in dict.fromkeys([ic or full, full if high else None]) if x] if (moved or high) else []
    todo += [(m["cmd"], m.get("expect_exit", 0)) for m in (c.get("mechanical_checks") or []) if moved]
    todo += ci   # the project's CI-only commands see the tree that becomes main
    for cmd, want in todo:
        rc, out = run(cmd, cwd=wt, timeout=lim)
        text += f"$ {cmd} -> {rc}\n{out}\n"
        log.write_text(text)
        if rc != want:
            return f"check failed on the merged tree (exit {rc}, expected {want}): {cmd}"
    return None


def push_gate(cfg: dict, repo, rng: str) -> str | None:
    """Fail-closed gate before a push: one destination, the one that was checked; private if the project
    says so; no large blobs; no secrets."""
    r = cfg["remote"]
    url = git(repo, "config", "--get", f"remote.{r['name']}.url")[1]
    rc, push = git(repo, "remote", "get-url", "--push", "--all", r["name"])
    rc2, fetch = git(repo, "remote", "get-url", r["name"])
    if rc or rc2 or push.splitlines() != [fetch]:   # a pushurl, several URLs or a pushInsteadOf rule
        return (f"remote '{r['name']}' would push to {push.splitlines()} but it is read from {fetch!r} "
                f"(configured: {url!r}): one destination only, the one whose state is checked")
    if r["mode"] not in ("github_private", "github_public"):
        return f"unknown remote.mode {r['mode']!r} (none, github_private or github_public): failing closed"
    if fetch != url and not r.get("allow_url_rewrite"):   # insteadOf: the address used is not the one named
        return (f"remote '{r['name']}' is configured as {url!r} but git would use {fetch!r} (a url.*.insteadOf "
                "rule): the repository that is checked must be the one that receives the push")
    if r["mode"] == "github_private":   # github_public: the same gate without the visibility check
        m = re.search(r"^(?:https://|ssh://git@|git@)github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
        if not m:
            return f"cannot verify visibility: remote is not a GitHub repository ({url!r})"
        rc, vis = run([cfg.get("gh_executable", "gh"), "repo", "view", f"{m[1]}/{m[2]}", "--json",
                       "visibility", "-q", ".visibility"], timeout=60)
        if rc or vis.strip().upper() != "PRIVATE":
            return f"remote not verified PRIVATE ({vis.strip()[:100]})"
    rc, objs = git(repo, "rev-list", "--objects", rng)
    if rc:
        return f"cannot list the objects to push ({objs[:150]})"
    if objs:
        rc, sizes = run(["git", "-C", str(repo), "cat-file", "--batch-check=%(objecttype) %(objectsize) %(rest)"],
                        inp="\n".join(o.split()[0] for o in objs.splitlines()))
        if rc:
            return "cannot measure object sizes"
        big = [ln for ln in sizes.splitlines() if ln.startswith("blob ") and int(ln.split()[1]) > r["max_blob_mb"] << 20]
        if big:
            return f"blobs larger than {r['max_blob_mb']} MB: {big[:3]}"
    cmd = [a.replace("{range}", rng).replace("{repo}", str(repo)) for a in r["scanner_cmd"]]
    rc, out = run(cmd, timeout=900)
    if rc == r["scanner_found_exit"]:
        return "secret scanner found possible secrets"
    if rc != 0:
        return f"secret scanner did not complete (rc {rc}: {out[:150]}); failing closed"
    return None


def stage_problem(pj, st: dict) -> str:
    """What an open task's state lacks for the stage it claims. A task reaches a stage only through the
    ones before it: a state that says PUBLISHING without an implementation, a verifier session, a
    documentation step and a merge that contains what was verified was not written by the controller."""
    at, impl = STAGES.index(st["status"]), st.get("impl")
    if at >= STAGES.index("VERIFIED"):
        if not isinstance(impl, dict):
            return "no implementation is on record"
        if "verified_commit" not in st or st["verified_commit"] != (impl.get("commit") or "") \
                or "verifier" not in (st.get("models") or {}):
            return "no accepted verification of the recorded implementation is on record"
    if at >= STAGES.index("INTEGRATING") and not isinstance(st.get("doc"), dict):
        return "no documentation step is on record"
    if st["status"] == "PUBLISHING" and ((st.get("doc") or {}).get("doc_commit") or st.get("verified_commit")):
        repo, head = pj.repo(), (st.get("doc") or {}).get("doc_commit") or st["verified_commit"]
        if not st.get("merge_sha") or not repo or git(repo, "merge-base", "--is-ancestor", head, st["merge_sha"])[0] \
                or git(repo, "merge-base", "--is-ancestor", st["merge_sha"], "refs/heads/main")[0]:
            return "main does not hold a merge of the approved commit"
    return ""


def state_problems(pj) -> list[str]:
    """Task states that cannot be trusted: a file that exists and is not a JSON object (it would be read as
    'no such task' and hide an open task), or a status the controller does not know."""
    bad = []
    for d in sorted(pj.tasks.iterdir()) if pj.tasks.exists() else []:
        f = d / "state.json"
        if f.exists():
            st = read_json(f)
            if not isinstance(st, dict):
                bad.append(f"{f}: not readable as a JSON object")
            elif st.get("status") not in (*STAGES, "NEW", "NOT_READY", "DONE", "ABORTED"):
                bad.append(f"{f}: unknown status {st.get('status')!r}")
    return bad


def plan_problem(cfg: dict, pj) -> str | None:
    """A generated plan that was accepted and is now missing or invalid. Without this, a plan emptied after
    its task was DONE reads as 'no phases left' and the project closes with nothing built."""
    pl = cfg["plan"]
    if pl.get("source") != "generated" or pl.get("plan_task", "PLAN-T01") not in pj.done():
        return None
    plan = pj.plan()
    if not isinstance(plan, dict):
        return f"the plan file {pl.get('plan_file')} is missing or is not JSON"
    brief = Path(cfg["brief_file"]).read_text(encoding="utf-8") if cfg.get("brief_file") else ""
    errs = C.validate_plan(plan, brief)
    return f"the plan file {pl.get('plan_file')} is no longer valid: {'; '.join(errs[:5])}" if errs else None


def plan_at(cfg: dict, repo, commit: str) -> str | None:
    """The generated plan as a commit leaves it: present, JSON and valid against the brief."""
    import json
    rc, txt = git(repo, "show", f"{commit}:{cfg['plan']['plan_file']}")
    if rc:
        return "plan file not present in the verified commit"
    try:
        plan = json.loads(txt)
    except json.JSONDecodeError:
        return "plan file is not JSON"
    errs = C.validate_plan(plan, Path(cfg["brief_file"]).read_text(encoding="utf-8"))
    return "plan invalid: " + "; ".join(errs[:5]) if errs else None
