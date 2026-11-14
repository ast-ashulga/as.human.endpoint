---
id: T48
title: Финальная волна — бот: единые ожидания текста, проверки состояния при доставке
wave: 2
stage: 3
lane: bot
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T43, T44, T45, T46, T40, T42]
files: [hep/bot/app.py, hep/bot/dialog.py, hep/bot/principal.py, hep/bot/executor.py, hep/bot/dispatcher.py, hep/bot/notify.py, hep/bot/slot_ui/checklist.py, hep/bot/slot_ui/photo.py, tests/test_bot_waits.py, tests/test_bot_app.py, tests/test_dialog.py, tests/test_principal_bot.py, tests/test_executor_commands.py, tests/test_dispatcher_bot.py, tests/test_notify.py, tests/test_slot_checklist.py, tests/test_slot_photo.py, tests/test_offers.py]
verify: pytest -q
---

## Цель

Закрыть находки финального ревью волны 2 по боту: I1 и I2 (ожидания текста), M1 и отложенные мелочи бота из журнала.

## Прочитать

- `docs/plan/journal/_run/final-review-wave2.md` — I1, I2, M1 (дословно сценарии и места в коде).
- `docs/plan/rulings.md` — R32, R53, R54, **R57** (обязательный дизайн ожиданий).
- `docs/plan/journal/_run/w2_wait_probe.py` — пробник, воспроизводящий I1/I2.
- `docs/plan/journal/_ledger.md` — строки «Отложено T40/T42/T45/T46» и «В финальную волну».

## Сделать

1. **R57**: `dialog._begin` сохраняет чужой `await`; `app.drop_wait(...)`; все «Отмена», `/start` и любые команды сбрасывают ожидание через него; «Отменено» только при реальном сбросе; единый `until` у трёх видов; просроченное ожидание → текст в `dialog.on_input` (включая `principal.py`, I2); снятый диспетчер → текст в `dialog.on_input`.
2. **M1**: `executor.offer_text` берёт пометки из `executor_view` (`draft_to_dispatcher`, `is_draft`), без своего `_template_status`.
3. `notify.render_redo`: при доставке задача должна быть `accepted` у этого получателя, иначе `[]`; диспетчерская часть `task.disputed` — только если задача ещё `disputed`.
4. Чек-лист: пустой список закрывается только текстом (`InText`), `summary` пустого — «—». Фото: `OSError` при записи файла → та же подсказка, что при ошибке скачивания.
5. Кнопки `task.pending` после отклонения текстом убираются (если сообщение известно; иначе запись в журнал).

## Тесты

- `tests/test_bot_waits.py` (новый): сценарии I1 и I2 из пробника как регрессионные тесты (должны падать на текущем коде); две роли с ожиданиями — «Отмена» одной не оставляет живым другое; `/start` и чужая команда сбрасывают ожидание; просроченное ожидание любого вида передаёт текст в диалог.
- Тесты к пунктам 2–5 в файлах модулей.
- Правка существующих тестов этапов 1–2 из `files:` — только если их утверждения противоречат R57 (записать в журнал каждую).

## Готово, когда

`pytest -q` зелёный; тесты I1/I2 падали до исправления (записать в журнал).

## Нельзя

Менять ядро (`hep/core/*`), MCP, CLI; добавлять действия диспетчера вне бота.

## Журнал

`docs/plan/journal/T48.md`.
