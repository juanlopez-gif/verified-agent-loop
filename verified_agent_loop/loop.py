#!/usr/bin/env python3
"""verified-agent-loop — deterministic controller for a four-role development cycle.

    DECIDER -> IMPLEMENTER -> VERIFIER -> DOCUMENTER -> DECIDER

The controller is not an agent. It launches one fresh, independent Claude Code session
per role (`claude -p`), validates every artefact locally, and applies mechanical gates:
Definition of Ready, dependencies, scope and complexity budget, commit/branch identity,
documentation-only diffs, integration in a temporary worktree, a fail-closed push gate
and SHA reconciliation. It never trusts a role's claims when it can check them.

    python3 loop.py --config project.json preflight [--probe-models]
    python3 loop.py --config project.json run [--max-tasks N]
    python3 loop.py --config project.json status
    python3 loop.py --config project.json usage [--days N]

Nothing starts automatically. Size limit: 1100 lines (see docs/architecture.md, "Frozen").
Linux only (/proc). Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import checks as K  # noqa: E402
import contract as C  # noqa: E402
import records as R  # noqa: E402
import guards as G  # noqa: E402
from project import (Lock, NeedUser, Project, Stop, auth_check, foreign_processes, git, load_config,  # noqa: E402
                     mem_available_mb, now, preflight_checks, read_json, run, session_context, sha256_bytes, write_json)

CORE_VERSION = (HERE / "VERSION").read_text().strip() if (HERE / "VERSION").exists() else "dev"
ROLES = ("decider", "implementer", "verifier", "documenter")
METRIC_FIELDS = ("timestamp", "project", "phase", "task_id", "task_type", "risk_level", "complexity", "result",
                 "cycles", "not_ready_count", "env_retries", "interrupted", "failure_types", "files_changed",
                 "net_loc", "new_findings", "duration_seconds", "model_decider", "model_implementer",
                 "model_verifier", "model_documenter", "input_tokens", "output_tokens", "cli_estimated_cost_usd")
EXIT_OK, EXIT_BLOCKED, EXIT_PENDING, EXIT_USAGE = 0, 1, 3, 2
REDESIGNABLE = ("READY", "IMPLEMENTING", "VERIFYING")   # stages at which the operator may send a task back
Redesign = type("Redesign", (Exception,), {})   # the operator answered REDESIGN about the open task


# ============================================================================ controller
class Controller:
    def __init__(self, cfg: dict, args):
        self.cfg, self.args, self.pj = cfg, args, Project(cfg)
        self.run_id = f"{os.getpid()}-{int(time.time())}"
        self.runs = self.pj.state / "runs" / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.seq = 0
        self.limit_waited = 0
        self.phase_id, self.cur_task = "", ""   # for the session record
        self.open_st = None   # state of the task being run, while it runs

    # ---------------------------------------------------------------- log / mailbox
    def log(self, msg: str) -> None:
        line = f"- {now()} — {msg}"
        print(line, flush=True)
        self.pj.state.mkdir(parents=True, exist_ok=True)
        with (self.pj.state / "PROGRESS.md").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def status(self, msg: str) -> None:
        (self.pj.state / "LAST_STATUS.txt").write_text(f"{now()}\n{msg}\n", encoding="utf-8")
        self.log(f"STATUS: {msg}")

    def activity(self, msg: str) -> None:
        """What the controller is doing now (LAST_STATUS.txt only; PROGRESS.md already has the event)."""
        (self.pj.state / "LAST_STATUS.txt").write_text(f"{now()}\n{msg}\n", encoding="utf-8")

    def notify(self, msg: str) -> None:
        """Tell the user out of band (config `notify_cmd`, message in $VAL_MSG). Never stops the loop."""
        cmd = self.cfg.get("notify_cmd")
        if cmd:
            rc, out = run(cmd, env={**os.environ, "VAL_MSG": f"{self.cfg['project_name']}: {msg}"[:900]}, timeout=60)
            if rc != 0:
                self.log(f"notify_cmd failed (exit {rc}): {out[-200:]}")

    def _wait_memory(self) -> None:
        """Do not start a session the machine has no memory for (config `min_free_mem_mb`; 0 = off)."""
        need, waited = self.cfg["min_free_mem_mb"], 0
        while need and (free := mem_available_mb(self.cfg["meminfo_file"])) is not None and free < need:
            if waited >= self.cfg["mem_wait_s"]:
                self.ask(f"Only {free} MB of memory are available (min_free_mem_mb = {need}) after waiting "
                         f"{waited // 60} min. Free memory on the machine and answer 'continue'.")
                waited = 0
                continue
            if not waited:
                self.log(f"memory: {free} MB available, {need} MB required; waiting before the next session")
            self.activity(f"WAITING FOR MEMORY: {free} MB available, {need} MB required")
            time.sleep(self.cfg["mem_poll_s"])
            waited += self.cfg["mem_poll_s"]

    def checkpoint(self) -> None:
        """Defined pause/stop point: before and after every session and before integration."""
        if (self.pj.ctl / "STOP").exists():
            (self.pj.ctl / "STOP").unlink()
            raise Stop("STOP requested")
        said = False
        while (self.pj.ctl / "PAUSE").exists():
            if not said:
                self.log("PAUSE: waiting until control/PAUSE is removed")
                said = True
            time.sleep(30)
            if (self.pj.ctl / "STOP").exists():
                (self.pj.ctl / "STOP").unlink()
                raise Stop("STOP requested during pause")

    def ask(self, question: str) -> str:
        q, a = self.pj.ctl / "QUESTION.md", self.pj.ctl / "ANSWER.md"
        self.pj.ctl.mkdir(parents=True, exist_ok=True)
        if R.load(self.pj)["pending_question"] != question or not q.exists():
            a.unlink(missing_ok=True)   # an answer written while the controller was down belongs to this question
        R.save(self.pj, pending_question=question)
        q.write_text(f"# Question from the controller ({now()})\n\n{question}\n\nWrite your answer in {a}.\n"
                     "It is appended to INSTRUCTIONS.md (read by the decider). Answer exactly STOP to stop.\n",
                     encoding="utf-8")
        self.status(f"WAITING FOR YOUR ANSWER: {question}")
        self.notify(f"needs a decision: {question[:600]}")
        waited = 0
        while waited < self.cfg["max_answer_wait_s"]:
            if (self.pj.ctl / "STOP").exists():
                (self.pj.ctl / "STOP").unlink()
                raise Stop("STOP requested while waiting for an answer")
            if a.exists() and a.read_text(encoding="utf-8").strip():
                ans = a.read_text(encoding="utf-8").strip()
                with (self.pj.ctl / "INSTRUCTIONS.md").open("a", encoding="utf-8") as fh:
                    fh.write(f"\n## {now()}\n**Question:** {question}\n\n**User answer:** {ans}\n")
                hist = self.pj.ctl / "history"
                hist.mkdir(exist_ok=True)
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                q.rename(hist / f"{stamp}_question.md")
                a.rename(hist / f"{stamp}_answer.md")
                R.save(self.pj, pending_question="")
                self.log(f"ANSWER: {ans[:200]}")
                if ans.upper() == "STOP":
                    raise Stop("user answered STOP")
                if ans.upper().startswith("REDESIGN") and (self.open_st or {}).get("status") in REDESIGNABLE:
                    raise Redesign(ans[8:].strip(" :.\n") or f"the operator answered REDESIGN to: {question}")
                return ans
            step = max(1, min(20, self.cfg["max_answer_wait_s"] - waited))
            time.sleep(step)
            waited += step
        raise NeedUser(question)

    # ---------------------------------------------------------------- sessions
    def model_for(self, role: str, c: dict | None, redesign: bool = False) -> str:
        pv = self.cfg["provider"]
        if role == "decider":
            return pv["redesign_model"] if redesign else pv["decider_model"]
        cx = c.get("complexity", "routine") if c else "routine"
        if c and c.get("risk_level") == "CRITICAL":
            cx = "critical"
        return pv["models"][role].get(cx, pv["models"][role]["routine"])

    def prompt(self, role: str, header: dict, files: list[str], extra: str = "") -> str:
        text = (HERE / "roles" / f"{role}.md").read_text(encoding="utf-8")
        notes = self.cfg.get("role_notes_file")
        if notes and Path(notes).is_file():
            text += "\n\n## Project notes\n" + Path(notes).read_text(encoding="utf-8")
        head = "\n".join(f"{k}: {v}" for k, v in header.items())
        flist = "\n".join(f"- {f}" for f in files)
        return (f"You were launched by the verified-agent-loop controller as an independent session.\n"
                f"VAL-ROLE: {role}\n{head}\n\nRead ONLY these files (and what they explicitly cite):\n"
                f"- Rules: {self.pj.rules_file()}\n{flist}\n\n{text}\n\n{extra}\n"
                "Do not start subagents. Do not merge into main and do not push: the controller does that.\n"
                "Your LAST message must be only the JSON required by the output schema.\n")

    def session(self, role: str, model: str, prompt: str, again=None) -> dict:
        """One role session: fresh launches until one is neither refused for usage nor for the model.
        A model that is missing or out of usage falls back once (provider.fallback), on record; a usage
        limit without a fallback waits, and asks when the wait is exhausted (it never costs a cycle).
        `again()` runs before every relaunch and returns why the session must not be started again."""
        pv, want = self.cfg["provider"], ""
        while True:
            res, tag = self._launch(role, model, prompt)
            res["_model"], res["_wanted"], alt = model, want, pv["fallback"].get(model)
            if alt and not want and "_error" in res and (res.get("_limit") or G.MODEL_GONE.search(res["_error"])):
                self.log(f"{role}: model {model} unavailable or out of usage; fallback {alt}: {res['_error'][:200]}")
                R.session(self.pj, self.phase_id, self.cur_task if role != "decider" else "", role, res)
                want, model = model, alt
            elif res.get("_limit"):
                if self.limit_waited >= pv["max_limit_wait_s"]:
                    self.ask(f"The usage limit has lasted {self.limit_waited // 3600} h ({res['_error'][:300]}). "
                             "Answer 'continue' to keep waiting.")
                    self.limit_waited = 0
                if not self.limit_waited:   # say it once per wait, with the provider's own words (they give the reset time)
                    self.notify(f"usage limit reached, waiting and retrying every {pv['limit_wait_s'] // 60} min for up to "
                                f"{pv['max_limit_wait_s'] // 3600} h: {res['_error'][:300]}")
                self.activity(f"WAITING FOR THE USAGE LIMIT (waited {self.limit_waited // 60} min): {res['_error'][:300]}")
                self.limit_waited += pv["limit_wait_s"]
                self.log(f"{role}: subscription usage limit; waiting {pv['limit_wait_s'] // 60} min (no extra credit)")
                time.sleep(pv["limit_wait_s"])
                model, want = want or model, ""
            else:
                break
            if again and (err := again()):   # the first launch may have left work behind: look before repeating
                res = {"_error": f"not launched again after a refused session: {err}", "_model": model, "_wanted": want}
                break
        if "_error" not in res:
            self.limit_waited = 0
            errs = C.validate_report(role, {k: v for k, v in res.items() if not k.startswith("_")})
            if errs:
                res = {"_error": "invalid report: " + "; ".join(errs[:5]), **{k: v for k, v in res.items()
                                                                               if k.startswith("_")}}
        write_json(self.runs / f"{tag}.result.json", res)
        R.session(self.pj, self.phase_id, self.cur_task if role != "decider" else "", role, res)
        self.guard_main(f"during session {tag}")
        return res

    def _launch(self, role: str, model: str, prompt: str) -> tuple[dict, str]:
        self.checkpoint()
        self._wait_memory()
        pv = self.cfg["provider"]
        self.seq += 1
        self.runs.mkdir(parents=True, exist_ok=True)
        tag = f"{self.seq:03d}_{role}"
        (self.runs / f"{tag}.prompt.md").write_text(prompt, encoding="utf-8")
        cmd = [pv["executable"], "--print", "--model", model, "--output-format", "json",
               "--json-schema", json.dumps(C.REPORT_SCHEMAS[role]), "--permission-mode", "bypassPermissions",
               "--no-session-persistence"]
        if pv["max_usd_per_session"].get(role):
            cmd += ["--max-budget-usd", str(pv["max_usd_per_session"][role])]
        cwd, env = session_context(self.cfg)   # same cwd/env as preflight's auth check and probes
        env.update(VAL_RUN_ID=self.run_id, VAL_PROJECT=self.cfg["project_name"])
        ok, det = auth_check(self.cfg, cwd, env)   # effective auth, exactly as this session sees it; no model call
        if not ok:
            self.ask(f"Claude Code is not on the subscription login: {det}. Fix it and answer 'continue'.")
            ok, det = auth_check(self.cfg, cwd, env)
            if not ok:
                raise Stop(f"authentication: {det}")
        self.log(f"session {tag} [{model}]")
        self.activity(f"RUNNING: session {tag} [{model}]")
        t0 = time.time()
        log_path = self.runs / f"{tag}.log"
        out_path = self.runs / f"{tag}.stdout.json"
        with log_path.open("w", encoding="utf-8") as err, out_path.open("w", encoding="utf-8") as so:
            proc = subprocess.Popen(cmd + [prompt], stdout=so, stderr=err, text=True, cwd=str(cwd), env=env)
            self._wait(proc, pv["session_timeout_s"])
        res = R.parse_result(out_path.read_text(encoding="utf-8", errors="ignore"), log_path)
        res["_seconds"] = round(time.time() - t0, 1)
        return res, tag

    def guard_main(self, when: str) -> None:
        """Only the controller moves main. A commit a role made there was never verified (review 1.6.2, 02)."""
        repo = self.pj.repo()
        cur, was = (git(repo, "rev-parse", "refs/heads/main")[1] if repo else ""), R.load(self.pj)["main"]
        if was and cur != was:
            self.ask(G.MAIN_MOVED.format(when=when, was=was, cur=cur))
            cur = git(repo, "rev-parse", "refs/heads/main")[1]
        R.save(self.pj, main=cur)

    def _wait(self, proc, timeout: int) -> None:
        """Poll the session; KILL_SESSION terminates it (SIGINT, then SIGTERM)."""
        t0, kill = time.time(), self.pj.ctl / "KILL_SESSION"
        while proc.poll() is None:
            if kill.exists() or time.time() - t0 > timeout:
                why = "KILL_SESSION" if kill.exists() else "timeout"
                kill.unlink(missing_ok=True)
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(30)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(30)
                raise Stop(f"session terminated ({why})")
            time.sleep(0.5)

    def role_session(self, st: dict, role: str, model: str, prompt: str, again=None) -> dict:
        st["in_session"], self.cur_task = role, st["task_id"]
        self.save(st)
        res = self.session(role, model, prompt, again)
        st["in_session"] = None
        self._account(st, role, res)
        self.save(st)
        return res

    # ---------------------------------------------------------------- task state
    def tstate(self, tid: str) -> dict:
        return self.pj.task_state(tid)

    def save(self, st: dict) -> None:
        st["updated"] = now()
        write_json(self.pj.tasks / st["task_id"] / "state.json", st)

    def fail_report(self, st: dict, name: str, text: str) -> str:
        p = self.pj.tasks / st["task_id"] / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    # ---------------------------------------------------------------- decide
    def decide(self, phase: dict, last: bool) -> dict | None:
        """Decider proposes a contract; the controller validates it and applies the Definition of Ready.
        NOT_READY goes back to the decider without consuming an implementation attempt."""
        self._ab = self._last_aborted()   # read once: a NOT_READY below updates another task's state
        reasons, redesign, tries, waited = [], bool(self._ab), 0, 0
        while tries < 3:
            c = self._propose(phase, last, reasons, redesign)
            if c == "WAIT":   # a correct decision, not a failed attempt: it costs time, never one of the three tries
                waited += self.cfg["decider_wait_s"]
                if waited >= self.cfg["max_decider_wait_s"]:
                    self.ask(f"The decider has answered WAIT for {waited // 60} min in phase {phase['id']} "
                             f"({reasons[-1][:300]}). Answer 'continue' to keep waiting, or give instructions.")
                    waited = 0
                continue
            tries += 1
            if c is None:
                continue
            tid = c["task_id"]
            prev = self.tstate(tid)
            fresh = {"task_id": tid, "status": "NEW", "impl_attempts": 0, "env_retries": 0, "not_ready_count": 0,
                     "interrupted": 0, "failures": [], "history": prev.get("history", []), "started": time.time(),
                     "tokens_in": 0, "tokens_out": 0, "cost": 0.0, "models": {}}
            reasons = self._ready(c, phase, last)
            if not reasons:   # the contract is tested before any implementer session (docs/verification.md)
                more, start = K.adoption(self.cfg, self.pj, c)
                reasons = K.lint(c, self.cfg, self.pj.repo()) + more
                reasons = reasons or K.preconditions_dry(c)
                fresh["adopt_commit"] = start
                (self.pj.tasks / tid).mkdir(parents=True, exist_ok=True)
                reasons = reasons or K.dry_run(self.cfg, self.pj, c, self.pj.tasks / tid, start)
            if reasons:
                if prev.get("status") not in ("ABORTED", "DONE"):   # never overwrite a terminal state
                    st = prev or fresh
                    st["not_ready_count"] += 1
                    st["status"] = "NOT_READY"
                    st["history"].append({"at": now(), "event": "NOT_READY", "reasons": reasons})
                    self.save(st)
                self.log(f"{tid}: NOT_READY — {'; '.join(reasons)[:400]}")
                continue
            if prev.get("status") == "ABORTED":   # phase gate re-opened under a new revision
                fresh["history"].append({"at": now(), "event": "REOPENED", "previous_revision": prev.get("revision")})
                st = fresh
            else:
                st = prev or fresh
            st["adopt_commit"] = fresh.get("adopt_commit", "")
            raw = self._raw   # the bytes that were validated, not a second read of a file a role can rewrite
            st.update(status="READY", contract_sha256=sha256_bytes(raw), revision=c["revision"], phase=phase["id"],
                      task_type=c["task_type"], risk_level=c["risk_level"], complexity=c["complexity"])
            (self.pj.tasks / tid).mkdir(parents=True, exist_ok=True)
            (self.pj.tasks / tid / f"contract.v{c['revision']}.json").write_bytes(raw)   # versioned, immutable
            st["contract_file"] = str(self.pj.tasks / tid / f"contract.v{c['revision']}.json")
            ab = self._ab
            self.save(st)
            if ab.get("abort_cause") == "CONTRACT_DEFECT" and ab.get("task_id") != tid:
                R.redesign(self.pj, ab["task_id"], tid, c.get("adopt_from") == ab["task_id"])
            return st
        self.ask(f"The decider produced no READY contract in 3 attempts for phase {phase['id']}. "
                 f"Last reasons: {'; '.join(reasons)[:800]}")
        return None   # the answer is in INSTRUCTIONS.md; the next iteration asks the decider again

    def _propose(self, phase: dict, last: bool, reasons: list, redesign: bool) -> dict | str | None:
        ctl = self.pj.ctl
        files = [f"Phase plan ({phase['id']}): {self._phase_doc(phase)}",
                 f"Invariants: {self.pj.doc_root() / self.cfg['invariants_file']}",
                 f"Contract template: {HERE / 'templates' / 'contract.example.json'}",
                 f"User instructions: {ctl / 'INSTRUCTIONS.md' if (ctl / 'INSTRUCTIONS.md').exists() else '(none)'}"]
        if self.cfg.get("brief_file"):
            files.append(f"Product brief: {self.cfg['brief_file']}")
        repo = self.pj.repo()
        if repo and (repo / self.cfg["state_doc"]).is_file():
            files.append(f"Project state: {repo / self.cfg['state_doc']}")
        if (cl := R.checklist(self.pj)):
            files.append(f"Contract-defect checklist (go through it before returning a contract): {cl}")
        if (self.pj.state / "contract_defects.jsonl").exists():
            files.append(f"Contract defects of this project (log): {self.pj.state / 'contract_defects.jsonl'}")
        table = "\n".join(f"  {d.name}: {self.tstate(d.name).get('status')} attempts={self.tstate(d.name).get('impl_attempts', 0)}"
                          for d in sorted(self.pj.tasks.iterdir())) if self.pj.tasks.exists() else "  (none)"
        header = {"PHASE": phase["id"], "PHASE-GATE-TASK": phase["gate_task"], "LAST-PHASE": last,
                  "CONTRACT-DIR": self.pj.tasks / "<task_id>", "REPO": repo or "(none yet)",
                  "VALIDATE-CMD": f"{sys.executable} {HERE / 'checks.py'} --config {self.cfg['_path']} <contract.json> [--dry-run]",
                  "DECLARE-BASE": {"always": "every mechanical check must declare on_base", "never": "optional",
                                   "adopted": "mandatory for every mechanical check of a contract with adopt_from"
                                   }[self.cfg["dry_run"]["declare_base"]]}
        extra = f"TASK STATUS (controller):\n{table}\n{K.form_summary()}"
        if (ctl / "MAIN_RED.md").exists():
            extra += (f"MAIN IS RED: the post-merge check of the last merge failed (details: {ctl / 'MAIN_RED.md'}). "
                      "The next task must repair main; no other work and no phase gate until it is green.\n")
        if reasons:
            extra += "Your previous contract was NOT_READY. Fix exactly these points:\n- " + "\n- ".join(reasons) + "\n"
        if redesign:
            ab = self._ab
            if ab.get("abort_cause") == "CONTRACT_DEFECT":
                extra += (f"Task {ab['task_id']} was ABORTED because a CONTRACT DEFECT was reported by its implementer, "
                          f"the operator or the controller (report: {ab.get('last_fail')}). Read that report and check "
                          "the claim yourself. If it is right, issue a corrected contract under a new task_id; a criterion is corrected, never "
                          "weakened to make the task pass. If it is wrong, say why in the new contract.\n")
            else:
                extra += (f"Task {ab.get('task_id')} was ABORTED after {ab.get('impl_attempts')} failed cycles "
                          f"(reports in {self.pj.tasks / str(ab.get('task_id'))}): redesign or split it under a "
                          "new task_id.\n")
        d = self.session("decider", self.model_for("decider", None, redesign), self.prompt("decider", header, files, extra))
        if "_error" in d:
            reasons[:] = [f"decider session failed: {d['_error']}"]
            return None
        self.log(f"DECIDER -> {d['action']} {d['task_id']}: {d['reason'][:200]}")
        if d["action"] == "WAIT":
            reasons[:] = [f"WAIT: {d['reason'][:300]}"]
            self.activity(f"WAITING (decider): {d['reason'][:300]}")
            time.sleep(self.cfg["decider_wait_s"])
            return "WAIT"
        if d["action"] == "BLOCKED":
            self.ask(d["reason"])
            return None
        try:
            self._raw = Path(d["contract_path"]).read_bytes()
            c = json.loads(self._raw)
        except (OSError, ValueError):
            c = None
        if not isinstance(c, dict) or not C.TASK_ID_RE.match(str(c.get("task_id") or "")):
            reasons[:] = [f"contract file {d['contract_path']} missing, not a JSON object or without a valid task_id"]
            return None
        c["_path"] = d["contract_path"]
        return c

    def _ready(self, c: dict, phase: dict, last: bool) -> list[str]:
        cfg = self.cfg
        r = C.validate_contract({k: v for k, v in c.items() if k != "_path"}, known_invariants=self.pj.invariants(),
                                code_globs=cfg["code_globs"], doc_globs=cfg["doc_globs"])
        if r:
            return r
        done = self.pj.done()
        if c["task_id"] in done:
            return [f"{c['task_id']} is already DONE"]
        prev = self.tstate(c["task_id"])
        if prev.get("status") == "ABORTED" and not (c["task_id"] == phase["gate_task"] and c["revision"] > prev.get("revision", 0)):
            return [f"{c['task_id']} was ABORTED: redesign it under a new task_id"
                    + (" (a phase gate is re-opened with a higher revision after fixing the cause)"
                       if c["task_id"] == phase["gate_task"] else "")]
        if c["phase"] != phase["id"]:
            return [f"contract phase {c['phase']} is not the active phase {phase['id']}"]
        if prev.get("status") != "ABORTED" and prev.get("contract_sha256") and prev.get("revision") and c["revision"] <= prev["revision"] \
                and sha256_bytes(self._raw) != prev["contract_sha256"]:
            return [f"contract changed without a new revision (current revision {prev['revision']})"]
        ins = self.pj.ctl / "INSTRUCTIONS.md"
        overrides = G.overrides(ins.read_text(encoding="utf-8") if ins.exists() else "")
        r = C.readiness_gate(c, done_tasks=done, dependency_overrides=overrides)
        if c["task_id"] == phase["gate_task"]:
            r += C.gate_coverage(c, self.pj.plan(), phase["id"], last)
            if (self.pj.ctl / "MAIN_RED.md").exists():
                r.append("main is red (control/MAIN_RED.md): a phase gate cannot open until the post-merge check passes")
        if c["risk_level"] in ("HIGH", "CRITICAL") and c["scope"]["allowed_files"] and not cfg.get("full_test_command"):
            r.append("HIGH/CRITICAL task that changes files but the project has no full_test_command (fail closed)")
        if self.pj.repo() is None and c["task_type"] != "OPERATIONS":
            r.append("no repository exists yet: only OPERATIONS tasks can run")
        return r

    def _phase_doc(self, phase: dict) -> str:
        if phase.get("plan_file"):
            return str(self.pj.doc_root() / phase["plan_file"])
        if phase["id"] == "PLAN":
            return f"(write the plan JSON to {self.cfg['plan'].get('plan_file')} from the brief)"
        return f"{self.pj.repo() / self.cfg['plan']['plan_file']} (phase {phase['id']})"

    def _last_aborted(self) -> dict:
        """State of the most recently updated task if it is ABORTED, else {}."""
        if not self.pj.tasks.exists():
            return {}
        states = sorted((self.tstate(d.name) for d in self.pj.tasks.iterdir()), key=lambda t: t.get("updated", ""))
        return states[-1] if states and states[-1].get("status") == "ABORTED" else {}

    # ---------------------------------------------------------------- mechanical checks
    def is_doc(self, path: str) -> bool:
        """Documentation = matches doc_globs and NOT code_globs (code classification takes priority)."""
        return C.match_any(path, self.cfg["doc_globs"]) and not C.match_any(path, self.cfg["code_globs"])

    def changes(self, repo, base: str, head: str, c: dict, doc_exempt: bool = False, doc_owned: tuple = ()) -> dict:
        """Scope and budget measurement of base..head (see checks.measure)."""
        return K.measure(self.cfg, repo, base, head, c, doc_exempt, doc_owned)

    def check_impl(self, st: dict, im: dict, c: dict) -> str | None:
        repo = Path(im["repo_path"]) if im["repo_path"] else None
        if im["contract_sha256"] != st["contract_sha256"]:
            return "implementer reported a different contract hash"
        want = self.pj.tasks / st["task_id"] / f"impl_c{st['impl_attempts']}.md"
        if not want.is_file() or Path(im["report_path"]).resolve() != want.resolve():
            return f"implementation report must be written to {want} (reported: {im['report_path']!r})"
        if not im["commit"]:
            if im["branch"]:
                return "declares a branch but no commit"
            return None if c["task_type"] == "OPERATIONS" or not c["scope"]["allowed_files"] else (
                f"a {c['task_type']} task whose contract allows file changes must deliver a commit (only OPERATIONS, "
                "or a contract with empty allowed_files, ends without one)")
        if not repo or repo.resolve() != (self.pj.repo() or Path("/nonexistent")).resolve():
            return f"repo {im['repo_path']!r} is not the project repository"
        if git(repo, "cat-file", "-e", f"{im['commit']}^{{commit}}")[0]:
            return f"commit {im['commit']} does not exist"
        im["commit"] = git(repo, "rev-parse", f"{im['commit']}^{{commit}}")[1]   # a short id is the same commit
        if git(repo, "merge-base", "--is-ancestor", im["commit"], "main")[0] == 0:
            return f"commit {im['commit'][:12]} is already contained in main: the task delivered nothing of its own"
        if not im["branch"].startswith(f"task/{st['task_id']}-"):
            return f"branch {im['branch']!r} must start with task/{st['task_id']}-"
        if git(repo, "rev-parse", f"refs/heads/{im['branch']}")[1] != im["commit"]:
            return f"branch {im['branch']} head is not the declared commit (state presented != commit)"
        if git(repo, "status", "--porcelain")[1]:
            return "working tree is not clean"
        return None

    def preconditions(self, st: dict, c: dict) -> tuple[str | None, bool]:
        """Contract `preconditions` plus the profile's `required_preconditions` for this task id (which the
        decider cannot omit), run before every implementer launch. One with `wait_s` is polled for that
        long before it counts as failed. Returns (error, the failed one belongs to the contract)."""
        own = c.get("preconditions") or []
        req = [pc for pc in self.cfg["required_preconditions"] if re.search(pc["task_regex"], st["task_id"])]
        waited, poll = 0, self.cfg["precondition_poll_s"]
        while (bad := K.run_preconditions(own + req, self.pj.tasks / st["task_id"] / "preconditions.log")):
            pc, rc, _ = bad
            if waited >= pc.get("wait_s", 0):
                return (f"{pc.get('why', 'precondition')}: `{pc['cmd']}` exited {rc}"
                        + (f" after waiting {waited} s" if waited else ""), any(pc is o for o in own))
            if not waited:
                self.log(f"{st['task_id']}: waiting up to {pc['wait_s']} s for a precondition — `{pc['cmd'][:200]}`")
            self.activity(f"WAITING FOR A PRECONDITION of {st['task_id']} ({waited // 60} min): `{pc['cmd'][:200]}`")
            self.checkpoint()
            time.sleep(poll)
            waited += poll
        return None, False

    def run_checks(self, st: dict, c: dict, commit: str, what: str) -> str | None:
        """Controller-run checks in a temporary worktree of `commit` (fail closed). `what` in
        {'full', 'mechanical'}. Returns an error or None."""
        repo = self.pj.repo()
        cmds = []
        if what == "full":
            cmds = [{"cmd": self.cfg["full_test_command"], "expect_exit": 0}]
        else:
            cmds = c.get("mechanical_checks") or []
        if not cmds:
            return None
        tmp = Path(tempfile.mkdtemp(prefix="val-"))
        try:
            if repo:
                rc, out = git(repo, "worktree", "add", "--detach", str(tmp / "wt"), commit)
                if rc:
                    return f"cannot create temporary worktree: {out[:200]}"
            cwd = tmp / "wt" if repo else Path.home()
            for m in cmds:
                rc, out = run(m["cmd"], cwd=cwd, timeout=c["resource_limits"].get("wall_clock_s", 3600))
                with (self.pj.tasks / st["task_id"] / f"check_{what}.log").open("a") as fh:
                    fh.write(f"$ {m['cmd']}\n{out}\n")
                if rc != m.get("expect_exit", 0):
                    return f"{what} check failed ({rc}): {m['cmd']}"
            return None
        finally:
            if repo:
                git(repo, "worktree", "remove", "--force", str(tmp / "wt"))
            shutil.rmtree(tmp, ignore_errors=True)

    # ---------------------------------------------------------------- one task
    def header(self, st: dict, c: dict) -> dict:
        return {"TASK": st["task_id"], "TASK-TYPE": c["task_type"], "RISK": c["risk_level"],
                "CONTRACT": st["contract_file"], "CONTRACT-SHA256": st["contract_sha256"],
                "REPO": self.pj.repo() or "(none)", "OPS-JOURNAL": self.pj.tasks / st["task_id"] / "ops.jsonl",
                "DRY-RUN": self.pj.tasks / st["task_id"] / "dry_run.json", "ADOPT-COMMIT": st.get("adopt_commit") or "(none)"}

    def run_task(self, st: dict, phase: dict) -> str:
        """Task lifecycle: READY -> IMPLEMENTING -> VERIFYING -> VERIFIED -> DOCUMENTING -> INTEGRATING ->
        PUBLISHING -> DONE (or ABORTED). State is persisted after every step; a restart resumes the stage
        and never resets counters. An in-flight session at restart is recorded as an interruption."""
        cf = Path(st.get("contract_file") or "/nonexistent")
        if st.get("status") not in G.STAGES or not cf.is_file() or sha256_bytes(cf.read_bytes()) != st.get("contract_sha256"):
            self.ask(f"{st['task_id']}: its state cannot be trusted (status {st.get('status')!r}; the contract file {cf} "
                     "must exist and match the hash recorded when it was issued). Restore it and answer 'continue'.")
            return "RETRY"
        c = read_json(cf)
        tid, tdir, header = st["task_id"], self.pj.tasks / st["task_id"], self.header(st, c)
        if st.get("in_session"):
            st["interrupted"] += 1
            st["history"].append({"at": now(), "event": "INTERRUPTED", "role": st["in_session"]})
            st["in_session"] = None
            self.save(st)
            self.log(f"{tid}: resumed after an interrupted {st['history'][-1]['role']} session "
                     f"(interruptions {st['interrupted']}; attempts kept at {st['impl_attempts']})")
            if st["interrupted"] > 3:
                self.ask(f"{tid} was interrupted {st['interrupted']} times. Answer to continue or STOP.")
        max_cycles = c["resource_limits"]["max_cycles"]
        while st["status"] in ("READY", "IMPLEMENTING", "VERIFYING"):
            if st["status"] == "VERIFYING" and st.get("impl"):
                if self.verify(st, c, header, st["impl"]["commit"]) == "PASS":
                    break
                st["impl"], st["status"] = None, "IMPLEMENTING"
                self.save(st)
                continue
            if st["impl_attempts"] >= max_cycles:
                st["status"] = "ABORTED"
                self.save(st)
                self.metrics(st, c, "ABORTED")
                self.log(f"{tid}: ABORTED after {st['impl_attempts']} cycles")
                return "ABORTED"
            err, own = self.preconditions(st, c)
            if err:   # nothing is started: zero implementer sessions while a precondition fails
                st["precondition_failures"] = st.get("precondition_failures", 0) + 1
                st["history"].append({"at": now(), "event": "PRECONDITION_FAILED", "detail": err})
                self.save(st)
                self.log(f"{tid}: precondition failed, implementer not started — {err}")
                if own and st["impl_attempts"]:   # it held before cycle 1: no answer can make it true again
                    return self.to_redesign(st, c, "The controller", K.STALE_PRECONDITION.format(
                        n=st["impl_attempts"] + 1, err=err))
                self.ask(f"{tid}: precondition failed, the operation was not started: {err}. Fix it and answer, "
                         "or answer `REDESIGN <why>` to send the task back to the decider as a contract defect.")
                return "RETRY"
            st["status"] = "IMPLEMENTING"
            n = st["impl_attempts"] + 1
            h = {**header, "CYCLE": f"{n}/{max_cycles}", "REPORT-PATH": tdir / f"impl_c{n}.md",
                 "BRANCH-PREFIX": f"task/{tid}-", "PREVIOUS-FAIL-REPORT": st.get("last_fail") or "(none)"}
            im = self.role_session(st, "implementer", self.model_for("implementer", c),
                                   self.prompt("implementer", h, [f"Contract: {st['contract_file']}"]),
                                   again=lambda: self.preconditions(st, c)[0])
            st["impl_attempts"] = n
            if im.get("commit"):   # kept after an abort so that a redesigned task can adopt the work (adopt_from)
                st["last_commit"] = {"branch": im.get("branch", ""), "commit": im["commit"]}
            if not im.get("_error") and im["status"] == "CONTRACT_DEFECT" and im["reason"].strip() \
                    and im["contract_sha256"] == st["contract_sha256"]:   # a claim about another contract is not one
                # The contract itself cannot be met as written: repeating the cycle with the same contract
                # cannot help, so the task goes straight back to the decider for redesign.
                return self.to_redesign(st, c, "The implementer", im["reason"],
                                        f"Implementer report: {im.get('report_path') or '(none)'}\n")
            why = im.get("_error") or (f"BLOCKED: {im['reason']}" if im["status"] == "BLOCKED"
                                       else "CONTRACT_DEFECT without a reason or for another contract hash" if im["status"] == "CONTRACT_DEFECT"
                                       else self.check_impl(st, im, c))
            if why:
                st["failures"].append("IMPLEMENTER")
                st["last_fail"] = self.fail_report(st, f"controller_c{n}.md", f"Controller rejected the implementation: {why}\n")
                self.log(f"{tid}: implementation rejected — {why}")
                self.save(st)
                continue
            st["impl"] = {k: im[k] for k in ("repo_path", "branch", "commit", "report_path")}
            st["changes"] = None
            if im["commit"]:
                base = git(im["repo_path"], "merge-base", "main", im["commit"])[1]
                ch = self.changes(im["repo_path"], base, im["commit"], c)
                st["changes"] = {k: ch[k] for k in ("files", "net_loc", "measured", "drift")}
                if ch["out_of_scope"] or ch["over_budget"]:
                    st["failures"].append("SCOPE")
                    st["last_fail"] = self.fail_report(st, f"controller_c{n}.md", "Mechanical FAIL cause=SCOPE\n"
                                                       f"Out of scope: {ch['out_of_scope']}\nOver budget: {ch['over_budget']}\n")
                    self.log(f"{tid}: mechanical FAIL (scope/budget) {ch['out_of_scope']} {ch['over_budget']}")
                    st["impl"] = None
                    self.save(st)
                    continue
            st["status"] = "VERIFYING"
            self.save(st)
        return self.finish(st, c, phase, header)

    def to_redesign(self, st: dict, c: dict | None, who: str, reason: str, extra: str = "") -> str:
        """Abort as a contract defect reported by the implementer, the operator (answer REDESIGN) or the
        controller (a stale precondition): the next decider session redesigns the task under a new id."""
        n, tid, c = st["impl_attempts"], st["task_id"], c or read_json(Path(st["contract_file"]))
        st["failures"].append("CONTRACT_DEFECT")
        st["last_fail"] = self.fail_report(st, "contract_defect.md", f"{who} reported a contract defect in cycle {n}.\n\n"
                                           f"Reason: {reason}\n\n{extra}Contract: {st['contract_file']}\n")
        st["status"], st["abort_cause"], st["in_session"] = "ABORTED", "CONTRACT_DEFECT", None
        st["history"].append({"at": now(), "event": "CONTRACT_DEFECT", "by": who.split()[-1], "cycle": n})
        self.save(st)
        R.defect(self.pj, st, c, n, reason)
        self.metrics(st, c, "ABORTED")
        self.log(f"{tid}: ABORTED in cycle {n} — CONTRACT_DEFECT reported by {who[0].lower() + who[1:]}: {reason[:300]}")
        return "ABORTED"

    def verify(self, st: dict, c: dict, header: dict, commit: str) -> str:
        tid, tdir, repo = st["task_id"], self.pj.tasks / st["task_id"], self.pj.repo()
        while True:
            if repo and git(repo, "status", "--porcelain")[1]:
                raise Stop("working tree not clean before verification")
            st["verify_base_main"] = git(repo, "rev-parse", "main")[1] if repo else ""
            n = st["impl_attempts"]
            h = {**header, "VERIFY-COMMIT": commit or "(no commit: operations task)",
                 "BRANCH": st["impl"]["branch"] or "-", "IMPLEMENTATION-REPORT": st["impl"]["report_path"],
                 "MECHANICAL-CHECKS": json.dumps(st.get("changes") or {}), "REPORT-PATH": tdir / f"verify_c{n}.md"}
            vr = self.role_session(st, "verifier", self.model_for("verifier", c), self.prompt("verifier", h, [
                f"Contract: {st['contract_file']}", f"Implementation report: {st['impl']['report_path']}",
                f"Invariants: {self.pj.doc_root() / self.cfg['invariants_file']}"]))
            if "_error" in vr:
                st["env_retries"] += 1
                if st["env_retries"] > 2:
                    self.ask(f"{tid}: verifier session keeps failing ({vr['_error']}). How to continue?")
                continue
            errs = [] if vr["contract_sha256"] == st["contract_sha256"] else ["verifier used another contract hash"]
            errs += C.verifier_consistency(vr, c, commit, (st.get("changes") or {}).get("drift", "NONE"))
            if not (tdir / f"verify_c{n}.md").is_file() or Path(vr["report_path"]).resolve() != (tdir / f"verify_c{n}.md").resolve():
                errs.append(f"the verification report must be written to {tdir / f'verify_c{n}.md'}")
            st["new_findings"] = st.get("new_findings", 0) + vr.get("new_findings", 0)
            st["scientific_result"] = vr["scientific_result"]
            if vr["verdict"] == "FAIL" and vr["cause"] == "ENVIRONMENT":
                st["env_retries"] += 1
                self.save(st)
                self.log(f"{tid}: environment failure (not counted as a cycle): {vr['reason'][:200]}")
                if st["env_retries"] > 2:
                    self.ask(f"{tid}: repeated environment failures: {vr['reason']}. Fix the environment and answer.")
                self._wait_foreign()
                continue
            if vr["verdict"] == "PASS" and not errs:
                err = None
                if c["risk_level"] in ("HIGH", "CRITICAL") and commit:   # full suite only for repository changes
                    err = self.run_checks(st, c, commit, "full")
                err = err or self.run_checks(st, c, commit or "main", "mechanical")
                pl = self.cfg["plan"]   # the plan is validated whenever a task writes it, not only the first time
                if pl.get("source") == "generated" and commit and (c["task_id"] == pl.get("plan_task") or pl.get(
                        "plan_file") in ((st.get("changes") or {}).get("files") or [])):
                    err = err or G.plan_at(self.cfg, self.pj.repo(), commit)
                if err:
                    vr = {**vr, "verdict": "FAIL", "cause": "REGRESSION"}
                    errs = [err]
                else:
                    st["status"], st["verified_commit"] = "VERIFIED", commit
                    self.save(st)
                    self.log(f"{tid}: PASS ({vr['scientific_result']})")
                    return "PASS"
            st["failures"].append(vr["cause"] if vr["verdict"] == "FAIL" else "INVALID_REPORT")
            st["last_fail"] = vr["report_path"] if not errs else self.fail_report(
                st, f"controller_verify_c{n}.md", "Verification not accepted:\n- " + "\n- ".join(errs) +
                f"\nVerifier report: {vr['report_path']}\n")
            self.log(f"{tid}: verification FAIL/invalid — {vr['cause']} {'; '.join(errs)[:300]}")
            self.save(st)
            return "FAIL"

    # ---------------------------------------------------------------- document, integrate, publish
    def finish(self, st: dict, c: dict, phase: dict, header: dict) -> str:
        tid, tdir, repo = st["task_id"], self.pj.tasks / st["task_id"], self.pj.repo()
        if st["status"] in ("VERIFIED", "DOCUMENTING"):
            is_gate = tid == phase["gate_task"]
            branch = st["impl"]["branch"] or f"task/{tid}-docs"
            h = {**header, "BRANCH": branch, "VERIFIED-COMMIT": st.get("verified_commit") or "-",
                 "IMPLEMENTATION-REPORT": st["impl"]["report_path"], "REPORT-PATH": tdir / "doc.md",
                 "DOC-GLOBS": json.dumps(self.cfg["doc_globs"]), "CODE-GLOBS": json.dumps(self.cfg["code_globs"]),
                 "SCIENTIFIC-RESULT": st.get("scientific_result"),
                 "FINDINGS-FILE": self.cfg["findings_file"]}
            if is_gate:
                write_json(tdir / "phase_metrics.json", R.phase_metrics(self.pj, phase["id"]))
                h.update({"PHASE-GATE": phase["id"], "PHASE-METRICS": tdir / "phase_metrics.json",
                          "HEALTH-REPORT": self.cfg["health_report_path"].format(phase=phase["id"])})
            if st.get("doc_reject"):   # a retried documenter is told why its previous commit was refused
                h["PREVIOUS-REJECTION"] = st["doc_reject"]
            st["status"] = "DOCUMENTING"
            self.save(st)
            doc = self.role_session(st, "documenter", self.model_for("documenter", c), self.prompt("documenter", h, [
                f"Contract: {st['contract_file']}", f"Verification report: {tdir / ('verify_c%d.md' % st['impl_attempts'])}"]))
            err = doc.get("_error") or (doc["reason"] if doc["status"] == "BLOCKED" else None)
            if not err and doc["contract_sha256"] != st["contract_sha256"]:
                err = "documenter used another contract hash"
            if not err and doc["doc_commit"]:
                err = self._check_doc(st, c, doc, branch, is_gate, phase, header)
            elif not err and repo and is_gate:
                err = "a phase gate must commit its health report"
            if err:
                st["status"], st["doc_reject"] = "VERIFIED", " ".join(str(err).split())[:1500]
                self.save(st)
                self.ask(f"{tid}: documentation not accepted: {err}")
                return "RETRY"
            st["doc_reject"] = None
            st["doc"] = {k: doc[k] for k in ("branch", "doc_commit", "report_path")}
            st["status"] = "INTEGRATING"
            self.save(st)
        if st["status"] == "INTEGRATING":
            self.checkpoint()
            err = self.integrate(st, c)
            if err:
                self.save(st)
                self.ask(f"{tid}: integration blocked: {err}")
                return "RETRY"
        if st["status"] == "PUBLISHING":
            err = self.publish(st)
            if err:
                self.save(st)
                self.ask(f"{tid}: publication not confirmed: {err}")
                return "RETRY"
        if st["status"] != "PUBLISHING":   # every path to DONE goes through integration and publication
            raise Stop(f"{tid}: cannot be DONE from status {st['status']!r}")
        for b in {(st.get("impl") or {}).get("branch"), (st.get("doc") or {}).get("branch")} - {None, ""}:
            if repo and st.get("merge_sha"):
                git(repo, "branch", "-d", b)
        st["status"] = "DONE"
        self.save(st)
        self.metrics(st, c, "DONE")
        self.log(f"{tid}: DONE")
        return "DONE"

    def _check_doc(self, st, c, doc, branch, is_gate, phase, header) -> str | None:
        repo = self.pj.repo()
        base = st.get("verified_commit") or git(repo, "rev-parse", "main")[1]
        rc, full = git(repo, "rev-parse", "--verify", "-q", f"{doc['doc_commit']}^{{commit}}")
        doc["doc_commit"] = doc["doc_commit"] if rc else full   # a short id is the same commit
        if git(repo, "rev-parse", f"refs/heads/{branch}")[1] != doc["doc_commit"] or doc["branch"] != branch:
            return f"documentation commit is not the head of {branch}"
        if git(repo, "status", "--porcelain")[1]:
            return "working tree not clean after documentation"
        rc, names = G.names(repo, f"{base}..{doc['doc_commit']}")
        if rc:
            return "cannot list what the documentation commit changes"
        non_doc = [f for f in names if not self.is_doc(f)]
        if (ctl := [f for f in names if C.match_any(f, G.control_files(self.cfg, self.pj))]):
            return (f"the documentation commit changes {ctl}, which govern the loop (plan, rules, invariants): the "
                    "documenter never changes them; that takes a task whose contract allows it, and its verification")
        if is_gate:
            hp = self.cfg["health_report_path"].format(phase=phase["id"])
            if git(repo, "cat-file", "-e", f"{doc['doc_commit']}:{hp}")[0]:
                return f"phase gate needs the health report {hp}"
        # Final content check: whatever the verifier says, the content that will be integrated must respect
        # the contract scope and budget (documentation is the documenter's own scope). Metrics are recomputed.
        mb = git(repo, "merge-base", "main", doc["doc_commit"])[1]
        if st.get("verified_commit"):   # the documenter's right to the findings file never covers the implementer
            if self.cfg["findings_file"] in G.names(repo, f"{mb}..{st['verified_commit']}")[1]:
                return f"the verified implementation touches the findings file {self.cfg['findings_file']}"
        owned = tuple(self.cfg["documenter_owned_docs"]) + (
            (self.cfg["health_report_path"].format(phase=phase["id"]),) if is_gate else ())
        fin = self.changes(repo, mb, doc["doc_commit"], c, doc_exempt=True, doc_owned=owned)
        st["changes"] = {k: fin[k] for k in ("files", "net_loc", "measured", "drift")}
        if fin["out_of_scope"] or fin["over_budget"]:
            return (f"the documentation commit brings content outside the contract: out of scope {fin['out_of_scope']}, "
                    f"over budget {fin['over_budget']} (scope changes need a contract revision)")
        if non_doc:   # documentation touched executable content: the integrated tree must be re-verified
            self.log(f"{st['task_id']}: documenter changed non-doc files {non_doc}; re-verifying")
            if self.verify(st, c, header, doc["doc_commit"]) != "PASS":   # verified_commit stays the approved one
                return f"re-verification after documentation changes failed ({non_doc})"
        return None

    def integrate(self, st: dict, c: dict) -> str | None:
        """Merge in a temporary worktree; run checks on the tree that will be integrated if main moved
        or the risk requires it; then fast-forward main. A stale PASS never accepts a different tree."""
        repo, tid = self.pj.repo(), st["task_id"]
        head = (st.get("doc") or {}).get("doc_commit") or st.get("verified_commit")
        if not head:
            st["status"] = "PUBLISHING"
            return None
        if (err := G.approved(repo, st, head, self.is_doc)):
            return err
        if st.get("merge_sha") and not git(repo, "merge-base", "--is-ancestor", st["merge_sha"], "main")[0]:
            st["status"] = "PUBLISHING"   # already merged before an interruption
            return None
        main = git(repo, "rev-parse", "main")[1]
        # The merged tree differs from the verified tree iff main has commits the verified head lacks.
        moved = git(repo, "merge-base", "--is-ancestor", main, head)[0] != 0
        tmp = Path(tempfile.mkdtemp(prefix="val-merge-"))
        wt = tmp / "wt"
        try:
            rc, out = git(repo, "worktree", "add", "--detach", str(wt), main)
            if rc:
                return f"cannot create merge worktree: {out[:200]}"
            ident = [] if git(repo, "config", "user.email")[1] else ["-c", "user.name=verified-agent-loop", "-c",
                                                                       "user.email=verified-agent-loop@localhost"]
            rc, out = git(wt, *ident, "merge", "--no-ff", "-m", f"Merge {tid}\n\nTask: {tid}\nMerged-by: verified-agent-loop", head)
            if rc:
                return f"merge conflict: {out[:300]}"
            merge_sha = git(wt, "rev-parse", "HEAD")[1]
            code = [f for f in G.names(repo, f"{main}...{head}")[1] if not self.is_doc(f)]
            if (err := G.merged_checks(self.cfg, c, wt, moved, bool(code), self.pj.tasks / tid / "integration_check.log")):
                return err
        finally:
            git(repo, "worktree", "remove", "--force", str(wt))
            shutil.rmtree(tmp, ignore_errors=True)
        if git(repo, "checkout", "main")[0] or git(repo, "merge", "--ff-only", merge_sha)[0]:
            return "fast-forward of main failed"
        st["merge_sha"], st["status"] = merge_sha, "PUBLISHING"
        R.save(self.pj, main=merge_sha)
        self._op(st, {"op": "merge", "sha": merge_sha})
        self.save(st)
        return None

    def sync_check(self) -> None:
        """Before new work: local main must contain the remote main (no silent divergence)."""
        repo, r = self.pj.repo(), self.cfg["remote"]
        if not repo or r["mode"] == "none" or git(repo, "config", "--get", f"remote.{r['name']}.url")[0]:
            return
        if git(repo, "fetch", r["name"], "main", timeout=300)[0] == 0 and \
                git(repo, "merge-base", "--is-ancestor", f"{r['name']}/main", "main")[0]:
            self.ask("Local main does not contain the remote main (divergence). Reconcile and answer 'continue'.")

    def publish(self, st: dict) -> str | None:
        """Fail-closed push gate, push, and SHA reconciliation. No reset on ambiguity."""
        repo, r = self.pj.repo(), self.cfg["remote"]
        if not repo or not st.get("merge_sha"):
            return None
        has_remote = git(repo, "config", "--get", f"remote.{r['name']}.url")[0] == 0
        if r["mode"] == "none" or (not has_remote and not self.pj.remote_required()):
            self.log(f"{st['task_id']}: local integration only ({'no remote in this project' if r['mode'] == 'none' else 'remote not required yet'})")
            return None
        if not has_remote:
            return f"remote '{r['name']}' is required but not configured"
        rc, out = git(repo, "fetch", r["name"], "main", timeout=300)
        remote_main = git(repo, "rev-parse", f"{r['name']}/main")[1] if rc == 0 else None
        if remote_main == st["merge_sha"] or (remote_main and not git(repo, "merge-base", "--is-ancestor",
                                                                     st["merge_sha"], f"{r['name']}/main")[0]):
            return None   # already published (e.g. before an interruption)
        rng = f"{remote_main}..{st['merge_sha']}" if remote_main else st["merge_sha"]
        err = G.push_gate(self.cfg, repo, rng)
        if err:
            return f"push gate: {err}"
        rc, out = git(repo, "push", r["name"], f"{st['merge_sha']}:refs/heads/main", timeout=600)
        rc2, ls = git(repo, "ls-remote", r["name"], "refs/heads/main", timeout=120)
        got = ls.split()[0] if rc2 == 0 and ls else None
        self._op(st, {"op": "push", "rc": rc, "remote": got})
        if got == st["merge_sha"]:
            return None
        if got == remote_main:
            return f"push not received by the remote (rc {rc}): {out[:200]}; local main keeps the merge"
        return f"ambiguous remote state (remote main {got}); reconcile manually"

    def post_merge(self, tid: str, sha: str) -> None:
        R.save(self.pj, post_merge=[tid, sha])   # owed until it has an answer: a cut here repeats it on start
        pm, det = K.post_merge(self.cfg, self.pj, tid, sha)
        R.save(self.pj, post_merge=None)
        if pm in ("RED", "UNKNOWN"):
            self.log(f"{tid}: post-merge check {pm} — {det[:300]}")
        if pm == "RED":
            self.notify(f"main is RED after {tid}: {det[:300]}")

    def _op(self, st: dict, op: dict) -> None:
        with (self.pj.tasks / st["task_id"] / "ops.jsonl").open("a") as fh:
            fh.write(json.dumps({"at": now(), "by": "controller", **op}) + "\n")

    # ---------------------------------------------------------------- metrics & health
    def _account(self, st: dict, role: str, res: dict) -> None:
        st["models"][role] = res.get("_model", "")
        for k, f in (("tokens_in", "_in"), ("tokens_out", "_out")):
            st[k] = None if res.get(f) is None or st.get(k) is None else st[k] + res[f]
        st["cost"] = None if res.get("_cost") is None or st.get("cost") is None else round(st["cost"] + res["_cost"], 4)

    def metrics(self, st: dict, c: dict, result: str) -> None:
        new = not self.pj.metrics.exists()
        row = {"timestamp": now(), "project": self.cfg["project_name"], "phase": st.get("phase"),
               "task_id": st["task_id"], "task_type": c["task_type"], "risk_level": c["risk_level"],
               "complexity": c["complexity"], "result": result, "cycles": st["impl_attempts"],
               "not_ready_count": st["not_ready_count"], "env_retries": st["env_retries"],
               "interrupted": st["interrupted"], "failure_types": "|".join(st["failures"]),
               "files_changed": len((st.get("changes") or {}).get("files", [])) if st.get("changes") else 0,
               "net_loc": (st.get("changes") or {}).get("net_loc", 0), "new_findings": st.get("new_findings", 0),
               "duration_seconds": int(time.time() - st["started"]),
               **{f"model_{r}": st["models"].get(r, "") for r in ROLES},
               "input_tokens": st["tokens_in"] if st.get("tokens_in") is not None else "n/a",
               "output_tokens": st["tokens_out"] if st.get("tokens_out") is not None else "n/a",
               "cli_estimated_cost_usd": st["cost"] if st.get("cost") is not None else "n/a"}
        with self.pj.metrics.open("a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=METRIC_FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)

    def _wait_foreign(self) -> None:
        waited = 0
        while (fp := foreign_processes(self.cfg, self.run_id)):
            if waited >= self.cfg["foreign_wait_s"]:
                self.ask("Foreign processes keep working on the project: " + json.dumps(fp)[:600])
                return
            self.log(f"foreign activity on the project ({len(fp)} processes); waiting 5 min")
            time.sleep(300)
            waited += 300

    # ---------------------------------------------------------------- main loop
    def loop(self, max_tasks: int) -> int:
        lock = Lock(self.pj.state / "controller.lock")
        err = lock.acquire()
        if err:
            print(err)
            return EXIT_BLOCKED
        try:
            problems = [r for r in preflight_checks(self.cfg, essential=True) if r[0] == "FAIL"]
            if problems:
                for p in problems:
                    print(f"[FAIL] {p[1]}: {p[2]}")
                return EXIT_BLOCKED
            mem = R.load(self.pj)   # survives a restart: the question being asked and the aborts in a row
            aborts = mem["aborts"]
            self.notify(f"controller started (core {CORE_VERSION})")
            if mem["post_merge"]:   # the controller was cut during the check of a merge: it is owed
                self.post_merge(*mem["post_merge"])
            if mem["pending_question"]:
                self.log("a question was pending when the controller stopped: asking it again")
                self.open_st = self.tstate(self.pj.open_task() or "") or None   # it may be about the open task
                try:
                    self.ask(mem["pending_question"])
                except Redesign as why:
                    self.to_redesign(self.open_st, None, "The operator", str(why))
                self.open_st = None
                aborts = R.save(self.pj, aborts=0)["aborts"]
                if mem["pending_question"].startswith("main moved"):   # answered: main is where the operator left it
                    R.save(self.pj, main=git(self.pj.repo(), "rev-parse", "refs/heads/main")[1])
            for _ in range(max_tasks):
                self.checkpoint()
                self._wait_foreign()
                self.guard_main("while no session was running")
                red = self.pj.ctl / "MAIN_RED.md"
                if (bad := G.state_problems(self.pj) or [G.plan_problem(self.cfg, self.pj)])[0]:
                    self.ask(f"The controller's own records cannot be trusted: {'; '.join(bad)[:800]}. Restore them and answer 'continue'.")
                    continue
                phase, last = self.pj.active_phase()
                if phase is None and red.exists():
                    self.ask(f"Every phase gate is DONE but main is RED ({red}): the project is not closed. Repair main, "
                             "delete that file when its check is green and answer 'continue'.")
                    continue
                if phase is None:
                    self.status("All phases closed.")
                    return EXIT_OK
                self.phase_id = phase["id"]
                self.sync_check()
                tid = self.pj.open_task()
                if not tid and (self.pj.ctl / "STOP_AFTER_TASK").exists():   # between tasks: nothing is cut
                    (self.pj.ctl / "STOP_AFTER_TASK").unlink()
                    raise Stop("STOP_AFTER_TASK requested: no task is open")
                st = self.tstate(tid) if tid else self.decide(phase, last)
                if st is None:
                    continue
                if tid:
                    self.log(f"resuming {tid} at stage {st['status']} (attempts {st['impl_attempts']})")
                self.open_st = st
                try:
                    result = self.run_task(st, phase)
                except Redesign as why:
                    result = self.to_redesign(st, None, "The operator", str(why))
                self.open_st = None
                if result == "DONE":
                    self.post_merge(st["task_id"], st.get("merge_sha") or "")
                aborts = aborts + 1 if result == "ABORTED" else 0 if result == "DONE" else aborts
                R.save(self.pj, aborts=aborts)
                if aborts >= 2:
                    self.ask(f"Two tasks aborted in a row (last {st['task_id']}; reports in {self.pj.tasks / st['task_id']}). "
                             "Retries without progress must end in diagnosis and redesign: how should we continue?")
                    aborts = R.save(self.pj, aborts=0)["aborts"]
                if result == "DONE" and st["task_id"] == phase["gate_task"]:
                    self.log(f"PHASE CLOSED: {phase['id']}" + (" (main is RED: the next task must repair it)" if (self.pj.ctl / "MAIN_RED.md").exists() else ""))
                    self.notify(f"phase {phase['id']} closed")
                    if phase["id"] == self.cfg.get("stop_after_phase"):
                        self.status(f"Phase {phase['id']} closed: configured stop point reached.")
                        return EXIT_OK
                    if self.cfg["on_phase_close"] == "ask" and phase["id"] != "PLAN":
                        self.ask(f"Phase {phase['id']} is closed. Answer 'continue' or give instructions.")
            self.status(f"max tasks ({max_tasks}) reached")
            return EXIT_OK
        except Stop as s:
            self.status(f"STOPPED: {s}")
            self.notify(f"stopped: {s}")
            return EXIT_OK
        except NeedUser as q:
            self.status(f"STOPPED: no answer to: {q}")
            self.notify(f"stopped: no answer to: {str(q)[:300]}")
            return EXIT_BLOCKED
        except Exception as exc:   # a controller defect: say so before dying (a supervisor may restart it)
            self.status(f"CRASHED: {type(exc).__name__}: {exc}")
            self.notify(f"controller crashed: {type(exc).__name__}: {str(exc)[:300]}")
            raise
        finally:
            lock.release()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="verified-agent-loop controller")
    ap.add_argument("--config", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preflight", help="check requirements; starts no implementation agent")
    p.add_argument("--probe-models", action="store_true", help="one tiny real call per configured model")
    r = sub.add_parser("run", help="run the four-role cycle")
    r.add_argument("--max-tasks", type=int, default=1000)
    sub.add_parser("status", help="show phase, open task and last status")
    u = sub.add_parser("usage", help="sessions, tokens and estimated cost per role, model and task")
    u.add_argument("--days", type=int, default=7)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if a.cmd == "preflight":
        res = preflight_checks(cfg, probe=a.probe_models)
        for r_, n, d in res:
            print(f"[{r_:7}] {n}: {d}")
        fails, pend = sum(r_ == "FAIL" for r_, *_ in res), sum(r_ == "PENDING" for r_, *_ in res)
        code = EXIT_BLOCKED if fails else EXIT_PENDING if pend else EXIT_OK
        print(f"\nRESULT: {['READY', 'BLOCKED', '', 'PENDING'][code]} ({fails} failed, {pend} pending) — "
              f"core {CORE_VERSION}, exit {code}")
        return code
    if a.cmd == "status":
        pj = Project(cfg)
        ph, _ = pj.active_phase()
        tid = pj.open_task()
        print(f"core {CORE_VERSION} · project {cfg['project_name']} · active phase {ph['id'] if ph else '(none)'}")
        print(f"open task: {tid} {pj.task_state(tid).get('status') if tid else ''}")
        held = Lock.holder(pj.state / "controller.lock")
        print(f"controller: {'running — ' + held if held else 'NOT RUNNING'}")
        st = pj.state / "LAST_STATUS.txt"
        print(st.read_text() if st.exists() else "(no status yet)")
        nd = sum(d.get("event") == "CONTRACT_DEFECT" for d in R.defects(pj))
        print(f"contract defects recorded: {nd}" + (f" ({pj.state / 'contract_defects.jsonl'})" if nd else ""))
        return EXIT_OK
    if a.cmd == "usage":
        print(R.usage(Project(cfg), a.days))
        return EXIT_OK
    return Controller(cfg, a).loop(a.max_tasks)


if __name__ == "__main__":
    sys.exit(main())
