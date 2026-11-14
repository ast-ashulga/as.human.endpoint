---
id: T49
title: После прогона — бот: правка сообщений, меню команд, баннер, реестр карточек
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T48, T35]
files: [hep/bot/__main__.py, hep/bot/telegram.py, hep/bot/adapter.py, hep/bot/app.py, hep/bot/slot_ui/__init__.py, hep/cli/commands/bot.py, tests/test_adapter.py, tests/test_bot_app.py, tests/test_cli_skeleton.py]
verify: pytest -q tests/test_adapter.py tests/test_bot_app.py tests/test_cli_skeleton.py
---

## Цель

Основа для остальных исправлений бота после прогона: правка отправленных сообщений, реестр карточек, подпись слота; плюс видимый старт и меню команд.

## Прочитать

- `docs/plan/rulings.md` — **R76 (реестр), R79/R79a (подпись), R83**.
- `docs/plan/contracts.md` §9 (бот), адаптер в `hep/bot/adapter.py` (Protocol и `FakeAdapter`), `hep/bot/telegram.py`.

## Сделать

1. **Адаптер.** В Protocol, `FakeAdapter` и `TelegramAdapter`: `edit_text(chat_id, message_id, text, buttons=None) -> None` (`editMessageText`; `buttons=None` убирает кнопки; ответ Telegram «message is not modified» — не ошибка); `set_commands(commands: list[tuple[str, str]]) -> None` (`setMyCommands`); `get_me() -> dict` (`getMe`). В `FakeAdapter` правки видны тестам (история правок сообщения).
2. **Реестр карточек (R76).** В контексте бота: `ctx.remember_card(task_id, role, kind, message_id)` и `ctx.cards(task_id) -> list[dict]`, `ctx.forget_cards(task_id, message_ids)`; хранение — `doc('cards', task_id)` (список `{chat_id, message_id, role, kind}`), короткая транзакция. Использовать будут T52–T54.
3. **R79a.** `slot_ui.slot_label(slot) -> str` в `hep/bot/slot_ui/__init__.py`: первая фраза `prompt` (до первого `.`, `?`, `!` включительно), если она ≤ 40 символов; иначе `one_line(prompt, 40)`; пустой `prompt` → `name`.
4. **R83.** Старт `python -m hep.cli bot`: баннер в stdout (имя бота из `get_me`, путь к базе, диспетчеры, мандат, число шаблонов, «Готов, жду сообщений»; ANSI-цвет только при `isatty`; без токена). `set_commands` для `/tasks`, `/my`, `/wallet`, `/help` (описания по-русски). Ошибка `get_me`/`set_commands` не мешает старту — WARNING.
5. **R83.** `TelegramNetworkError` в `_answer` и в цикле — одна строка WARNING без traceback; прочие исключения — как сейчас.

## Тесты

Фейк: `edit_text` меняет текст и кнопки; реестр переживает перезапуск `Bot` на той же базе; `slot_label` на примерах из прогона («Вы на месте? Отправьте геопозицию кнопкой ниже.» → «Вы на месте?»; длинная фраза → 40 символов с «…»); баннер выводится и не содержит токен; `set_commands` вызван со списком; сетевой сбой — без traceback в логе (`caplog`).

## Нельзя

Менять `dialog.py`, `notify.py`, `principal.py`, `dispatcher.py`, `executor.py`, `slot_ui/*` кроме `__init__.py`, ядро.

## Журнал

`docs/plan/journal/T49.md`.
