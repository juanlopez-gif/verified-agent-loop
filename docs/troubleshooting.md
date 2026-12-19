# Troubleshooting

| Symptom | Cause | What to do |
|---|---|---|
| `preflight` FAIL "authentication mode …" or "`claude auth status` exited 1" | not logged in, logged in with an API key / console account, or a contradictory state | `claude auth logout`, then `claude auth login` with your subscription (not `--console`); unset `ANTHROPIC_API_KEY`; check `claude auth status` shows `loggedIn: true`, `authMethod: claude.ai` |
| "`claude auth status` reports loggedIn=false" although `authMethod` is `claude.ai` | expired or revoked login | log in again; the controller never continues on a contradictory state |
| "apiKeyHelper configured in …" | a settings file (user, `CLAUDE_CONFIG_DIR`, project `.claude/`, managed) defines `apiKeyHelper` | remove it from that file; the controller is subscription-only |
| Preflight passes in one folder and fails in another | project-scoped settings live in the repository's `.claude/` | the check, the probes and the sessions all use the project repository as working directory; fix the settings there |
| "claude CLI flags: missing […]" | old Claude Code | update Claude Code |
| "model X usable with this login: …" FAIL | model not available on your plan | change `provider.models` or add a `provider.fallback` |
| "config: provider.kind '…' is not implemented" | a provider other than Claude Code | only `claude` is implemented |
| Task NOT_READY repeatedly | contract fails validation | read `tasks/<id>/` and the reasons in `PROGRESS.md`; after three, the controller asks you |
| Cycle FAIL with cause SCOPE | files outside `allowed_files`, under `forbidden_paths`, findings file touched, or budget exceeded | the contract was too narrow (revise it with a reason) or the implementation drifted |
| "the documentation commit brings content outside the contract" | the Documenter changed a forbidden path or code outside scope (a `.py` under `docs/` is code) | nothing is integrated; the task is not DONE; the Decision Maker redesigns |
| "a contract check that passed on the verified commit fails on the documentation commit" | the Documenter changed something the contract checks (or the check counts the documenter's own files) | answer the question: the Documenter is launched again and told why; if the check itself is at fault, answer `REDESIGN <why>` (the task goes back to the Decision Maker, which can adopt the verified work under a corrected contract) |
| "the merge would bring into main content outside the contract" | `main` changed under the task (a rename, a moved file) and git carried the task's change into a path the contract forbids | nothing is integrated; rebase the task by hand or abort it and let the Decision Maker redesign |
| "its state cannot be trusted (status … but …)" | a task state claims a stage without the records of the stages before it | restore `state.json` from before the change; the controller never writes such a state |
| Exit status 70 | the controller itself failed (a defect); the service restarts it, unlike a stop (0) or a block (1) | read `LAST_STATUS.txt` and the service log |
| "integration check failed on the merged tree" | `main` moved and the combination breaks | the task returns; the next cycle starts from the new `main` |
| "main has commits the verified head lacks and no integration_check_command is configured" | fail-closed integration | configure `integration_check_command` or `full_test_command` |
| Push gate FAIL (scanner missing, timeout, finding; remote not private; large blob) | fail-closed publication | install the scanner / make the remote private / remove the blob; nothing is pushed until it passes |
| "another controller holds the lock" | a controller already runs for this project | use `status`, or `STOP` it; the lock disappears with the process |
| Waits on "foreign processes" | another tool runs in the project (tests, another agent CLI) | let it finish or stop it yourself; the controller never kills foreign processes |
| Backup "template placeholders" | the backup config still has `REPLACE_WITH_…` | copy the template outside the repository and fill it |
| Backup `check` asks for a password / BatchMode fails | no key in `ssh-agent` for this user | set up key authentication; the tool never accepts passwords |
| Tests leave `.demo/` | the examples' default work directory | delete it; it is ignored by Git |
