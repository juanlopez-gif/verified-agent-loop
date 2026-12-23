# Verification: what is checked, what is instructed, what is not covered

Legend: **[Checked]** implemented by the controller and covered by a test in `tests/`;
**[Instructed]** natural-language instruction to a role, judged by the Verifier or the user;
**[Limitation]** not covered.

## The Verifier's commit

- The Implementer's report must name a commit that exists, is the head of a branch `task/<task_id>-…`,
  with a clean working tree **[Checked]**.
- The Verifier must report `verified_commit` equal to that commit; otherwise its verdict is ignored
  **[Checked]**.
- The Verifier reads the contract, runs the acceptance checks and judges the Definition of Done of the
  type and each affected invariant **[Instructed]**. A PASS must list every affected invariant as PASS
  **[Checked]**.

## Scope, budget and drift

- Before the Verifier starts, the controller measures `main…commit`: files outside `allowed_files`,
  files under `forbidden_paths`, or a touched findings file fail the cycle with cause SCOPE **[Checked]**.
- Complexity budget: changed files, net lines, new dependency lines (`dependency_files`), new CLI flags
  (`cli_flag_regex`), new config fields (`config_field_regex`; "not measured" when unset). Exceeding it
  fails with cause SCOPE **[Checked]**. Budgets are not raised after seeing the implementation
  **[Instructed]**.
- A Verifier PASS that reports `scope_drift: UNAUTHORIZED`, or contradicts the measurements, is
  rejected **[Checked]**.

## Documentation step

- The Documenter's commit must be the head of the task branch with a clean tree **[Checked]**.
- The **final content** (merge-base with `main` … documentation commit) is checked again against the
  contract, whatever the Verifier answered **[Checked]**:
  - `forbidden_paths` apply to **every** changed file, documentation included;
  - the findings file has its own rule: only the Documenter may change it (new findings and lifecycle
    moves), and it always may, even if the contract lists that file under `forbidden_paths`; a verified
    implementation that touches it is rejected;
  - the same exemption covers the health report of a phase gate and the documents the project lists in
    `documenter_owned_docs` (for example the changelog): a contract may forbid them to keep the
    Implementer away, and the Documenter may still write them;
  - a file is documentation only if it matches `doc_globs` **and does not** match `code_globs` — code
    classification wins (so `docs/tool.py` is code when `code_globs` contains `**/*.py`);
  - only genuine documentation is exempt from `allowed_files` and from the budget;
  - out-of-scope or over-budget content is never integrated, and the task is not DONE.
- If the Documenter changed any non-documentation file, the controller re-verifies that commit before
  integrating **[Checked]**.
- At a phase gate the health report must be committed **[Checked]**.

## Tests the controller runs itself

- Contract `preconditions` before every Implementer launch; a failure means no Implementer session
  **[Checked]**. Project `required_preconditions` by task id cannot be omitted by the Decision Maker
  **[Checked]**. A precondition with `wait_s` is polled for that long first **[Checked]**. A contract
  precondition that held before cycle 1 and fails before a later cycle aborts the task as a contract
  defect instead of asking: no answer can make it true **[Checked]**. A project precondition that fails
  is always a question (the cause is the environment).
- `mechanical_checks` of any task, after the Verifier's PASS, on the verified commit **[Checked]**
  (required for OPERATIONS).
- `full_test_command` for HIGH/CRITICAL tasks on the verified commit (temporary worktree) **[Checked]**.
- The project's `ci_commands` (what the hosted CI runs besides the tests) for any task with a commit, on
  the verified commit and again on the merged tree; a failure is a REGRESSION and `main` does not move
  **[Checked]**.
- `integration_check_command` (or the full test) on the **merged** tree when `main` has commits the
  verified head lacks, or for HIGH/CRITICAL non-documentation changes; without a command in the first
  case the integration fails closed **[Checked]**.

## The contract is tested before the Implementer starts

