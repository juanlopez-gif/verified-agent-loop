# Independent review of 1.6.2 and what 1.6.3 does about it

On 14 December 2026 an independent reviewer (another model, with read access to the repository and no
other context) was asked whether a `DONE` from this controller can be trusted. It read the documentation
and the code, ran the suite, and wrote 21 extra cases with the simulated provider. All 21 reproduced on
the tag `v1.6.2`. Its verdict: unattended integration and publication should be suspended for that
version, because "the sessions are independent in their conversation, but they share files and
permissions".

Before changing anything, the history of the one project that runs on this controller was audited: every
commit that entered its `main` since the loop started is a merge made by the controller, of a verified
commit or of its documentation commit; no documentation commit touched code or removed a file. The holes
were real and none had been used.

Each finding below has a test in `tests/test_review.py` (same number), which runs the reviewer's scenario
and asserts the opposite outcome.

| # | Severity | Finding | 1.6.3 |
|---|---|---|---|
| 01 | Critical | After a FAIL of the re-verification that follows a documentation commit, a `retry` published the failed commit | Fixed. The approved commit is never overwritten; the head is compared with the approval before every merge |
| 02 | Critical | A commit a role made on `main` stayed there after the task was aborted and was published with the next task | Detected, not prevented. `main` is compared after every session and before every task; a move stops the loop with a question |
| 03 | Critical | A HIGH bugfix passed with no commit; its checks ran on whatever branch was checked out | Fixed. A commit is owed unless the task is OPERATIONS or may change no file; no-commit tasks are checked on `main`; a commit already in `main` is rejected |
| 04 | Critical | Moving a source file into documentation showed only the destination: no re-verification, the source file disappeared | Fixed. Diffs are read without rename detection |
| 05 | Critical | With `main` moved, only a generic command ran on the merged tree; the contract's own check failed there | Fixed. The contract's mechanical checks run on the merged tree when `main` moved; HIGH/CRITICAL code always gets the full suite |
| 06 | Critical | The Documenter could empty the plan and the project closed | Fixed. Plan, rules and invariants are closed to the Documenter; a missing or invalid accepted plan stops the loop |
| 07 | High | The change itself can supply all the evidence; `mandatory_tests` are not run by the controller | Not changed. Limit stated in `docs/verification.md` |
| 08 | High | A Verifier report with two results for one invariant, or pointing at another role's report, was accepted | Fixed |
| 09 | High | A timeout on the base state counted as "fails before the task"; self-tests were skipped without mechanical checks | Fixed |
| 10 | High | The contract file could be changed during a pause; the old hash was still reported | Fixed for the stored contract (hash checked at every resume, bytes read once at issue). Preconditions still run with the controller's environment |
| 11 | High | The task type and `read_only_files` were applied to patterns, not to the paths that changed | Fixed |
| 12 | High | A question that named `OVERRIDE-DEPENDENCY` granted it, whatever the answer | Fixed. Overrides are not consumed after use (still open) |
| 13 | High | The Decider can propose the phase gate first, and chooses type and risk | Not changed. Limit stated |
| 14 | High | The phase closed with a red post-merge check; a check cut by a stop was not repeated | Partly fixed. The check is repeated on start; a project is not closed while `main` is red. A phase that is not the last still closes, and its first next task must repair `main` |
| 15 | High | With a `pushurl`, the push went to an address that was not the checked one | Fixed for `pushurl`, several URLs and `pushInsteadOf`. An `insteadOf` rule that rewrites both directions is not detected |
| 16 | High | A contract defect with another hash was accepted; aborting the task named in `required_after_task` switched the obligation off | Fixed |
| 17 | High | An unknown status became DONE; an unreadable state file read as "no task" | Fixed |
| 18 | High | A contract without `task_id` crashed the controller | Fixed |
| 19 | High | After a refused session the role was relaunched without looking at what the first launch left | Partly fixed. Preconditions run again before a relaunch; the branch is not reconciled |
| 20 | High | Fallbacks chained; the refused attempt left no record; any error with the word "model" triggered one | Fixed. Also: the retry was a recursion that would have exhausted the stack after days of waiting |
| 21 | High | When the wait for a usage limit ran out, the error consumed implementation cycles | Fixed. The controller asks. The waited time is still kept in memory only |
| 22 | Medium | The rules file was chosen by any `.git` entry in a parent directory | Fixed |
| 23 | Medium | Timeouts are per command; waits do not all check STOP; only the direct child is signalled | Not changed |
| 24 | Medium | The wheel does not carry `docs/contract-defects.md` | Not changed (projects that vendor the repository have it) |

What the review says about the tests stands: the simulated Verifier copies the commit and the invariants
it is given, so the suite proves the controller's bookkeeping, not the quality of a verification.
`tests/test_review.py` asserts what ended up in `main` and in the remote, which the older tests did not.
