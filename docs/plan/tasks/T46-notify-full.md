---
id: T46
title: Бот — сообщения исполнителю по всем событиям, доработка, очистка диалога
wave: 2
stage: 3
lane: bot
status: todo
model: sonnet
advisor: false
owner: ""
depends_on: [T12, T25, T45]
files: [hep/bot/notify.py, tests/test_notify.py]
verify: pytest -q tests/test_notify.py
---

## Цель

Дописать `hep/bot/notify.py`: рендереры всех событий для исполнителя и споров для диспетчера; доработка запускает слоты заново; отмена, истечение и просрочка закрывают диалог.

## Прочитать

- `docs/telegram-bot.md:94-106` (таблица сообщений), `:153` (споры).
- `docs/plan/contracts.md` §8 «События», §9 `renderer`.

## Сделать

| Событие | Сообщение | Ещё |
| --- | --- | --- |
| `task.settled` | «✅ „<title>“ принято! +<net> ħ на кошелёк.» | — |
| `task.redo` | «✏️ Заказчик просит доработать „<title>“: <comment>. Сдать до <complete_by>» | нет другого активного диалога → `dialog.start_redo`; иначе «Вернитесь к доработке через /my» |
| `task.cancelled` | «⛔ „<title>“ — отменено агентом: <reason>» | очистить диалог этой задачи |
| `task.timeout` | «⛔ „<title>“ — срок вышел» + исход: вернулось заказчику / закрыто / вернулось в очередь | очистить диалог |
| `task.expired` | «⛔ „<title>“ — закрыто: срок задания вышел» | очистить диалог |
| `task.disputed` | исполнителю: «⚖️ Заказчик оспорил „<title>“: <reason>. Решит диспетчер»; диспетчеру — `dispatcher.dispute_message` | человек, который и исполнитель, и диспетчер, получает оба |
| `task.refunded` | исполнителю: «⚖️ Спор по „<title>“ решён в пользу заказчика»; диспетчеру — «Спор закрыт» | — |

- «Очистить диалог» — `doc('dialog', recipient)` сбрасывается, только если `task_id` совпадает.
- Отправка — без `parse_mode`; время — `clock.fmt_local(…, cfg.tz)`.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- события `task.redo`, `task.timeout`, `task.disputed` и др. — `make_task` в нужном состоянии + прямой `core.events.emit(...)`; не вызывать `review`/`timers` (T24, T22 могут быть ещё не готовы).

## Тесты (`tests/test_notify.py`) — части критериев №10, №12, №15

- `test_each_event_text` (параметризованный).
- `test_redo_restarts_slots_with_comment`.
- `test_redo_while_busy_points_to_my`.
- `test_cancel_clears_dialog_next_input_says_no_task`.
- `test_dispute_both_roles_same_person`.
- `test_restart_no_double_delivery`.

## Журнал

`docs/plan/journal/T46.md` — пишет исполнитель (карточку не правит).
