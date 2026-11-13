---
id: T14
title: Ядро — скелет пути review_merge от human до settled
wave: 1
stage: 1
lane: core
status: in_progress
model: opus
advisor: true
owner: sonnet-impl
depends_on: [T06, T03, T04]
files: [hep/core/create.py, hep/core/lifecycle.py, hep/core/review.py, hep/core/views.py, tests/test_core_skeleton.py]
verify: pytest -q tests/test_core_skeleton.py
---

## Цель

Проверенный шаблон проходит путь `human` (по ссылке) → `offered` → `take` → `submit` → `accept` → `settled` с выплатой; `cancel` до сдачи. Модули честные, но упрощённые: волна 2 доводит каждый в отдельной задаче (см. «Что оставить волне 2»).

## Прочитать

- `docs/plan/contracts.md` §2, §8 (фасад, `_task`, `deadlines`, «Вид задачи для агента»).
- `docs/protocol.md:178-255` (вызов `human`, жизненный цикл, сроки).
- `docs/agent-interface.md:169-188` (ответ `human`), `:329-370` (вид задачи).
- Код T06: `hep/core/_task.py`, `deadlines.py`, `mandate.py`, `events.py`, `executors.py`.

## Сделать

1. **`create.py` `human()`** — только `template` строкой (описание объектом → `HepError('bad_template', 'Описание на месте появится в T21')`): конверт → `mandate.load_checked` → идемпотентность (тот же ключ и тот же `request_hash` → вернуть существующую; другой → `idempotency_conflict`) → `templates.resolve` → `mandate.check_template` → `jsonschema` по `input_schema` (`bad_input` с `details.path`) → `slots.render` → награда (`fixed`: `reward` нет или равен) → `mandate.check_budget` → `haatpay.create_payment(payer=mandate.account, idem_key=f'task:{task_id}')` → строка `task` в `offered` со сроками из `deadlines` → `mandate.reserve` → `events.emit('task.offered')`. Всё в одной `store.tx`. Ответ: вид + `terms` + `notices` + `next`.
2. **`lifecycle.py`**: `take` (только `offered`; навыки и `route_to`; занятость → `executor_busy`; `transition(expect='offered')`; `complete_by`), `submit` (`slots.check_result`, `result`, `ever_submitted=1`, `submitted_at`, `review_by`, `submitted`, событие `task.submitted`), `cancel_task` (из `offered/accepted`, если `ever_submitted == 0`, иначе `too_late`; `finish_refund(to='cancelled')`), `available_tasks`, `my_tasks`.
3. **`review.py`**: `review_task(decision='accept')` из `submitted` → `finish_payout(decided_by=actor)`. Не `submitted` → `nothing_to_review`. `redo`/`dispute` → `HepError('not_implemented')` до T24.
4. **`views.py`**: `agent_view(conn, task)` по `agent-interface.md:329-370` (без `path` у фото, без `executor_id`; `executor` — alias; `result`/`evidence` с `submitted`); `get_task`, `list_tasks` (по мандату, новые сверху); `next` — короткая подсказка по состоянию; `executor_view` (минимальный: `title`, `brief`, `slots`, `rendered`, сроки, `reward`, `net`, `principal_name`, `prohibited`); `task_photos`.
5. Каждая публичная функция: своя `store.tx`, в начале `timers.apply_due` (пока заглушка).

## Правила

- Мандат проверяется первым после конверта; о шаблонах и исполнителях до этого ничего не сообщается (`docs/protocol.md:274`).
- `request_hash` = `templates.content_hash({template, input, reward, route_to, parent_task})`.
- `terms.net_to_executor = reward − haatpay.fee_for(reward, cfg.fee_pct)`.
- Оплата в сделку и создание задачи — одна транзакция; при ошибке не остаётся ни сделки, ни задачи (`docs/protocol.md:186`).

## Тесты (`tests/test_core_skeleton.py`)

Фикстура: база, `load_starters`, `mint('principal:demo', 10000)`, мандат `mnd_demo` как в контракте, исполнитель-диспетчер `tg1` (`username: 'disp'`).

- `test_review_merge_happy_path` — `human('hep.dev/review_merge@0.0.1', input, route_to='@disp')` → `offered`, 20 ħ в сделке; `take` → `accepted`; `submit({decision: 'merged', merge_url: 'https://x/1'})` → `submitted`; `review_task(accept)` → `settled`, `payout.net == 18`, `executor:tg1 == 18`, `fee:haat == 2`, мандат `spent == 20, reserved == 0`, `haatpay.audit().ok`.
- `test_idempotent_human` и `test_idempotency_conflict`.
- `test_bad_input_has_path` — без `mr_url` → `bad_input`, `details.path`.
- `test_take_race_second_gets_unavailable`.
- `test_submit_invalid_result_keeps_state` — `merged` без `merge_url` → `bad_result`, состояние `accepted`.
- `test_cancel_before_submit_refunds` и `test_cancel_after_submit_too_late`.
- `test_agent_view_hides_executor_identity` — в JSON нет `tg1`, `disp`, `path`.

## Что оставить волне 2

`pending`, черновики, `hide`, `abort`, переназначения (T23); `redo`, `dispute`, принципал, автоприёмка (T24); таймеры (T22); полный мандат (T20); полный `human` (T21); получатели всех событий (T25); полный вид и `next` (T26).

## Нельзя

Трогать файлы T06; обходить `_task.transition`; бот, MCP, консоль.

## Журнал

`docs/plan/journal/T14.md` — пишет исполнитель (карточку не правит).
