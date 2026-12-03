"""The example projects run end to end with the simulated provider, on the same unmodified core.

This is the acceptance check that adopting a project (here: two different ones) needs only files under
examples/<name>/ — configuration, seed repository, contract and scenario — and no edit of the core.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "verified_agent_loop"


def core_digest() -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in CORE.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(str(f.relative_to(CORE)).encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


def demo(name, work):
    return subprocess.run([sys.executable, str(ROOT / "examples" / "run_demo.py"), name, "--simulated",
                           "--workdir", str(work)], capture_output=True, text=True, timeout=300)


class Examples(unittest.TestCase):
    def test_textstats_bugfix_is_integrated(self):
        work = Path(tempfile.mkdtemp(prefix="val-ex-"))
        p = demo("textstats", work)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("Phase TS1 closed", p.stdout + p.stderr)
        out = subprocess.run([sys.executable, "textstats.py"], input="hello - world", cwd=work / "repo",
                             capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "2")
        st = json.loads((work / "state" / "tasks" / "TS1-T01" / "state.json").read_text())
        self.assertEqual(st["status"], "DONE")
        self.assertEqual(sorted(st["changes"]["files"]), ["CHANGELOG.md", "tests/test_textstats.py", "textstats.py"])

    def test_textstats_contract_is_valid_and_ready(self):
        sys.path.insert(0, str(CORE))
        import contract as C
        c = json.loads((ROOT / "examples" / "textstats" / "contract.json").read_text())
        errs = C.validate_contract(c, known_invariants={"INV-001", "INV-002"}, code_globs=["**/*.py"],
                                   doc_globs=["*.md", "docs/**"])
        self.assertEqual(errs, [])

    def test_two_projects_share_an_unmodified_core(self):
        before = core_digest()
        for name in ("textstats", "minimal"):
            p = demo(name, Path(tempfile.mkdtemp(prefix=f"val-{name}-")))
            self.assertEqual(p.returncode, 0, f"{name}: {p.stdout}{p.stderr}")
        self.assertEqual(core_digest(), before)
        names = ("textstats", "calc.py", "minimal-calculator")
        for f in CORE.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                text = f.read_text(errors="ignore")
                self.assertFalse([n for n in names if n in text], f"core file {f} mentions an example")


if __name__ == "__main__":
    unittest.main()
