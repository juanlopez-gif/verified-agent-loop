# Adopting a project

A project adopts verified-agent-loop through its own files. **Nothing in `verified_agent_loop/` is
edited**; two projects use the same core unchanged (`tests/test_examples.py` checks this with
`examples/textstats` and `examples/minimal`).

## What a project provides

| File | Purpose |
|---|---|
| `project.json` | configuration (below); keep it outside the core directory |
| rules file (e.g. `RULES.md` or `AGENTS.md`) | the project's own rules and absolute prohibitions; its folder is the doc root |
| invariants file | `INV-NNN` properties referenced by contracts (template: `verified_agent_loop/templates/INVARIANTS.template.md`) |
| phase plans | static: one plan document per phase with a gate task id; or a product brief for a generated plan |
| tests | a fast test command and, for HIGH/CRITICAL work, a `full_test_command` |
| optional `role_notes_file` | project notes appended to every role prompt |
| optional backup config | private, outside any repository ([ssh-backups.md](ssh-backups.md)) |

## Steps

1. Copy `verified_agent_loop/templates/project.example.json` to your project's private configuration
   folder and fill it in. Use one `state_dir` per project.
2. Write the rules and invariants files; write the first phase plan (or a brief).
3. Decide on `remote.mode`: `none`, `github_private` (requires `gh`, a private remote and a secret
   scanner; publication fails closed without them) or `github_public` (the same gate without the
   visibility check: one destination, blob limit, secret scanner).
4. Run `preflight`; fix every FAIL; read every PENDING (each says what it blocks).
5. Optionally `preflight --probe-models` (one tiny real call per configured model).
6. `run` when you are ready. Nothing starts automatically.

## Configuration reference (`project.json`, schema version 1)

Paths accept `~` and `{profile}` (the directory of the config file). Unknown keys are ignored; nested
objects are deep-merged with the defaults in `verified_agent_loop/project.py`.

| Key | Meaning | Default |
|---|---|---|
| `config_schema_version` | must be 1 | required |
| `project_name` | label for logs and notifications | required |
| `state_dir` | this project's controller state (tasks, runs, metrics, control/mailbox). One per project | required |
| `rules_candidates` | rules files in priority order; the first that exists is used (its folder is the doc root) | required |
| `repo_candidates` | project repositories in priority order; the first Git repo is used | required |
| `plan.source` | `static` (phases listed here) or `generated` (from `brief_file`) | `static` |
| `plan.phases` | static: `[{id, plan_file (relative to the doc root), gate_task}]` in order | `[]` |
| `plan.plan_file`, `plan.plan_task` | generated: plan JSON path in the repo and the plan task id | — , `PLAN-T01` |
| `brief_file` | product brief (generated plans) | none |
| `role_notes_file` | project notes appended to every role prompt | none |
| `invariants_file` | relative to the doc root; ids `INV-NNN` | `INVARIANTS.md` |
| `state_doc`, `findings_file` | project state document and findings file (in the repo) | `STATE.md`, `docs/BACKLOG.md` |
| `doc_globs` / `code_globs` | what counts as documentation / code; a path matching both is code | `*.md, docs/**` / `**/*.py` |
| `dependency_files`, `cli_flag_regex`, `config_field_regex` | complexity-budget measurements | none |
| `full_test_command` | run by the controller for HIGH/CRITICAL tasks (required for them) | none |
| `integration_check_command` | run on the merged tree when main has commits the verified head lacks | falls back to the full test |
| `ci_commands` | `[{cmd, why, expect_exit}]`: what the hosted CI runs besides the tests (a linter, a packaging step, demo data run by path). The controller runs each one after a PASS on the verified commit and again on the merged tree, so a red CI is caught before `main` moves; the Implementer sees them as `CI-COMMANDS` | `[]` |
| `health_report_path` | phase health report (in the repo) | `docs/phase_reports/{phase}_HEALTH.md` |
| `on_phase_close` | `ask` or `continue` | `ask` |
| `stop_after_phase` | stop after this phase closes | none |
| `remote.mode` | `none`, `github_private` or `github_public`; any other value fails closed at the push | `none` |
| `remote.allow_url_rewrite` | accept a remote whose address git rewrites (`url.*.insteadOf`); otherwise the push is refused, because the repository checked would not be the one that receives it | `false` |
| `post_merge_check.on_unknown` | `continue`, or `ask`: a check without a result (no run, timeout, the CI service failing) is asked about and can be run again | `continue` |
| `remote.required_after_task` | after this task is DONE, integration without the remote is refused | none (= always) |
| `remote.scanner_cmd`, `remote.scanner_found_exit`, `remote.max_blob_mb` | secret scanner (`{range}`, `{repo}` placeholders) | gitleaks, 3, 5 |
| `gh_executable` | GitHub CLI | `gh` |
| `foreign_processes` | `watch_roots`, `exe`, `python_modules`, `python_scripts` (identity rules; list other agent CLIs in `exe` to forbid them) | `exe`: `pytest`, `codex` |
| `backup` | `{enabled, config_file, required_at_start}` — checked by preflight | disabled |
| `required_preconditions` | `[{task_regex, cmd, expect_exit, why}]` run before every implementer launch of matching tasks (`{profile}` allowed in `cmd`) | `[]` |
| `provider` | `executable`, `decider_model`, `redesign_model`, `models.<role>.<complexity>`, `fallback`, `max_usd_per_session.<role>`, `accepted_auth_methods`, timeouts | Claude aliases `opus`/`sonnet`; auth `["claude.ai"]` |
| `notify_cmd` | shell command run with `$VAL_MSG` on start, question, phase close, red main, stop and crash (see operations.md) | none |
| `dry_run.declare_base` | when every mechanical check must declare what it does on the base state (`on_base`): `never`, `adopted` (contracts with `adopt_from`), `always` | adopted |
| `provider.user_memory` | let role sessions read and write the user's Claude Code auto memory for the project | false |
| `min_free_mem_mb`, `mem_wait_s` | memory that must be available before a session starts; wait before asking | 0 (off), 30 min |
| `max_answer_wait_s`, `foreign_wait_s`, `min_free_gb` | waits and disk check | 7 d, 6 h, 5 |

`provider.kind` must be `claude` (the only implemented provider). Model names are Claude Code aliases
(`opus`, `sonnet`, `haiku`, `fable`) or full names; availability depends on your plan. `max_usd_per_session`
maps to `--max-budget-usd`, a CLI estimate used only to cut a runaway session.

## Using a pinned copy instead of installing

A consumer may ship an **unmodified copy** of an identified release instead of installing the package
(this is how a project can deliver a single archive to a machine without cloning or installing the
framework):

1. Take the files from a release tag (`git archive vX.Y.Z verified_agent_loop/`), not from a working tree.
2. Store them under a directory such as `core/verified-agent-loop/verified_agent_loop/` and record, in the
   consumer's manifest, the version, the tag, the source commit and a SHA-256 list of every file.
3. At start, verify the SHA-256 list before running anything; refuse to run on a mismatch.
4. Never update the copy automatically: replacing it is a deliberate change of the consumer, with a new
   manifest and checksums.

Run it as `python3 core/verified-agent-loop/verified_agent_loop/loop.py --config <project.json> …`.

## Rules of thumb

- Keep consumer-specific code, data and history in the consumer's repository, never in this one.
- Prefer contracts with commands as acceptance checks; a criterion without a check is rejected.
- Put destructive operations behind `required_preconditions` (e.g. a verified backup) by task id.
