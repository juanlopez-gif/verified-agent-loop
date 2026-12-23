# Changelog

## 1.7.1 — what the hosted CI runs is run before main moves

A consumer project's `main` went red after a merge that every local check had passed: the hosted CI runs
a linter before the tests, and an unused import in a new script reached `main`. The loop repaired it on
its own (a CI task, about half an hour of red), but the controller could have seen it first.

- **`ci_commands`** (project configuration, default `[]`): `[{cmd, why, expect_exit}]`, the commands the
  hosted CI runs besides the test suite. After the Verifier's PASS the controller runs them on the
  verified commit, and again on the merged tree for any merge that changes code or lands on a moved
  `main`. A failure is a REGRESSION: the task goes back to the Implementer and `main` does not move.
  A malformed entry stops the controller at start.
- The Implementer's header names them (`CI-COMMANDS`) and its role text asks it to run them before it
  finishes.
- Closes the change proposed for pattern D26 in `docs/contract-defects.md`.

## 1.7.0 — the state of a task never runs ahead of the evidence for it

A second independent review, of 1.6.4 (`docs/review-1.6.4.md`), reproduced 27 more cases. This release
fixes 35 of its 38 findings and states the other three as limits. `loop.py` gave its mailbox and its
integration to two new modules, `mailbox.py` and `integration.py`, with no change in behaviour (the 183
tests of 1.6.4 pass on that step alone).

- **What `main` receives is what was approved.** The contract's mechanical checks run again on the
  documentation commit; scope and budget are measured again on the merge itself; `read_only_files` bind
  the Documenter; a control file is protected whether or not the commit still has it.
- **An answer is about what was asked.** "main moved" is accepted only by `continue` and only for the
  commit the question names; it is asked again about `main` as it is after a restart, and `main` is
  compared right before integrating. An override named in a question is neutralised when recorded. The
  answer file is consumed by one rename and read once; `REDESIGN` is a whole word, accepted until
  documentation.
- **No restart finishes work.** The post-merge check is owed from before DONE; a stage requires the
  records of the stages before it; a gate id is refused outside its phase and closes only its own phase;
  the generated plan is read from `main`; an unreadable `controller.json` stops the controller; the cycle
  count is saved with the end of the session.
- **Hosted CI**: `ci_github.py --workflow` names the workflows that must pass (others are not judged);
  without it the verdict waits for a stable list of runs. `post_merge_check.on_unknown: "ask"`. A stop
  point reached with `main` red exits 1.
- **Publication**: the remote is asked for its `main` (no tracking ref); an address rewritten by
  `insteadOf` is refused unless `remote.allow_url_rewrite`; `remote.mode: "github_public"`; an unknown
  mode fails closed.
- **Reports and sessions**: the Verifier's short commit id; a Documenter that is not DONE, or without its
  report; a CLI that exits non-zero after answering; a model that cannot be used is a question, not a
  cycle; one verification report per session.
- **Controller**: a timeout never equals an expected exit status; output that is not UTF-8 is kept; a
  defect exits 70 (restarted by the service; 1 is a block); every wait hears STOP within seconds; paths
  with spaces or non-ASCII characters are measured; contract fields are type-checked.
- **Catalogue**: pattern D26 (CI-only commands outside the suite) for case C22.

Upgrading: a project whose remote is reached through `insteadOf` must set `remote.allow_url_rewrite`.
A check that counts the files of the whole branch will now fail after the documentation commit.

## 1.6.4 — a short commit id is the same commit

- A role that reported its commit by an abbreviated id was refused: "documentation commit is not the head
  of <branch>" (documenter) or "branch head is not the declared commit" (implementer), because the id was
  compared as text with the full one. Seen once in the consumer project (2026-12-16, documenter, 1 of 19
  tasks; the retry reported the full id and passed). The reported id is now resolved to the full commit
  before any comparison; an id that does not resolve is refused as before.

## 1.6.3 — what reaches main is what was approved

An independent review of 1.6.2 (`docs/review-1.6.2.md`) reproduced 21 cases in which a DONE could not be
trusted: a commit that had received FAIL was published after a retry, a commit a role made on `main` rode
along with the next task, a HIGH bugfix passed without a commit. None had happened in the consumer
project (its history was audited), all were possible. This release closes 19 of the 24 findings and
states the rest as limits.

