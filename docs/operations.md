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
| `ANSWER.md` | you | picked up within ~20 s; appended to `INSTRUCTIONS.md`; `STOP` stops |
| `INSTRUCTIONS.md` | you / controller | read by the Decision Maker before every task; overrides the phase plan, never the project's absolute prohibitions. `OVERRIDE-DEPENDENCY: <task>` authorises one dependency exception |
| `PAUSE` | you | wait at the next checkpoint until removed |
| `STOP` | you | stop at the next checkpoint (the running session finishes first) |
| `KILL_SESSION` | you | terminate the running session now (SIGINT, then SIGTERM); the task resumes on the next `run` |
| `MAIN_RED.md` | controller | the post-merge check failed: the Decision Maker must repair main and no phase gate opens. Removed by the next green check; delete it yourself only if the failure was not real |

Checkpoints: before and after every session and before integration. `notify_cmd` (optional) runs with
`$VAL_MSG` when a decision is needed.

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

## Usage limits

With a subscription, sessions are limited by your plan's usage limits. When the CLI reports a limit, the
controller waits (`limit_wait_s`, up to `max_limit_wait_s`) without consuming a cycle. Nothing is billed
per call by the controller; it never switches to API billing.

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
