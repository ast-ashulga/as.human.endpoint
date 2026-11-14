---
id: T35
title: Блокировка черновика отклоняет его задачи в pending
wave: 2
stage: 4
lane: templates
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T33, T45, T48]
files: [hep/core/dispatch.py, tests/test_dispatch_core.py, tests/test_dispatcher_bot.py]
verify: pytest -q tests/test_dispatch_core.py
---

## Цель

Решение владельца R66: заблокированный черновик не держит деньги принципала — его задачи в `pending` сразу отклоняются с возвратом.

## Прочитать

- `docs/plan/rulings.md` — R66, R50.
- `hep/core/dispatch.py` — `block_template` (≈ строка 199), `reject_pending` (≈ строка 132: образец отклонения с возвратом).
- `docs/plan/contracts.md` §8 — `_task.finish_refund`, `dispatch`.

## Сделать

1. В `block_template` после `set_status(..., "blocked")`, в той же `store.tx`: найти все задачи с этим `template_ref` (id@version) в состоянии `pending`; для каждой — `extra.rejection = {"reason": f"черновик заблокирован: {reason}"}` и `_task.finish_refund(conn, task, to="rejected", actor=dispatcher_id, note=..., data={"reason": ...})`, как в `reject_pending`.
2. Возвращать запись версии плюс `rejected_tasks: [task_id, ...]`.
3. Задачи в других состояниях (offered/accepted/…) не трогать.

## Тесты (`tests/test_dispatch_core.py`)

- `test_block_rejects_pending_tasks_and_refunds` — черновик с двумя `pending`-задачами: после `/block` обе `rejected`, у каждой `extra.rejection.reason` с причиной, баланс принципала восстановлен, `ledger.reserved == 0`, `haatpay.audit()["ok"]`; `rejected_tasks` — оба id.
- `test_block_leaves_non_pending_tasks` — задача того же черновика в `offered` (одобренная) не меняется.
- `test_block_rollback_on_error` — если `finish_refund` падает на второй задаче, черновик не заблокирован и первая задача осталась `pending` (одна транзакция).
- Тест R50 (не диспетчер → `forbidden`, без изменений) остаётся зелёным.

## Готово, когда

`pytest -q` зелёный.

## Нельзя

Менять `_task.py`, `events.py`, бот, MCP, CLI.

## Журнал

`docs/plan/journal/T35.md`.
