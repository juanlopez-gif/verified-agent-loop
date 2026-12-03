# Phase TS1 — correct word counting

Goal: `word_count` must not count tokens made only of punctuation (for example a dash between
two words) as words.

Tasks:
- TS1-T01 (BUGFIX): ignore punctuation-only tokens; add a regression test.
- TS1-GATE (OPERATIONS): the controller runs the acceptance commands on main.
