---
id: T27
title: Финальная волна — ядро: адресат-диспетчер, hide, work_by, порядок проверок, история
wave: 2
stage: 2
lane: core
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T21, T22, T23, T24, T26]
files: [hep/core/lifecycle.py, hep/core/review.py, hep/core/create.py, hep/core/views.py, hep/core/timers.py, hep/core/executors.py, tests/test_lifecycle.py, tests/test_review.py, tests/test_human.py, tests/test_views.py, tests/test_timers.py, tests/test_core_skeleton.py, tests/test_core_base.py]
verify: pytest -q
---

## Цель

Закрыть находки финального ревью волны 2 по ядру (M2–M5) и отложенные мелочи ядра из журнала.

## Прочитать

- `docs/plan/journal/_run/final-review-wave2.md` — M2, M3, M4, M5 и «Already in the ledger».
- `docs/plan/rulings.md` — R45, R46, R48, **R58–R61**.
- `docs/plan/journal/_ledger.md` — «В финальную волну» для T21, T22, T23.
- `docs/plan/journal/_run/w2_money_probe.py` — денежный пробник (условие мержа).

## Сделать

1. **R58**: `executors.route_is_dispatcher(conn, route_to, cfg)`; использовать в `create.py` и `views._draft_to_dispatcher`.
2. **R59**: `hide` адресатом → `expire(..., recipients=[])`.
3. **R60**: таймаут по `work_by` без `ever_submitted` → сразу `expired`, `outcome: 'closed'`, без `requeue` и без `task.offered`.
4. **M3/R45**: в `review_task` принципала — `apply_due` после проверки `forbidden`, затем перечитать задачу.
5. **R61**: `views._history` показывает действия диспетчера как «диспетчер»; `decided_by='dispatcher'` и после спора в пользу заказчика (`refunded`).
6. `create.py`: `allow_drafts` проверять до `drafts.resolve_inline` (описание на месте без права на черновики → `drafts_denied`); `route_to` неверного формата (не `@username` и не `tg<цифры>`) → `bad_input` в конверте.
7. `timers.sweep`: в начале — проверка, что вызвано вне транзакции (`RuntimeError`); предупреждение в лог при исчерпании `_MAX_STEPS`; строка в docstring про `submitted` без `review_by`.

## Тесты

К каждому пункту — тест, падающий до правки. Правка существующих тестов из `files:` — только если они закрепляют старое поведение пунктов 1–7 (каждую записать в журнал).

## Готово, когда

`pytest -q` зелёный; `python -I docs/plan/journal/_run/w2_money_probe.py` проходит без ошибок (вывод — в журнал).

## Нельзя

Менять бот, MCP, CLI, `_task.py`, `haatpay.py`; события и таблицу получателей (M6/M7 — вне волны).

## Журнал

`docs/plan/journal/T27.md`.
