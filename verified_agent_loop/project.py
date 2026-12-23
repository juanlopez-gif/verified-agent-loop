"""verified-agent-loop — project environment: configuration, project view, atomic lock, detection of
foreign processes by identity, and the preflight checks. No agent logic lives here.
Linux only (/proc). Standard library only."""
from __future__ import annotations

import datetime as dt
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
API_ENV_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
                "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "AWS_BEARER_TOKEN_BEDROCK")
REQUIRED_CLI_FLAGS = ("--print", "--model", "--output-format", "--json-schema", "--permission-mode",
                      "--no-session-persistence", "--max-budget-usd")


class Stop(Exception):
    """Orderly stop requested (STOP/ANSWER=STOP) or session killed on request."""


class NeedUser(Exception):
    """A question was asked and not answered in time."""


# ============================================================================ utilities
def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


TIMEOUT_RC = -124   # `run` gave up waiting: no process exits with it, so no `expect_exit` can ask for it


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def run(cmd, cwd=None, timeout=600, env=None, inp=None) -> tuple[int, str]:
    """Run a command. Missing executable -> rc 127; timeout -> TIMEOUT_RC, which is not an exit status a
    command can produce (a check that expects 124 does not pass because the controller stopped waiting).
    Output that is not UTF-8 is kept with replacement characters: it never stops the controller."""
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, input=inp,
                           shell=isinstance(cmd, str), encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout + p.stderr).strip()
    except FileNotFoundError as exc:
        return 127, f"not found: {exc}"
    except subprocess.TimeoutExpired:
        return TIMEOUT_RC, f"timeout after {timeout}s"


def git(repo, *args, timeout=600) -> tuple[int, str]:
    return run(["git", "-C", str(repo), *args], timeout=timeout)


def expand(p: str, profile: Path) -> Path:
    return Path(os.path.expanduser(p.replace("{profile}", str(profile)))).resolve()


# ============================================================================ configuration
DEFAULTS = {
    "brief_file": None, "plan": {"source": "static", "phases": []}, "role_notes_file": None,
    "state_doc": "STATE.md", "findings_file": "docs/BACKLOG.md", "invariants_file": "INVARIANTS.md",
    "doc_globs": ["*.md", "docs/**"], "code_globs": ["**/*.py"], "dependency_files": [],
    "cli_flag_regex": None, "config_field_regex": None, "full_test_command": None,
    "integration_check_command": None, "ci_commands": [], "health_report_path": "docs/phase_reports/{phase}_HEALTH.md",
    "on_phase_close": "ask", "stop_after_phase": None,
    "remote": {"mode": "none", "name": "origin", "required_after_task": None, "max_blob_mb": 5,
               "scanner_cmd": ["gitleaks", "git", "--no-banner", "--exit-code", "3", "--log-opts={range}", "{repo}"],
               "scanner_found_exit": 3, "allow_url_rewrite": False},
    "foreign_processes": {"watch_roots": [], "exe": ["pytest", "codex"], "python_modules": ["pytest"],
                          "python_scripts": []},
    "backup": {"enabled": False},
    "required_preconditions": [],
    "documenter_owned_docs": [],
    "dry_run": {"enabled": True, "timeout_s": 900, "skip_task_types": [],
                "require_failing_check_for": ["BUGFIX", "FEATURE"], "declare_base": "adopted"},
    "post_merge_check": {"cmd": None, "red_exit": 1, "timeout_s": 3600},
    "min_free_gb": 5,
    "min_free_mem_mb": 0, "mem_wait_s": 1800, "mem_poll_s": 60, "meminfo_file": "/proc/meminfo",
    "provider": {"kind": "claude", "executable": "claude", "decider_model": "opus", "redesign_model": "opus",
                 "models": {"implementer": {"routine": "sonnet", "hard": "opus", "critical": "opus"},
                            "verifier": {"routine": "opus", "hard": "opus", "critical": "opus"},
                            "documenter": {"routine": "sonnet", "hard": "sonnet", "critical": "sonnet"}},
                 "fallback": {}, "max_usd_per_session": {}, "session_timeout_s": 14400,
                 "accepted_auth_methods": ["claude.ai"],
                 "limit_wait_s": 1800, "max_limit_wait_s": 86400, "user_memory": False},
    "max_answer_wait_s": 604800, "foreign_wait_s": 21600,
    "precondition_poll_s": 60, "decider_wait_s": 600, "max_decider_wait_s": 43200,
}


