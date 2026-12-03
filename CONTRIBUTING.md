# Contributing

This is a private repository. No licence has been granted yet (see [LICENSE-PENDING.md](LICENSE-PENDING.md));
contributions are accepted only from people the owner has invited.

## Ground rules

- Standard library only; Linux; Python ≥ 3.9.
- `verified_agent_loop/loop.py` stays at most 1000 lines. The architecture is frozen at 1.x
  ([docs/architecture.md](docs/architecture.md#frozen)): change it only with a reproducible case, evidence
  from real tasks or a metric showing a problem.
- Nothing consumer-specific in this repository: no consumer code, data, plans, configurations, audits or
  history. A consumer may be named only as a use case.
- Every behaviour change comes with a regression test that fails before the change.
- Documentation states which guarantees are **checked**, which are **instructed** and which are
  **limitations**; never claim more than the tests show.

## Before every commit

```bash
python3 -m unittest discover -s tests            # must pass; report skipped tests separately
python3 -m pyflakes verified_agent_loop tests examples   # if available
scripts/acceptance_clean_clone.sh                # clean clone: install, preflight, demo
```

## Before every push

- Scan the tree **and the history** for secrets, e.g. `gitleaks detect --source . --log-opts="--all"`.
  Never commit passwords, tokens, keys, internal host names, personal paths or local configuration
  (`.gitignore` covers the usual files).
- Never force-push `main`.

## Releases

1. Update `verified_agent_loop/VERSION` and `CHANGELOG.md`.
2. Commit, tag `vX.Y.Z` (annotated), push the tag.
3. Consumers pin a tag, never a branch; see [docs/adopting-a-project.md](docs/adopting-a-project.md#using-a-pinned-copy-instead-of-installing).
