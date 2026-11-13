---
id: T10
title: Бот — цикл, маршрутизатор, контекст, ожидание текста
wave: 1
stage: 1
lane: bot
status: done
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T06, T09]
files: [hep/bot/app.py, hep/bot/__main__.py, tests/test_bot_app.py]
verify: pytest -q tests/test_bot_app.py
---

## Цель

Каркас бота: один шаг цикла (`Bot.step`) принимает входящие, регистрирует человека, раздаёт события обработчикам по декораторам, проверяет таймеры и доставляет исходящие события. Сами обработчики пишут другие задачи в своих модулях.

## Прочитать

- `docs/plan/contracts.md` §9 «Бот» и таблица префиксов `callback_data`.
- `docs/telegram-bot.md:13-30` (роли, регистрация), `:185-189` (прогресс диалога в базе).

## Сделать

1. Реестры модуля: `COMMANDS: dict[name, (handler, role)]`, `CALLBACKS: dict[prefix, handler]`, `AWAITING: dict[kind, handler]`, `RENDERERS: dict[kind, handler]`; декораторы `command`, `callback`, `awaiting`, `renderer`. Повторная регистрация того же ключа → `ValueError` (ловит конфликты между модулями).
2. `Ctx` по контракту. `ctx.expect_text(kind, payload)` пишет `dialog.await = {kind, payload}` в `doc('dialog', executor_id)` (создаёт документ, если его нет).
3. `Bot.__init__`: соединение (`store.connect(cfg.db_path)`, если не передано), импорт `HANDLER_MODULES` через `importlib` (модуль, которого ещё нет или в котором `NotImplementedError` при импорте, — предупреждение в лог, не падение).
4. `Bot.step(poll_timeout)`:
   1) `adapter.poll`; для каждого события — `core.register_executor`; `Ctx`;
   2) если в `dialog.await` есть ожидание и событие `InText` не команда — снять ожидание и вызвать `AWAITING[kind](ctx, payload)`;
   3) `InButton` → `CALLBACKS[data.split(':')[0]]`, затем `adapter.answer_button(callback_id)`; неизвестный префикс → ответ «Кнопка устарела»;
   4) `InText` с `/` → `COMMANDS[name]` с проверкой роли: `dispatcher` — `ctx.is_dispatcher`; `principal` — исполнитель совпадает с `principal.telegram` любого мандата (функция `is_principal(conn, executor)`); иначе «Команда недоступна»; неизвестная команда → «Не знаю такой команды. /help»;
   5) прочее → `hep.bot.dialog.on_input(ctx)`;
   6) исключение в обработчике → лог в stderr и «Что-то пошло не так, попробуйте ещё раз», цикл продолжается;
   7) `core.sweep(conn, cfg)`; затем `hep.bot.notify.deliver_pending(bot)`.
5. `run_forever()`: `while True: step()`; `KeyboardInterrupt` → выход без трейсбека.
6. `hep/bot/__main__.py` — то же, что `python -m hep.cli bot`.

## Тесты (`tests/test_bot_app.py`) с `FakeAdapter` и тестовыми обработчиками, зарегистрированными в тесте

- `test_first_message_registers_executor`.
- `test_command_routing_and_roles` — `/x` с `role='dispatcher'` от не-диспетчера → «Команда недоступна».
- `test_callback_routing_and_unknown_prefix`.
- `test_expect_text_survives_restart` — `expect_text`, новый `Bot` на той же базе, текст уходит в `@awaiting`.
- `test_handler_exception_does_not_crash`.
- `test_duplicate_registration_raises`.

## Нельзя

Тексты и логика конкретных ролей (это T12, T43–T46); `parse_mode`.

## Журнал

`docs/plan/journal/T10.md` — пишет исполнитель (карточку не правит).
