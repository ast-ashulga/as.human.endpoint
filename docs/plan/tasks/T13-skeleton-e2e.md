---
id: T13
title: Сквозной автотест скелета — MCP по stdio + бот на фейке
wave: 1
stage: 1
lane: tests
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T07, T08, T12]
files: [tests/test_e2e_skeleton.py, tests/helpers.py]
verify: pytest -q tests/test_e2e_skeleton.py
---

## Цель

Одним автотестом доказать, что скелет связан: агент по MCP (настоящий stdio-подпроцесс) создаёт задачу `review_merge`, человек в боте (`FakeAdapter`, тот же `HEP_DATA`) её берёт и сдаёт, агент принимает, человек видит «+18 ħ». Плюс общие тестовые помощники для волны 3.

## Прочитать

- `docs/plan/contracts.md` §9 (MCP, чат, бот).
- `docs/implementation-plan.md:149` (готовность этапа 1).

## Сделать

1. `tests/helpers.py`:
   - `init_db(tmp_path, **cfg_overrides) -> (cfg, conn)` — `setup.init`, исполнитель-диспетчер `tg1/@disp`;
   - `class McpClient` — синхронная обёртка над `mcp.client.stdio` (запуск подпроцесса с `HEP_DATA`, `HEP_AGENT_ID=claude-code`), `call(name, **args) -> (data: dict, images: list, is_error: bool)`;
   - `make_task(conn, *, template_ref, state, mandate_id='mnd_demo', executor_id=None, route_to=None, input=None, reward=None, ever_submitted=0, redo_count=0, reassign_count=0, excluded=(), result=None, extra=None) -> dict` — **конструктор предусловий** для тестов волны 2: настоящая сделка через `haatpay.create_payment` + `mandate.reserve`, сроки через `deadlines`, `rendered` через `slots.render`, строка `task` пишется напрямую в нужном состоянии;
   - `make_draft(conn, *, inline, principal_id='demo', screened=False, status='draft', blocked_reason=None) -> dict` — черновик через `templates.insert_version` (без `drafts.py`);
   - `class BotHarness` — `Bot(FakeAdapter(), cfg)`; `send_text/press/send_location/send_photo(chat, …)`, затем `step(poll_timeout=0)`; `last_text(chat)`, `buttons(chat)`; `press_label(chat, 'Взять')` — найти кнопку по подписи.
2. `tests/test_e2e_skeleton.py::test_review_merge_end_to_end`:
   `human` (`route_to='@disp'`) → `offered` → бот шлёт предложение → «Взять» → «✅ Смержил» → ссылка → «Сдать» → MCP `get_task` → `submitted`, `result` без пути и имени → MCP `review_task accept` → `settled`, `payout.net == 18` → бот после `step` шлёт «+18 ħ» → `haatpay.audit().ok`.
3. `test_template_stringified_object_rejected_cleanly` — пока описание на месте не реализовано (T21), строка `'{"title": …}'` даёт понятную ошибку, а не падение сервера.

## Готово, когда

`verify` зелёный за < 30 с.

## Журнал

`docs/plan/journal/T13.md` — пишет исполнитель (карточку не правит).
