#!/usr/bin/env bash
# Acceptance check: from a clean clone, with an empty HOME and nothing else from any consumer project,
# installation, preflight and the deterministic demo must work.
#
#   scripts/acceptance_clean_clone.sh [SOURCE]     # SOURCE: a git URL or local path (default: this clone)
#
# Uses only this repository's own files plus Python, Git and (for `pip install .`) the package index
# that pip normally uses to fetch setuptools. Never calls a model: the demo uses the simulated provider.
set -euo pipefail
SRC="${1:-$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel)}"
WORK="$(mktemp -d -t val-accept-XXXXXX)"
export HOME="$WORK/home"; mkdir -p "$HOME"
unset ANTHROPIC_API_KEY CLAUDE_CONFIG_DIR || true
git config --global user.name  "acceptance"
git config --global user.email "acceptance@localhost"

echo "== clone";   git clone -q "$SRC" "$WORK/clone"
cd "$WORK/clone"
echo "== install"; python3 -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install -q .
"$WORK/venv/bin/verified-agent-loop" --help > /dev/null
"$WORK/venv/bin/python" -c "import verified_agent_loop as v; print('installed', v.__version__)"

echo "== demo (simulated provider; runs preflight first)"
"$WORK/venv/bin/python" examples/run_demo.py textstats --simulated --workdir "$WORK/demo"
test "$(printf 'hello - world' | python3 "$WORK/demo/repo/textstats.py")" = 2

echo "== preflight via the installed command (expect READY or PENDING, never BLOCKED)"
set +e
"$WORK/venv/bin/verified-agent-loop" --config "$WORK/demo/project.json" preflight
rc=$?
set -e
test "$rc" -eq 0 -o "$rc" -eq 3

echo "== status via the installed command"
"$WORK/venv/bin/verified-agent-loop" --config "$WORK/demo/project.json" status

echo "ACCEPTANCE OK ($WORK)"
