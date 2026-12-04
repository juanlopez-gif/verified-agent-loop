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
  **[Checked]**.
- OPERATIONS `mechanical_checks` **[Checked]**.
- `full_test_command` for HIGH/CRITICAL tasks on the verified commit (temporary worktree) **[Checked]**.
- `integration_check_command` (or the full test) on the **merged** tree when `main` has commits the
  verified head lacks, or for HIGH/CRITICAL non-documentation changes; without a command in the first
  case the integration fails closed **[Checked]**.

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
- Contract defect: an Implementer that shows a criterion, check or precondition cannot be met as written
  returns `CONTRACT_DEFECT` with a reason. The task is ABORTED in that cycle (`abort_cause:
  CONTRACT_DEFECT`, report `contract_defect.md`) instead of repeating the same contract, and the next
  Decision Maker prompt names the task and the report **[Checked]**. A `CONTRACT_DEFECT` without a reason
  is an ordinary rejection and consumes the cycle **[Checked]**. Whether the claim is right, and that the
  corrected criterion is not weaker, is judged by the Decision Maker **[Instructed]**.
- Findings not caused by the change are reported as new findings, not as a FAIL **[Instructed]**.
- Engineering verdict and scientific result are separate; a negative scientific result is valid
  **[Checked]** for the fields, **[Instructed]** for the interpretation.

## Integration and publication

- Merge `--no-ff` in a temporary worktree, then fast-forward `main`; a stale PASS never accepts a
  different tree **[Checked]**.
- `remote.mode = github_private`: before every push the remote must be reported PRIVATE by `gh`, no blob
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
