# Contract defects: case log and what the framework should learn

A *contract defect* is a task that could not finish because of how its contract was written, not because
of the implementation. Every case observed in a consumer project is recorded here, in the same format, so
that the framework (role texts, readiness checks, controller) can be changed on evidence.

Rules for this file:
- One entry per aborted or blocked task whose cause was the contract. Add the entry when it happens.
- Describe the defect in general terms; quote the defective fragment only as far as needed. No
  credentials, hosts, private paths, task ids or data from the consumer project: the consumer keeps its
  own table from case number to task.
- Each entry names a *pattern*. A new pattern gets a row in the table of proposed changes.
- A proposed change moves to "Done" with the version that implemented it.

## Patterns and proposed framework changes

| # | Pattern | Seen in | Proposed change | State |
|---|---|---|---|---|
| D1 | The same defective contract is handed to every implementation cycle before the redesign | C1, C2, C3, C4 | Implementer status `CONTRACT_DEFECT`: abort in that cycle and name the report to the Decider | Done in 1.3.0 |
| D2 | A `check` cannot run as written (shell or tool usage error), so it fails whatever the state | C1 | Definition of Ready: reject checks that fail `bash -n`; treat exit 126/127 and usage errors of a check as "check defect", not as an implementation failure | Done in 1.4.0: lint with `/bin/sh -n`; the dry run rejects a check that cannot run (exit 126, command not installed) |
| D3 | A `check` passes whatever the state (ends in `; exit 0`, `|| true`, or tests nothing in the place it runs) | C1, C2 | Definition of Ready: reject checks whose exit status is forced; Decider text: say what makes each check fail | Done in 1.4.0: forced exit status rejected by lint; for the configured task types at least one check must fail on the base state |
| D4 | A criterion needs something the same contract forbids (a non-goal, a forbidden path, a frozen environment) | C2 | Decider text: for each criterion, list what must change for it to pass and confirm the contract allows it | Partly done in 1.4.0: a path both allowed and forbidden is rejected; a criterion that conflicts with a non-goal or a frozen environment is still instruction only |
| D5 | An exact-equality oracle ignores files that the required procedure itself generates | C3 | Decider text: run the check against the real state before issuing the contract | Partly done in 1.4.0: mechanical checks are run on the base state before cycle 1; an exact comparison that only breaks on the final tree is still instruction only (then caught by D1 in cycle 1) |
| D6 | Finished, correct work is discarded with the aborted task and must be redone under the new id | C3 | Let a redesigned task adopt the aborted task's branch when the scope is identical | Done in 1.4.0: contract field `adopt_from` |
| D7 | Nobody tests the contract before the Implementer starts | C1, C2, C3, C4 | Optional "contract dry run" step: the controller runs every check once before cycle 1 and records which already pass, fail, or cannot run | Done in 1.4.0: dry run before cycle 1, recorded in `dry_run.json`; covers `mechanical_checks`, not the free-text `check` of each criterion |
| D8 | The complexity budget is written without knowing how the controller measures it (merge-base of `main` and the branch, so an adopted merge counts in full) | C4 | Show the measurement rule in the contract template and Decider text; at readiness, warn when a budget of 0 meets a task whose goal is to bring existing commits in | Done in 1.4.0: rule in the Decider text; a contract whose budget or scope the adopted commit already breaks is rejected with the measured values |
| D9 | The contract forbids a file that the controller or the role text requires from another role (health report, changelog) | C5 | Health report owned by the gate's Documenter; retry reason passed to the Documenter. Still open: reject at readiness a contract whose `forbidden_paths` cover a controller-required file | Done in 1.4.0: project setting `documenter_owned_docs`, exempt from `forbidden_paths` for the Documenter like the health report (1.3.1) |
| D10 | An oracle requires a recorded identity hash (e.g. a plan hash) to equal one recomputed on the final tree, but the hash covers the files the task must commit after recording it (the results file itself, the report), so equality needs a hash fixed point | C6 | Decider text: for each hash compared across commits, state what it covers and confirm that nothing the task writes after the measurement is inside it; contract dry run (D7) on a tree that already contains a placeholder results file | Instruction only in 1.4.0 (Decider text names the fixed-point case); when missed it costs one cycle (D1) |
| D11 | The Decider writes a contract that the readiness check rejects for its form (a value outside a closed list, a field with the wrong shape, a block that the task type requires and is missing). Seen five times in two days, twice for the same field. Not an abort: the controller rejects it and the Decider corrects it in a second session | — (readiness rejections, no case) | Put the closed lists and the shape of every field in the Decider role text or the contract template; let the Decider validate its contract with a command before returning it | Done in 1.4.0: the enforced form is generated from the validator into every Decider prompt; `checks.py` validates a contract file on request |
| D12 | The regression command of the contract runs in a local environment that does not match a clean install (the consumer reported an outdated installed copy of the package being imported by subprocess tests), so the local gate passes while the hosted CI fails; several tasks were closed before anyone looked at the CI | — (found by the Decider, no abort) | Preflight check that the importable package is the checkout under test; optional controller step that reads the CI result of `main` after each merge and blocks the next task when it is red | Done in 1.4.0: `post_merge_check` (with `ci_github.py` for GitHub Actions) marks main red, makes its repair the next task and keeps the phase gate closed. The preflight check that the importable package is the checkout stays with the consumer (`required_preconditions`) |
| D13 | A new oracle encodes a convention (an identifier format, a naming rule) that contradicts a validator already in the tree, and that validator sits in a path the contract forbids. Both must pass, so no implementation can | C7 | Decider text: before writing an oracle, read the existing validators that the acceptance criteria also call and reuse their conventions. The dry run cannot see this: the check fails on the base as it should. Open |
| D14 | The desired behaviour states a guarantee for every case ("always ends in a valid safe state") that the domain cannot give in some reachable case, and names no outcome for that case | C8 | Decider text: for every "always" in a contract, name the case where it cannot hold and what the system must report then. Found only by running real scenarios. Open |
| D15 | The oracle builds its own test data by editing a valid artefact and forgets a derived field (a digest, a signature), so the existing validator rejects the data before the behaviour under test is reached | C9 | Decider text: an oracle that edits an artefact must rebuild it with the project's own writer, or show that its control case passes on the base. A dry run of the control case alone would catch it. Open |
| D16 | An oracle check is false on the base state even where the new feature cannot matter: a helper looks for an event name the system never emits, or a scenario cannot finish within the instance's limits under the existing behaviour. The dry run cannot see it because the whole oracle is expected to fail on the base | C11, C12 | Decider text: run each control case of the oracle (runs where the feature has no effect, the same scenario without the feature) on the base and confirm it passes before issuing the contract. Could be made a contract field (`control_checks`, PASS on base) checked by the dry run. Open |
| D17 | The contract prescribes an existing component as the mechanism for a new behaviour (here a safety check written for another purpose) and the component's built-in assumption makes the acceptance criterion false even in the control case (no disturbance). Nobody ran the prescribed mechanism against the oracle's control case before issuing the contract | C13 | Decider text: when the contract fixes *how* (a named function or check), prototype that mechanism on the oracle's control case first, or state only the property it must guarantee and let the oracle judge. Open |
| D18 | A redesign keeps an oracle's completion target (most disturbed runs must finish) and adds a safety property (never start an atomic move that relies on another agent leaving a place in time) without checking that the oracle's own test data admits both. A structural property of the data (here a cycle in the order in which agents must occupy shared places) makes the two contradict for every implementation | C14 | Decider text: when a contract adds a safety property next to a completion target, check on the oracle's data that at least one schedule satisfies both (for ordering properties, look for a cycle in the required precedences), or name the honest outcome for data that admits none. Open |
| D19 | An oracle compares orderings after sorting by (start time, identifier). A zero-length action that shares its start with another action is placed by the identifier, not by its physical order, so any delay applied to it changes the computed order although the real order is kept. The code the task adopted existed, and the oracle was never run against it | C15 | Order by (start, end, identifier), or check that every pair strictly ordered in the reference stays ordered. Run the oracle on the adopted code before issuing the contract | Done in 1.6.0: with `adopt_from` every mechanical check declares what it does on the adopted commit (`on_base`, `base_output`) and the dry run rejects a check that behaves otherwise |
| D20 | The complexity budget forbids something the same contract requires: the budget says no new command-line option, while a required change and a mechanical check both need a new script to accept one. The controller's budget check rejects every correct implementation | C16 | Decider text and checklist: after writing the checks, read each budget line against the required changes and the check commands (every option a check passes to a new file is a new option). At readiness, warn when a zero budget meets a check command that passes an option to a file that does not exist on the base | Done in 1.6.1: how each budget is measured is in the contract form given to the Decider; a zero `max_new_dependencies` with a dependency file in `allowed_files` is rejected, and so is a zero `max_new_cli_flags` when `required_changes` name an option that exists nowhere in `main` |
| D21 | A precondition checks that no process is running with `pgrep -f <name>`. The controller runs the precondition as a shell command line that contains `<name>`, so the check always finds its own shell and can never pass. The contract cannot be changed while the task is open and the controller only offers to retry, so the task can neither start nor go back to the Decider | C17 | Decider text and checklist: run every precondition once, as written, before issuing; never match a process by a pattern that the check's own command line contains (`pgrep -f "[n]ame"`, or a PID file). Core: run the preconditions in the dry run and reject a contract whose precondition fails there for a reason the Implementer cannot change; let the operator answer a failed precondition with a word that aborts the task for redesign | Done in 1.6.1: preconditions are run when the contract is issued, as the controller runs them; `pgrep -f` without a self-excluding pattern is rejected by lint; the operator answers `REDESIGN <why>` |
| D22 | The full suite must pass and existing tests may not change, but an existing test pins a value the task changes on purpose (a final status, the size of a collection the task adds to). No implementation can satisfy both | C18, C21, C24 | Decider text and checklist: when a task changes an observable result or adds members to something tests enumerate, search the tests for the old value or total before fixing the scope, put those test files in `allowed_files` and state the expected new value. Not mechanical: the conflict only exists once the change does (then caught by D1 in cycle 1) | Partly done in 1.6.1: instruction and checklist only |
| D23 | A precondition is written for another working directory: relative paths and `git` without a repository argument. The controller runs preconditions from its home directory, so the command fails although every fact it checks is true | C19 | Tell the Decider where preconditions run; run them when the contract is issued | Done in 1.6.1: stated in the contract form; a precondition that fails at issue is NOT_READY |
| D24 | A precondition is true only before the first cycle (for example: the file this task creates does not exist). Preconditions run before every implementer launch, so cycle 2 can never start. The run at issue cannot see it | C20 | Abort the task as a contract defect when a contract precondition that held before cycle 1 fails before a later cycle; Decider text | Done in 1.6.1 |
| D25 | A task depends on an external process that outlives an implementer session (a measurement run of several hours). The session ends BLOCKED, the task is aborted after its cycles, and each correct WAIT of the Decider is counted as a failed attempt to produce a contract | C17 (related) | A precondition that waits (`wait_s`): one task launches the process detached and records its PID, the next waits for it through the controller, with no session open; WAIT decisions are not attempts | Done in 1.6.1 |
| D26 | A task changes what a validator accepts, and its contract and inventory are built from the test suite. The hosted CI also runs commands that are not tests (it installs the package and runs demo data by path); they still use data the new rule rejects. The suite, the mechanical checks and the Verifier pass, and main is red after the merge | C22 | Decider text and checklist: when a task changes what a validator accepts, search the CI workflow and the scripts for every consumer of the affected data, not only the tests; a project can declare its CI-only commands as a mechanical check | Done in 1.7.1: `ci_commands` in the project configuration, run by the controller before `main` moves |
| D27 | The Decider's readiness evidence states a property of existing code or data (here: the unit of a recorded timestamp) without checking it, and the contract makes that code read-only. The criterion built on the false property cannot be met by any implementation | C25 | Decider text: every factual claim in the readiness evidence about existing code names the file and line it was read from, and is checked against a real run when it concerns units, determinism or provenance of a value; a field whose unit matters to an oracle is quoted from its producer | Open |

