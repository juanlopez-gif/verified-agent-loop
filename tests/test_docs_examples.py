"""The documentation's examples are true: invalid contract cases fail with the documented message,
and relative links in the Markdown documents point to existing files."""
import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "verified_agent_loop"))
import contract as C  # noqa: E402

KW = dict(known_invariants={"INV-001", "INV-002"}, code_globs=["**/*.py"], doc_globs=["*.md", "docs/**"])


def deep(base, patch):
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep(base[k], v)
        else:
            base[k] = v
    return base


class DocumentedContracts(unittest.TestCase):
    def test_invalid_cases_fail_as_documented(self):
        base = json.loads((ROOT / "examples" / "textstats" / "contract.json").read_text())
        self.assertEqual(C.validate_contract(copy.deepcopy(base), **KW), [])
        cases = json.loads((ROOT / "docs" / "contracts" / "invalid_cases.json").read_text())
        doc = (ROOT / "docs" / "task-contracts.md").read_text()
        self.assertGreaterEqual(len(cases), 8)
        for case in cases:
            errs = C.validate_contract(deep(copy.deepcopy(base), copy.deepcopy(case["patch"])), **KW)
            self.assertIn(case["expect_error"], errs, case["name"])
            self.assertIn(f"`{case['name']}`", doc, f"{case['name']} missing from task-contracts.md")


class Links(unittest.TestCase):
    def test_relative_links_exist(self):
        docs = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *sorted((ROOT / "docs").glob("*.md"))]
        bad = []
        for d in docs:
            for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", d.read_text()):
                if "://" in target or target.startswith("mailto:"):
                    continue
                if not (d.parent / target).exists():
                    bad.append(f"{d.relative_to(ROOT)} -> {target}")
        self.assertEqual(bad, [])



class Readme(unittest.TestCase):
    def test_the_readme_names_the_version_and_the_limit_the_code_has(self):   # review 1.6.4, finding 38
        core = Path(__file__).resolve().parent.parent / "verified_agent_loop"
        readme = (core.parent / "README.md").read_text()
        self.assertIn(f"`verified_agent_loop/VERSION` ({(core / 'VERSION').read_text().strip()})", readme)
        limit = re.search(r"Size limit: (\d+) lines", (core / "loop.py").read_text())[1]
        self.assertIn(f"(≤ {limit} lines)", readme)
        self.assertLessEqual(len((core / "loop.py").read_text().splitlines()), int(limit))


if __name__ == "__main__":
    unittest.main()
