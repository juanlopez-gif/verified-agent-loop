# Operations

## Commands

```bash
verified-agent-loop --config project.json preflight                 # checks only: exit 0 READY, 3 PENDING, 1 BLOCKED
verified-agent-loop --config project.json preflight --probe-models  # + one tiny real call per configured model
verified-agent-loop --config project.json run [--max-tasks N]       # the cycle (repeats essential checks first)
verified-agent-loop --config project.json status
```

Without installing: `python3 verified_agent_loop/loop.py --config project.json <command>`.

`preflight` starts no agent (unless `--probe-models`). It checks Python, Git, the Claude Code CLI and
its flags, the authentication state (see [architecture.md](architecture.md#providers)), rules file,
state directory, lock, foreign processes, Git identity, disk space and, if enabled, the backup tool.
Every PENDING line says what it blocks.

## Talking to a running controller (mailbox)

Everything goes through files in `<state_dir>/control/`. An editor chat (for example Claude Code in an
editor) can read the state and write these files; it must not run the project's tools, Git writes or
tests while the controller runs (`<state_dir>/controller.lock` shows its pid).

| File | Written by | Effect |
|---|---|---|
| `QUESTION.md` | controller | it needs a decision and is waiting |
| `ANSWER.md` | you | picked up within ~20 s; appended to `INSTRUCTIONS.md`; `STOP` stops; `REDESIGN <why>` sends the open task back to the Decision Maker (see below) |
| `INSTRUCTIONS.md` | you / controller | read by the Decision Maker before every task; overrides the phase plan, never the project's absolute prohibitions. `OVERRIDE-DEPENDENCY: <task>` authorises one dependency exception |
| `PAUSE` | you | wait at the next checkpoint until removed |
| `STOP` | you | stop at the next checkpoint (the running session finishes first) |
| `STOP_AFTER_TASK` | you | stop when no task is open: the task in progress is finished (verified, documented, merged) and the next one is not started. Use it to install a new version |
| `KILL_SESSION` | you | terminate the running session now (SIGINT, then SIGTERM); the task resumes on the next `run` |
| `MAIN_RED.md` | controller | the post-merge check failed: the Decision Maker must repair main and no phase gate opens. Removed by the next green check; delete it yourself only if the failure was not real |

Checkpoints: before and after every session and before integration.

**Sending a task back.** When a question is about a task that cannot go on as its contract is written (a
precondition that can never pass, a verifier that keeps failing for a reason in the contract), answer
`REDESIGN <why>`. The task is ABORTED as a contract defect with your reason as the report
(`contract_defect.md`, recorded in `contract_defects.jsonl`), and the next Decision Maker session
redesigns it under a new id and may adopt its commit. It works while the task is READY, IMPLEMENTING or
VERIFYING; after verification the answer is taken as plain text. Nothing has to be edited by hand and
the controller is not stopped.

**Waiting without asking.** A contract precondition with `wait_s` is polled every `precondition_poll_s`
(60 s) for up to that many seconds before it counts as failed; `LAST_STATUS.txt` says
`WAITING FOR A PRECONDITION`. `STOP` and `PAUSE` are obeyed between polls. A WAIT decision of the Decision
Maker pauses `decider_wait_s` (600 s) and is asked again; after `max_decider_wait_s` (12 h) of waiting
the controller asks you.

A question that is waiting when the controller stops (a `STOP`, a crash, no answer in time) is kept in
`<state_dir>/controller.json` and asked again when it starts; an answer written to `ANSWER.md` while it
was down is used. The count of consecutive aborted tasks is kept there too.

`python3 verified_agent_loop/loop.py --config project.json usage [--days N]` adds up the sessions recorded
in `<state_dir>/sessions.jsonl`: sessions, hours, tokens and the CLI's cost estimate per role and model,
and the most expensive tasks. On a subscription the cost is an indicator of where the allowance goes.

`<state_dir>/contract_defects.jsonl` is the controller's own log of contract defects: one line when an
implementer reports one, one when a redesigned task follows. `status` prints the count.

`LAST_STATUS.txt` says what the controller is doing now (the running session, a wait, a question, why it
stopped). `status` also says whether a controller is running: a `RUNNING` text with `controller: NOT
RUNNING` means it died.

## Running unattended

**As a service (Linux).** A controller started from a terminal, an editor or tmux dies with it; the
out-of-memory handling of the system kills whole process groups. Install it once as a systemd user service:

```sh
python3 verified_agent_loop/service.py install --name myproject \
    --exec 'python3 /path/verified_agent_loop/loop.py --config /path/project.json run' \
    --log ~/myproject_runs/console.log
python3 verified_agent_loop/service.py start --name myproject      # also: status, stop, uninstall
```

A crash or a kill is restarted after two minutes, at most five times an hour, and the open task resumes.
The controller's own exits are not restarted: a `STOP`, a configured stop point, a blocked preflight. The
service is not enabled at boot; after a reboot you start it. Stop it with the `STOP` file; `service.py stop`
terminates the running session at once. To survive the end of the desktop session the user needs
lingering (`loginctl enable-linger`), which is an administrator's decision.

**Notifications.** `notify_cmd` (optional) is a shell command run with the message in `$VAL_MSG` when the
controller starts, asks, closes a phase, finds main red, stops or crashes. If it fails, the failure is
logged and the loop goes on. A kill leaves no time to notify: the message you get is the `controller
started` of the restart.

Through GitHub: copy `templates/notify.workflow.yml` to `.github/workflows/notify.yml` of a repository you
own and set

```json
"notify_cmd": "python3 {core}/notify_github.py --repo OWNER/NAME"
```

The workflow comments on an issue named "Agent loop notifications" as the Actions bot and mentions the
owner. GitHub then notifies by e-mail and in the mobile app, according to the owner's notification
settings. Each notification is one short workflow run.

**Memory.** With `min_free_mem_mb` set, the controller does not start a session while less memory is
available; it waits up to `mem_wait_s` and then asks.

A chat answering for the user explains the question with the task's reports and writes the user's own
decision to `ANSWER.md`; it does not decide for them.

## Where to look

`<state_dir>/LAST_STATUS.txt`, `PROGRESS.md`, `tasks/<id>/` (contract versions, reports, `state.json`,
`ops.jsonl`, check logs), `runs/<stamp>/NNN_<role>.*` (prompt, CLI output, stderr),
`process_metrics.csv`, phase health reports in the repository.

## Recovery

- Interrupting the controller (Ctrl-C, reboot, `STOP`) is safe: the next `run` resumes each task from its
  recorded stage, counts an interrupted session as an interruption, and never repeats a recorded merge
  or push.
- A rejected or ambiguous push leaves the task in PUBLISHING; the next run compares local and remote SHAs
  and continues; nothing is reset.
- A stale lock cannot exist: the lock is an `flock` released by the kernel when the process ends.

## When main moves

After every session and before every task the controller compares `main` with where it left it. If it
moved, it asks: `main moved during session NNN_role: it was <sha> and is now <sha>`. If you moved it,
answer `continue`. If a role did, put `main` back to the first SHA, leave the working tree clean and then
answer `continue`; the stray commits remain reachable by their SHA. Nothing is merged or pushed meanwhile.

The same happens with the controller's own records: a task state that is not readable or has an unknown
status, a contract file that no longer matches its hash, or an accepted plan that is missing, stop the
loop with a question that names the file.

## Usage limits

With a subscription, sessions are limited by your plan's usage limits. When the CLI reports a limit, the
controller waits (`limit_wait_s`, up to `max_limit_wait_s`) without consuming a cycle. Nothing is billed
per call by the controller; it never switches to API billing.

If the limited model has an entry in `provider.fallback`, the session runs on the fallback model at once
(one hop: a fallback of the fallback is not followed) and the wait starts only if that one is limited too.
When the wait reaches `max_limit_wait_s` the controller asks instead of spending cycles. Before a role
is launched again after a refused session, the task's preconditions are run again. Each later session asks for the configured model
first, so nothing has to be changed back. A session run by a fallback model has `"wanted"` in its line of
`sessions.jsonl`, and `usage` ends with the list of them: time, task, role, model wanted and model that
ran. Use that list to review the work once the configured model is back; the prompt, report and log of
each session stay in `<state_dir>/runs/`.

## Running an example with real Claude Code

This uses your subscription's usage limits (a few sessions). Requirements: Claude Code installed and
logged in with your subscription (`claude auth login`), `claude auth status` reporting `loggedIn: true`
and `authMethod: claude.ai`.

```bash
python3 examples/run_demo.py textstats --fresh      # preflight, then the real four-role cycle
```

What differs from the simulated run: the Decision Maker writes its own contract (it may differ from
`examples/textstats/contract.json`); sessions take minutes, not milliseconds; the outcome depends on the
models. The controller's gates are the same. If you only want to know whether your login and models
work, run `preflight --probe-models` on the generated `.demo/textstats/project.json`.

## Nothing automatic

The controller is never started by installation, login, an editor or a reboot. If you want it to run
unattended, start it yourself (for example in `tmux`).
