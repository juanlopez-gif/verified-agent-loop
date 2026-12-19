#!/usr/bin/env python3
"""verified-agent-loop — post-merge check for projects whose CI runs on GitHub Actions.

Waits for the workflow runs of one commit and reports them with an exit code the controller understands
(config `post_merge_check`, see docs/verification.md):

    0  every run of the commit completed successfully (or was skipped)
    1  at least one run failed, was cancelled or timed out            -> main is RED
    3  no run appeared for the commit within --appear-s               -> not determined
    4  runs still in progress after --timeout-s, or `gh` failed       -> not determined

    python3 ci_github.py [--sha SHA] [--gh gh] [--workflow NAME]... [--appear-s 180] [--settle-s 60]
                         [--timeout-s 2700] [--poll-s 30]

`--workflow` (repeatable) names the workflows the commit must pass: all of them must have a run, and only
they are judged (a notification workflow that fails does not turn main red). Without it every run of the
commit is judged, and the answer is given only when the list of runs has not changed for --settle-s: a
quick auxiliary workflow that ends green is not the verdict while a slower one has not appeared yet.

Run from inside the repository. SHA defaults to $VAL_MERGE_SHA. Reads only; uses the `gh` login already
on the machine. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

GOOD = ("success", "skipped", "neutral")


def runs(gh: str, sha: str):
    p = subprocess.run([gh, "run", "list", "--commit", sha, "--limit", "200", "--json",
                        "status,conclusion,workflowName,url"], capture_output=True, text=True, timeout=120)
    return json.loads(p.stdout) if p.returncode == 0 else None   # gh lists 20 runs unless told otherwise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="wait for the GitHub Actions runs of a commit")
    ap.add_argument("--sha", default=os.environ.get("VAL_MERGE_SHA", ""))
    ap.add_argument("--gh", default="gh")
    ap.add_argument("--workflow", action="append", default=[], help="a workflow that must pass (repeatable)")
    ap.add_argument("--appear-s", type=int, default=180)
    ap.add_argument("--settle-s", type=int, default=60)
    ap.add_argument("--timeout-s", type=int, default=2700)
    ap.add_argument("--poll-s", type=int, default=30)
    a = ap.parse_args(argv)
    if not a.sha:
        print("no commit given (--sha or VAL_MERGE_SHA)")
        return 4
    t0, errors, seen, since = time.time(), 0, None, 0.0
    while True:
        waited = time.time() - t0
        try:
            rs = runs(a.gh, a.sha)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            rs = None
        if rs is not None and a.workflow:
            rs = [r for r in rs if r["workflowName"] in a.workflow]
        missing = sorted(set(a.workflow) - {r["workflowName"] for r in rs or []})
        if rs is None:
            errors += 1
            if errors >= 5:
                print("gh could not list the runs (5 attempts)")
                return 4
        elif (not rs or missing) and waited >= a.appear_s:
            print(f"no run of {missing} for {a.sha} after {a.appear_s}s" if missing else
                  f"no workflow run for {a.sha} after {a.appear_s}s")
            return 3
        elif rs and not missing and all(r["status"] == "completed" for r in rs):
            key = sorted(r["url"] for r in rs)
            if key != seen:
                seen, since = key, time.time()
            if a.workflow or time.time() - since >= a.settle_s:   # named workflows are all there: no need to wait
                bad = [r for r in rs if r["conclusion"] not in GOOD]
                for r in rs:
                    print(f"{r['workflowName']}: {r['conclusion']} {r['url']}")
                return 1 if bad else 0
        if waited >= a.timeout_s:
            print(f"runs of {a.sha} still not completed after {a.timeout_s}s")
            return 4
        time.sleep(min(a.poll_s, max(1, a.timeout_s - waited)))


if __name__ == "__main__":
    sys.exit(main())