A contract that cannot be met as written used to be discovered by the Implementer, after the work. Since
1.4.0 the controller tests it first; every rejection below is a NOT_READY that goes back to the Decision
Maker and costs no implementation attempt. The case log behind each rule is
[contract-defects.md](contract-defects.md).

- Static lint of `preconditions` and `mechanical_checks` **[Checked]**: a command that `/bin/sh` cannot
  parse, or whose exit status is forced by its ending (`|| true`, `; exit 0`, `|| :`), is rejected.
- A path listed in `allowed_files` and also covered by `forbidden_paths` is rejected **[Checked]**.
- Preconditions are run when the contract is issued, exactly as before a launch (`/bin/sh`, the
  controller's home directory); one that fails is NOT_READY **[Checked]**. `pgrep -f` without a pattern
  that excludes its own shell is rejected **[Checked]**.
- A budget read against the same contract **[Checked]**: `max_new_dependencies` 0 with a dependency file
  in `allowed_files`; `max_new_cli_flags` 0 when `required_changes` name an option found nowhere in
  `main` (a heuristic: it reads the `--name` form).
- Not checked, instruction only: a test that pins a value the task changes while the contract forbids
  touching tests. It shows in cycle 1 as a contract defect reported by the Implementer.
- Dry run **[Checked]**: every mechanical check is run once on the base state (a clean temporary worktree
  of `main`, or of the adopted commit) and recorded in `tasks/<id>/dry_run.json` with its exit code and one
  of `FAILS_ON_BASE`, `PASSES_ALREADY`, `CANNOT_RUN`, `TIMEOUT`. `CANNOT_RUN` (exit 126, or a command that
  is not installed) is rejected. A script that does not exist yet is not: the task may create it.
- For the task types in `dry_run.require_failing_check_for` (default `BUGFIX`, `FEATURE`) at least one
  mechanical check must fail on the base state **[Checked]**. If all of them already pass, no check tells a
  finished task from an unstarted one. `dry_run.skip_task_types`, `dry_run.timeout_s` and
  `dry_run.enabled` tune it per project.
- Declared behaviour on the base state **[Checked]**: a mechanical check may say `"on_base": "pass"`, or
  `"on_base": "fail"` with `"base_output"`, a regex found in its output there (why it fails before the
  task is done). The dry run rejects a check that passes or fails against its declaration, or that fails
  without matching `base_output`: a check failing for a reason its author did not expect is usually wrong
  itself. `dry_run.declare_base` makes the declaration mandatory for contracts with `adopt_from`
  (default), always or never. What it cannot see: a criterion no implementation can meet for reasons
  that only appear in the finished behaviour (contract-defects.md, D14, D17, D18).
- `check_self_tests` **[Checked]**: optional commands of the contract that prove its checks (the oracle
  rejects an input altered on purpose); run on the base state, a wrong exit code is NOT_READY.
- `adopt_from` **[Checked]**: a redesigned task may continue from the last commit of an ABORTED task
  instead of redoing its work. The controller checks that the task and commit exist, measures the adopted
  commit against the new scope and budget, and rejects the contract if it already breaks them. The budget
  is measured from the merge-base of `main` and the task branch, so adopted commits count in full.
- The Decision Maker receives the enforced form (closed lists and field shapes, generated from the
  validator's constants) in every prompt, and a command that applies the same validation:
  `python3 checks.py --config <project.json> <contract.json> [--dry-run]` **[Checked]** (the command
  exists and agrees with the controller) / **[Instructed]** (that the Decision Maker runs it).
- Not covered **[Limitation]**: `acceptance_criteria[].check` is free text for the Verifier and is not
  executed by the controller; only `mechanical_checks` are. A criterion that needs something the contract
  forbids in prose (a non-goal), or an exact comparison that includes a file the task writes afterwards,
  is caught by the Decision Maker's own review **[Instructed]** or, failing that, by the Implementer's
  `CONTRACT_DEFECT` in the first cycle.

## Post-merge check

`post_merge_check: {cmd, red_exit, timeout_s}` (optional) runs after every task is merged and published,
from the repository, with `VAL_MERGE_SHA` and `VAL_TASK` in the environment **[Checked]**. It exists
because a local gate can pass in an environment that a clean install does not reproduce.

- The check is owed from before the task is DONE until it has an answer: a controller cut in between
  runs it on start **[Checked]**.
- Any other exit status is "no result". With `on_unknown: "ask"` the operator is asked and may have it
  run again; by default the loop goes on.
- `ci_github.py --workflow NAME` (repeatable) names the workflows that must pass; without it the verdict
  waits until the list of runs has been stable for `--settle-s`.
- Exit 0: main is green; `control/MAIN_RED.md` is removed.
- Exit `red_exit` (default 1): `control/MAIN_RED.md` is written with the task, the commit and the output.
  While it exists the Decision Maker is told that the next task must repair main, and a phase gate is
  NOT_READY. The merge itself is not undone.
- Any other exit: logged as not determined; nothing changes (a network failure must not stop the work).
- `ci_github.py` is a ready-made command for GitHub Actions: it waits for the runs of the commit and exits
  0 / 1 / 3 (no run appeared) / 4 (still running, or `gh` failed).
  Example: `"cmd": "python3 {core}/ci_github.py --timeout-s 2700"`.

## Cycles, causes, aborts

- Failure causes: CRITERIA, REGRESSION, SCOPE, ENVIRONMENT, OTHER. ENVIRONMENT does not consume a cycle
  and waits for foreign processes; repeated environment failures ask the user **[Checked]**.
- At most `max_cycles` (≤ 3) cycles per task; then ABORTED, and the Decision Maker redesigns or splits
  under a new id (a phase gate re-opens with a higher revision) **[Checked]**. Two aborts in a row ask the
  user **[Checked]**.
- Phase gate: the health report is required by the controller from the gate's Documenter, so a gate
  contract cannot forbid it to that role (outside a gate the path obeys `forbidden_paths` like any other
  document) **[Checked]**. A refused documentation commit is reported to the next Documenter session as
  `PREVIOUS-REJECTION`; one more commit that undoes the refused file is accepted, because the net change
  of the branch is what is checked **[Checked]**.
- Contract defect, three sources **[Checked]**: the Implementer (below), the operator (answer
  `REDESIGN <why>` to a question about an open task that is not yet verified) and the controller (a stale
  contract precondition). All three end the same way.
- Contract defect: an Implementer that shows a criterion, check or precondition cannot be met as written
  returns `CONTRACT_DEFECT` with a reason. The task is ABORTED in that cycle (`abort_cause:
  CONTRACT_DEFECT`, report `contract_defect.md`) instead of repeating the same contract, and the next
  Decision Maker prompt names the task and the report **[Checked]**. A `CONTRACT_DEFECT` without a reason
  is an ordinary rejection and consumes the cycle **[Checked]**. Whether the claim is right, and that the
  corrected criterion is not weaker, is judged by the Decision Maker **[Instructed]**.
- Findings not caused by the change are reported as new findings, not as a FAIL **[Instructed]**.
- Engineering verdict and scientific result are separate; a negative scientific result is valid
  **[Checked]** for the fields, **[Instructed]** for the interpretation.

## What reaches main is what was approved

The role sessions share the repository and the permissions of the controller. Their independence is in the
conversation; the controller supplies the rest (`guards.py`, added in 1.6.3 after the independent review
in `docs/review-1.6.2.md`):

- The commit that is merged is the verified commit, or documentation on top of it **[Checked]**. A
  documentation commit that fails its re-verification never replaces the approved commit, and a retry
  cannot publish it.
- Only the controller moves `main` **[Checked]**. Its position is recorded after every merge and compared
  after every session and before every task; if it moved, the controller asks before doing anything else.
- A task whose contract allows file changes must deliver a commit of its own, not one already in `main`
  **[Checked]**. Only OPERATIONS, or a contract with empty `allowed_files`, ends without one, and its
  mechanical checks then run on `main`, not on whatever branch is checked out.
- Diffs are read with both ends of a rename **[Checked]**: a source file moved into documentation is a
  deleted source file, measured against scope and re-verified.
- The rules file, the invariants file, the plan and the phase plans (plus the project's `control_files`)
  are never changed by the Documenter **[Checked]**. A generated plan that is missing or invalid after
  its task was DONE stops the loop instead of reading as "no phases left".
- The task type and `read_only_files` apply to the paths that really changed **[Checked]**, not only to
  the patterns of `allowed_files`. A path named literally in `allowed_files` is the exception to a
  read-only pattern (`tests/**` read-only, `tests/test_x.py` allowed); an allowed pattern is not.
- A Verifier report must be at the path it was assigned and give one result per invariant **[Checked]**.
- The contract file is compared with its recorded hash every time a task is resumed **[Checked]**.
- If `main` has commits the verified head lacks, the contract's own mechanical checks run on the merged
  tree before `main` advances, and a HIGH/CRITICAL change of code gets the full suite there **[Checked]**.
- A push goes to one address, the one the remote is read from **[Checked]** (a `pushurl` or a
  `pushInsteadOf` rule blocks publication).

Not covered, by design or for now: the roles still have write access to the repository (the guards detect
a move of `main`, they do not prevent it); `mandatory_tests` and `acceptance_criteria[].check` are text for
the Verifier, the controller runs only `mechanical_checks`; the Decider chooses the task type and the
risk, and can propose a phase gate before any other task.

## Integration and publication

- Merge `--no-ff` in a temporary worktree, then fast-forward `main`; a stale PASS never accepts a
  different tree **[Checked]**.
- The contract's mechanical checks run again on the documentation commit, and the scope and the budget
  are measured again on the merge itself (`main..merge`): what `main` receives is what was approved
  **[Checked]**.
- `remote.mode = github_private`: before every push the remote must be reported PRIVATE by `gh`
  (`github_public` skips only this), the address git uses must be the one configured, no blob
  may exceed the limit, and the secret scanner must complete with no finding. A missing scanner, a
  timeout or an error **fails closed** **[Checked]**. After the push local and remote SHAs are compared;
  a rejected or ambiguous push keeps local state (no reset) and is reconciled on the next run
  **[Checked]**.
- `remote.required_after_task`: once that task is DONE, integration without a remote is refused
  **[Checked]**.

## Authentication and billing

Covered in [architecture.md](architecture.md#providers): exit code 0, `loggedIn: true`, accepted
`authMethod`, no `apiKeyHelper` in any scope; same working directory and environment for the check, the
probes and the sessions; zero model calls on rejection **[Checked]** (with a simulated CLI).

## Metrics

`process_metrics.csv` gets one row per DONE or ABORTED task (type, risk, complexity, result, cycles,
NOT_READY count, retries, interruptions, files, net lines, findings, duration, models, tokens/cost as
reported by the CLI) **[Checked]**. The CLI's cost figure is a client-side estimate, not a bill. Metrics
never decide PASS or FAIL. Indicative health targets (≥ 70 % first-cycle PASS, < 5 % aborted, 0 merges
without PASS) are indicators, not guarantees.

## Limitations

- The tests run the controller against a **simulated** Claude Code CLI. They prove the controller's
  logic, not compatibility with a particular Claude Code release; run `preflight --probe-models` and an
  example with real Claude Code on your machine for that **[Limitation]**.
- The Verifier is a model. A subtle semantic bug that the contract's checks do not exercise can pass
  **[Limitation]**. Strong acceptance checks and adversarial cases in the contract are the mitigation.
- The controller cannot tell whether free-text evidence is true **[Limitation]**.
- Sessions run with `--permission-mode bypassPermissions`. A session can, in principle, act outside the
  repository; the controller detects changes to the repository, not to the rest of the machine
  **[Limitation]**.
- `--max-budget-usd` is a CLI-side estimate used as a runaway cut, not a billing control.
- Foreign-process detection is Linux-only (`/proc`) and identity-based; a tool started under an
  unexpected name is not recognised **[Limitation]**.
- The secret scan before a push is only as good as the configured scanner (gitleaks by default).
