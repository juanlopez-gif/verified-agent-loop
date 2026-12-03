#!/usr/bin/env python3
"""Stand-in for `ssh` (tests only): runs the remote command locally with HOME=$FAKE_SSH_HOME.
Faults: FAKE_SSH_REFUSE=1 (password required -> 255), FAKE_SSH_FAIL_UPLOAD_AFTER=N,
FAKE_SSH_CORRUPT_READ=<substring of a path read with cat>. FAKE_SSH_LOG=<file> records every call."""
import os
import subprocess
import sys

args = sys.argv[1:]
if os.environ.get("FAKE_SSH_LOG"):
    with open(os.environ["FAKE_SSH_LOG"], "a") as fh:
        fh.write(" ".join(args) + "\n")
i = 0
while i < len(args) and args[i].startswith("-"):
    i += 2 if args[i] in ("-o", "-p", "-l", "-i", "-F") else 1
if "BatchMode=yes" not in args:
    sys.exit("fake_ssh: BatchMode=yes is required")
cmd = " ".join(args[i + 1:])
if os.environ.get("FAKE_SSH_REFUSE"):
    sys.stderr.write("Permission denied (publickey,password).\n")
    sys.exit(255)
home = os.environ["FAKE_SSH_HOME"]
os.makedirs(home, exist_ok=True)
counter = os.path.join(home, ".uploads")
if "cat >" in cmd and os.environ.get("FAKE_SSH_FAIL_UPLOAD_AFTER"):
    n = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(n + 1))
    if n >= int(os.environ["FAKE_SSH_FAIL_UPLOAD_AFTER"]):
        sys.stdin.read()
        sys.stderr.write("connection lost\n")
        sys.exit(1)
bad = os.environ.get("FAKE_SSH_CORRUPT_READ")
if bad and cmd.startswith("cat ") and bad in cmd and ">" not in cmd:
    out = subprocess.run(["sh", "-c", cmd], cwd=home, env={**os.environ, "HOME": home}, capture_output=True)
    sys.stdout.buffer.write(out.stdout + b"corrupted")
    sys.exit(out.returncode)
sys.exit(subprocess.run(["sh", "-c", cmd], cwd=home, env={**os.environ, "HOME": home}).returncode)
