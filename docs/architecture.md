# Architecture

Legend used in all documents: **[Checked]** implemented by the controller and covered by a test;
**[Instructed]** stated in a role's natural-language instructions and judged by the Verifier or the
user, not by code; **[Limitation]** not covered.

## Roles

Four roles, always in this order, each in a fresh and independent Claude Code session
(`claude -p --no-session-persistence`); no session sees another's conversation, only files:

| Role (id) | Does | Must not |
|---|---|---|
| Decision Maker (`decider`) | chooses the next task from the phase plan, the state and `INSTRUCTIONS.md`; writes the task contract | implement, verify, merge |
| Implementer (`implementer`) | changes the repository within the contract on `task/<id>-…`; one commit; clean tree | edit the findings file, widen the scope, change criteria |
| Verifier (`verifier`) | checks the declared commit against the contract, Definition of Done and invariants; reports a verdict | fix the code |
| Documenter (`documenter`) | updates documentation, findings states and, at a phase gate, the health report | change behaviour |

There is no fifth role, committee, vote or agent-to-agent authentication. The role instructions are in
`verified_agent_loop/roles/`; a project can append notes to every prompt (`role_notes_file`).

## The controller

`verified_agent_loop/loop.py` is a deterministic program. For each task it:

1. checks the control files (`PAUSE`, `STOP`, `KILL_SESSION`) and foreign processes;
2. launches the Decision Maker; validates the contract (schema, readiness, type rules, dependencies,
   profile preconditions) **[Checked]**; a contract that fails returns as NOT_READY without consuming an
   attempt **[Checked]**;
3. runs the contract's preconditions, then launches the Implementer; checks the reported branch and
   commit, clean tree, scope and complexity budget **[Checked]**;
4. launches the Verifier on that commit; checks that the report names the same commit and is
   consistent with the measurements **[Checked]**; runs the full test command itself for HIGH/CRITICAL
   tasks **[Checked]**;
5. launches the Documenter; re-checks the final content against the contract (forbidden paths apply to
   every file; documentation means `doc_globs` and not `code_globs`); re-verifies if non-documentation
   content changed **[Checked]**;
6. merges in a temporary worktree, runs the integration check on the merged tree when required, and
   fast-forwards `main` **[Checked]**;
7. publishes if the project requires a remote (private-remote check, secret scan, blob limit, SHA
   reconciliation; fail closed) **[Checked]**; records metrics.

Every report is a JSON object validated against a schema passed to the CLI (`--json-schema`) and again
locally **[Checked]**. Failures, retries (at most three cycles per task), aborts and redesign are
described in [verification.md](verification.md).

## Components

| Module | Responsibility |
|---|---|
| `loop.py` | the cycle, gates, integration, publication, metrics, CLI (`preflight`, `run`, `status`) |
| `contract.py` | pure validation: contracts, reports, generated plans, glob matching |
| `project.py` | configuration (defaults + deep merge), project view, lock, authentication check, session context, foreign-process detection, preflight |
| `backup_ssh.py` | optional, independent SSH backup tool |

Standard library only. The modules run as plain scripts (`python3 verified_agent_loop/loop.py`) or as an
installed package (`verified-agent-loop`, `python -m verified_agent_loop`).

## Dependency direction and per-project state

```text
consumer project (config, rules, invariants, contracts, tests)
        │  uses a pinned, unmodified copy or an installed release
        ▼
verified-agent-loop core (this repository)
```

The core never imports, names or reads a consumer project. Everything project-specific comes from the
project's `project.json` and the files it points to; adopting a project never requires editing the core
([adopting-a-project.md](adopting-a-project.md)). `tests/test_examples.py` runs two different projects
on the same core and checks that the core is byte-identical afterwards **[Checked]**.

Each project has its own `state_dir`:

```text
<state_dir>/
  controller.lock          flock held for the controller's life
  LAST_STATUS.txt PROGRESS.md process_metrics.csv
  control/                 QUESTION.md ANSWER.md INSTRUCTIONS.md PAUSE STOP KILL_SESSION
  tasks/<id>/              contract.v<rev>.json, reports, state.json, ops.jsonl, check logs
  runs/<stamp>/            NNN_<role>.prompt.md / .stdout.json / .log
```

Two projects never share state. A restart resumes each task from its recorded stage, without resetting
counters or repeating a recorded merge or push **[Checked]**.

## Providers

| Provider | Status |
|---|---|
| Claude Code CLI (`provider.kind = "claude"`) | implemented |
| any other | **not implemented**; rejected at configuration load |

Subscription only **[Checked]**: one session context — working directory (the project repository, or
`HOME` before it exists) and environment (API-billing variables removed) — is used for the
authentication check, for the preflight's model probes and for every role session. Before probes and
before every session the controller runs `claude auth status` in that context and continues only if it
exits 0 and reports `loggedIn: true`, an `authMethod` in `accepted_auth_methods` (default `claude.ai`)
and no `apiKeyHelper` in any settings scope (user / `CLAUDE_CONFIG_DIR`, project, local, managed).
Otherwise it stops with zero model calls. It never reads or extracts tokens and never falls back to
another billing mode or provider.

Model selection: `provider.models.<role>.<complexity>` and `decider_model` (Claude Code aliases such as
`opus`, `sonnet`, `haiku`, `fable`, or full names); `provider.fallback` maps a model that is unavailable or out
of usage to another one, once per session (`docs/operations.md`, Usage limits).

## Concurrency and safety rails

- One controller per project: `flock` on `controller.lock` **[Checked]**.
- Foreign processes on the project (same user, cwd inside a watched root, identified by executable,
  `python -m` module or interpreter script — never by text in arguments) make the controller wait;
  the controller's own sessions carry `VAL_RUN_ID` **[Checked]**.
- Nothing starts automatically.

## Frozen

The architecture is frozen at 1.x. It changes only with evidence from real tasks, a reproducible case
or a metric showing a problem — not because it "could be better". `loop.py` stays at most 1100 lines (what
ties an approval to the integrated tree lives in `guards.py`; the mailbox and the integration have their
own modules since 1.7.0, `mailbox.py` and `integration.py`) and
is not extended with identities, receipts, leases or agent authentication.
