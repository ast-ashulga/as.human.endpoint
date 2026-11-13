---
id: T43
title: Бот — команды исполнителя /tasks /my /wallet /abort с причиной
wave: 2
stage: 3
lane: bot
status: todo
model: sonnet
advisor: false
owner: ""
depends_on: [T12, T23]
files: [hep/bot/executor.py, tests/test_executor_commands.py]
verify: pytest -q tests/test_executor_commands.py
---

## Цель

Дописать `hep/bot/executor.py`: всё, что исполнитель делает вне слотов.

## Прочитать

- `docs/telegram-bot.md:85-92` (отказ), `:159-168` (команды для всех), `:183` (справка), `:185-189`.
- `docs/plan/contracts.md` §9 префиксы `my`, `abort`, `abr`; `ctx.expect_text`.

## Сделать

1. `/tasks` — доступные задания (`core.available_tasks`): по сообщению-предложению на задание (`offer_text` + «Взять»/«Скрыть»), не больше 10; пусто → «Сейчас заданий нет. Пришлю, когда появятся».
2. `/my` — `core.my_tasks`: `accepted` → «<title> — сдать до <complete_by>» с кнопками «▶️ Продолжить» (`my:<id>`) и «Отказаться» (`abort:<id>`); `submitted` → «<title> — на проверке до <review_by>».
3. `my:<id>` → если диалог на этой задаче — `dialog.resume`; если это доработка — `dialog.start_redo(ctx, id, extra.last_comment)`.
4. `/wallet` — `haatpay.balance('executor:<id>')` и 5 последних движений (`haatpay.history`).
5. `/abort` — задание в работе; несколько (доработка) — выбрать кнопками `abort:<id>`.
6. `abort:<id>` → «Почему отказываетесь?» кнопки `abr:<id>:0..3`: «Не успеваю», «Не могу попасть на место», «Задание непонятно», «Другое». 0–2 → `core.abort(reason=подпись)`; 3 → `ctx.expect_text('abort_other', {task_id})` и «Напишите причину одним сообщением»; `@awaiting('abort_other')` → `core.abort`.
7. После `abort` — очистить диалог этой задачи и ответить по результату: `returned` → «Задание вернулось заказчику с вашим прежним результатом»; `closed` → «Задание закрыто»; `requeued` → «Задание вернулось в очередь». Плюс «Штрафа нет».
8. `/help` — короткая справка: что это прототип HaaT, задания дают ИИ-агенты, хаатики — внутренняя валюта, не деньги; список команд.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- доработка у занятого исполнителя — `make_task(state='accepted', ever_submitted=1, …)`.

## Тесты (`tests/test_executor_commands.py`) — части критериев №10 и №15

- `test_tasks_lists_available_only`.
- `test_my_shows_continue_and_abort`.
- `test_abort_reason_buttons_and_other_text` — причина видна агенту в `get_task().aborts`.
- `test_abort_outcomes_texts` — три исхода.
- `test_aborter_not_offered_again` — через `/tasks` (`available_tasks`), не через рассылку предложений (это T25).
- `test_wallet_after_settle`.
- `test_busy_cannot_take_second` — «Сначала сдайте текущее задание…».

## Нельзя

Тексты событий (T46), принципал (T44), диспетчер (T45).

## Журнал

`docs/plan/journal/T43.md` — пишет исполнитель (карточку не правит).
