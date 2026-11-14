---
id: T23
title: Жизненный цикл на стороне исполнителя — take, hide, abort, переназначение, отмена
wave: 2
stage: 2
lane: core
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T13, T20]
files: [hep/core/lifecycle.py, tests/test_lifecycle.py, hep/core/_task.py]
verify: pytest -q tests/test_lifecycle.py
---

## Цель

Все переходы, которые запускает исполнитель или отмена агентом, по правилам `docs/protocol.md`, включая три правила отказа, лимит переназначений, адресные задачи и черновики, адресованные диспетчеру.

## Прочитать

- `docs/protocol.md:198-240` (состояния и правила переходов — дословно), `:242-255` (сроки).
- `docs/telegram-bot.md:32-39` (кому предлагать), `:62` (Скрыть у адресата), `:85-92` (отказ), `:187` (одно задание в работе).
- `docs/agent-interface.md:128-136` (`route_to`), `:311-317` (`cancel_task`).
- `docs/plan/contracts.md` §8 (`_task.finish_refund`, `transition`, `deadlines`, `executors`, события).

## Сделать (публичные — своя транзакция и `timers.apply_due` в начале)

- `take(executor_id, task_id)`: только `offered`; `route_to` задан и не этот человек → `task_unavailable`; нет навыков → `forbidden`; уже есть задача в `accepted` (кроме доработки этой же) → `executor_busy`; `transition(expect='offered')`; `executor_id`; `complete_by = deadlines.complete_by(now, sla, work_by)`. Если шаблон — черновик, а взявший — диспетчер → `templates.set_status(screened=True)`.
- `hide(executor_id, task_id)`: адресат адресной задачи → `expire` («отказался адресат»); иначе добавить в `excluded`.
- `abort(executor_id, task_id, reason)` → `'returned' | 'closed' | 'requeued'`. Причина обязательна (`bad_input`). Запись в `aborts` `{executor_id, alias, reason, at}`, событие `task.aborted`. Затем первое подходящее правило:
  1. `ever_submitted` → `submitted` с прежним результатом, `redo_count = redo_limit` (доработок больше нет), `review_by = deadlines.review_by(now, …)` → `'returned'`;
  2. `route_to` задан → `expire` → `'closed'`;
  3. иначе `requeue` → `'requeued'`.
- `timeout(conn, task)` (для T22): то же, что `abort` с причиной «срок вышел», но событие `task.timeout {outcome}` вместо `task.aborted`. Получателя события — исполнителя — вычислять **до** того, как `executor_id` обнуляется (`requeue`, закрытие адресной), и передавать в `emit(..., recipients=[executor_id])` явно: иначе по умолчанию (`task.executor_id`) список окажется пустым (R16). `finish_refund` не принимает `cfg`: события возврата читают `HEP_*` из окружения, тест с нестандартным `Config` задаёт `HEP_*` или передаёт `recipients`.
- `requeue(conn, task)`: если `reassign_count >= 2` → `expire`; иначе `offered`, `executor_id = NULL`, `excluded += [исполнитель]`, `reassign_count += 1`, `accept_by = deadlines.accept_by(now, …)`, событие `task.offered`.
- `expire(conn, task, note)` → `_task.finish_refund(to='expired')`.
- `cancel_task(agent_id, task_id, reason)`: из `pending`, `offered`, `accepted` и только при `ever_submitted == 0`; иначе `too_late` (в том числе во время доработки). Мандат проверяется вариантом без шагов «отозван»/«истёк» (T20): отозванный или истёкший мандат не мешает отменить свою открытую задачу. Возврат → `cancelled`, событие `task.cancelled` исполнителю, если был.
- `submit(executor_id, task_id, result)`: только `accepted` этого исполнителя; `slots.check_result(lenient=cfg.geo_lenient)` → `bad_result`; `result`, `submitted_at`, `ever_submitted = 1`, `review_by`; событие `task.submitted`.
- `available_tasks`, `my_tasks` — как в T14, плюс фильтры: `excluded`, навыки, `route_to`. (`executor_view` — в `views.py`, T26.)


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- задача в доработке — `make_task(state='accepted', ever_submitted=1, redo_count=1, result=…)` (настоящий `redo` — T24);
- получателей `task.offered` здесь не проверять (фильтр `excluded` в событиях — T25): «не предлагается» проверять через `available_tasks` и `task.excluded`.

## Тесты (`tests/test_lifecycle.py`) — части критериев №9, №10, №15

- `test_abort_requires_reason`.
- `test_abort_requeue_excludes_aborter` — отказавшийся в `task.excluded` и не видит задачу в `available_tasks`.
- `test_two_reassignments_then_expired`.
- `test_routed_abort_expires`, `test_routed_hide_expires`, `test_hide_unrouted_only_excludes`.
- `test_abort_during_redo_returns_submitted_no_more_redo`.
- `test_cancel_pending_offered_accepted_ok`, `test_cancel_after_first_submit_too_late` (и во время доработки).
- `test_cancel_accepted_notifies_executor` — у события `task.cancelled` получатель — исполнитель.
- `test_take_draft_by_dispatcher_screens`.
- `test_one_task_at_a_time`.
- `test_concurrent_take_threads` — два потока, два соединения, одновременный `take` → ровно один успех.

## Нельзя

`accept`/`redo`/`dispute` (T24), таймеры (T22), вид для агента (T26).

## Журнал

`docs/plan/journal/T23.md` — пишет исполнитель (карточку не правит).
