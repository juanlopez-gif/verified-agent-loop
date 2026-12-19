# Independent review of 1.6.4 and what 1.7.0 does about it

On 18 December 2026 a second independent reviewer (another model, with the tag `v1.6.4` and no other
context) was asked the same question as the first: can this system call a piece of work good when it is
not, or stop without a reason? It ran the suite (183 passed), measured coverage (85 % of the package, 0 %
of `ci_github.py`) and wrote 27 extra cases with real Git and the simulated provider. Its verdict: not
reliable for unattended integration and publication, because "the administrative state of a task can run
ahead of the technical evidence that should justify it". It asked for three properties before any new
feature: the tree that is integrated meets the whole contract; no decision of the operator applies to a
state other than the one asked about; no restart turns a pending obligation into finished work.

The records of the one project that runs on this controller were read against the new rules before
installing them: every phase gate is DONE as the gate of its own phase, no task is open, no state skips a
stage. The holes were real; nothing shows that one was used.

Findings marked R were reproduced by the reviewer, C were read in the code. Each fixed finding has a test
in `tests/test_review_164.py` whose name starts with its number, unless the last column says otherwise.

| # | Severity | Finding | 1.7.0 |
|---|---|---|---|
| 1 | Critical (R) | A documentation commit changed content a contract check had approved; the task was DONE and the check failed on `main` | Fixed. The contract's mechanical checks run again on the documentation commit |
| 2 | Critical (R) | `main` renamed a file; the merge carried the task's change into the new name, which the contract forbade | Fixed. Scope and budget are measured again on `main..merge` before `main` moves |
| 3 | Critical (R) | An answer to "main moved A→B" accepted a later commit C; a "no" was accepted too | Fixed. The question names both commits, only `continue` accepts, and only the commit asked about; after a restart it is asked about `main` as it is |
| 4 | Critical (R) | `main` moved during a pause before integration was used as the base without a question | Fixed. `main` is compared again right before integrating (no dedicated test: it is the same guard) |
| 5 | Critical (R) | A rejected branch that removed a phase from a generated plan closed the project | Fixed. The plan is read from `main`, never from the working tree; a project with an open task is not closed (no dedicated test) |
| 6 | Critical (R) | A task that took the id of a future phase's gate closed that phase | Fixed. A gate id is refused outside its phase, and a gate closes a phase only if it ran as that phase's gate |
| 7 | Critical (R) | A question with Markdown headings carried an `OVERRIDE-DEPENDENCY` line past the filter | Fixed. The token is neutralised when a question is recorded |
| 8 | Critical (R) | A state edited from READY to PUBLISHING ended DONE with no session, merge or push | Fixed. Every stage requires the records of the stages before it (`guards.stage_problem`) |
| 9 | High (R) | A crash between DONE and the post-merge check lost the check | Fixed. The check is on record as owed before DONE |
| 10 | High (R) | A quick green workflow was the verdict before a slower one appeared | Fixed. `--workflow` names the required ones; otherwise the list of runs must be stable for `--settle-s`; `--limit 200` |
| 11 | High (R) | A post-merge check without a result, or red at the configured stop point, still closed cleanly | Fixed. `post_merge_check.on_unknown: "ask"`; a stop point reached with `main` red exits 1 |
| 12 | High (R) | A stale tracking ref confirmed a publication that had not happened | Fixed. The remote is asked (`ls-remote`); tracking refs are not read |
| 13 | High (R) | A BUGFIX that only added the failing test passed with a shallow check and a compliant Verifier | Not changed. The quality of `mechanical_checks` is a trust boundary (`docs/verification.md`) |
| 14 | High (R) | The Documenter deleted the rules file: a deleted file was no longer protected | Fixed. Control files are named from the configuration, existing or not |
| 15 | High (R) | The Documenter's exemption also waived `read_only_files` | Fixed |
| 16 | High (R) | A check that expected exit 124 passed when the controller timed out | Fixed. A timeout is reported with a status no process can produce |
| 17 | High (R) | A truncated `controller.json` silently reset the pending question, the recorded `main` and the owed check | Fixed. Unreadable is not empty: the controller stops and leaves the file |
| 18 | High (R) | A cut right after an Implementer report started the same cycle again | Fixed. The cycle count is saved in the same write as the end of the session (no dedicated test) |
| 19 | High (R) | A Documenter answering BLOCKED with no reason, or naming a report that does not exist, finished the task; cleanup could delete a foreign branch | Fixed. Only DONE with the report at its path is accepted; only `task/<id>-*` branches are cleaned |
| 20 | High (R) | A `url.*.insteadOf` rule made the repository checked differ from the one pushed to | Fixed. Refused unless `remote.allow_url_rewrite` (the tests use it to reach a local repository) |
| 21 | High (C) | Contract commands run with the controller's environment and authority | Not changed. Stated as a limit; a contract is the Decider's and is tested, not sandboxed |
| 22 | High (R) | A CLI that answered and then exited non-zero was accepted | Fixed |
| 23 | High (R/C) | A controller defect exited 1, which the service unit does not restart | Fixed. Exit 70 |
| 24 | Medium (R) | The Verifier's short commit id was still compared as text | Fixed |
| 25 | Medium (R) | Paths with non-ASCII characters or spaces were measured as zero lines or zero options | Fixed |
| 26 | Medium (R) | `expect_exit: "0"`, `wall_clock_s: "30"`, a numeric `covers_requirements` passed validation | Fixed |
| 27 | Medium (R) | A model that cannot be used, with no fallback, consumed the task's cycles | Fixed. It is a question, not a cycle (no dedicated test) |
| 28 | Medium (R/C) | The answer file was read twice; `REDESIGNATED` was read as `REDESIGN` | Fixed. One rename, one read, whole word. Answers still carry no id of their question, except for "main moved" |
| 29 | Medium (R) | STOP waited behind sleeps of up to 30 minutes | Fixed. Every wait of the controller hears STOP within seconds (no dedicated test) |
| 30 | Medium (R/C) | `last_commit` kept the name `HEAD` instead of a commit | Fixed (no dedicated test) |
| 31 | Medium (R) | A re-verification overwrote the report of the accepted PASS | Fixed. One report file per Verifier session; the accepted one is on record |
| 32 | Medium (R) | PASS with an invariant reported FAIL was accepted if the contract did not list it | Fixed |
| 33 | Medium (C) | A contract that only removes a dependency is refused by the budget lint | Not changed |
| 34 | Medium (R) | A check declared `on_base: "pass"` that timed out on the base was accepted | Fixed (no dedicated test) |
| 35 | Medium (C) | The contract read was not required to be the one the Decider named, in the task's folder | Fixed (no dedicated test) |
| 36 | Medium (R) | Output that is not UTF-8 stopped the controller | Fixed |
| 37 | Low (R) | Case C22 of the defect catalogue reused pattern D25 | Fixed. D26 |
| 38 | Low (C) | The README named version 1.3.2 and a 1000-line limit | Fixed, with a test that keeps them true |

Also in 1.7.0: `remote.mode: "github_public"` (the push gate without the visibility check; any unknown
mode fails closed), and `REDESIGN` is accepted up to the documentation stage, so that a contract whose
check cannot survive a documentation commit has a way back to the Decider.