def load_config(path: str) -> dict:
    p = Path(path).resolve()
    raw = read_json(p)
    if not isinstance(raw, dict):
        raise SystemExit(f"config {p} is not valid JSON")
    if raw.get("config_schema_version") != 1:
        raise SystemExit("config_schema_version must be 1")
    def merge(base: dict, over: dict) -> dict:
        for k, v in over.items():
            base[k] = merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
        return base
    cfg = merge(json.loads(json.dumps(DEFAULTS)), raw)
    for k in ("project_name", "state_dir", "rules_candidates", "repo_candidates"):
        if not cfg.get(k):
            raise SystemExit(f"config: '{k}' is required")
    if cfg["provider"].get("kind") != "claude":
        raise SystemExit(f"config: provider.kind {cfg['provider'].get('kind')!r} is not implemented; the only "
                         "implemented provider is 'claude' (Claude Code CLI). See docs/architecture.md, 'Providers'.")
    if cfg["dry_run"].get("declare_base") not in ("never", "adopted", "always"):
        raise SystemExit("config: dry_run.declare_base must be 'never', 'adopted' or 'always'")
    prof = p.parent
    cfg["_profile"] = prof
    cfg["_path"] = p
    cfg["state_dir"] = expand(cfg["state_dir"], prof)
    cfg["rules_candidates"] = [expand(x, prof) for x in cfg["rules_candidates"]]
    cfg["repo_candidates"] = [expand(x, prof) for x in cfg["repo_candidates"]]
    cfg["foreign_processes"]["watch_roots"] = [expand(x, prof) for x in cfg["foreign_processes"]["watch_roots"]]
    for k in ("brief_file", "role_notes_file"):
        if cfg.get(k):
            cfg[k] = expand(cfg[k], prof)
    for pc in cfg["required_preconditions"]:
        if not all(isinstance(pc.get(k), str) and pc[k] for k in ("task_regex", "cmd", "why")):
            raise SystemExit("config: required_preconditions entries need task_regex, cmd and why")
        pc["cmd"] = pc["cmd"].replace("{profile}", str(prof))
    if not isinstance(cfg["ci_commands"], list):
        raise SystemExit("config: ci_commands must be a list of {cmd, why, expect_exit}")
    for m in cfg["ci_commands"]:
        if not (isinstance(m, dict) and all(isinstance(m.get(k), str) and m[k] for k in ("cmd", "why"))
                and isinstance(m.get("expect_exit", 0), int)):
            raise SystemExit("config: ci_commands entries need cmd and why (and an integer expect_exit)")
        m["cmd"] = m["cmd"].replace("{profile}", str(prof)).replace("{core}", str(HERE))
    if isinstance(cfg.get("notify_cmd"), str):
        cfg["notify_cmd"] = cfg["notify_cmd"].replace("{profile}", str(prof)).replace("{core}", str(HERE))
    if cfg["post_merge_check"].get("cmd"):
        cfg["post_merge_check"]["cmd"] = cfg["post_merge_check"]["cmd"].replace("{profile}", str(prof)).replace("{core}", str(HERE))
    return cfg


