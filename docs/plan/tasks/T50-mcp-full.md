---
id: T50
title: MCP-сервер — все десять инструментов, ожидание, фото
wave: 2
stage: 4
lane: mcp
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [G1, T20, T26, T32]
files: [hep/mcp_server.py, hep/mcp_tools/common.py, hep/mcp_tools/tasks.py, hep/mcp_tools/templates.py, hep/mcp_tools/mandate.py, tests/test_mcp_tools.py, tests/test_mcp_skeleton.py, hep/mcp_tools/human.py]
verify: pytest -q tests/test_mcp_tools.py
---

## Цель

Полный интерфейс агента из `docs/agent-interface.md`: десять инструментов, `get_task` с ожиданием и фото, `add_template`/`fork_template` — `not_implemented`. Учесть выводы журнала G1 о `oneOf`.

## Прочитать

- Журнал `docs/plan/tasks/G1-live-skeleton.md` (как клиенты передают `template`).
- `docs/agent-interface.md:21-45`, `:208-325`, `:372-400`, `:422-426`.
- `docs/plan/contracts.md` §9 «MCP».

## Сделать

1. `templates.py`: `find_templates(tags?, status?, slot_types?, own_only?, limit?)` → `core.find_templates`; `get_template(ref)`; `add_template(template, force?, mandate_id?)` и `fork_template(ref, changes, force?, mandate_id?)` → всегда `HepError('not_implemented', 'add_template в HEP 0.0 не реализован. Передайте описание задачи прямо в human — черновик создастся там.')` (для fork — своё имя в тексте).
2. `mandate.py`: `get_mandate(mandate_id?)`.
3. `tasks.py`: `get_task(task_id, wait_seconds=0..55, include_photos=false, mandate_id?)` — ожидание: опрос базы раз в секунду (новое соединение или `conn` без открытой транзакции), пока `state` или `updated_at` не изменились или не вышло время; `include_photos: true` и состояние ≥ `submitted` → `ToolResult.images` из `core.task_photos` (до 12, `image/jpeg`). `list_tasks(state?, template?, limit?, mandate_id?)`. `review_task`/`cancel_task` — с `mandate_id`.
4. Описания служебных инструментов начинаются с «Human Endpoint: …» (`docs/agent-interface.md:40-43`). Схемы — JSON Schema с `additionalProperties: false`, `wait_seconds` — `integer, minimum 0, maximum 55`.
5. `mcp_server.py`: `INSTRUCTIONS` — дословно `docs/agent-interface.md:426`.

## Тесты (`tests/test_mcp_tools.py`) — критерий №17 частично (целиком — T66)

- `test_ten_tools_listed` — ровно десять имён из таблицы `docs/agent-interface.md:25-36`.
- `test_add_fork_not_implemented`.
- `test_get_task_wait_returns_on_change` — изменение состояния из другого потока в течение ожидания возвращает ответ раньше таймаута.
- `test_include_photos_false_by_default`.
- `test_get_mandate_shape`.
- `test_no_dispatcher_tools` — нет `approve`, `verify`, `block`, `grant`, `resolve`.

## Нельзя

Инструменты диспетчера; импорт `hep.core.dispatch`; `include_photos` по умолчанию `true`.

## Журнал

`docs/plan/journal/T50.md` — пишет исполнитель (карточку не правит).