## Cases

### C1 — operations task, first task of a clean-up phase (2026-12-03)
- Task: the first operations task (OPERATIONS / CRITICAL). Result: ABORTED after 3 cycles; redone as a new id, DONE.
- Defect 1 (D2): a check piped `git rev-list --objects` into `git cat-file --batch-check='%(objectsize)'`
  without separating the object name (`%(rest)` or `cut`), so every line printed `missing` and `test`
  ended with "too many arguments" (exit 2). The real state met the criterion.
- Defect 2 (D3): another check passed vacuously when run outside a repository.
- Cost: three implementer sessions; the user had to answer, because the task gated the remote. The
  profile's `remote.required_after_task` named the aborted id and had to be edited by hand.
- Extra lesson: a config key that names a task id breaks when that task is redesigned under a new id.

### C2 — merge task (2026-12-04)
- Task: a merge task (BUGFIX / CRITICAL). Result: ABORTED after 3 cycles in 4 minutes; redesigned by the
  Decider without help as a second task.
- Defect (D4): a criterion required the full suite to pass with the shared virtual environment, while the
  contract listed changing that environment as a non-goal. Three new tests imported the installed package,
  which was older than the merged code, so they could only pass after re-installing.
- Also (D3): the check of that criterion ended in `; exit 0`, so mechanically it could never fail; the
  Implementer reported the real result instead of relying on it.

