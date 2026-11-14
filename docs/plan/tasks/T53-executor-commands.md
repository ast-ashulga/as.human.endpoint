---
id: T53
title: После прогона — команды исполнителя: /tasks, /my, /wallet, адресное предложение
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T36, T49]
files: [hep/bot/executor.py, tests/test_executor_commands.py, tests/test_offers.py]
verify: pytest -q tests/test_executor_commands.py tests/test_offers.py
---

## Цель

Команды и предложение исполнителю по итогам прогона (`docs/plan/journal/smoke-2026-11-14.md` №17, №21, №22, №24, №18).

## Прочитать

- `docs/plan/rulings.md` — **R68, R69, R78**; R54 (ожидание причины отказа).
- `docs/telegram-bot.md` — команды исполнителя, предложение.
- Код: `hep/bot/executor.py`; из T36: `core.wallet_view`, `executor_view(...)["is_routed"]`, `["title"]`.

## Сделать

1. `offer_text`: при `is_routed` строка «📌 Предложено лично вам» сразу под заголовком.
2. `/tasks`: если у человека есть задания в работе — в конце «У вас в работе: „<название>“ — /my» (несколько — «У вас в работе N заданий — /my»), и при пустом списке тоже.
3. `/my`: по каждой задаче — название, состояние («в работе, шаг k» — `k` из документа диалога `doc('dialog', executor_id)`, если он про эту задачу; «на проверке до …»; «спор — решит диспетчер»), «💰 придёт N ħ», срок. Кнопки как сейчас.
4. `/wallet` через `core.wallet_view`: «Баланс: N ħ», при `pending > 0` — «Ожидается: N ħ», строки «+27 ħ — за „<название>“ (14.11 15:26)»; без названия — прежний `memo`.
5. Название задачи — `view["title"]` (R69).

## Тесты

На каждый пункт; существующие утверждения про старые тексты правьте только там, где правило меняет текст (записать в журнал).

## Нельзя

Менять другие модули бота, ядро, `haatpay.py`.

## Журнал

`docs/plan/journal/T53.md`.
