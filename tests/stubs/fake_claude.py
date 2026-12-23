#!/usr/bin/env python3
"""Scenario-driven stand-in for `claude -p` (tests only). Never calls any API.

Scenario JSON ($FAKE_SCENARIO): {"decider": [...], "implementer": [...], "verifier": [...],
"documenter": [...]}; entries are consumed in order per role, the last one repeats. The role and
the controller's header (KEY: value lines) are read from the prompt.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = Path(os.environ.get("FAKE_CONTRACT_TEMPLATE") or HERE.parent.parent / "verified_agent_loop" / "templates" / "contract.example.json")

if "--help" in sys.argv:
    print("--print --model --output-format --json-schema --permission-mode --no-session-persistence "
          "--max-budget-usd" if not os.environ.get("FAKE_MISSING_FLAGS") else "--print --model")
    sys.exit(0)
if "--version" in sys.argv:
    print("9.9.9 (fake claude for tests)")
    sys.exit(0)

if sys.argv[1:3] == ["auth", "status"]:   # emulates `claude auth status` (JSON, authMethod)
    method = os.environ.get("FAKE_AUTH_METHOD", "claude.ai")
    cfgdir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    for f in (cfgdir / "settings.json", cfgdir / "settings.local.json",
              Path.cwd() / ".claude" / "settings.json", Path.cwd() / ".claude" / "settings.local.json"):
        if f.is_file() and "apiKeyHelper" in f.read_text():
            method = "api_key_helper"
    if os.environ.get("ANTHROPIC_API_KEY"):
        method = "api_key"
    logged = method != "none"
    if "FAKE_AUTH_LOGGEDIN" in os.environ:   # simulate a contradictory state, e.g. claude.ai + loggedIn false
        logged = json.loads(os.environ["FAKE_AUTH_LOGGEDIN"])
    rc = int(os.environ.get("FAKE_AUTH_RC", 0 if method != "none" else 1))
    if os.environ.get("FAKE_STATE"):
        Path(os.environ["FAKE_STATE"]).mkdir(parents=True, exist_ok=True)
        with (Path(os.environ["FAKE_STATE"]) / "context.log").open("a") as fh:
            fh.write(json.dumps({"kind": "auth", "cwd": os.getcwd(),
                                 "api_vars": sorted(k for k in os.environ if k.startswith("ANTHROPIC_"))}) + "\n")
    print(json.dumps({"loggedIn": logged, "authMethod": method, "configDirectory": str(cfgdir)}))
    sys.exit(rc)


def log_context(kind):
    if os.environ.get("FAKE_STATE"):
        Path(os.environ["FAKE_STATE"]).mkdir(parents=True, exist_ok=True)
        with (Path(os.environ["FAKE_STATE"]) / "context.log").open("a") as fh:
            fh.write(json.dumps({"kind": kind, "cwd": os.getcwd(),
                                 "auto_memory_off": os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY"),
                                 "api_vars": sorted(k for k in os.environ if k.startswith("ANTHROPIC_"))}) + "\n")


prompt = sys.argv[-1]
head = dict(re.findall(r"^([A-Z][A-Z0-9-]+): (.*)$", prompt, re.M))
role = head.get("VAL-ROLE", "probe")
log_context(role)
if role == "probe":
    if os.environ.get("FAKE_STATE"):
        Path(os.environ["FAKE_STATE"]).mkdir(parents=True, exist_ok=True)
        with (Path(os.environ["FAKE_STATE"]) / "calls.log").open("a") as fh:
            fh.write(f"probe {sys.argv[sys.argv.index('--model') + 1]}\n")
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "OK"}))
    sys.exit(0)
state = Path(os.environ["FAKE_STATE"])
state.mkdir(parents=True, exist_ok=True)
counts = json.loads((state / "counts.json").read_text()) if (state / "counts.json").exists() else {}
n = counts.get(role, 0)
counts[role] = n + 1
(state / "counts.json").write_text(json.dumps(counts))
model = sys.argv[sys.argv.index("--model") + 1]
with (state / "calls.log").open("a") as fh:
    fh.write(f"{role} {model}\n")
if role in ("decider", "documenter", "implementer"):   # lets tests assert what the controller told these roles
    with (state / ("prompts.log" if role == "decider" else f"prompts_{role}.log")).open("a") as fh:
        fh.write(prompt + "\n=====\n")
if os.environ.get("ANTHROPIC_API_KEY"):
    (state / "API_KEY_LEAKED").write_text("the controller must remove API billing variables")
if model == "fable" and os.environ.get("FAKE_NO_FABLE"):
    print(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True,
                      "result": "model not available for this account: fable"}))
    sys.exit(1)
if model == "fable" and os.environ.get("FAKE_FABLE_LIMIT"):
    print(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True,
                      "result": "You've hit your weekly limit for Fable · resets Dec 20, 7am"}))
    sys.exit(1)
scen = json.loads(Path(os.environ["FAKE_SCENARIO"]).read_text()).get(role, [{}])
step = scen[min(n, len(scen) - 1)]
time.sleep(step.get("sleep", 0))


def g(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True).stdout.strip()


def deep(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep(base[k], v)
        else:
            base[k] = v
    return base


def emit(out):
    if step.get("error"):
        print(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True,
                          "result": step["error"]}))
        sys.exit(1)
    out = {"report_schema_version": 1, **out, **step.get("override", {})}
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "",
                      "structured_output": out, "usage": {"input_tokens": 1000, "output_tokens": 100},
                      "total_cost_usd": 0.01}))
    if step.get("exit"):   # a CLI that answers and then fails
        sys.exit(step["exit"])


def commit_files(repo, branch, files, base="main"):
    exists = g(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")
    g(repo, "checkout", "-q", branch) if exists else g(repo, "checkout", "-q", "-b", branch, base)
    for rel, content in files.items():
        p = Path(repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", f"{role} {head.get('TASK')}")
    return g(repo, "rev-parse", "HEAD")


repo = head.get("REPO", "")
if role == "decider":
    if step.get("action", "TASK") != "TASK":
        emit({"action": step["action"], "task_id": "", "contract_path": "", "reason": step.get("reason", "")})
        sys.exit(0)
    c = json.loads(TEMPLATE.read_text())
    c["phase"] = head["PHASE"]
    tid = step.get("task_id") or f"{head['PHASE']}-T{n + 1:02d}"
    if step.get("gate"):
        tid = head["PHASE-GATE-TASK"]
    c["task_id"] = tid
    c["mechanical_checks"] = []   # the template's example check belongs to the template's example task
    deep(c, step.get("contract", {}))
    d = Path(head["CONTRACT-DIR"].replace("<task_id>", tid))
    d.mkdir(parents=True, exist_ok=True)
    (d / "contract.json").write_text(json.dumps(c, indent=1))
    emit({"action": "TASK", "task_id": tid, "contract_path": str(d / "contract.json"), "reason": "next"})
elif role == "implementer":
    Path(head["REPORT-PATH"]).write_text("implementation report\n")
    files = step.get("files", {})
    if not files:
        emit({"contract_sha256": head["CONTRACT-SHA256"], "status": step.get("status", "DONE"),
              "report_path": head["REPORT-PATH"], "repo_path": "", "branch": "", "commit": "", "reason": ""})
        sys.exit(0)
    branch = step.get("branch") or head["BRANCH-PREFIX"] + "work"
    adopt = head.get("ADOPT-COMMIT", "(none)")
    sha = commit_files(repo, branch, files, base="main" if adopt.startswith("(") else adopt)
    if step.get("advance_main"):
        g(repo, "checkout", "-q", "main")
        (Path(repo) / "other.txt").write_text("concurrent change\n")
        g(repo, "add", "-A")
        g(repo, "commit", "-q", "-m", "concurrent change on main")
        g(repo, "checkout", "-q", branch)
    if step.get("main_rename"):   # main renames a file the branch still knows by its old name
        g(repo, "checkout", "-q", "main")
        g(repo, "mv", *step["main_rename"])
        g(repo, "commit", "-q", "-m", "rename on main")
        g(repo, "checkout", "-q", branch)
    if step.get("dirty"):
        (Path(repo) / "untracked.tmp").write_text("x")
    emit({"contract_sha256": head["CONTRACT-SHA256"], "status": "DONE", "report_path": head["REPORT-PATH"],
          "repo_path": repo, "branch": branch,
          "commit": step.get("lie_commit") or (sha[:7] if step.get("short") else sha), "reason": ""})
elif role == "verifier":
    Path(head["REPORT-PATH"]).write_text("verification report\n")
    c = json.loads(Path(head["CONTRACT"]).read_text())
    verdict = step.get("verdict", "PASS")
    sci = step.get("scientific_result") or ("POSITIVE" if c["task_type"] in ("SCIENTIFIC", "PERFORMANCE")
                                            else "NOT_APPLICABLE")
    vc = head["VERIFY-COMMIT"] if not head["VERIFY-COMMIT"].startswith("(") else ""
    emit({"contract_sha256": head["CONTRACT-SHA256"], "verified_commit": vc[:7] if step.get("short") else vc,
          "verdict": verdict, "cause": step.get("cause", "NONE" if verdict == "PASS" else "CRITERIA"),
          "engineering_verdict": "PASS" if verdict == "PASS" else "FAIL", "scientific_result": sci,
          "scope_drift": "NONE", "definition_of_done_met": verdict == "PASS",
          "invariants": [{"id": i, "result": "PASS"} for i in c.get("affected_invariants", [])],
          "new_findings": step.get("new_findings", 0), "report_path": head["REPORT-PATH"], "reason": "fake"})
elif role == "documenter":
    Path(head["REPORT-PATH"]).write_text("documentation report\n")
    if not repo or repo.startswith("(") or step.get("no_commit"):
        emit({"contract_sha256": head["CONTRACT-SHA256"], "status": "DONE", "report_path": head["REPORT-PATH"],
              "repo_path": "", "branch": "", "doc_commit": "", "reason": ""})
        sys.exit(0)
    files = {"CHANGELOG.md": f"- {head['TASK']}\n", **step.get("files", {})}
    for rel in step.get("drop", []):   # undo a file a previous documentation commit added to the branch
        files.pop(rel, None)
        g(repo, "checkout", "-q", head["BRANCH"])
        (Path(repo) / rel).unlink(missing_ok=True)
    if head.get("HEALTH-REPORT"):
        files[head["HEALTH-REPORT"]] = "# health\n" + Path(head["PHASE-METRICS"]).read_text()
    sha = commit_files(repo, head["BRANCH"], files)
    emit({"contract_sha256": head["CONTRACT-SHA256"], "status": "DONE", "report_path": head["REPORT-PATH"],
          "repo_path": repo, "branch": head["BRANCH"],
          "doc_commit": sha[:7] if step.get("short") else sha, "reason": ""})