### C3 — redesign of C2 (2026-12-04)
- Task: a second task (BUGFIX / CRITICAL). Result: ABORTED after 3 cycles; the controller asked the user
  ("two tasks aborted in a row"). Redesign requested with only the defective term corrected.
- Defect (D5): the check compared the installed package with the source tree using `diff -rq`; the
  non-editable installation that the same contract required always adds a generated build-manifest file,
  so the diff could never be empty. Everything else passed (full suite, acceptance gate, oracle).
- Correction asked of the Decider: exclude exactly that generated file and add an equality check of the
  build identity, so the criterion is not weaker than before.
- Cost (D6): the complete, correct implementation of cycle 1 could not be accepted.

### C4 — second redesign of C2 (2026-12-04)
- Task: the third contract for the same merge (BUGFIX / CRITICAL). Result: one mechanical FAIL (budget), then two BLOCKED cycles and
  ABORTED; redesigned by the Decider without help as a fourth task, DONE.
- Defect (D8): `complexity_budget` set `max_new_dependencies: 0` and `max_new_cli_flags: 0`, while the
  task had to carry an existing merge unchanged. The controller measures from the merge-base with `main`,
  so the merge counted as 31 new dependencies and 18 new CLI flags. The criteria and the budget could not
  both hold.
- Note: the first cycle was rejected by the controller's own budget check, not by the Implementer; with
  1.3.0 the Implementer could have reported the defect in cycle 2 instead of repeating it in cycle 3.
- Running total for this merge: four contracts (C2, C3, C4 and the one that passed) for one piece of work.

