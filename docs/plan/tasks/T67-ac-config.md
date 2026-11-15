---
id: T67
title: Тесты этапа 5 — флаги выключены, стартовые шаблоны, граница доверия
wave: 3
stage: 5
lane: tests
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T51, T50, T27, T48, T71, T72]
files: [tests/test_ac_config.py]
verify: pytest -q tests/test_ac_config.py
---

## Цель

Короткие проверки этапа 5 (`docs/implementation-plan.md:154`), решений №31 (флаги) и №30 (граница доверия).

## Тесты (`tests/test_ac_config.py`)

- `test_flags_default_off` — пустое окружение: `load_config(env={}, dotenv=None).geo_lenient is False` (без аргументов `load_config` читает `.env` репозитория — R91); схема `get_task` в MCP: у `include_photos` `default: false` (или нет `default`, а сервер считает `false`); мандат без `allow_drafts` → `drafts_denied`.
- `test_env_example_flags_off` — в `.env.example` строка `HEP_GEO_LENIENT=0`.
- `test_starters_description_ge_40` — у всех `spec/templates/*.yaml` `len(description) >= 40`.
- `test_data_dir_not_in_git` — в `.gitignore` есть `data/` и `.env`.
- `test_no_dispatcher_entrypoints` — `python -m hep.cli --help` и список инструментов MCP не содержат `approve`, `verify`, `deprecate`, `block`, `grant`, `resolve`, `topup`.

## Журнал

`docs/plan/journal/T67.md` — пишет исполнитель (карточку не правит).
