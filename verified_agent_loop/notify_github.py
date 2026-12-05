#!/usr/bin/env python3
"""verified-agent-loop — notify the user through GitHub (config `notify_cmd`, see docs/operations.md).

Starts a `workflow_dispatch` workflow of a repository with the message as input. The workflow (template:
templates/notify.workflow.yml) comments on an issue as github-actions[bot] and mentions the owner, so GitHub
sends the notification by e-mail and to the mobile app. A comment written with your own login would not
notify you; that is why a workflow writes it.

    python3 notify_github.py [--repo OWNER/NAME] [--workflow notify.yml] [--gh gh] [--message TEXT]

The message defaults to $VAL_MSG. Without --repo, `gh` uses the repository of the current directory.
Exit 0 when the workflow run was requested, 1 otherwise. Standard library only; uses the `gh` login already
on the machine and sends nothing but the message.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="request the notification workflow of a GitHub repository")
    ap.add_argument("--repo", default="")
    ap.add_argument("--workflow", default="notify.yml")
    ap.add_argument("--gh", default="gh")
    ap.add_argument("--message", default=os.environ.get("VAL_MSG", ""))
    a = ap.parse_args(argv)
    msg = " ".join(a.message.split())[:900]
    if not msg:
        print("no message (--message or VAL_MSG)")
        return 1
    cmd = [a.gh, "workflow", "run", a.workflow, "-f", f"message={msg}"] + (["-R", a.repo] if a.repo else [])
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"gh failed: {exc}")
        return 1
    if p.returncode != 0:
        print((p.stdout + p.stderr).strip()[-300:])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