### C5 — phase gate (2026-12-04)
- Task: a phase gate (OPERATIONS / CRITICAL). Result: implementation verified PASS, then the documentation
  commit was refused and the controller asked the user. Not aborted.
- Defect (D9): to keep the Implementer away, the contract listed `docs/phase_reports/**` and
  `CHANGELOG.md` under `forbidden_paths`. The controller requires the health report in that folder from
  the gate's Documenter, and the Documenter role text asks for a changelog entry, so no documentation
  commit could pass.
- Second problem, in the framework: a retried Documenter got the same prompt with no reason, so it would
  have repeated the same commit for ever.
- Resolution: framework 1.3.1 (health report owned by the gate's Documenter; rejection reason passed on).
  The changelog stays forbidden for this task, as the contract says.

### C6 — experimental ablation with a frozen decision rule (2026-12-04)
- Task: a performance ablation (PERFORMANCE / HIGH). Result: CONTRACT_DEFECT reported by the Implementer in
  cycle 1; every other check of the oracle passed.
- Defect (D10): one oracle check re-ran the default command on the final tree and required the plan hash to
  equal the one recorded in the committed results manifest. The plan hash includes a code-snapshot field
  that hashes every file of the checkout, including the results manifest (which stores the plan hash) and
  the task report (which must quote the oracle output). Measured: the snapshot changes when the manifest is
  added and again when one byte of it changes. The makespans matched; only the hash could never match.
- Correction proposed: compare the plan hash without the code-snapshot field (or compare makespan plus a
  hash of the logical plan that excludes provenance fields), or restrict the snapshot to the code paths
  that the identity is meant to cover.
- Cost: one implementer cycle; the campaign (24 runs) is reusable if the redesign keeps the measured commit.

### C7 — executing an optimised plan in the simulator (2026-12-04)
- Task: a feature (FEATURE / HIGH), first contract written under 1.4.1. Result: CONTRACT_DEFECT reported by
  the Implementer in cycle 1, three minutes after starting. The dry run had accepted the contract (its one
  mechanical check failed on the base, as required).
- Defect (D13): the oracle script required the start event of each empty move to carry the identifier
  `timeline/<row id>`. The existing execution validator, which the same criterion also calls and which is in
  a forbidden path, requires the set of those identifiers to equal the row ids without a prefix. With the
  prefix the validator rejects the execution; without it the oracle does. Measured by the Implementer with a
  minimal script on a real plan.
- Correction proposed by the Implementer: key the oracle by the row id (the prefixed form belongs to the
  segments, not to the action), and allow checkpoints only with at most one active move.
- Cost: one short implementer cycle. No repository change. The redesign was interrupted by an unrelated
  machine incident and resumed eight hours later.
- What 1.4.x did and did not do: the early report (D1) worked. The dry run (D7) cannot detect an
  unsatisfiable oracle; only running the oracle against a candidate implementation can.

### C8 — redesign of C7 (2026-12-05)
- Task: the redesign of C7, adopting nothing (C7 left no commit). Result: first implementation failed
  verification on criteria; in cycle 2 the Implementer reported CONTRACT_DEFECT with a reproduction script.
- Defect (D14): the contract required that every deviation from the plan end in a valid held state, without
  pre-empting or rescheduling anything already started. With one kind of delay this is impossible: a vehicle
  already travelling to a single-capacity station must finish its move while the delayed vehicle is still
  there. The state is invalid at the moment of the deviation, whatever the implementation does.
- Correction proposed by the Implementer: add the case "the held state is unsafe" to the contract, with its
  own reported outcome (a failed safe stop with the first incompatible instant, never a crash).
- Resolution: second redesign, which adopts the commit of this task (`adopt_from`, 1.4.0), so the work
  done is kept.
- Cost: two implementer cycles and one verification. Three contracts so far for this piece of work.

### C9 — a new kind of seeded delay in the simulator (2026-12-05)
- Task: a feature (FEATURE / HIGH). Result: cycle 1 passed every mechanical check and the full suite, but
  verification failed on the free-text desired behaviour; in cycle 2 the Implementer reported CONTRACT_DEFECT.
- Defect (D4, with the shape of D13): the contract required that a failed safe stop never be reported with
  bookkeeping causes (wrong action link, missing coverage), only physical ones. An existing validator, in a
  forbidden path, assigns every pending trajectory segment of a checkpoint to every active move without
  filtering by vehicle. With two moves active in the retained state, which the required semantics make
  reachable, the validator reports those causes for any choice of pending segments (measured for all four:
  all, either vehicle only, none). The defect was latent; the new feature made it reachable. The same
  limitation had been noted in C7 ("allow checkpoints only with at most one active move") but did not reach
  this contract.
- Correction proposed by the Implementer: a prior CRITICAL task that fixes the validator, then re-issue the
  task adopting the cycle-1 commit; or accept the false causes as a known limitation for two or more active
  moves.
- Cost: one implementer cycle, one verification and one short cycle. The mechanical checks did not encode
  the "never" statement; only an adversarial sweep by the Verifier found it (6 of 100 scenarios).
- Lesson: a limitation found in an earlier contract (C7) should be carried into later contracts on the same
  component; "never X" statements in the desired behaviour need a mechanical check or an explicit exception.

### C9 — a new kind of disturbance in the simulator (2026-12-05)
- Task: a feature (FEATURE / HIGH). Result: CONTRACT_DEFECT reported by the Implementer in cycle 1.
- Defect (D15): one part of the oracle changed a configuration value inside each stored checkpoint and did
  not recompute the checkpoint's digest. The existing validator rejects a checkpoint whose digest does not
  match, so the oracle's own "benign" control case could never be accepted.
- Resolution: redesign with the oracle rebuilding the data correctly; done in one cycle.
- Cost: one short implementer cycle.

### C10 — a second kind of disturbance, several vehicles (2026-12-05)
- Task: a feature (FEATURE / HIGH). Result: CONTRACT_DEFECT reported by the Implementer in cycle 2.
- Defect (D4): the required behaviour could not be reached because of a defect in an existing validator,
  which the contract listed as forbidden. The validator attributed every pending route segment to each
  active move, so a correct execution with several vehicles was reported as a linkage error.
- Resolution: the Decision Maker opened a separate task to correct the validator (CRITICAL, verified on its
  own), then a redesign that adopted the aborted task's commit and merged the corrected main. Both done.
- Note: this is the sequence the framework intends. The contract was right to forbid the validator; the
  defect was that the criterion depended on the validator's bug. The Implementer of C7 had already pointed
  at this validator behaviour in its report, two tasks earlier, and nobody acted on it then.

### C11 — job cancellation in the simulator (2026-12-05)
- Task: a feature (FEATURE / CRITICAL). Result: CONTRACT_DEFECT reported by the Implementer in cycle 1.
- Defect (D16), two parts of the same oracle:
  1. The helper that decides whether a job finished looks for a `COMPLETE` event; the simulator only emits
     `START` and `END`. Every run fails "the other job does not finish", including the control runs that
     must be identical to the base run (which has no such event either).
  2. One scenario asks for a completed run with an observation delay of 8 ticks on an instance with a
     horizon of 100. Under the existing decision rule (act only after observing the previous completion)
     the remaining job ends at tick 95 and its last observation arrives at 103, after the horizon. The same
     scenario without the new feature also fails on the base commit. The largest delay that fits is 6.
- Evidence: with only those two lines changed in a temporary copy (`END`, delay 6) the oracle passes on the
  Implementer's commit.
- Correction proposed: fix the event name; use a delay of at most 6 or an instance with a longer horizon.
- Cost: one implementer cycle (implementation kept on the branch for adoption).
- Resolution: redesign with both points corrected; done.

### C12 — adding a job during execution (2026-12-06)
- Task: a feature (FEATURE / CRITICAL). Result: CONTRACT_DEFECT reported by the Implementer in cycle 1; all
  other parts of the oracle passed.
- Defect (D16): one scenario had to complete inside a time limit that the dispatcher fixed by the same
  contract cannot meet. The Implementer gave the arithmetic: the last event falls at the sum of durations
  plus the observation delay times the number of actions, well beyond the limit.
- Resolution: redesign running that scenario with a larger limit; done.
- Cost: one implementer cycle (about an hour, because the rest of the work was complete and is adopted).

### C13 — executing a given plan with time shifts only (2026-12-06)
- Task: a feature (FEATURE / HIGH). Result: CONTRACT_DEFECT reported by the Implementer in cycle 1.
- Defect (D17): the contract required that, before a movement starts, its route be checked with an existing
  prefix-safety check. That check assumes every vehicle that is not moving now stays where it is until the
  horizon. In the plan under test two movements that start together cross, a few ticks later, a place that
  the other vehicle has already left in the plan; whichever is checked second is rejected, in any order. So
  even the run with no disturbance cannot reproduce the plan, which the oracle requires (it also requires
  most disturbed runs to finish). Measured: 0 of 11 runs finished; all ended in an honest, verified hold.
  The same implementation without the check finishes the undisturbed run identical to the plan, but
  disturbed runs collide, so some interlock is needed: the prescribed one is too conservative.
- Correction proposed: an interlock that keeps the plan's own spatial order (an action-dependency graph
  built from the plan), with the final validator as the judge of geometry.
