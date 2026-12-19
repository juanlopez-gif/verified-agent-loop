"""Records the controller keeps across sessions and restarts (1.6.0). Standard library only.

    <state_dir>/controller.json          consecutive aborts and the question still waiting for an answer
    <state_dir>/contract_defects.jsonl   one line per contract defect reported, and per redesign that followed
    <state_dir>/sessions.jsonl           one line per role session: task, role, model, tokens, estimated cost
    <state_dir>/CONTRACT_CHECKLIST.md    the known defect patterns, extracted for the decider

None of these files is an input to a gate: they inform the user and the decider.
"""
from __future__ import annotations

import datetime as dt
import csv
import json
import re
from pathlib import Path

from project import Stop, git, now, read_json, write_json

HERE = Path(__file__).resolve().parent
CATALOGUE = HERE.parent / "docs" / "contract-defects.md"


# --------------------------------------------------------------------------- controller state
def load(pj) -> dict:
    f = pj.state / "controller.json"
    d = read_json(f, {}) or {}
    if f.exists() and (not isinstance(read_json(f), dict)):   # unreadable is not "nothing to remember"
        raise Stop(f"{f} exists but is not readable as a JSON object: it holds the question being asked, where "
                   "the controller left main and the post-merge check that is owed. Restore it (or delete it "
                   "knowingly) before starting again")
    return {"aborts": int(d.get("aborts") or 0), "pending_question": d.get("pending_question") or "",
            "main": d.get("main") or "",              # where the controller left main (guard_main)
            "post_merge": d.get("post_merge") or None}  # [task, merge sha] whose post-merge check is owed


def save(pj, **changes) -> dict:
    d = {**load(pj), **changes}
    pj.state.mkdir(parents=True, exist_ok=True)
    write_json(pj.state / "controller.json", d)
    return d


# --------------------------------------------------------------------------- jsonl
def _append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": now(), **row}, ensure_ascii=False) + "\n")


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            continue   # a line cut by a crash is not worth stopping for
    return out


# --------------------------------------------------------------------------- contract defects
def defect(pj, st: dict, c: dict, cycle: int, reason: str) -> None:
    _append(pj.state / "contract_defects.jsonl",
            {"event": "CONTRACT_DEFECT", "task_id": st["task_id"], "phase": st.get("phase"), "cycle": cycle,
             "task_type": c.get("task_type"), "risk_level": c.get("risk_level"), "reason": reason,
             "report": st.get("last_fail"), "contract": st.get("contract_file"),
             "commit": (st.get("last_commit") or {}).get("commit", ""), "adopt_from": c.get("adopt_from") or ""})


def redesign(pj, aborted: str, new: str, adopted: bool) -> None:
    _append(pj.state / "contract_defects.jsonl",
            {"event": "REDESIGNED", "task_id": aborted, "redesigned_as": new, "adopted": adopted})


def defects(pj) -> list[dict]:
    return _rows(pj.state / "contract_defects.jsonl")


def checklist(pj) -> Path | None:
    """The pattern table of docs/contract-defects.md (pattern and what prevents it), without the case log.
    One source: the catalogue; the extract is rewritten when the catalogue is newer."""
    out = pj.state / "CONTRACT_CHECKLIST.md"
    if not CATALOGUE.is_file():
        return None
    if out.exists() and out.stat().st_mtime >= CATALOGUE.stat().st_mtime:
        return out
    lines = []
    for ln in CATALOGUE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*(D\d+)\s*\|(.*)\|\s*$", ln)
        cells = [x.strip() for x in m[2].split(" | ")] if m else []
        if len(cells) >= 3:   # pattern | seen in | proposed change | state
            lines.append(f"- {m[1]}: {cells[0]}\n  Avoid it: {cells[2]}")
    if not lines:
        return None
    pj.state.mkdir(parents=True, exist_ok=True)
    out.write_text("# Contract defects seen so far (check your contract against each one)\n\n"
                   "Every line is a way in which a contract made a task impossible or meaningless. Before you\n"
                   "return a contract, go through the list and make sure it does not repeat any of them.\n\n"
                   + "\n".join(lines) + "\n", encoding="utf-8")
    return out


LIMIT_MARKERS = ("usage limit", "limit reached", "rate_limit", "rate limit", "overloaded", "weekly limit")


