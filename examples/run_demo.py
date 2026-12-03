#!/usr/bin/env python3
"""Create an example project's repository from its seed and run verified-agent-loop on it.

    python3 examples/run_demo.py textstats --simulated   # deterministic: scripted provider, no model call
    python3 examples/run_demo.py minimal --simulated
    python3 examples/run_demo.py textstats               # real Claude Code with your subscription login
                                                         # (uses your plan limits; see docs/operations.md)

Options: --workdir DIR (default: .demo/<example> in the clone), --fresh (delete that workdir first).
The example is defined only by files under examples/<name>/: project.json, seed/, and for the
simulated run simulated_scenario.json. Nothing in verified_agent_loop/ is example-specific.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SIMULATED_PROVIDER = ROOT / "tests" / "stubs" / "fake_claude.py"


def build_repo(example: Path, repo: Path) -> None:
    shutil.copytree(example / "seed", repo)
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "config", "user.name", "demo"],
                ["git", "config", "user.email", "demo@localhost"], ["git", "add", "-A"],
                ["git", "commit", "-q", "-m", "seed"]):
        subprocess.run(cmd, cwd=repo, check=True)


def subst(obj, mapping):
    if isinstance(obj, str):
        for k, v in mapping.items():
            obj = obj.replace(k, v)
        return obj
    if isinstance(obj, list):
        return [subst(x, mapping) for x in obj]
    if isinstance(obj, dict):
        return {k: subst(v, mapping) for k, v in obj.items()}
    return obj


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("example", choices=sorted(p.name for p in HERE.iterdir() if (p / "project.json").exists()))
    ap.add_argument("--simulated", action="store_true", help="scripted provider; no account, no model call")
    ap.add_argument("--workdir")
    ap.add_argument("--fresh", action="store_true")
    a = ap.parse_args()
    example = HERE / a.example
    work = Path(a.workdir).resolve() if a.workdir else ROOT / ".demo" / a.example
    if a.fresh:
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    if not (work / "repo").exists():
        build_repo(example, work / "repo")
    cfg = subst(json.loads((example / "project.json").read_text()),
                {"{workdir}": str(work), "{profile}": str(example)})
    env = dict(os.environ)
    if a.simulated:
        scen = json.loads((example / "simulated_scenario.json").read_text())
        for step in scen.get("decider", []):
            if isinstance(step.get("contract"), str) and step["contract"].startswith("@"):
                step["contract"] = json.loads((example / step["contract"][1:]).read_text())
        (work / "scenario.json").write_text(json.dumps(scen))
        cfg["provider"]["executable"] = str(SIMULATED_PROVIDER)
        cfg["max_answer_wait_s"] = 1
        env.update(FAKE_SCENARIO=str(work / "scenario.json"), FAKE_STATE=str(work / "simulated-provider"))
    (work / "project.json").write_text(json.dumps(cfg, indent=1))
    loop = [sys.executable, str(ROOT / "verified_agent_loop" / "loop.py"), "--config", str(work / "project.json")]
    rc = subprocess.run(loop + ["preflight"], env=env).returncode
    if rc == 1:
        return rc
    rc = subprocess.run(loop + ["run"], env=env).returncode
    print(f"\nrepository: {work / 'repo'}\nstate:      {work / 'state'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