- Cost: one implementer cycle; the rest of the work is committed and adoptable.

### C14 — the same feature, redesigned with an order-keeping interlock (2026-12-10)
- Task: the redesign of C13 (FEATURE / HIGH). Result: CONTRACT_DEFECT reported by the Implementer in cycle 1.
- Defect (D18): the new contract kept the oracle of C13 (all single-disturbance runs and most combined runs
  must finish) and replaced the prescribed check with two properties: keep the plan's order of occupation of
  shared places, and never start an atomic move that relies on another agent leaving a place in time when
  durations are uncertain. In the plan under test four agents rotate through three shared places while in
  flight, each one setting off towards a place that another still holds. With those two properties every
  move in the rotation must wait for the previous holder to leave, and the waits form a cycle that contains
  a strict step. A short script that reads only the plan finds the cycle. So no implementation can finish a
  disturbed run. Measured with an implementation of both properties: the undisturbed run reproduces the
  plan; 11 of 11 disturbed runs stop at the same four-agent cycle in an honest, verified hold.
- Correction proposed: keep the safety property and make the honest hold the expected outcome for this
  plan, or use a plan without in-flight rotations, or allow the bet for overlapping manoeuvres and let the
  final validator judge.
- Cost: one implementer cycle; the interlock is committed and adoptable.

