---
id: T08
title: MCP-сервер — скелет с human, get_task, review_task, cancel_task
wave: 1
stage: 1
lane: mcp
status: done
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T14, T07]
files: [hep/mcp_server.py, hep/mcp_tools/__init__.py, hep/mcp_tools/common.py, hep/mcp_tools/human.py, hep/mcp_tools/tasks.py, tests/test_mcp_skeleton.py]
verify: pytest -q tests/test_mcp_skeleton.py
---

## Цель

_Уточнение после реализации (R2, R20): тесты T08 готовят базу через `hep.setup.init` (T07), поэтому T07 — зависимость. Установленный `mcp` 2.x: `Server(name, instructions=…, on_list_tools=…, on_call_tool=…)`, типы `mcp.types` (snake_case), в `requirements.txt` — `mcp>=2`; неизвестные аргументы инструмента (до T50 — `wait_seconds`, `include_photos`) дают `bad_input`._

`python -m hep.mcp_server` по stdio отдаёт четыре инструмента скелета. Главный риск этапа 1 — как клиенты передают `template` (строка, объект, объект строкой), поэтому разбор `template` делается здесь сразу правильно.

## Прочитать

- `docs/plan/contracts.md` §9 «MCP».
- `docs/agent-interface.md:5-45` (подключение, инструменты, защита от путаницы), `:57-73` (сигнатура и `oneOf`), `:271-317` (get/review/cancel), `:372-400` (ошибки), `:422-426` (инструкция сервера — дословно в `INSTRUCTIONS`).
- Документация пакета `mcp`: `mcp.server.lowlevel.Server`, `mcp.server.stdio.stdio_server`, `mcp.types` (`Tool`, `TextContent`, `ImageContent`, `CallToolResult`).

## Сделать

1. `common.py`: `ok(data) -> ToolResult`; `parse_template(value)` — `dict` → как есть; `str`, начинающаяся (после пробелов) с `{` → `json.loads` (ошибка → `bad_input`); иначе строка-ссылка. `connect()` — новое соединение `store.connect()` на вызов.
2. `human.py`: `Tool('human', …)` со схемой: `template` — `{"oneOf": [{"type": "string"}, {"type": "object"}]}`, `input` object, `reward` integer, `route_to`/`parent_task`/`mandate_id`/`idempotency_key` string; `required: ['template']`. Описание — по-русски, начинается с «Human Endpoint: вызвать человека…». Handler → `core.human(agent_id=ctx.agent_id, …)`.
3. `tasks.py`: `get_task` (пока без `wait_seconds` и `include_photos` — T50), `review_task`, `cancel_task`. Описания начинаются с «Human Endpoint: задача, созданная вызовом human…».
4. `__init__.py`: `TOOLS = human.TOOLS + tasks.TOOLS + templates.TOOLS + mandate.TOOLS` (последние два пока пустые списки).
5. `mcp_server.py`: `Server('humanendpoint', instructions=INSTRUCTIONS)`; `list_tools` из `TOOLS`; `call_tool(name, arguments)` → handler в `anyio.to_thread.run_sync`; `HepError` → `CallToolResult(isError=True, content=[TextContent(type='text', text=json)])`; прочие исключения → `{"error": "internal", "message": str(e)}` с `isError`. `main()` через `stdio_server`. `if __name__ == '__main__'`.

## Тесты (`tests/test_mcp_skeleton.py`)

Через клиент `mcp.client.stdio` (`StdioServerParameters(command=sys.executable, args=['-m','hep.mcp_server'], env={HEP_DATA: tmp, HEP_AGENT_ID: 'test'})`), база заранее `init`:
- `test_list_tools_skeleton` — есть `human`, `get_task`, `review_task`, `cancel_task`.
- `test_human_ref_string` — `offered`.
- `test_template_object_and_stringified_equal` — `parse_template` даёт одинаковый dict для объекта и для `json.dumps(объекта)` (юнит-тест без stdio).
- `test_error_is_tool_error` — `template_not_found` приходит с `isError: true` и JSON `{"error": …}`.

## Нельзя

Инструменты диспетчера; импорт `hep.core.dispatch`; печать в stdout (ломает stdio) — только логирование в stderr.

## Журнал

`docs/plan/journal/T08.md` — пишет исполнитель (карточку не правит).
