#!/usr/bin/env python3
"""verified-agent-loop — run the controller as a systemd user service (Linux), see docs/operations.md.

A controller started from a terminal, an editor or tmux dies with it: the kernel's out-of-memory handling
and the desktop session kill whole process groups. As a user service it has its own group, survives the
terminal, and systemd starts it again if it dies. It is never enabled at boot: it runs only after `start`.

    python3 service.py install --name NAME --exec 'COMMAND' [--log FILE] [--env KEY=VALUE]... [--print]
    python3 service.py start | stop | status | uninstall --name NAME

COMMAND is the command that runs the controller in the foreground (for example
`python3 /path/verified_agent_loop/loop.py --config /path/project.json run`). Exit codes 0-3 are the
controller's own decisions (stopped, blocked, usage, pending) and are not restarted; anything else (a
crash, a kill) is restarted after two minutes, at most five times an hour. To stop in an orderly way write
the STOP file of the mailbox; `stop` here terminates the running session at once.

The unit takes HOME, PATH and LANG from the installing shell and nothing else, plus every --env.
Standard library only.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

KEEP = ("HOME", "PATH", "LANG")


def unit_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise SystemExit("service name: letters, digits, '_', '.' and '-' only")
    return f"val-{name}.service"


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def render(name: str, command: str, log: str | None, env: dict) -> str:
    """The unit file text."""
    if "\n" in command or not command.strip():
        raise SystemExit("--exec: one non-empty line")
    lines = ["[Unit]", f"Description=verified-agent-loop controller ({name})",
             "StartLimitIntervalSec=3600", "StartLimitBurst=5", "", "[Service]", "Type=simple",
             f"ExecStart=/bin/sh -c {quote('exec ' + command)}",
             "Restart=on-failure", "RestartSec=120", "RestartPreventExitStatus=1 2 3",
             "KillMode=control-group", "TimeoutStopSec=90"]
    lines += [f"Environment={quote(f'{k}={v}')}" for k, v in sorted(env.items())]
    if log:
        lines += [f"StandardOutput=append:{log}", "StandardError=inherit"]
    return "\n".join(lines) + "\n"


def systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", "--user", *args]).returncode


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="run the controller as a systemd user service")
    ap.add_argument("action", choices=["install", "start", "stop", "status", "uninstall"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--exec", dest="command", default="")
    ap.add_argument("--log", default=None)
    ap.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--print", dest="show", action="store_true", help="print the unit instead of installing it")
    a = ap.parse_args(argv)
    unit = unit_name(a.name)
    path = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / unit
    if a.action == "install":
        env = {k: os.environ[k] for k in KEEP if os.environ.get(k)}
        for item in a.env:
            if "=" not in item:
                raise SystemExit(f"--env {item}: KEY=VALUE expected")
            k, v = item.split("=", 1)
            env[k] = v
        text = render(a.name, a.command, str(Path(a.log).expanduser().resolve()) if a.log else None, env)
        if a.show:
            print(text, end="")
            return 0
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"installed {path} (not started, not enabled at boot)")
        return systemctl("daemon-reload")
    if a.action == "uninstall":
        systemctl("stop", unit)
        path.unlink(missing_ok=True)
        return systemctl("daemon-reload")
    if a.action == "status":
        return systemctl("status", "--no-pager", "--lines=0", unit)
    return systemctl(a.action, unit)


if __name__ == "__main__":
    sys.exit(main())