### C15 — the same feature, third contract: the oracle's own ordering was ambiguous (2026-12-10)
- Task: the redesign of C14 (FEATURE / HIGH), adopting the committed implementation. Result: CONTRACT_DEFECT
  reported by the Implementer in cycle 1, after seven minutes.
- Defect (D19): the oracle's "sequences per resource are kept" check sorted actions by (start, id). In the
  reference plan a zero-length move and a load both start at the same instant on the same vehicle; the
  identifier put the load first, the physics (and the simulator, which rejects the opposite order) put the
  move first. A delay on the zero-length move then always changes the computed order. Measured on the
  adopted commit: every other property passed in all 22 runs; the only failures were this comparison, and
  with (start, end, id) the difference is empty.
- Correction proposed: keep the property, fix the tie-break, and run the oracle against the adopted commit
  before issuing the contract (the code existed, so the oracle could have been validated).
- Cost: one short implementer session; the fix found on the way (a stationary wait for a delayed
  zero-length move) is committed and adoptable.
- Lesson for the framework: three contracts in a row for one feature failed on an oracle that was never
  run against a real case. When a task adopts existing code, the Decider should run its oracle on that code.

### C16 — a checker for a new kind of final state: the budget contradicted the required interface (2026-12-11)
- Task: an independent checker plus a small command-line tool (FEATURE / CRITICAL). Result: one mechanical
  FAIL (budget) in cycle 1, then CONTRACT_DEFECT reported by the Implementer in cycle 2, after one minute.
- Defect (D20): `complexity_budget.max_new_cli_flags` was 0, while a required change and the first
  mechanical check both needed the new tool to accept one option (the Decider's own oracle called it with
  that option). The controller counts options with the project's regular expression, found 1 > 0 and
  rejected an implementation that met every criterion.
- Correction: redesign with the budget set to what the contract itself requires, adopting the committed
  work. The redesign was issued four minutes later.
- Cost: one implementer session of 23 minutes whose work was adopted, plus one minute; no verifier session.
- Lesson for the framework: D8 was a budget written without knowing how it is measured; this one is a
  budget not read against the rest of the same contract. Both are caught only after the implementation
  exists. A readiness warning (zero budget against an option passed by a check to a new file) would catch
  it before the first session.

### C17 — assembling the results of a finished measurement run: a precondition that matched itself (2026-12-12)
- Task: build the manifest and the documentation from a measurement run that had already finished
  (SCIENTIFIC / HIGH), adopting the commit of the aborted task that launched it. Result: the Implementer was
  never started; the controller asked the operator.
- Defect (D21): one precondition was `! pgrep -f <driver script name>`, meant to prove that the run was over.
  `pgrep -f` matches full command lines and the shell that executes the precondition has the script name in
  its own, so the check found that shell every time. The log of the precondition shows the shell's PID. No
  run was alive.
- Why it could not be answered: the contract is immutable while the task is open, the controller re-runs the
  same precondition after every answer, and there is no operator action that sends an unstarted task back
  to the Decider. The operator stopped the controller, set the task state to ABORTED (CONTRACT_DEFECT) by
  hand with a written report, and restarted it.
- Correction: redesign with the same content and a check that cannot match itself.
- Cost: no role session beyond the Decider's; about ten minutes of operator time and one controller restart.
- Related, same night: the measurement run outlived two Implementer sessions (about seven hours), so the task
  that launched it was aborted after two BLOCKED cycles, and three correct WAIT decisions in a row were
  counted as three failed attempts to produce a contract and raised a question. A task that depends on a
  long external process has no clean path in the controller yet.
- Lesson for the framework: preconditions are executable contract text and deserve the same dry run as the
  mechanical checks; a failed precondition needs an exit other than "fix the world and retry".

### C18 — a change of final status: a pinned test outside the allowed files (2026-12-12)
- Task: make one strategy end in a certified final state instead of running out of budget (FEATURE /
  CRITICAL), following a decision amendment issued by the previous task. Result: CONTRACT_DEFECT reported by
  the Implementer in cycle 1, after about half an hour.
- Defect (D22): one criterion required the full suite to pass and another allowed changes only in a listed
  set of files. An existing integration test pinned the old final status of that strategy on a small case;
  under the amended decision the status changes there, so the test had to change, and its file was not in
  the list. Exactly two test cases failed, both on that assertion.
- Correction: redesign adding the test file to the allowed files, with the expected new value stated in the
  contract and a copy of the old test kept as the base for comparison; the committed work is adopted.
