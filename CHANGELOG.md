# Changelog

## 1.3.2 — documentation only

- `docs/contract-defects.md` no longer names tasks of the consumer project (the core must not reference
  any consumer). No code change since 1.3.1.

## 1.3.1 — a phase gate cannot be made impossible by its own contract

- Fix: a gate contract that listed the health-report folder under `forbidden_paths` could never close:
  the controller requires that report from the gate's Documenter and then rejected it as out of scope.
  The health report of the phase is now the Documenter's own in a gate task, like the findings file.
  Outside a gate the path still obeys `forbidden_paths`.
- New: when a documentation commit is refused, the next Documenter session receives the reason as
  `PREVIOUS-REJECTION`. Before, the retry got the same prompt and repeated the same commit.
- Documenter role text: leave the changelog and state document alone when the contract forbids them.
- Tests: three regressions in `tests/test_cycle.py`. Case C5 added to `docs/contract-defects.md`.

## 1.3.0 — a defective contract goes back to the decider at once

- New: the Implementer may return `status: CONTRACT_DEFECT` (with a reason) when the contract cannot be
  met as written whatever the implementation. The controller aborts the task in that cycle
  (`abort_cause: CONTRACT_DEFECT`, report `tasks/<id>/contract_defect.md`) and the next Decider prompt names
  the task and the report. Before, the same contract was handed to three Implementers in a row before the
  redesign. The redesign still needs a new task_id and "two aborts in a row" still asks the user.
- A `CONTRACT_DEFECT` without a reason is an ordinary rejection and consumes the cycle.
- The redesign prompt now always names the aborted task and where its reports are.
- Role texts: Implementer (when the status applies and when it does not), Decider (verify the claim,
  correct without weakening, run the checks it writes).
- Tests: two regressions in `tests/test_cycle.py`. Closes the known limitation noted under 1.2.1.
- Not checked mechanically: that the defect claim is true. The Decider judges it.

## 1.2.2 — the findings file is governed by its own rule only

- Fix: a contract that listed the findings file under `forbidden_paths` (deciders do this to keep the
  Implementer away) still blocked the Documenter after 1.2.1. The findings file is now exempt from
  `forbidden_paths` for the Documenter; nobody else may touch it. Other documentation under a forbidden
  path is still rejected.
- Documenter role text and `docs/verification.md` updated; regression test replaced accordingly.

## 1.2.1 — documenter may update the findings file

- Fix: the final content check of the documentation step rejected any change to `findings_file`, although
  the Documenter role is instructed to record new findings there. Every task with a new finding stopped
  with "documentation commit brings content outside the contract". The findings file is now accepted from
  the Documenter when it is genuine documentation outside the contract's `forbidden_paths`; it is still
  rejected in the implementation and in a verified implementation commit.
- Tests: two regressions in `tests/test_cycle.py`.
- Known limitation (not changed): an Implementer that finds a defective oracle cannot send the contract
  back to the Decider within the same task; the task ends ABORTED and must be redesigned under a new id.

## 1.2.0 — first release as `verified-agent-loop`

Fresh history. Derived from the private prototype `agentcycle` 1.1.0 (not included).

Fixed (regressions in `tests/test_cycle.py`, class `Revision110`):
- Documentation exemption could bypass `forbidden_paths` and code controls: a file is documentation
  only if it matches `doc_globs` and not `code_globs`; `forbidden_paths` and the findings-file rule apply
  to every changed file, documentation included; DOCUMENTATION contracts cannot list code paths.
- Authentication check now requires `claude auth status` to exit 0 and report `loggedIn: true`; a missing
  or contradictory field is rejected (zero model calls).
- Preflight model probes, the authentication check and every role session use one session context
  (repository working directory, environment without API-billing variables).

Changed:
- Package `verified_agent_loop` with `pyproject.toml` (console scripts `verified-agent-loop`,
  `verified-agent-loop-backup`); templates and `VERSION` inside the package.
- Environment markers `VAL_RUN_ID`, `VAL_PROJECT`, `VAL_MSG`; prompt header `VAL-ROLE`.
- Backup tool refuses a configuration that still has template placeholders (never connects).
- Unimplemented providers are reported as such.

Added:
- Main example `examples/textstats` (text-processing utility) and a generic `examples/run_demo.py`.
- Documentation set (`docs/architecture.md`, `task-contracts.md`, `verification.md`,
  `adopting-a-project.md`, `operations.md`, `ssh-backups.md`, `troubleshooting.md`).
- CI workflow and `scripts/acceptance_clean_clone.sh`.
- Tests: examples on an unmodified core, documented invalid contracts, documentation links.