- **The merged commit is the verified one.** A documentation commit that fails re-verification no longer
  replaces the approved commit; before every merge the head is compared with the approval (`guards.py`).
- **Only the controller moves `main`.** Its position is recorded and compared after every session and
  before every task; a move is a question, not a base for the next task.
- **A commit is owed.** A task whose contract allows file changes cannot pass without a commit of its
  own. No-commit tasks are checked on `main`.
- **Renames are read at both ends**; the rules, the invariants and the plan are closed to the Documenter;
  a generated plan that is missing or invalid stops the loop; the task type and `read_only_files` apply
  to real paths; a file both allowed and read-only is rejected at issue.
- **Reports**: the Verifier's and the Implementer's report must be at the assigned path; one result per
  invariant; a contract defect claimed for another contract hash is an ordinary rejection.
- **Contract**: its bytes are read once when issued and compared with the hash at every resume; a
  contract without a task id or with a field of the wrong shape is NOT_READY, not a crash; a check that
  times out on the base state does not count as failing there; self-tests run without mechanical checks.
- **Overrides**: `OVERRIDE-DEPENDENCY` counts only when the user writes it, never inside a question.
- **Closing**: a post-merge check cut by a stop is repeated on start; a project whose last merge left
  `main` red is not closed; an aborted `required_after_task` still makes the remote mandatory; an unknown
  task status or an unreadable state file stops the loop; DONE is reached only from PUBLISHING.
- **Publication**: one push address, the one the remote is read from.
- **Sessions**: the retry after a usage limit is a loop, not a recursion (1.6.2 would have exhausted the
  stack after about five days of waiting with a fallback configured); one fallback hop per launch; the
  refused attempt is on record; a missing model is recognised by its message, not by the word "model";
  when the wait is exhausted the controller asks instead of spending cycles; preconditions run again
  before a role is relaunched.
- Changes of behaviour: all of the above reject or ask where 1.6.2 went on. `checks.dry_run` says "no
  mechanical check was seen to fail" instead of "every mechanical check already passes".
- Not changed (limits, see `docs/verification.md`): shared write access of the roles; `mandatory_tests`
  are not run by the controller; the Decider picks type and risk and may propose a gate first; waits and
  timeouts are per command; the wheel does not carry `docs/contract-defects.md`.

## 1.6.2 — a model that is out of usage falls back, and the session is on record

A plan can limit one model on its own. Until now a usage limit always meant waiting, so a role configured
for a limited model kept the loop waiting for days even though `provider.fallback` named a substitute.

- **A usage limit on a model with a fallback uses the fallback at once.** Before, `provider.fallback`
  applied only to a model the login does not have. The wait (`limit_wait_s`) now starts only when the
  fallback is limited too, or when the model has none; after a wait the configured model is tried again.
  Every later session still asks for the configured model first, so it comes back on its own.
- **Sessions run by a fallback model are on record.** Their line in `sessions.jsonl` carries
  `"wanted": "<configured model>"` next to `"model"`, and `usage` lists them (time, task, role), so they
  can be reviewed when the configured model is available again. `PROGRESS.md` has the provider's message.
- Change of behaviour: a project that maps a model in `provider.fallback` no longer waits for that
  model's limit. To keep waiting, remove the mapping.

## 1.6.1 — a task that cannot start goes back to the decider; preconditions are tested like checks

In two days one consumer project had six defective contracts. In three of them the implementer could not
be started at all: a precondition matched its own shell, another was written for a directory the
controller does not run it from, a third was true only before the first cycle. Each time the only way out
was to stop the controller and edit the task state by hand. Two more set a budget of zero for something
the same contract asked to add, and a measurement run of seven hours outlived two implementer sessions.

- **`REDESIGN <why>` as an answer.** A question about an open task that is not yet verified can be
  answered with `REDESIGN` and a reason: the task is ABORTED as a contract defect with that reason as the
  report, and the decider redesigns it. No stop, no manual edit.