# ============================================================================ project view
class Project:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state = cfg["state_dir"]
        self.tasks = self.state / "tasks"
        self.ctl = self.state / "control"
        self.metrics = self.state / "process_metrics.csv"

    def rules_file(self) -> Path | None:
        """First candidate inside a Git work tree, else the first existing one (a stale copy outside the
        repository never shadows the repository's rules)."""
        existing = [p for p in self.cfg["rules_candidates"] if p.is_file()]
        repo = self.repo()   # inside the project's repository, not under any directory that has a `.git`
        in_repo = [p for p in existing if repo and repo.resolve() in p.resolve().parents]
        return (in_repo or existing or [None])[0]

    def repo(self) -> Path | None:
        return next((p for p in self.cfg["repo_candidates"] if (p / ".git").exists()), None)

    def doc_root(self) -> Path:
        r = self.rules_file()
        return r.parent if r else self.cfg["_profile"]

    def task_state(self, tid: str) -> dict:
        return read_json(self.tasks / tid / "state.json", {}) or {}

    def done(self) -> set[str]:
        if not self.tasks.exists():
            return set()
        return {d.name for d in self.tasks.iterdir() if self.task_state(d.name).get("status") == "DONE"}

    def invariants(self) -> set[str]:
        f = self.doc_root() / self.cfg["invariants_file"]
        return set(re.findall(r"\b(INV-\d{3})\b", f.read_text(encoding="utf-8"))) if f.is_file() else set()

    def plan(self) -> dict | None:
        pl = self.cfg["plan"]
        if pl.get("source") != "generated":
            return None
        repo = self.repo()   # the plan main holds: a branch a role left checked out is not the approved plan
        rc, txt = git(repo, "show", f"refs/heads/main:{pl['plan_file']}") if repo else (1, "")
        try:
            return json.loads(txt) if rc == 0 else None
        except ValueError:
            return None

    def phases(self) -> list[dict]:
        pl = self.cfg["plan"]
        if pl.get("source") == "static":
            return pl["phases"]
        plan_task = pl.get("plan_task", "PLAN-T01")
        if plan_task not in self.done() or not self.plan():
            return [{"id": "PLAN", "gate_task": plan_task, "plan_file": None}]
        return [{"id": "PLAN", "gate_task": plan_task}] + self.plan()["phases"]

    def active_phase(self) -> tuple[dict | None, bool]:
        ph, done = self.phases(), self.done()
        for i, p in enumerate(ph):
            # DONE as the gate of this phase: a task that took a gate's id in another phase closes nothing
            if p["gate_task"] not in done or self.task_state(p["gate_task"]).get("phase") not in (None, p["id"]):
                return p, i == len(ph) - 1 and p["id"] != "PLAN"
        return None, False

    def remote_required(self) -> bool:
        r = self.cfg["remote"]
        # An aborted (and redesigned) task still marks the point after which the remote is owed.
        return r["mode"] != "none" and (not r.get("required_after_task") or self.task_state(
            r["required_after_task"]).get("status") in ("DONE", "ABORTED"))

    def open_task(self) -> str | None:
        """A task that was started and not finished (resume after an interruption)."""
        if not self.tasks.exists():
            return None
        live = [(self.task_state(d.name).get("updated", ""), d.name) for d in self.tasks.iterdir()
                if self.task_state(d.name).get("status") not in (None, "DONE", "ABORTED", "NOT_READY")]
        return max(live)[1] if live else None


# ============================================================================ lock & processes
def session_env() -> dict:
    """Environment for every Claude Code process: API-billing variables removed (subscription only)."""
    return {k: v for k, v in os.environ.items() if k not in API_ENV_VARS}


def session_context(cfg: dict) -> tuple[Path, dict]:
    """The single (cwd, env) used for every Claude Code process of a project: the authentication check,
    the model probes and the role sessions. Keeping them identical means the login that was checked is
    the login that is used (project-scoped settings live under the working directory)."""
    env = session_env()
    if not cfg["provider"].get("user_memory"):
        # A role session is independent: it neither reads nor writes the notes that the user's own
        # interactive sessions keep for this project (Claude Code auto memory).
        env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    return (Project(cfg).repo() or Path.home()), env


def auth_check(cfg: dict, cwd: Path, env: dict | None = None) -> tuple[bool, str]:
    """Effective authentication of Claude Code as a session would see it (same environment and working
    directory), via the supported `claude auth status`. Accepted only if ALL hold: exit code 0, JSON
    with `loggedIn` exactly true, `authMethod` in `accepted_auth_methods`, and no apiKeyHelper in any
    settings scope (user / CLAUDE_CONFIG_DIR, project, local, managed). Anything else, including a
    missing or contradictory field, is rejected. Makes no model call and reads no token."""
    rc, out = run([cfg["provider"]["executable"], "auth", "status"], cwd=cwd, timeout=60,
                  env=session_env() if env is None else env)
    if rc != 0:
        return False, f"`claude auth status` exited {rc} (not logged in or unknown state): {out[:120]!r}"
    try:
        info = json.loads(out[out.find("{"): out.rfind("}") + 1])
        method, logged = info["authMethod"], info["loggedIn"]
    except (ValueError, KeyError, TypeError):
        return False, f"cannot determine the authentication state (`claude auth status`: {out[:120]!r})"
    if logged is not True:
        return False, f"`claude auth status` reports loggedIn={logged!r} (authMethod {method!r}): contradictory or logged out"
    accepted = cfg["provider"]["accepted_auth_methods"]
    if method not in accepted:
        return False, (f"authentication mode is {method!r}, required {accepted}: log in with your subscription "
                       "(`claude auth login`, without --console) and remove other credentials")
    cdir = Path(info.get("configDirectory") or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    scopes = [cdir / "settings.json", cdir / "settings.local.json", cwd / ".claude" / "settings.json",
              cwd / ".claude" / "settings.local.json", Path("/etc/claude-code/managed-settings.json")]
    helpers = [str(f) for f in scopes if f.is_file() and "apiKeyHelper" in f.read_text(errors="ignore")]
    if helpers:
        return False, f"apiKeyHelper configured in {helpers}: contradicts subscription-only"
    return True, f"{method} (config {cdir})"


def mem_available_mb(meminfo: str = "/proc/meminfo") -> int | None:
    """MemAvailable in MB, or None where the kernel does not report it (the check is then skipped)."""
    try:
        for line in Path(meminfo).read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


class Lock:
    """Exclusive per-project lock: fcntl.flock on a file kept open for the controller's whole life.
    The kernel releases it when the process ends (no stale locks); the file's content is informational
    only, so an empty or half-written file is never mistaken for a dead owner. The file is never deleted
    (deleting it would let a second process lock a different inode). Requires a local filesystem."""

    def __init__(self, path: Path):
        self.path, self.fd = path, None

    def acquire(self) -> str | None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            info = read_json(self.path, {}) or {}
            return f"another controller holds the lock (pid {info.get('pid', 'unknown')} since {info.get('since', '?')})"
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"pid": os.getpid(), "since": now()}).encode())
        os.fsync(fd)
        self.fd = fd
        return None

    def release(self) -> None:
        if self.fd is not None:
            os.ftruncate(self.fd, 0)
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None

    @staticmethod
    def holder(path: Path) -> str | None:
        """None if nobody holds the lock (checked by trying to take it), else a description."""
        if not path.exists():
            return None
        lk = Lock(path)
        err = lk.acquire()
        lk.release()
        return err