- Cost: one implementer session whose work was adopted; no verifier session.
- Lesson for the framework: when a task changes an observable result on purpose, the Decider should search
  the existing tests for the old value before fixing the list of allowed files. This is D16/D20 again in
  another form: two parts of one contract not read against each other.

### C19 — the redesign of C18: a precondition written for another working directory (2026-12-12)
- Task: the redesign of C18. Result: the Implementer was never started; the controller asked the operator.
- Defect (D23): the precondition chained several checks and ended with a `git` command without a
  repository path, plus one relative path. The controller runs preconditions from the home directory, which
  is not a repository, so `git` exited 128. Every fact the precondition wanted to establish was true when
  checked from the repository. The relative path check was vacuous from that directory.
- Why it could not be answered: as in C17. The operator stopped the controller, set the task to ABORTED
  (CONTRACT_DEFECT) by hand with a written report, and restarted it.
- Correction: redesign with absolute paths and an explicit repository argument, and an instruction to run
  each precondition from the home directory before issuing.
- Cost: one Decider session (25 minutes, strongest model) lost; about ten minutes of operator time and one
  controller restart.
- Lesson for the framework: second unstartable precondition in six hours, after an explicit instruction to
  "run each precondition once before issuing" — the Decider ran it, but from the repository. The dry run
  must execute preconditions itself, with the controller's own working directory and environment, and
  reject the contract when they fail. The role prompt should also state where preconditions run.

### C20 — a new validation rule with a small data file: a budget against a required line, and a precondition true only once (2026-12-12)
- Task: a pure validation function plus a small packaged data file (FEATURE / CRITICAL). Result: mechanical
  FAIL (budget) in cycle 1; cycle 2 never started because a precondition failed; the controller asked the
  operator. First defective contract under core 1.6.0.
- Defect 1 (D20 again): `max_new_dependencies` was 0 while a required change asked for the data file to be
  declared in the packaging file, "adding lines only". The controller counts every non-empty line added to
  a dependency file as one new dependency, so two packaging lines measured 2 > 0. No dependency was added.
- Defect 2 (D24): the precondition included "the file this task creates does not exist". Preconditions run
  before every Implementer launch, and after cycle 1 the repository is on the task branch with that file
  committed. The check is true exactly once. The base-state dry run of 1.6.0 could not see it: on the base
  the precondition passes.
- Why it could not be answered: as in C17 and C19. Manual ABORTED (CONTRACT_DEFECT) with a report, the
  pending question cleared in the controller state, one line added to the defect log by hand, restart.
- Correction: redesign adopting the committed work, with the budget covering the required lines and
  preconditions that stay true in every cycle.
- Cost: one implementer session whose work is adopted; ten minutes of operator time and one restart.
- Lesson for the framework: (1) three unstartable preconditions in sixteen hours (C17, C19, C20) and three
  manual aborts: the operator answer that sends a task back to the Decider is now the most valuable missing
  feature. (2) A precondition that fails after at least one implementer cycle should abort the task as
  CONTRACT_DEFECT automatically; nothing the operator does can make it true. (3) The dependency count
  measures lines added to a file, which is not what its name says; the Decider prompt should state it, or
  the count should look only at dependency tables.

### C21 — two new data instances: an existing test counted every instance (2026-12-12)
- Task: add two new instances that comply with a rule introduced by the previous task (FEATURE / HIGH).
  Result: CONTRACT_DEFECT reported by the Implementer in cycle 1, after about half an hour. Everything
  else in the contract held.
- Defect (D22 again): the full suite had to pass and existing tests could not be modified, but a test
  written by the previous task in the same series asserted the total number of loadable instances (40).
  Adding the two required instances made it 42. One test failed, on that count.
- Correction: redesign allowing that one assertion to change (the count of violating instances stays), or
  exclude the new instances from the count; the committed work is adopted. Issued automatically.
- Cost: one implementer session whose work is adoptable; no verifier session.
- Lesson for the framework: second case in one day of "full suite green" against "do not touch existing
  tests" (C18). When a task adds or changes data that tests enumerate, the Decider should run the suite
  against a trial of the change, or search the tests for pinned totals, before fixing the scope. A test
  that pins a total of a growing collection is also a smell the Verifier could flag when it is written.

### C22 — making a rule blocking: a CI step outside the test suite still used data that breaks the rule (2026-12-16)
- Task: make a validation rule blocking in the independent plan validator, as the last step of a long
  migration of tests to compliant data (FEATURE / CRITICAL). Result: PASS and DONE; the post-merge CI was
  RED twenty minutes later. First red main since the migration series began (45 tasks).
- Defect (new pattern, D26): the contract and the migration inventory were built from the test suite. The
  CI workflow has one step that is not a test: it installs the wheel and solves and verifies two demo
  instances by path. Those two are the instances that break the rule; compliant copies exist under other
  names. With the rule blocking, the solve returns "not executable" and the step exits non-zero. The full
  suite, the mechanical checks and the Verifier all passed, because none of them runs that step, and the
  workflow file was not in the allowed files.