- **Preconditions run when the contract is issued**, as they run before a launch (`/bin/sh`, the
  controller's home directory). One that fails is NOT_READY. `checks.py` runs them too. `pgrep -f` without
  a self-excluding pattern is rejected by lint.
- **A stale contract precondition aborts the task.** If a precondition of the contract fails before cycle
  2 or 3, it held before cycle 1 and nothing the operator does can restore it: the task goes back to the
  decider as a contract defect. Project `required_preconditions` still ask (their cause is the
  environment). Change of behaviour: before, every failed precondition was a question.
- **Waiting preconditions**: `"wait_s": N` on a precondition. It is not run at issue; before a launch the
  controller polls it every `precondition_poll_s` for up to N seconds with no session open. This is how a
  task waits for a process that outlives a session.
- **WAIT is not a failed attempt.** A WAIT decision no longer consumes one of the decider's three tries.
  New settings `decider_wait_s` (600) and `max_decider_wait_s` (43200, then the user is asked).
- **Budgets read against the contract.** The contract form given to the decider says how each budget is
  measured. Rejected at readiness: `max_new_dependencies` 0 with a dependency file in `allowed_files`
  (every added line counts), and `max_new_cli_flags` 0 when `required_changes` name an option that exists
  nowhere in `main`.
- **Decider text**: where and when preconditions run; search the tests for pinned values before fixing the
  scope of a task that changes a result or adds to a collection (not mechanical, see D22); long work is
  two tasks joined by a waiting precondition.
- The contract form no longer says that preconditions run from a worktree of the commit: they never did.
- Not done: a mechanical check for D22 (a pinned test outside the allowed files). It needs the change to
  exist; it is still found in cycle 1.

## 1.6.0 — checks proved before the contract is issued; records that survive a restart

Three contracts in a row for one feature were aborted in their first cycle. In the third the code already
existed (adopted from the second) and passed everything except one comparison that the contract's own
oracle computed wrongly; nobody had run the oracle against that code. The same day a question from the
controller was lost because the controller was restarted while it waited.

- **A check says what it does on the base state.** A mechanical check may carry `"on_base": "pass"`, or
  `"on_base": "fail"` with `"base_output"`, a regex found in its output there: the reason it fails before
  the task is done. The dry run compares. A check that passes or fails against its declaration, or fails
  for another reason, makes the contract NOT_READY before any implementer session. `dry_run.declare_base`
  says when the declaration is mandatory: `adopted` (default: for a contract with `adopt_from`, where the
  code exists and the check can be run against it), `always` or `never`.
- **`check_self_tests`** (contract, optional): commands that prove the checks themselves, such as the
  oracle rejecting an input altered on purpose. Run on the base state; a wrong exit code is NOT_READY.
- **The decider gets the known defect patterns.** The pattern table of `docs/contract-defects.md` is
  extracted to `<state_dir>/CONTRACT_CHECKLIST.md` and named in the decider's file list.
- **The controller records contract defects itself**: `<state_dir>/contract_defects.jsonl`, one line per
  defect reported (task, cycle, reason, report, commit) and one per redesign that followed. `status`
  prints the count; the decider is given the file.
- **A pending question survives a restart.** The question and the count of consecutive aborts are kept in
  `<state_dir>/controller.json`. A controller that starts with a question pending asks it again, and an
  answer written while it was down is used. Before, the question was dropped and the answer deleted.
  Change of behaviour: restarting no longer counts as an answer. A controller that stopped on a question
  (push rejected, precondition failed) asks it again after the cause is fixed; answer `continue`.
- **Usage**: every session is recorded in `<state_dir>/sessions.jsonl` (task, role, model, tokens,
  estimated cost, duration); `loop.py usage [--days N]` adds them up per role and model and lists the most
  expensive tasks.
- **`STOP_AFTER_TASK`** (mailbox): stop when no task is open, so that nothing is cut. `STOP` still stops
  after the running session.
- Fixed: after a NOT_READY, the next message to the decider about an aborted task named "Task None".
- `loop.py` is 1056 lines; the stated limit moves from 1000 to 1100. The new records live in `records.py`.

## 1.5.2 — role sessions do not share the user's memory

- Role sessions are started with Claude Code's auto memory disabled (`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`).
  Before, a session launched in the project's repository loaded and wrote the same per-project notes as
  the user's interactive sessions there: roles followed notes written for the user's own assistant (one
  committed and pushed to another repository in the middle of a task) and added notes of their own.
  Project rules and `CLAUDE.md` are still loaded. `provider.user_memory: true` restores the old behaviour.

## 1.5.1 — a usage-limit wait is announced

- When a session hits the provider's usage limit the controller notifies once (`notify_cmd`), with the
  provider's own message, which carries the reset time, and `LAST_STATUS.txt` shows the wait. Before, the
  loop waited in silence for `max_limit_wait_s` and only then asked. For a weekly limit set
  `provider.max_limit_wait_s` above seven days so the loop resumes by itself when the limit resets.

## 1.5.0 — operating the loop unattended

A controller started from an editor's terminal was killed with the editor by the kernel's out-of-memory
handling and stayed down for eight hours with nobody told. Nothing here changes contracts or verification.

- **Service** (`service.py`, Linux): installs the controller as a systemd user service with its own process
  group. A crash or a kill is restarted after two minutes, at most five times an hour; the controller's own
  exits (0–3) are not. Never enabled at boot.
- **Notifications**: `notify_cmd` now also runs when the controller starts, stops, crashes, closes a phase
  or finds main red, not only when it asks. The message carries the project name. A failing command is
  logged and never stops the loop. `{profile}` and `{core}` are expanded in it.
- **Notifications through GitHub**: `notify_github.py` plus `templates/notify.workflow.yml`. A workflow
  comments on an issue as the Actions bot and mentions the owner, so GitHub notifies by e-mail and in the
  mobile app (a comment made with your own login would not).
- **Live status**: `LAST_STATUS.txt` names the running session; `status` says whether a controller is
  running. Before, the file kept the text of the last stop while the loop was working.
- **Memory**: `min_free_mem_mb` (default 0 = off). Before each session the controller waits while less
  memory is available (`mem_wait_s`, default 30 min) and then asks. Preflight reports it. Skipped where the
  system does not report available memory.

## 1.4.1 — the validation command reports a missing mechanical check without a dry run

- `checks.py <contract.json>` (no `--dry-run`) now also reports a BUGFIX or FEATURE that has no mechanical
  check at all. Before, only `--dry-run` and the controller said so, which cost the Decision Maker one
  rejected contract. No change to what the controller accepts.

## 1.4.0 — the contract is tested before the Implementer starts

Closes the open patterns of `docs/contract-defects.md` (D2–D12). Every new rejection is a NOT_READY that
returns to the Decision Maker and costs no implementation attempt.

- New module `checks.py`:
  - lint of `preconditions` and `mechanical_checks`: unparseable commands and forced exit statuses
    (`|| true`, `; exit 0`) are rejected (D2, D3); a path both allowed and forbidden is rejected (D4);
  - dry run: every mechanical check runs once on the base state before cycle 1 and is recorded in
    `tasks/<id>/dry_run.json`; a check that cannot run is rejected; BUGFIX and FEATURE need at least one
    check that fails on the base state (D3, D5, D7). Settings under `dry_run`;
  - `adopt_from`: a redesigned task continues from the last commit of an aborted one; the adopted commit
    is measured against the new scope and budget first (D6, D8);
  - `post_merge_check`: optional command after each merge; a red result writes `control/MAIN_RED.md`,
    makes repairing main the next task and keeps the phase gate closed (D12). `ci_github.py` waits for
    the GitHub Actions runs of the merge commit;
  - the same validation as a command for the Decision Maker:
    `checks.py --config <project.json> <contract.json> [--dry-run]` (D11).
- Every Decider prompt now carries the enforced contract form, generated from the validator's constants,
  and the validation command (D11).
- `documenter_owned_docs`: documents a contract cannot forbid to the Documenter (D9).
- Mechanical checks may be given for any task type (they already ran after PASS; now documented).
- `loop.py`: scope and budget measurement moved to `checks.py`; the controller is back under 1000 lines.
- Role texts: Decider (test the contract, budget rule, exact comparisons, adoption, red main),
  Implementer (`ADOPT-COMMIT`, `DRY-RUN`).
- Template and examples: the example BUGFIX and FEATURE carry a mechanical check that fails on the base.
- Tests: `tests/test_contract_checks.py` (17).
- Behaviour change for existing projects: a BUGFIX or FEATURE contract without a mechanical check that
  fails on the base state is now NOT_READY. Set `dry_run.require_failing_check_for` to `[]` to keep the
  old behaviour.
- Still not checked mechanically: the free-text `check` of each acceptance criterion, a criterion that
  conflicts with a non-goal, and an exact comparison that only breaks on the final tree (D4, D5, D10 in
  part). These remain instructions, backed by `CONTRACT_DEFECT` in the first cycle.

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
