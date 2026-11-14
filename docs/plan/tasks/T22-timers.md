---
id: T22
title: Таймеры — ленивая проверка сроков и sweep
wave: 2
stage: 2
lane: core
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T23, T24]
files: [hep/core/timers.py, tests/test_timers.py]
verify: pytest -q tests/test_timers.py
---

## Цель

`timers.apply_due(conn, task_id)` и `sweep(conn, cfg)`: каждая просроченная задача переходит дальше по правилам 48 часов. Переходы делают функции T23 и T24, здесь — только когда и какую вызвать.

## Прочитать

- `docs/protocol.md:198-255` (жизненный цикл и сроки) — особенно таблицу «Сроки».
- `docs/plan/contracts.md` §8 (`deadlines`, `_task`).
- Код T23 (`lifecycle.expire`, `lifecycle.timeout`) и T24 (`review.auto_settle`, `review.dispute_deadline`).

## Правила (проверять по порядку, повторять, пока задача меняется)

| Состояние | Условие | Действие |
| --- | --- | --- |
| `pending`, `offered` | `now ≥ accept_by` или `now ≥ deadline_at` | `lifecycle.expire` → `expired`, возврат |
| `accepted` | `now ≥ complete_by` | `lifecycle.timeout` (как `abort`: вернуть в `submitted`, закрыть адресную, переназначить) |
| `accepted` | `now ≥ deadline_at` | был результат → `review.auto_settle`; нет → `lifecycle.expire` |
| `submitted` | `now ≥ review_by` | `review.auto_settle` → `settled`, `decided_by: 'auto'` |
| `disputed` | `now ≥ deadline_at` | `review.dispute_deadline` → `settled` в пользу исполнителя |

- Статус мандата (`revoked`, `valid_until` в прошлом) таймеры не останавливает: открытые задачи истекают, автоприёмка и возврат идут как обычно (`mandate.settle/release` статус не проверяют), `apply_due` в `get_task` и `cancel_task` работает при отозванном мандате (см. T20).
- `sweep`: выбрать кандидатов индексами (`state, accept_by`), (`state, complete_by`), (`state, review_by`), (`state, deadline_at`) — `WHERE … <= now`; по каждой задаче `apply_due` в своей транзакции. Возвращает число изменённых задач.
- `apply_due` вызывается внутри уже открытой транзакции вызывающего.
- Повторный `sweep` без сдвига часов ничего не меняет.

## Тесты (`tests/test_timers.py`) на замороженных часах (`clock.freeze`/`advance`) — части критериев №9, №11, №12

- `test_accept_by_expires_and_refunds`.
- `test_complete_by_reassigns_then_expires_after_two` — три просрочки подряд разными исполнителями → `expired`.
- `test_routed_timeout_expires_immediately`.
- `test_timeout_during_redo_returns_submitted`.
- `test_review_by_auto_settles_decided_by_auto`.
- `test_review_by_never_after_deadline` — `review_by ≤ deadline_at` для сдачи за 1 час до `deadline_at`.
- `test_work_by_without_submit_expires`.
- `test_dispute_unresolved_settles_for_executor`.
- `test_lazy_on_get_task` — без `sweep`, `core.get_task` после истечения уже видит `expired`.
- `test_sweep_idempotent`.
- `test_revoked_mandate_does_not_block_timers` — мандат отозван, `accept_by` прошёл: задача `expired`, возврат идёт, `reserved` вернулся в ноль.

## Нельзя

Дублировать логику переходов из T23/T24.

## Журнал

`docs/plan/journal/T22.md` — пишет исполнитель (карточку не правит).
