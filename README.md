# verified-agent-loop

A small, deterministic controller for developing software with Claude Code in a fixed four-role cycle:

```text
Decision Maker -> Implementer -> Verifier -> Documenter -> Decision Maker
```

Each role runs as a fresh, independent `claude -p` session. Between sessions a **deterministic
controller** (plain Python, no model) validates every contract and report and applies mechanical gates:
readiness, dependencies, scope and complexity budget, commit identity, documentation-only diffs,
integration checks on the merged tree, a fail-closed push gate and SHA reconciliation. The controller is
not an agent, a server or a project manager, and it never trusts a role's claim when it can check it.

- Version: `verified_agent_loop/VERSION` (1.7.0). Changes: [CHANGELOG.md](CHANGELOG.md).
- Status: private repository; **no licence has been granted yet** ([LICENSE-PENDING.md](LICENSE-PENDING.md)).
- Platform: Linux (uses `/proc`), Python ≥ 3.9 (standard library only), Git.

## What it does and does not promise

The documentation separates three kinds of statement, and so should you when you rely on it:

| Kind | Meaning | Example |
|---|---|---|
| **Checked** | implemented in the controller and covered by a test | a documentation commit that adds a file under a forbidden path is never merged |
| **Instructed** | written in a role's natural-language instructions; the model may not follow it | "do not change acceptance criteria to fit an observed result" |
| **Limitation** | not covered at all | the verifier's judgement of a subtle semantic bug |

Nothing here guarantees correct software. The gates make specific failure modes mechanical and
visible; the rest depends on your tests, your contracts and the models. See
[docs/verification.md](docs/verification.md) for the full list.

## Quick start (no account needed)

```bash
git clone <this repository> verified-agent-loop && cd verified-agent-loop
python3 -m unittest discover -s tests               # isolated suite: simulated provider, fake ssh/gh/gitleaks
python3 examples/run_demo.py textstats --simulated   # deterministic demo: preflight + one task + phase gate
```

Optional installation (adds the `verified-agent-loop` command; nothing else is installed):

```bash
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/verified-agent-loop --config path/to/project.json preflight
```

`scripts/acceptance_clean_clone.sh` repeats all of this from a fresh clone with an empty `HOME`.

## Main example: a text-processing utility

`examples/textstats/` is a tiny command line tool, `textstats.py`, that counts words. Its seed
repository has a real bug: `printf 'hello - world' | python3 textstats.py` prints `3`, because the
dash is counted as a word.

The project is defined only by files in its own folder:

| File | Role |
|---|---|
| `project.json` | configuration: one phase `TS1` with a gate task, test command, doc/code globs, no remote |
| `seed/` | the initial repository: code, tests, `RULES.md`, `INVARIANTS.md`, the phase plan `docs/TS1.md` |
| `contract.json` | the task contract `TS1-T01` (BUGFIX, risk LOW) — what the Decision Maker writes |
| `simulated_scenario.json` | what the simulated provider answers for each role in the demo |

The contract states the problem with evidence, the scope (`textstats.py`, `tests/test_textstats.py`;
`docs/` forbidden), a complexity budget, the readiness evidence and measurable acceptance criteria,
each with a command:

```json
"acceptance_criteria": [
  {"id": "AC1", "statement": "punctuation-only tokens are not words",
   "check": "python3 -m unittest tests.test_textstats"},
  {"id": "AC2", "statement": "the CLI prints 2 for 'hello - world'",
   "check": "test \"$(printf 'hello - world' | python3 textstats.py)\" = 2"},
  {"id": "AC3", "statement": "existing behaviour preserved", "check": "python3 -m unittest -q"}
]
```

Run it:

```bash
python3 examples/run_demo.py textstats --simulated --fresh
```

What happens: the controller runs `preflight`; the Decision Maker proposes `TS1-T01`; the controller
validates the contract (schema, readiness, type rules); the Implementer commits the fix on
`task/TS1-T01-…`; the controller checks commit identity, clean tree, scope and budget; the Verifier
reports PASS on that exact commit; the Documenter commits the changelog; the controller re-checks the
final content against the contract, merges in a temporary worktree and fast-forwards `main`. Then the
phase gate `TS1-GATE` runs the acceptance commands itself (`mechanical_checks`) and the phase closes.
Afterwards `printf 'hello - world' | python3 .demo/textstats/repo/textstats.py` prints `2`.

