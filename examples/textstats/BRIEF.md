# Example: textstats

A small text-processing utility used as the main example of verified-agent-loop.
The seed repository contains a known bug: `printf 'hello - world' | python3 textstats.py`
prints 3 instead of 2, because the dash is counted as a word. Phase TS1 (`seed/docs/TS1.md`)
fixes it through one contract (`contract.json`) and a phase gate.