- Correction: left to the loop. The controller reported the red check and started the Decider with it in
  view; the expected task changes the two paths in the workflow (OPERATIONS or FEATURE with the workflow
  file allowed). No operator action.
- Cost: none in sessions so far; main red until the corrective task merges (about two hours).
- Lesson for the framework: (1) "the full suite passes" is not "CI will pass" when the workflow runs
  commands of its own. When a task changes what a validator accepts, the Decider should search the CI
  workflow and scripts for every consumer of the affected data, not only the tests. (2) A project can
  declare its CI-only commands as a mechanical check, so the Verifier runs them before the merge.
  (3) The post-merge check did its job: it is the only control that saw this.

### C23 — freezing the design of a long experiment with a pilot run: the oracle assumed every row had run (2026-12-17)
- Task: freeze the design of a measurement campaign and commit a pilot of it (SCIENTIFIC / HIGH). Result:
  CONTRACT_DEFECT reported by the Implementer in cycle 1, eighteen minutes in. Redesigned automatically in
  three minutes; the committed work was adopted and the redesign passed.
- Defect (D15 again: an oracle stricter than the behaviour it checks): the Decider's check script required
  a positive running time on every row of the pilot's results. The contract also required one instance for
  which no method finds an executable starting plan; the runner, correctly, records those rows as "no
  starting plan" with zero time. The results file could not be adjusted either, because the oracle compared
  its hash. Every other check of the oracle passed.
- Correction: the redesign accepts zero time on rows whose recorded status says nothing ran, and keeps the
  requirement on the rest.
- Cost: one implementer session (adopted) and one Decider session; no verifier session, no operator action.
- Lesson for the framework: an oracle that states a universal ("every row …") over data that the same
  contract requires to include a degenerate case should be run by the Decider against a trial of that case
  before it is fixed. The contract-defect path worked as designed: report with evidence, adoption, redesign.

### C24 — marking a planner profile as legacy: an existing test said the command was not legacy (2026-12-23)
- Task: mark one planner profile as legacy in the command help, a warning and the documentation, without
  changing its behaviour or any published result (FEATURE / MEDIUM). Result: CONTRACT_DEFECT reported by
  the Implementer in cycle 1, about 45 minutes in. Everything else held: the task's own oracle passed and
  the published results still regenerated identically.
- Defect (D22 again, third case): the oracle required the word "legacy" in the help of the command that
  selects the profile. An existing test, written when other commands were frozen as legacy, asserted that
  this command's help does not contain that word. The full suite had to pass and existing tests could not
  be modified; that test file was not in the allowed files. One test failed, on that assertion.
- Correction: the loop's automatic redesign, with no operator action. The Decider confirmed the defect and
  reissued the task with that test in the allowed files; the test now tells the frozen-command marker apart
  from the profile marker. The redesigned task passed verification and closed about 1 h 25 min later.
- Cost: one implementer session, whose work is adoptable; no verifier session, no operator action.
- Lesson for the framework: D22 is not only about counts and statuses. A test that asserts the absence of
  a marker ("this command is not legacy") pins the very change a later task makes on purpose. Before fixing
  the scope, the Decider should search the tests for the literal its oracle requires, also in negative
  assertions, and put those files in `allowed_files` with the expected new behaviour. Three cases now
  argue for making that search a mechanical readiness check instead of an instruction.

### C25 — freezing a measurement protocol: the contract assumed a recorded time was in reproducible units (2026-12-23)
- Task: freeze the protocol of a baseline measurement campaign, with a resumable runner and a measured pilot
  (SCIENTIFIC / HIGH). Result: the Verifier failed cycle 1 on one requirement; in cycle 2 the Implementer
  reported CONTRACT_DEFECT within a minute. Everything else in the work passed, including the oracle and the
  independent recomputations.
- Defect (new pattern D27): the contract asked for an improvement curve and a time-to-first-valid-plan in
  the solver's nominal, deterministic time units, read from an existing history of incumbent plans. The
  Decider's readiness evidence stated that this history was already recorded in nominal units. It was not:
  each event stores wall-clock time, which the code itself labels as telemetry only; only the total of the
  run is nominal. The source code was read-only for the task, so no implementation could produce a nominal
  curve. The Verifier showed it with two identical deterministic runs whose curves differed, and whose last
  point exceeded the nominal time of the whole run.
- Correction: the loop's automatic redesign, five minutes after the report, with no operator action. The
  Decider confirmed the defect and reissued the task adopting the committed work: the curve and the time to
  the first plan are recorded and labelled as wall-clock telemetry, and the deterministic consumption of the
  run is recorded separately as the reproducible quantity.
- Cost: one implementer session and one verifier session, whose work is adoptable; a second implementer
  session that only reported; no operator action.
- Lesson for the framework: the readiness evidence is where a contract's facts come from, and here one was
  asserted, not read. When an oracle depends on the unit, determinism or origin of a value, the Decider
  should quote the line that produces it and, for determinism, compare two runs before fixing the contract.
  The Verifier's independent rerun is what caught it; an oracle that checks only field names cannot.
