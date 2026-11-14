---
id: T20
title: Мандат — полный порядок проверок, ledger, get_mandate
wave: 2
stage: 2
lane: core
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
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
- **Закрытие и чтение не зависят от статуса мандата.** Сейчас `get_task`/`cancel_task` проходят `load_checked`, и отозванный или истёкший мандат не даёт даже прочитать или отменить уже открытую задачу (журнал T14, R19). Дать в `mandate.py` вариант проверки без шагов «отозван» и «истёк» (только `no_mandate` и `agent_mismatch`; форму — ключевое слово у `load_checked` или отдельную функцию — выбрать и записать в журнал, оркестратор внесёт в `contracts.md` §8): им пользуются `get_task`/`list_tasks` (T26) и `cancel_task` (T23). Создание задачи (`human`) по-прежнему идёт через полную проверку. `reserve/settle/release` статус мандата не проверяют и после отзыва закрывают сделки как обычно.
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
- `test_revoked_or_expired_lookup_for_read_and_cancel` — вариант проверки без статуса пропускает отозванный и истёкший мандат, но по-прежнему даёт `no_mandate` и `agent_mismatch`; `load_checked` отвергает по-прежнему.
- `test_get_mandate_available_now` — 10 000 на кошельке, `per_task` 500 → 500; после трат до `total − 100` → 100; кошелёк 30 → 30.

## Нельзя

Менять файлы других задач; проверять кошелёк здесь.

## Журнал

`docs/plan/journal/T20.md` — пишет исполнитель (карточку не правит).
