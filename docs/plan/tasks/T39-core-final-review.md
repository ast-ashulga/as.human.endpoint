---
id: T39
title: Финальное ревью — ядро: task.submitted при возврате, получатели pending, деньги по спору
wave: 2
stage: 4
lane: core
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T36, T37, T38, T55, T71]
files: [hep/core/lifecycle.py, hep/core/events.py, hep/core/views.py, tests/test_lifecycle.py, tests/test_events.py, tests/test_views.py, tests/test_timers.py]
verify: pytest -q
---

## Цель

Ядерная часть находок финального ревью (`docs/plan/journal/_run/smoke/final-review.md`, I1, I2, M5).

## Прочитать

`docs/plan/rulings.md` — **R87, R88 (получатели), R89 (`wallet_view`)**; R40, R72, R76 (как устроены получатели); `hep/core/lifecycle.py` (`_after_abort`, путь таймаута доработки), `hep/core/events.py`, `hep/core/views.py` (`wallet_view`).

## Сделать

1. **R87.** Возврат задачи в `submitted` с прежним результатом (отказ во время доработки и истечение `complete_by` во время доработки) эмитит `task.submitted` в той же транзакции; получатели — как у обычной сдачи.
2. **R88.** `task.cancelled|expired` задачи без доставленного `task.offered` (была в `pending`) получают диспетчеры, которым доставлено `task.pending` этой задачи. Остальные правила получателей не меняются.
3. **R89.** `wallet_view`: `pending` — только `accepted|submitted`; новое поле `disputed` (сумма `net_to_executor` задач в споре).

## Тесты

На каждый пункт, тест падает до исправления. Существующие тесты правьте только там, где правило меняет ожидание (в журнал).

## Нельзя

Менять бот, `haatpay.py`, DDL, переходы состояний.

## Журнал

`docs/plan/journal/T39.md`.