def foreign_processes(cfg: dict, run_id: str) -> list[dict]:
    """Processes that may modify the project: same uid, cwd inside a watched root, identified by
    executable / python module / script name (never by substring of arguments). Our own sessions
    carry VAL_RUN_ID and are ignored; an interactive `claude` (no -p) is a read-only
    consultation tab and is ignored."""
    fp, roots, out, me = cfg["foreign_processes"], cfg["foreign_processes"]["watch_roots"], [], os.getpid()
    if not roots:
        return out
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) in (me, os.getppid()):
            continue
        try:
            if d.stat().st_uid != os.getuid():
                continue
            cwd = Path(os.readlink(d / "cwd"))
            argv = (d / "cmdline").read_bytes().split(b"\0")
            env = (d / "environ").read_bytes()
        except OSError:
            continue
        argv = [a.decode(errors="ignore") for a in argv if a]
        if not argv or not any(cwd == r or r in cwd.parents for r in roots):
            continue
        if f"VAL_RUN_ID={run_id}".encode() in env.split(b"\0"):
            continue
        exe = Path(argv[0]).name
        why = None
        if exe == "claude":
            why = "headless claude session" if ("-p" in argv or "--print" in argv) else None
        elif exe in fp["exe"]:
            why = f"executable {exe}"
        elif re.match(r"(python\d*(\.\d+)?|node|nodejs|bun|deno)$", exe):   # interpreter: identify its program
            rest = argv[1:]
            if exe.startswith("python") and "-m" in rest and rest.index("-m") + 1 < len(rest):
                mod = rest[rest.index("-m") + 1]
                if any(mod == m or mod.startswith(m + ".") for m in fp["python_modules"]):
                    why = f"python -m {mod}"
            elif "-c" not in rest:
                script = next((Path(a) for a in rest if not a.startswith("-")), Path(""))
                if any(fnmatch.fnmatch(script.name, pat) for pat in fp["python_scripts"]):
                    why = f"script {script.name}"
                elif script.name in fp["exe"] or script.stem in fp["exe"]:
                    why = f"{exe} running {script.name}"
        if why:
            out.append({"pid": int(d.name), "why": why, "cwd": str(cwd), "argv": " ".join(argv)[:160]})
    return out


