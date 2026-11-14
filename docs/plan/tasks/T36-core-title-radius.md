---
id: T36
title: После прогона — ядро: название задачи, радиус агента, виды для бота
wave: 2
stage: 4
lane: core
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T27, T35, T50, T34, T37]
files: [spec/template.schema.json, spec/templates/walk.yaml, spec/templates/ui_test.yaml, spec/templates/review_merge.yaml, hep/slots.py, hep/core/create.py, hep/core/views.py, hep/core/dispatch.py, hep/core/__init__.py, tests/test_slots.py, tests/test_views.py, tests/test_templates_load.py, tests/test_human.py, tests/test_dispatch_core.py, tests/test_catalog.py, tests/test_core_skeleton.py, tests/test_core_base.py, tests/test_mcp_tools.py, tests/test_e2e_skeleton.py, tests/test_mcp_skeleton.py, hep/drafts.py, hep/moderation.py, tests/helpers.py, tests/test_drafts.py, tests/test_moderation.py, tests/test_notify.py, tests/test_offers.py, tests/test_principal_bot.py, tests/test_dispatcher_bot.py, tests/test_review.py]
verify: pytest -q
---

## Цель

Ядерная часть исправлений после живого прогона (`docs/plan/journal/smoke-2026-11-14.md`): у задачи своё название, действует радиус агента, бот получает из видов всё, что нужно для доработки без повторных ответов, кошелька и адресных предложений.

## Прочитать

- `docs/plan/rulings.md` — **R68, R69, R70, R71, R73 (только `next`), R75 (только поле вида), R77 (только actor), R78 (только ядро)**.
- `docs/plan/contracts.md` §5 (`slots.py`), §6 (шаблоны), §8 (ядро, «Правила ядра волн 2 и финальной»).
- `docs/protocol.md` — шаблон, `brief`, слоты, `near`; `docs/agent-interface.md` — «Задача в ответе», `terms`, `next`.
- `spec/template.schema.json`, `spec/templates/*.yaml`.

## Сделать

1. **R69 `task_title`.** Схема: необязательное `task_title` (строка 3–120) в шаблоне и в `$defs/inline_template`. `slots.render` (или рядом, та же очистка подстановок, что `brief`) рендерит его в `rendered.title`; без поля — `title` шаблона. Стартовые шаблоны (R70, на месте): `walk` → `"Прогулка: {place.name}"`, `ui_test` → `"Проверка: {feature}"`, `review_merge` → `"{title}"`. Все виды (`executor_view.title`, вид задачи для агента — новое поле `title`, `dispatch` — карточки черновика и спора) отдают название задачи. Модерация стоп-листом — как для отрендеренного `brief`.
2. **R71 радиус.** `walk.yaml`: у слота `checkin` убрать `near.radius_m`. `human` (в `create.py`) подставляет `default` из `input_schema` рекурсивно по `properties` объектов до проверки входа и рендера (входные данные агента не перетираются). `terms.near = {<слот>: radius_m}` — только если в отрендеренном `near` есть слоты.
3. **R73 `next`.** После отказа исполнителя (в `aborts` есть запись после последнего `offered`) для `offered`: «исполнитель отказался (причина в aborts): ждите другого исполнителя или отмените cancel_task».
4. **R75.** `executor_view(...)["previous_result"]` — прежний результат, пока задача `accepted` и `redo_count > 0` (иначе ключа нет).
5. **R77.** `views.DISPATCHER_ACTOR` = `"dispatcher"`.
6. **R78.** `executor_view(...)["is_routed"]` (bool, `route_to` задан). Новая функция фасада `core.wallet_view(conn, executor_id) -> {"balance": int, "pending": int, "movements": [{"amount": int, "title": str|None, "memo": str, "at": str}]}`: движения кошелька как сейчас в `/wallet` (`haatpay` только читается), к каждому — название задачи по `deal_id`; `pending` — сумма `net_to_executor` по задачам исполнителя в `accepted|submitted|disputed`. Записать сигнатуру в журнал (оркестратор внесёт в contracts).

## Тесты

Новые тесты на каждый пункт (схема с `task_title` и без; рендер с очисткой; `default` вложенного `place.radius_m`; агентский радиус 200 действует; `terms.near`; `next` после отказа; `previous_result`; `is_routed`; `wallet_view` с названием и `pending`). Существующие тесты, где меняется **только** текст названия задачи у стартовых шаблонов или `диспетчер`→`dispatcher`, правьте в файлах из `files:`; каждую правку — в журнал. Если такая правка нужна в файле не из `files:` (тесты бота) — не правьте, перечислите в журнале: их поправят задачи бота.

## Готово, когда

`pytest -q` зелёный, кроме тестов бота, перечисленных в журнале как ожидаемые расхождения из-за названия (их должно быть мало; если больше 10 — сообщите DONE_WITH_CONCERNS).

## Нельзя

Менять `hep/haatpay.py`, бот, MCP-инструменты (вид задачи для агента меняется только через `views.py`), DDL.

## Журнал

`docs/plan/journal/T36.md`.
