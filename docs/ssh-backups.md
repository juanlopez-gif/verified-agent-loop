# Optional SSH backups (`verified_agent_loop/backup_ssh.py`)

Additive, verified copies to any SSH host (a NAS, a server). **Optional**: the framework works without
it, `backup.enabled` is `false` by default, and the shipped template
(`verified_agent_loop/templates/backup.example.json`) contains only placeholders — the tool refuses to
run while any value still starts with `REPLACE_WITH_`, so the example never connects to any host
**[Checked]**.

## Configuration (private, outside any repository)

```json
{
  "backup_schema_version": 1,
  "host": "my-backup-host",        // an alias from ~/.ssh/config, or a hostname/IP
  "port": 22,                       // optional
  "user": "me",                     // optional if the alias sets it
  "parent_dir": null,               // an authorised folder; null = the account's home if it is the single writable option
  "root_name": "my_project_backups",
  "status_dir": "~/.local/state/verified-agent-loop/backup_status",
  "ssh_executable": "ssh",
  "connect_timeout_s": 20
}
```

No password field is accepted. Authentication must be non-interactive: an SSH key loaded in `ssh-agent`
(or an equivalent mechanism) for the user and environment that run the controller. `check` uses
`BatchMode=yes`: a manual session that asks for a password proves nothing about unattended copies.
Host keys are verified by SSH's normal mechanism — connect once manually, compare the fingerprint with
one obtained from the host's administrator, and accept it. The tool never disables host-key checking,
and never changes ports, permissions or accounts on the destination.

The destination is never guessed (no `/volume1`, share names or hostnames in paths). With
`parent_dir: null` the account's home is used only if it exists and is writable; otherwise `check`
fails and asks you to set `parent_dir`.

## Commands and states

`check` · `init` · `push --label L PATHS…` · `verify --label L` · `status --label L` ·
`restore --label L --to DIR` · `list`.

Sources are copied under their own top-level name; two sources with the same top-level name (files or
folders) are a **collision** and the push is rejected before anything is written. A push writes
`<root>/<YYYYmmdd-HHMMSS>_<label>.partial/`, uploads every file (`.part` + `mv`),
uploads `MANIFEST.sha256`, then **reads every file back from the destination** and compares SHA-256,
restores into a temporary directory and, for Git bundles, runs `git bundle verify` and a clone. Only
then the folder is renamed without `.partial` and a `VERIFIED` marker is written. States: `VERIFIED`,
`INCOMPLETE` (interrupted, missing, or never finalised), `HASH_MISMATCH`, `RESTORE_FAILED`. `status`
exits 0 only for `VERIFIED` with the destination marker present: use it as the precondition of any
deletion. There is no delete command: deletions in the source are never propagated.

Only POSIX `sh`, `mkdir`, `cat`, `mv`, `ls`, `test` are needed on the destination; nothing is installed
there. Copies of Git worktrees with absolute links do not prove recoverability — back up bundles.

## Using it from a project

```bash
verified-agent-loop-backup --config ~/.config/my_project_backup/backup.json check
verified-agent-loop-backup --config ... push --label salvage path/to/bundle path/to/notes
verified-agent-loop-backup --config ... status --label salvage     # exit 0 only if VERIFIED
```

In `project.json`: `"backup": {"enabled": true, "config_file": "...", "required_at_start": false}` makes
preflight run `check`; `required_preconditions` can require `status --label …` before specific tasks
(e.g. deletions). Tests use a local fake `ssh` (`tests/stubs/fake_ssh.py`); no test contacts a real host.
