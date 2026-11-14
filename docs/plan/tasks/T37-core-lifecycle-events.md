---
id: T37
title: После прогона — ядро: адресный отказ закрывает задачу, получатели событий, review_by
wave: 2
stage: 4
lane: core
status: in_progress
model: sonnet
advisor: true
owner: sonnet-impl
depends_on: [T27, T35]
files: [hep/core/lifecycle.py, hep/core/events.py, hep/core/review.py, tests/test_lifecycle.py, tests/test_events.py, tests/test_review.py, tests/test_timers.py]
verify: pytest -q tests/test_lifecycle.py tests/test_events.py tests/test_review.py tests/test_timers.py
---

## Цель

Переходы и получатели событий по решениям владельца после прогона (`docs/plan/journal/smoke-2026-11-14.md`).

## Прочитать

- `docs/plan/rulings.md` — **R72, R73 (переход), R76 (только получатели), R84**; а также R35, R40, R45 (как устроены получатели сейчас).
- `docs/plan/contracts.md` §8 (ядро, события, «Правила ядра волн 2 и финальной»).
- `hep/core/events.py` (`_default_recipients`, `_offer_recipients`, `principal_recipient`), `hep/core/lifecycle.py` (`requeue`, `_after_abort`), `hep/core/review.py` (`_redo`).

## Сделать

1. **R72.** `_offer_recipients` для `task.cancelled|task.expired` исключает исполнителей из `task["excluded"]`.
2. **R73.** Отказ (`/abort` → путь `requeue`) адресата задачи с `route_to` → задача сразу закрывается тем же путём, что истечение `accept_by` (`expired`, возврат денег, резерв мандата снимается, событие `task.expired` по обычным правилам), в той же транзакции. Исход для бота — тот, что даёт закрытие (не `requeued`). Неадресная — как сейчас.
3. **R76.** Принципал (через `principal_recipient`) получает `task.redo`, `task.settled`, `task.disputed`, `task.refunded` задачи, если ему был доставлен (`delivered_at` не NULL) `task.submitted` этой задачи. Без дублей с другими получателями (если принципал — тот же человек, что исполнитель или диспетчер, получатель один).
4. **R84.** `_redo` ставит `review_by = None`.

## Тесты

На каждый пункт, включая: отказавшийся не получает `task.cancelled`; адресный отказ → `expired` + деньги вернулись (`haatpay.audit().ok`); неадресный → `offered`; принципал без доставленного `task.submitted` не получает `task.settled`; принципал = исполнитель — один получатель; `review_by` после `redo` — `None`, после повторной сдачи — новый.

## Нельзя

Менять `views.py` (подсказки `next` делает T36), бот, `haatpay.py`, DDL.

## Журнал

`docs/plan/journal/T37.md`.
