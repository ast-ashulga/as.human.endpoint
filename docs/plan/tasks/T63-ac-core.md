---
id: T63
title: Приёмочные тесты №8, №9, №13 — идемпотентность, порядок проверок, сроки, мандат
wave: 3
stage: 2
lane: tests
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T21, T22, T43, T46, T27, T48, T71, T72]
files: [tests/test_ac_core.py]
verify: pytest -q tests/test_ac_core.py
---

## Цель

Автотесты критериев №8, №9, №13 дословно по `docs/implementation-plan.md:169-170`, `:174`, на замороженных часах (`clock.freeze`, `clock.advance`).

## Сценарии

- **№8** `test_idempotency_same_and_conflict`, `test_check_order_revoked_before_template`, `test_check_order_revoked_before_not_eligible`.
- **№9** `test_cancel_accepted_notifies_executor` (сообщение в боте), `test_cancel_after_submit_and_during_redo_too_late`, `test_accept_by_expired`, `test_complete_by_reassigns`, `test_two_reassignments_expired`, `test_work_by_without_submit_expired`, `test_review_by_not_after_deadline`, `test_redo_after_work_by_too_late`, `test_money_returned` (проводки и баланс принципала после каждого закрытия).
- **№13** `test_mandate_errors` — `template_denied`, `over_limit`, `no_budget`, `mandate_revoked`, `insufficient_funds` при пустом кошельке.

## Готово, когда

Как в T60.

## Журнал

`docs/plan/journal/T63.md` — пишет исполнитель (карточку не правит).
