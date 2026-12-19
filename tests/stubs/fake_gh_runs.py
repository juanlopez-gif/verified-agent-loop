#!/usr/bin/env python3
"""Stand-in for `gh run list` (tests only). $FAKE_GH_RUNS is a JSON list with one answer per call (a list
of runs, or null for a failed call); the last answer repeats."""
import json
import os
import sys
from pathlib import Path

f = Path(os.environ["FAKE_GH_RUNS"])
n = Path(str(f) + ".n")
i = int(n.read_text()) if n.exists() else 0
n.write_text(str(i + 1))
answers = json.loads(f.read_text())
a = answers[min(i, len(answers) - 1)]
if a is None:
    sys.exit(1)
print(json.dumps(a))
