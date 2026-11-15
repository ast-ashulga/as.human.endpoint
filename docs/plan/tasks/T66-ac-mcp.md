---
id: T66
title: Приёмочный тест №17 — MCP по stdio целиком
wave: 3
stage: 4
lane: tests
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T50, T40, T21, T41, T27, T48, T71, T72]
files: [tests/test_ac_mcp.py]
verify: pytest -q tests/test_ac_mcp.py
---

## Цель

Критерий №17 дословно по `docs/implementation-plan.md:178`: агент — настоящий MCP-клиент по stdio (`tests/helpers.McpClient`), человек — бот на `FakeAdapter` с тем же `HEP_DATA`.

## Сценарий `test_mcp_end_to_end`

Десять инструментов в списке → `template` объектом и объектом в строке дают одну и ту же задачу/черновик → `find_templates` → `human` по ссылке (walk) дважды с одним ключом — одна задача (в ответе `human` есть `title` и `terms.near`) → человек сдаёт 3 фото → `get_task` без `include_photos` — картинок нет; с ним — ровно 3 `ImageContent` → `accept` → `payout.net == 90` → повторный `accept` → `nothing_to_review` → `list_tasks` находит задачу → `add_template` → `not_implemented`.

## Готово, когда

Как в T60.

## Журнал

`docs/plan/journal/T66.md` — пишет исполнитель (карточку не правит).