# ============================================================================ preflight
def preflight_checks(cfg: dict, essential: bool = False, probe: bool = False) -> list[tuple[str, str, str]]:
    """(result, check, detail) with result PASS | FAIL | PENDING. Starts no agents (unless --probe-models)."""
    res, pj = [], Project(cfg)
    add = lambda ok, name, det, pending=False: res.append(("PASS" if ok else "PENDING" if pending else "FAIL", name, det))  # noqa: E731
    add(sys.version_info >= (3, 9), "python>=3.9", sys.version.split()[0])
    add(shutil.which("git") is not None, "git", shutil.which("git") or "not found")
    exe = cfg["provider"]["executable"]
    found = shutil.which(exe)
    add(found is not None, "claude CLI", found or f"{exe} not found in PATH")
    if found:
        rc, ver = run([exe, "--version"], timeout=60)
        add(rc == 0, "claude --version", ver[:80])
        _, hlp = run([exe, "--help"], timeout=60)
        miss = [f for f in REQUIRED_CLI_FLAGS if f not in hlp]
        add(not miss, "claude CLI flags", "all required flags present" if not miss else f"missing {miss}")
    keys = [v for v in API_ENV_VARS if os.environ.get(v)]
    add(True, "API billing variables", f"present {keys}; removed for sessions" if keys else "none")
    cwd, env = session_context(cfg)   # the same context the sessions will use
    if found:
        ok, det = auth_check(cfg, cwd, env)
        add(ok, "authentication mode (subscription only)", det)
    if probe and found and any(r[0] == "FAIL" for r in res):
        add(False, "models not probed", "blocking failures above: no model call is made", True)
    elif probe and found:
        for m in sorted({cfg["provider"]["decider_model"], *[x for d in cfg["provider"]["models"].values() for x in d.values()]}):
            rc, out = run([exe, "--print", "--model", m, "--output-format", "json", "--no-session-persistence",
                           "Reply with the single word OK."], timeout=300, cwd=cwd, env=env)
            ok = rc == 0 and '"is_error":false' in out.replace(" ", "")
            add(ok, f"model {m} usable with this login", "ok" if ok else out[:150])
    else:
        add(False, "model availability", "not probed (preflight --probe-models) — blocks: nothing; a missing 'fable' "
            "falls back to 'opus', a missing 'opus'/'sonnet' stops the first session", True)
    rules = pj.rules_file()
    add(rules is not None, "rules file", str(rules) if rules else f"none of {cfg['rules_candidates']}")
    anc = next(a for a in [pj.state, *pj.state.parents] if a.exists())
    add(os.access(anc, os.W_OK), "state dir writable", f"{pj.state} (via {anc})")
    if not essential:   # (during `run` the controller itself holds the lock)
        held = Lock.holder(pj.state / "controller.lock")
        add(held is None, "no other controller", held or "free")
    fp = foreign_processes(cfg, "preflight")
    add(not fp, "no foreign processes on the project", "none" if not fp else json.dumps(fp)[:300])
    if essential:
        return res
    for ph in cfg["plan"].get("phases", []):
        f = pj.doc_root() / ph["plan_file"]
        add(f.is_file(), f"phase plan {ph['id']}", str(f))
    if cfg["plan"].get("source") == "generated":
        add(bool(cfg.get("brief_file")) and Path(cfg["brief_file"]).is_file(), "product brief", str(cfg.get("brief_file")))
    add(len(pj.invariants()) > 0, "invariants file", f"{len(pj.invariants())} invariants")
    repo = pj.repo()
    add(repo is not None, "project repository", str(repo) if repo else
        "not created yet — blocks: tasks other than OPERATIONS until a repository exists", True)
    ident = [run(["git", *(["-C", str(repo)] if repo else []), "config", k])[1].strip() for k in ("user.name", "user.email")]
    add(all(ident), "git identity (user.name/user.email)", " / ".join(ident) if all(ident)
        else "not configured: every commit would fail (git config --global user.name/user.email)")
    if cfg["remote"]["mode"] != "none":
        pend = not pj.remote_required()
        gh = cfg.get("gh_executable", "gh")
        rc, out = run([gh, "auth", "status"], timeout=60)
        add(rc == 0, "gh authenticated", (out.splitlines()[0][:100] if out else str(rc)) +
            (" — blocks: every push (remote verified PRIVATE with gh)" if rc else ""), pend)
        sc = shutil.which(cfg["remote"]["scanner_cmd"][0])
        add(sc is not None, "secret scanner installed", sc or f"{cfg['remote']['scanner_cmd'][0]} missing — blocks: every push "
            "(fail closed)", pend)
    if cfg["backup"].get("enabled"):
        bcfg = expand(cfg["backup"]["config_file"], cfg["_profile"])
        if not bcfg.is_file():
            add(False, "backup config", f"{bcfg} missing (copy the template and fill it)", not cfg["backup"].get("required_at_start"))
        else:
            rc, out = run([sys.executable, str(HERE / "backup_ssh.py"), "--config", str(bcfg), "check"], timeout=120)
            add(rc == 0, "backup: non-interactive SSH + destination", out.splitlines()[-1][:200] if out else str(rc),
                not cfg["backup"].get("required_at_start"))
    du = shutil.disk_usage(anc)
    add(du.free >= cfg["min_free_gb"] << 30, f"free disk >= {cfg['min_free_gb']} GB", f"{du.free >> 30} GB")
    if cfg["min_free_mem_mb"]:
        mem = mem_available_mb(cfg["meminfo_file"])
        add(mem is None or mem >= cfg["min_free_mem_mb"], f"available memory >= {cfg['min_free_mem_mb']} MB",
            "not reported by this system (check skipped)" if mem is None else f"{mem} MB", True)
    return res
