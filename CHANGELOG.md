# Changelog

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
