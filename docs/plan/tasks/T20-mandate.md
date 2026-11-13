---
id: T20
title: Мандат — полный порядок проверок, ledger, get_mandate
wave: 2
stage: 2
lane: core
status: todo
model: sonnet
advisor: false
owner: ""
depends_on: [T13]
files: [hep/core/mandate.py, tests/test_mandate.py]
verify: pytest -q tests/test_mandate.py
---

## Цель

Довести `hep/core/mandate.py` до спецификации: все проверки в правильном порядке с правильными кодами, учёт `reserved`/`spent`, представление `get_mandate` с `available_now`.

## Прочитать

- `docs/protocol.md:257-276` (мандат, порядок проверок).
- `docs/agent-interface.md:142-144`, `:153-167` (порядок проверок), `:319-325` (`get_mandate`).
- `docs/plan/contracts.md` §8 «Документы» (форма мандата).

## Правила

- Порядок: существует (`no_mandate`) → не отозван (`mandate_revoked`) → не истёк по `valid_until` относительно `clock.now()` (`mandate_expired`) → `agent == '*'` или совпадает (`agent_mismatch`). Это шаг 2: до него про шаблоны и исполнителей ничего не сообщается.
- `check_template(mandate, template_id, is_draft)`: любая маска из `templates` совпадает через `fnmatch.fnmatchcase` (`*` — всё) → иначе `template_denied`; `is_draft and not allow_drafts` → `drafts_denied`. Отсутствие `allow_drafts` = `False` (флаг выключен по умолчанию).
- `check_budget(mandate, reward)`: `reward > per_task` → `over_limit`; `reserved + spent + reward > total` → `no_budget`. Кошелёк (`insufficient_funds`) проверяет ХаатПэй следующим шагом — коды разные.
- `reserve(+r)`, `settle(reserved −r, spent +r)`, `release(reserved −r)` — внутри транзакции вызывающего.
- `get_mandate(conn, agent_id, mandate_id=None)` (публичная, своя транзакция): `{id, status, valid_until, principal: {name, kind}, account, balance, templates, allow_drafts, limits, reserved, spent, telegram_connected: bool, available_now}`; `available_now = max(0, min(per_task, total − reserved − spent, balance))`. Сам мандат проверяется теми же четырьмя шагами.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- мандаты с нужными полями — прямым `store.doc_put('mandate', …)`.

## Тесты (`tests/test_mandate.py`) — часть критериев №8 и №13

- `test_order_revoked_before_anything` — отозванный мандат → `mandate_revoked`, даже если агент не совпадает.
- `test_expired`, `test_agent_mismatch`, `test_no_mandate`.
- `test_template_mask_denied` — маска `["hep.demo/*"]`, шаблон `hep.dev/ui_test` → `template_denied`.
- `test_drafts_denied_by_default` — мандат без `allow_drafts`.
- `test_over_limit_and_no_budget`.
- `test_ledger_reserve_settle_release`.
- `test_get_mandate_available_now` — 10 000 на кошельке, `per_task` 500 → 500; после трат до `total − 100` → 100; кошелёк 30 → 30.

## Нельзя

Менять файлы других задач; проверять кошелёк здесь.

## Журнал

`docs/plan/journal/T20.md` — пишет исполнитель (карточку не правит).
