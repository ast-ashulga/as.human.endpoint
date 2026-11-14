# CLAUDE.md — working with the docs

Rules for any agent that creates, edits, moves or reviews files under `docs/`. All documentation lives under `docs/`; only `README.md` and the root `CLAUDE.md` stay at the repo root. Project-wide rules are in the root `CLAUDE.md`; this file only adds what is specific to documentation.

## Language

- Docs and bot message texts are in **Russian**. Keep new docs in Russian unless asked otherwise. `README.md` is Russian too, apart from one English line.
- `docs/review-*.md` are written in English and come with a Russian twin `review-*.ru.md`. Change one → change the other.
- `CLAUDE.md` files are in English.

## Map and source of truth

Paths are relative to `docs/`. Order = authority: when two docs disagree, the earlier one wins and the later one is the bug.

1. `protocol.md` — the source of truth for the model: templates, 6 slot types, task lifecycle/states, 48h cap, mandate, evidence levels L0–L3, events. Other docs derive from it; read it first.
2. Derived from the protocol:
   - `agent-interface.md` — MCP tools;
   - `telegram-bot.md` — executor / principal / dispatcher flows;
   - `haatpay.md` — payment stub, currency хаатик (HAT, ħ), integer-only;
   - `examples.md` — #0.0 walks, #0.1 UI test + review/merge, inline task → catalog.
3. `implementation-plan.md` — stack, SQLite tables, planned `hep/` layout, CLI commands, `.env` settings, stages, 17 acceptance criteria, and the **«Решения на ревью»** table.
4. `plan/` — multi-agent work plan derived from the implementation plan: `README.md` (roles, protocol), `contracts.md` (module interfaces, DDL), `tasks/*.md` (one card per task), `BOARD.md` (generated), `coverage.md`, `journal/` (executor logs).
5. `../spec/` — normative data, not prose, so it lives outside `docs/`: `template.schema.json` (`$defs/inline_template` for on-the-spot tasks) and `templates/*.yaml` (`hep.demo/walk`, `hep.dev/ui_test`, `hep.dev/review_merge`). If a doc contradicts the schema, the schema wins; fix the doc.

Not part of the chain:
- `review-*.md` / `review-*.ru.md` — dated review write-ups (English + Russian pair).
- `ideas/` — product ideas outside the current backlog (see [ideas/README.md](ideas/README.md)). They are **not decisions**: never implement, cite as decided, or mirror into `plan/` an idea unless its `status:` is `promoted` and it points at the protocol / «Решения на ревью» entry. One file per idea `ideas/<slug>.md` from `ideas/_template.md`; status lives in frontmatter (files don't move between folders); a grown idea becomes `ideas/<slug>/idea.md`. Adding or renaming an idea → update the index table in `ideas/README.md`. Russian, like other docs.

Decisions marked **принято** in «Решения на ревью» are final — don't re-open them in passing. **на ревью** items are still open; don't present them as decided.

## Keeping docs consistent

- Changing a concept means grepping every doc for it: `README.md` tables, `protocol.md`, `agent-interface.md`, `telegram-bot.md`, `haatpay.md`, `examples.md`, `implementation-plan.md`, `plan/contracts.md`, `plan/coverage.md`, task cards in `plan/tasks/`, `../spec/*.json|yaml`. Cross-doc consistency is what reviews check.
- Docs must not contradict the invariants listed in the root `CLAUDE.md` (flags off by default, dispatcher actions only in the bot, `not_implemented` tools).
- Dated review write-ups (`review-*.md`) are historical records. Don't rewrite them to match later changes; record new findings in a new dated review.

## Links and paths

- Links between docs are **relative** and use the real file name: `[protocol.md](protocol.md)`, from `plan/` → `../protocol.md`, to the schema → `../spec/template.schema.json` (from `plan/`: `../../spec/…`).
- Repo-root paths written in backticks (`docs/protocol.md`, `spec/templates/*.yaml`) are fine in prose, but a clickable link must be relative to the file it is in.
- Anchors follow GitHub slugs of Russian headings (lowercase, spaces → `-`). If you rename a heading, grep for `#<old-slug>` and fix the links.
- After moving, renaming or deleting a doc: grep the whole repo for the old name (README tables, reading order, `CLAUDE.md` files, `plan/` cards and `board.py`), then check that every relative link and anchor resolves.
- Git branch names in `plan/README.md` (`plan/T05`, `plan/bootstrap`) are branches, not paths — never rewrite them.

## `plan/`

- Task cards in `plan/tasks/*.md` (frontmatter = source of truth), `plan/contracts.md`, `plan/BOARD.md` — written **only by the orchestrator**. Executors edit only the files in their card's `files:` and their own `plan/journal/<id>.md`.
- `plan/BOARD.md` is generated. Never edit it by hand: change a card, then run `python3 docs/plan/board.py` (`--check` to validate without writing).
- A change to `implementation-plan.md` (stages, acceptance criteria, layout) must be mirrored in `plan/coverage.md` and the affected cards.

## Before you finish

- Re-read the sections you touched for leftovers of the old wording (names of states, tools, events, slot types, tables).
- Run `python3 docs/plan/board.py --check` if you touched anything in `plan/`.
- Don't commit without the owner's approval.