In the simulated run no model is called: `tests/stubs/fake_claude.py` plays every role from the
scenario file, so the run is deterministic. It demonstrates the controller, not the quality of a model.
Running the same example with real Claude Code is described in
[docs/operations.md](docs/operations.md#running-an-example-with-real-claude-code).

A second example, `examples/minimal/` (a calculator built from a product brief, with a generated plan),
runs on the same unmodified core; `tests/test_examples.py` checks that the core files are byte-identical
before and after running both.

## Requirements for real use (not bundled)

- Claude Code CLI with `--print --model --output-format --json-schema --permission-mode
  --no-session-persistence --max-budget-usd` and `claude auth status` (preflight checks them), logged in
  with **your subscription**. The controller removes `ANTHROPIC_API_KEY` and other API-billing variables
  from every session and stops, with zero model calls, unless `claude auth status` exits 0 and reports
  `loggedIn: true` with an accepted `authMethod` and no `apiKeyHelper` in any settings scope. It never
  uses `--bare` and never switches to another billing mode.
- Optional, per project: GitHub CLI `gh` (to verify the remote is private), `gitleaks` (secret scan;
  required for publishing — fails closed), OpenSSH (optional backups).

Sessions run with `--permission-mode bypassPermissions`: the limits are the project's rules and the
controller's gates, not Claude Code's permission prompts. Use it only on a machine and account where
you accept that.

## Providers

Claude Code (`provider.kind = "claude"`) is the only implemented provider. Other providers are **not
implemented**: a configuration that names one is rejected at load time. A consumer project may also
forbid other agent CLIs outright (it lists their executables in `foreign_processes.exe`, so a running
one blocks the controller); there is no automatic fallback to any other provider.

## Repository layout

| Path | What |
|---|---|
| `verified_agent_loop/loop.py` | controller: `preflight`, `run`, `status` (≤ 1100 lines) |
| `verified_agent_loop/mailbox.py` | the operator's mailbox: pause, stop, questions and answers, who moved `main` |
| `verified_agent_loop/integration.py` | from an approved commit to a published `main`: documentation check, merge, push, post-merge check |
| `verified_agent_loop/guards.py` | what ties an approval to the tree that is integrated; stage invariants; the push gate |
| `verified_agent_loop/contract.py` | validation of contracts, reports and generated plans |
| `verified_agent_loop/checks.py` | the contract tested before work starts: lint, dry run, adoption, scope/budget measurement, post-merge check; also a command for the Decision Maker |
| `verified_agent_loop/ci_github.py` | optional post-merge check that waits for the GitHub Actions runs of a commit |
| `verified_agent_loop/project.py` | configuration, project view, lock, authentication check, foreign-process detection, preflight |
| `verified_agent_loop/backup_ssh.py` | optional additive SSH backup verified by reading back (no delete command) |
| `verified_agent_loop/roles/*.md` | the four role instructions (role ids `decider`, `implementer`, `verifier`, `documenter`) |
| `verified_agent_loop/templates/` | contract, project, invariants and backup templates |
| `examples/` | `textstats` (main example), `minimal`, and `run_demo.py` |
| `tests/` | isolated tests with stub tools (no network, no model, no real host) |
| `scripts/acceptance_clean_clone.sh` | clean-clone acceptance check (also run in CI) |
| `docs/` | see below |

## Documentation

- [docs/architecture.md](docs/architecture.md) — roles, controller, components, state, dependency direction
- [docs/task-contracts.md](docs/task-contracts.md) — contract schema, Ready/Done, types, risk, dependencies, evidence, examples
- [docs/verification.md](docs/verification.md) — what is checked, what is instructed, limitations
- [docs/contract-defects.md](docs/contract-defects.md) — case log of defective contracts and the changes they motivate
- [docs/adopting-a-project.md](docs/adopting-a-project.md) — configuring a new project without editing the core; vendoring a pinned copy
- [docs/operations.md](docs/operations.md) — running, mailbox, pause/stop, recovery, real Claude Code, metrics
- [docs/ssh-backups.md](docs/ssh-backups.md) — the optional backup tool
- [docs/troubleshooting.md](docs/troubleshooting.md)
- [CONTRIBUTING.md](CONTRIBUTING.md)

Nothing starts automatically: not on install, login, opening an editor or reboot.