def parse_result(raw: str, log_path: Path) -> dict:
    """The CLI's JSON answer of one session as the report plus `_` fields (tokens, cost, error, limit)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        tail = log_path.read_text(errors="ignore")[-2000:].lower() + raw[-2000:].lower()
        return {"_error": f"no JSON from CLI ({raw[:200]!r})", "_limit": any(m in tail for m in LIMIT_MARKERS)}
    if isinstance(data, list):
        data = next((m for m in reversed(data) if isinstance(m, dict) and m.get("type") == "result"), {})
    if not isinstance(data, dict):
        return {"_error": "the CLI's answer is not a JSON object"}
    usage = data.get("usage") or {}
    meta = {"_in": usage.get("input_tokens"), "_out": usage.get("output_tokens"),
            "_cost": data.get("total_cost_usd")}
    so = data.get("structured_output")
    if data.get("is_error") or so is None:
        msg = f"{data.get('subtype')}: {str(data.get('result'))[:300]}"
        return {"_error": msg, "_limit": any(m in msg.lower() for m in LIMIT_MARKERS), **meta}
    return {**so, **meta} if isinstance(so, dict) else {"_error": "structured_output is not an object", **meta}


def phase_metrics(pj, phase: str) -> dict:
    rows = []
    if pj.metrics.exists():
        with pj.metrics.open() as fh:
            rows = list(csv.DictReader(fh))
    rows = [r for r in rows if r["phase"] == phase]
    done = [r for r in rows if r["result"] == "DONE"]
    return {"phase": phase, "main_commit": git(pj.repo(), "rev-parse", "main")[1] if pj.repo() else None,
            "tasks_done": len(done), "tasks_aborted": sum(r["result"] == "ABORTED" for r in rows),
            "first_cycle_pass_rate": round(sum(r["cycles"] == "1" for r in done) / len(done), 3) if done else None,
            "average_cycles": round(sum(int(r["cycles"]) for r in done) / len(done), 2) if done else None,
            "not_ready_total": sum(int(r["not_ready_count"]) for r in rows),
            "health_targets": "see docs/verification.md, Metrics (indicators, not guarantees)"}


# --------------------------------------------------------------------------- usage
def session(pj, phase: str, task: str, role: str, res: dict) -> None:
    _append(pj.state / "sessions.jsonl",
            {"phase": phase, "task_id": task, "role": role, "model": res.get("_model", ""),
             **({"wanted": res["_wanted"]} if res.get("_wanted") else {}),   # a fallback model ran instead
             "input_tokens": res.get("_in"), "output_tokens": res.get("_out"), "cost_usd": res.get("_cost"),
             "seconds": res.get("_seconds"), "ok": "_error" not in res})


def _table(title: str, groups: dict) -> list[str]:
    out = [title, f"  {'':28} {'sessions':>8} {'hours':>7} {'in tok':>10} {'out tok':>10} {'est. USD':>9}"]
    for k, v in sorted(groups.items(), key=lambda kv: -kv[1]["cost"]):
        out.append(f"  {k[:28]:28} {v['n']:>8} {v['s'] / 3600:>7.1f} {v['in']:>10} {v['out']:>10} {v['cost']:>9.2f}")
    return out


def usage(pj, days: int = 7, top: int = 8) -> str:
    """Text summary: per role and model for the last `days` days and in total, and the most expensive tasks.
    The cost is the CLI's own estimate at API prices; on a subscription it is an indicator, not a bill."""
    rows = _rows(pj.state / "sessions.jsonl")
    if not rows:
        return "usage: no sessions recorded yet (recorded since core 1.6.0)"
    since = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")

    def group(sel, key):
        g = {}
        for r in sel:
            v = g.setdefault(key(r), {"n": 0, "s": 0.0, "in": 0, "out": 0, "cost": 0.0})
            v["n"] += 1
            v["s"] += r.get("seconds") or 0
            v["in"] += r.get("input_tokens") or 0
            v["out"] += r.get("output_tokens") or 0
            v["cost"] += r.get("cost_usd") or 0
        return g
    recent = [r for r in rows if r.get("at", "") >= since]
    by_task = group(rows, lambda r: r.get("task_id") or f"(decider, {r.get('phase')})")
    costly = dict(sorted(by_task.items(), key=lambda kv: -kv[1]["cost"])[:top])
    failed = sum(not r.get("ok") for r in rows)
    out = _table(f"usage, last {days} days, by role and model:", group(recent, lambda r: f"{r['role']} [{r['model']}]"))
    out += _table("usage, all recorded sessions, by role and model:", group(rows, lambda r: f"{r['role']} [{r['model']}]"))
    out += _table(f"the {len(costly)} most expensive tasks:", costly)
    subs = [r for r in rows if r.get("wanted")]
    if subs:   # sessions a fallback model ran: what to review when the wanted model is back
        out.append(f"sessions run by a fallback model ({len(subs)}):")
        out += [f"  {r.get('at')}  {r.get('task_id') or '(decider)':24} {r['role']:12} wanted {r['wanted']}, ran {r['model']}"
                for r in subs]
    out.append(f"sessions: {len(rows)} recorded since {rows[0].get('at')}, {failed} without a valid report. "
               "Cost is the CLI's estimate at API prices (an indicator on a subscription).")
    return "\n".join(out)
