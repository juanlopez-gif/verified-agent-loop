# Task contracts

A task contract is the JSON document the Decision Maker writes for one task. The controller validates
it before anything is implemented, stores it as `tasks/<id>/contract.v<revision>.json` with its SHA-256,
and every later report must quote that hash **[Checked]**. Legend: [architecture.md](architecture.md#architecture).

Reference example (valid): [`examples/textstats/contract.json`](../examples/textstats/contract.json).
Template: `verified_agent_loop/templates/contract.example.json`.

## Schema (version 1)

Unknown `contract_schema_version` values are rejected **[Checked]**. Required fields **[Checked]**:

| Field | Content |
|---|---|
| `task_id`, `title`, `phase`, `stage` | identity; the branch is `task/<task_id>-…` |
| `task_type` | closed list, see below |
| `risk_level` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` (consequences of a wrong change) |
| `complexity` | `routine`, `hard`, `critical` (only selects models) |
| `reversible` | boolean |
| `revision`, `revision_reason` | a new revision needs a reason; criteria change only through revisions |
| `depends_on`, `blocks` | task ids |
| `readiness` | Definition of Ready items, each `{status: MET \| NOT_APPLICABLE, evidence}` |
| `problem` | `description`, `evidence[]`, `current_behavior`, `desired_behavior` |
| `scope` | `allowed_files`, `read_only_files`, `forbidden_paths` (+ `discovery_justification` if `allowed_files` is empty) |
| `affected_invariants` | ids from the project's invariants file (+ `invariants_justification` for HIGH/CRITICAL with none) |
| `required_changes`, `non_goals` | lists |
| `acceptance_criteria` | `[{id, statement, check}]` — every criterion has a concrete check |
| `mandatory_tests`, `adversarial_cases`, `regression_requirements` | lists |
| `complexity_budget` | `max_files_changed`, `max_new_dependencies`, `max_new_cli_flags`, `max_new_config_fields`, `max_net_loc` |
| `resource_limits` | `max_cycles` (1–3), `wall_clock_s`, `solver_seconds` |
| `stop_conditions`, `deliverables` | lists |
| `recovery` | `on_interruption`, `rollback` |
| `preconditions` (optional) | `[{cmd, expect_exit, wait_s?}]` run by the controller with `/bin/sh` from its home directory (not the repository): once when the contract is issued (a failure is NOT_READY) and before every implementer launch. With `wait_s` it is not run at issue and is polled for up to that many seconds before it counts as failed: the way to wait for an external process that outlives a session |
| `check_self_tests` | optional `[{cmd, expect_exit}]` that prove the checks themselves (an oracle accepts a correct case, rejects one altered on purpose); run once on the base state, a wrong exit code is NOT_READY |
| `mechanical_checks` | `[{cmd, expect_exit, on_base?, base_output?}]` run by the controller with `/bin/sh` from a clean worktree: once on the base state before the implementer starts (dry run) and again on the verified commit. Required for OPERATIONS; for BUGFIX and FEATURE at least one must fail on the base state (configurable) |
| `adopt_from` (optional) | id of an ABORTED task whose last commit this task continues from |

Validate a contract exactly as the controller will, before returning it:
`python3 verified_agent_loop/checks.py --config <project.json> <contract.json> [--dry-run]`.
See [verification.md](verification.md#the-contract-is-tested-before-the-implementer-starts).

## Task types and their extra fields **[Checked]**

| Type | Extra requirement |
|---|---|
| BUGFIX | `bugfix.reproduction` and `bugfix.regression_test` (or `no_test_justification`); readiness `problem_reproduced: MET` |
| FEATURE | at least one negative or edge case |
| REFACTOR | `behavior_equivalence.method` |
| CLEANUP | `preservation.unique_material_check` |
| PERFORMANCE, SCIENTIFIC | `protocol{frozen_config, seeds, budget, metric}` (+ `hypothesis` for SCIENTIFIC); `problem_reproduced: MET` |
| DOCUMENTATION | every path in scope is documentation: matches `doc_globs` and does **not** match `code_globs` |
| OPERATIONS | `mechanical_checks [{cmd, expect_exit}]` run by the controller; **no code paths in scope** |
| ROLLBACK | `regression{introduced_by (a DONE task), discovered_by, affected_behavior}` |

## Risk

Risk is independent of complexity **[Checked]**.

- **HIGH / CRITICAL** tasks that change the repository: the controller itself runs the project's
  `full_test_command` on the verified commit and on the merged tree; a project without one cannot accept
  such tasks **[Checked]**.
- **CRITICAL** additionally needs `critical_controls{independent_evidence, backup_precondition,
  fresh_environment}` (`"NOT_APPLICABLE: <reason>"` allowed); a backup precondition that applies must be
  backed by executable `preconditions` **[Checked]**; the critical Verifier model is used **[Checked]**.
- Changing an expected optimum, a validator or an accepted benchmark is CRITICAL and needs evidence
  independent of the new implementation **[Instructed]**.

## Dependencies

`depends_on` tasks must be DONE before a task is ready **[Checked]**. The only override is a line
`OVERRIDE-DEPENDENCY: <task>` written by the user in `control/INSTRUCTIONS.md` **[Checked]**: on a line of
its own or as the answer to a question. The text of a question never grants it.

## Evidence

Readiness items and `problem.evidence` are short, checkable statements: a command and what it shows, a
file and line, a log path. A bare `true` is rejected **[Checked]**; whether the evidence is *true* is
judged by the Verifier **[Instructed]** — the controller cannot run arbitrary evidence **[Limitation]**,
except preconditions, mechanical checks and the full test command, which it runs itself **[Checked]**.

## Definition of Ready

Readiness items: `problem_reproduced`, `evidence_available`, `scope_bounded`, `acceptance_measurable`,
`mandatory_tests_defined`, `dependencies_satisfied`, `oracle_defined`. A contract that fails validation
is **NOT_READY**: it returns to the Decision Maker with the reasons and does not consume an
implementation attempt; three NOT_READY proposals in a row ask the user **[Checked]**.

## Definition of Done (judged by the Verifier **[Instructed]**; controller checks noted)

| Type | Done when |
|---|---|
| BUGFIX | reproduced before the fix; regression test fails before and passes after; affected tests pass |
| FEATURE | behaviour implemented and tested, including a negative or edge case; other behaviour preserved |
| REFACTOR | behaviour before == after; no undeclared API change |
| CLEANUP | target proven unused or regenerable; unique material preserved; behaviour unchanged |
| PERFORMANCE | correctness preserved; frozen benchmark; before/after recorded and reproducible |
| SCIENTIFIC | design implemented; inputs, versions, seeds recorded; result POSITIVE, NEGATIVE or INCONCLUSIVE — all valid |
| DOCUMENTATION | matches verified behaviour; no unsupported claims |
| OPERATIONS | the controller's `mechanical_checks` pass **[Checked]** |
| ROLLBACK | regression attributed; reverted or repaired; capability restored |

For every type, DONE also requires **[Checked]**: a PASS on the declared commit, every affected
invariant reported PASS, scope and budget respected by the final content, integration on `main`, and
publication when the project requires a remote.

## Generated plans

With `plan.source = "generated"` the first phase turns a product brief into `PLAN.json`
(requirements with **literal** quotes from the brief, assumptions, phases). The controller rejects
non-literal quotes and uncovered requirements, and the last phase gate must cover every requirement
**[Checked]**. See `examples/minimal/`.

## Examples

### Valid

`examples/textstats/contract.json` (BUGFIX, LOW) validates with no error; `tests/test_examples.py`
checks it **[Checked]**.

### Invalid

Each case below is the valid textstats contract with one change. The expected first error is the
controller's actual message; `tests/test_docs_examples.py` replays every case from
[`docs/contracts/invalid_cases.json`](contracts/invalid_cases.json) **[Checked]**.

| Case | Change | Why it is rejected | Controller message (first error) |
|---|---|---|---|
| `readiness_bare_boolean` | `"problem_reproduced": true` | readiness needs status and evidence | `readiness.problem_reproduced must be {status: MET\|NOT_APPLICABLE, evidence: <text>}` |
| `bugfix_not_reproduced` | `problem_reproduced` → `NOT_APPLICABLE` | a BUGFIX must be reproduced | `BUGFIX requires readiness.problem_reproduced MET with evidence` |
| `bugfix_without_reproduction` | `"bugfix": null` | reproduction and regression test required | `BUGFIX needs bugfix.reproduction and bugfix.regression_test (or no_test_justification)` |
| `operations_touching_code` | type `OPERATIONS`, same scope | operations cannot bypass code review | `OPERATIONS cannot change code …` |
| `documentation_with_code_under_doc_glob` | type `DOCUMENTATION`, scope `docs/tool.py` | code classification wins over doc globs | `DOCUMENTATION may only touch documentation; non-doc paths in scope: ['docs/tool.py']` |
| `criterion_without_check` | criterion without `check` | criteria must be measurable | `acceptance_criteria[0] needs id, statement and a concrete check` |
| `too_many_cycles` | `max_cycles: 5` | at most three cycles | `resource_limits.max_cycles must be 1..3` |
| `critical_without_controls` | `risk_level: CRITICAL` | critical controls required | `CRITICAL needs critical_controls…` |
| `unknown_type` | `task_type: HOTFIX` | closed list | `task_type 'HOTFIX' not in (…)` |
| `unknown_invariant` | `affected_invariants: ["INV-999"]` | must exist in the invariants file | `affected_invariants not in the invariants file: ['INV-999']` |

### Reports

Role reports are JSON objects with `report_schema_version: 1` and the contract hash; their schemas are
`REPORT_SCHEMAS` in `verified_agent_loop/contract.py`, passed to the CLI with `--json-schema` and
validated again locally **[Checked]**.
