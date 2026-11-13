---
id: T06
title: Ядро — основа (задача, сроки, исполнители, мандат, события, закрытие с деньгами)
wave: 1
stage: 1
lane: core
status: in_progress
model: opus
advisor: true
owner: sonnet-impl
depends_on: [T02, T05]
files: [hep/core/__init__.py, hep/core/_task.py, hep/core/deadlines.py, hep/core/executors.py, hep/core/mandate.py, hep/core/events.py, hep/core/timers.py, tests/test_core_base.py]
verify: pytest -q tests/test_core_base.py
---

## Цель

Фундамент ядра, на который опираются все остальные его части. `_task.py` и `deadlines.py` пишутся окончательно и замораживаются; `executors.py` — полностью; `mandate.py` и `events.py` — честно, но упрощённо (довести — T20, T25). Путь задачи (`human`, `take`, `submit`, `accept`) — следующая задача T14.

## Прочитать

- `docs/plan/contracts.md` §2, §8 («Документы», `_task.py`, `core/executors.py`, `deadlines.py`, «События», фасад), §7 (вызовы ХаатПэй).
- `docs/protocol.md:198-255` (жизненный цикл и сроки), `:257-276` (мандат).
- `docs/haatpay.md:98-108` (деньги одной задачи).

## Сделать

1. **`_task.py`** полностью по контракту: `load`, `load_for_mandate`, `save`, `transition` (условный `UPDATE … WHERE id=? AND state IN (…)`; 0 строк → `task_unavailable`; запись `{state, at, actor, note}` в `history`), `finish_payout`, `finish_refund` — единственные места, где задача закрывается с деньгами.
2. **`deadlines.py`** полностью: `initial`, `accept_by`, `complete_by`, `review_by`, `sla_total` — формулы `docs/protocol.md:244-255`.
3. **`executors.py`** полностью по контракту: id `tg<chat_id>`, alias по контракту, `legal_status: self_employed_demo`, повтор регистрации обновляет имя; диспетчер — username или `tg<id>` из `cfg.dispatchers`, у него все навыки.
4. **`mandate.py`** (упрощённо): `load_checked(conn, mandate_id, agent_id)` — `no_mandate → mandate_revoked → mandate_expired → agent_mismatch`; `check_template(mandate, template_id, is_draft)` — маска `fnmatch` (`template_denied`), `drafts_denied`; `check_budget(mandate, reward)` — `over_limit`, `no_budget`; `reserve/settle/release`. `get_mandate` — заглушка (T20).
5. **`events.py`** (упрощённо): `emit` по контракту; получатели `task.offered` — зарегистрированные исполнители с навыками, совпадающие с `route_to`, без задачи в `accepted`; события с исполнителем задачи — ему; остальные — пустой список (T25).
6. **`timers.py`**: `apply_due` и `sweep` — заглушки, возвращающие 0 (T22).
7. **`__init__.py`**: фасад по контракту (реэкспорт; функции, которых ещё нет, — из заглушек T01).

## Тесты (`tests/test_core_base.py`)

- `test_transition_conditional` — второй переход из того же состояния → `task_unavailable`; `history` пополняется.
- `test_finish_payout_and_refund` — задача, собранная прямой вставкой строки `task` + `haatpay.create_payment`: `finish_payout` → `settled`, 90/10, мандат `spent`; другая → `finish_refund(to='expired')` → деньги у принципала; `haatpay.audit().ok`.
- `test_deadlines_formulas` — walk: `deadline_at = created + 48 ч`, `work_by = deadline − 12 ч`; `accept_by` упирается в `work_by`; `review_by` не позже `deadline_at`.
- `test_executor_register_alias_stable`, `test_dispatcher_has_all_skills`, `test_find_by_handle_case_insensitive`.
- `test_mandate_checks_order`.
- `test_events_offered_recipients_basic`.

## Нельзя

`create.py`, `lifecycle.py`, `review.py`, `views.py` (T14); `dispatch.py` (T33); бот, MCP, консоль.

## Журнал

`docs/plan/journal/T06.md` — пишет исполнитель (карточку не правит).
