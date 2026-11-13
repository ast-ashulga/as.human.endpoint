# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

HEP 0.0 (Human Endpoint Protocol, "Human as a Tool") — **specification under review, no code yet**. AI agents call a human via one MCP function `human(template, input) → task`. Docs are in Russian (README has one English line); keep new docs and bot messages in Russian unless asked otherwise.

## Where things live

- `docs/protocol.md` — the source of truth for the model (templates, 6 slot types, task lifecycle/states, 48h cap, mandate, evidence levels L0–L3, events). Other docs derive from it; read it first.
- `docs/implementation-plan.md` — stack, SQLite tables, planned `hep/` layout, CLI commands, `.env` settings, stages, 17 acceptance criteria, and the **"Решения на ревью"** table (**принято** = decided, don't re-litigate; **на ревью** = still open).
- `docs/agent-interface.md` (MCP tools), `docs/telegram-bot.md` (executor/principal/dispatcher flows), `docs/haatpay.md` (payment stub, currency хаатик HAT ħ, integer-only), `docs/examples.md` (#0.0 walks, #0.1 UI test + review/merge, inline task → catalog).
- `docs/review-*.md` / `*.ru.md` — dated review write-ups, English + Russian pair.
- `spec/template.schema.json` — normative JSON Schema (Draft 2020-12); `$defs/inline_template` for on-the-spot task descriptions. `spec/templates/*.yaml` — starter templates (`hep.demo/walk`, `hep.dev/ui_test`, `hep.dev/review_merge`) loaded into the DB at `init`.

When changing a concept, update every doc that mentions it (README tables, protocol, agent-interface, bot, plan, schema, YAML) — cross-doc consistency is what reviews check.

## Planned implementation (from implementation-plan.md)

- Python 3.10+, deps only `mcp` (low-level `Server`, stdio), `jsonschema`, `pyyaml`, `pytest`. Telegram Bot API via `urllib` long polling. SQLite (WAL, `BEGIN IMMEDIATE` per operation), no ORM.
- **Three processes, one DB**: MCP server (`python -m hep.mcp_server`), bot (`python -m hep.cli bot`), console (`python -m hep.cli …`). They communicate only through the DB; `hep/core.py` is a library all three call, one transaction per operation.
- Outgoing notifications go through `events` + `event_delivery` tables (per-recipient delivery), polled by the bot — no webhooks/IPC. Timers are lazy (on task access and once per bot loop).
- **Trust boundary**: dispatcher actions (approve/block drafts, verify/deprecate templates, grant skills, resolve disputes) exist only in the bot — never add them to the CLI or MCP server.
- Data dir defaults to `data/` at repo root (`HEP_DATA`); `data/` and `.env` must stay out of git (`.env` is already in `.gitignore`; add `data/` when code lands).
- Build order: walking skeleton first (`review_merge` end-to-end via live Telegram + Claude Code), then deepen (stages 2–7). Tests use a fake chat adapter and MCP over stdio.

## Invariants to respect

- All feature flags default to off (`HEP_GEO_LENIENT=0`, `include_photos=false`, `allow_drafts=false`; demo mandate enables drafts explicitly).
- `add_template` / `fork_template` return `not_implemented` in 0.0.
