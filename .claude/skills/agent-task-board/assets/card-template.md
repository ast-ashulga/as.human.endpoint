---
id: T01                          # must equal the start of the file name: T01-short-name.md
title: One line - what gets built
wave: 1                          # integer; waves group tasks that can start together
lane: core                       # free label: store, core, api, ui, tests, docs, live ...
status: todo                     # todo | in_progress | review | done | blocked (orchestrator only)
model: sonnet                    # cheapest tier that can do it: haiku | sonnet | opus | human
advisor: false                   # true = executor consults a stronger model before coding and before handoff
owner: ""                        # set by the orchestrator on dispatch, e.g. sonnet-impl
depends_on: []                   # [T00, T02]
files: [src/module.py, tests/test_module.py]   # EVERYTHING this task creates or changes (a "dir/" entry covers the folder)
verify: pytest -q tests/test_module.py          # one command that proves the task is done
---

## Goal
One or two sentences. What exists after this task that did not exist before.

## Read
- Exact sections of the contract / spec with line numbers, so a cheap model reads 80 lines, not 3000.

## Steps
1. Numbered, concrete, in order.

## Rules
Rules from the spec quoted right here (numbers, error codes, formulas). The executor should not have to hunt for them.

## Tests
- `test_name` - what it proves.

## Done when
- `verify` is green and the full test suite did not get worse.
- Only files from `files:` and `journal/<id>.md` were changed.
- Journal filled in.

## Do not
- Things that look in scope but belong to another card.

## Journal
`journal/<id>.md` - written by the executor (not the card).
