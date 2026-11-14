---
id: T24
title: Приёмка — accept, redo, dispute (агент и принципал), решение спора, автоприёмка
wave: 2
stage: 2
lane: core
status: in_progress
model: sonnet
advisor: true
owner: sonnet-impl
depends_on: [T13, T20]
files: [hep/core/review.py, tests/test_review.py]
verify: pytest -q tests/test_review.py
---

## Цель

Всё, что происходит с задачей в `submitted` и `disputed`: решение агента или принципала (первое окончательное), доработка по правилам, спор и его решение, автоприёмка по молчанию.

## Прочитать

- `docs/protocol.md:217-235` (правила переходов: доработка, молчание, принципал, спор), `:242-255`.
- `docs/agent-interface.md:293-309` (`review_task`).
- `docs/telegram-bot.md:108-124` (принципал), `:151-153` (споры).
- `docs/plan/contracts.md` §8 (`_task.finish_payout`, `finish_refund`).

## Сделать

- `review_task(task_id, decision, comment, actor, actor_id, mandate_id)`:
  - `actor='agent'` — задача по мандату (`load_for_mandate`); `actor='principal'` — `actor_id` должен быть Telegram-исполнителем принципала мандата этой задачи, иначе `forbidden`.
  - Не `submitted` → `nothing_to_review`, `details: {state, decided_by}` (так агент узнаёт, что принципал уже решил).
  - `accept` → `finish_payout(decided_by=actor)`.
  - `redo`: без `comment` → `bad_input`; `redo_count >= redo_limit` → `redo_limit`; `now >= work_by` → `too_late`; иначе `accepted` тому же исполнителю, `redo_count += 1`, `complete_by = deadlines.complete_by(now, …)`, `extra.last_comment`, событие `task.redo {comment, by}`.
  - `dispute`: без `comment` → `bad_input`; → `disputed`, `extra.dispute = {reason, by, at}`, событие `task.disputed`.
- `resolve(conn, task, winner, note, dispatcher_id)` (вызывает T33): только `disputed`; `executor` → `finish_payout(decided_by='dispatcher')`; `caller` → `finish_refund(to='refunded')`, событие `task.refunded`.
- `auto_settle(conn, task)` (для T22) → `finish_payout(decided_by='auto')`.
- `dispute_deadline(conn, task)` (для T22) → `finish_payout(decided_by='auto', note='спор не решён к сроку')`.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- задачи в `submitted`/`disputed` — `make_task(state='submitted', executor_id=…, ever_submitted=1, result=…)`.

## Тесты (`tests/test_review.py`) — части критериев №3, №4, №11, №12

- `test_accept_by_agent`, `test_accept_by_principal_then_agent_nothing_to_review` (с `details.decided_by == 'principal'`).
- `test_principal_wrong_person_forbidden`.
- `test_redo_requires_comment`, `test_redo_limit`, `test_redo_after_work_by_too_late`.
- `test_redo_returns_to_same_executor_with_event`.
- `test_review_merge_redo_limit_zero` — `redo_limit: 0` → сразу `redo_limit`.
- `test_dispute_then_resolve_caller_refunded` — хаатики у принципала, у исполнителя 0.
- `test_dispute_then_resolve_executor_paid`.
- `test_paid_once` — повторный `accept` → `nothing_to_review`, проводка одна.

## Нельзя

Таймеры (T22), действия исполнителя (T23), бот.

## Журнал

`docs/plan/journal/T24.md` — пишет исполнитель (карточку не правит).
