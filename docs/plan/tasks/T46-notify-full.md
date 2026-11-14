---
id: T46
title: Бот — сообщения исполнителю по всем событиям, доработка, очистка диалога
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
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
| `task.cancelled` | у исполнителя задачи: «⛔ „<title>“ — отменено агентом: <reason>»; задачу ещё никто не брал (R35): «⛔ Предложение „<title>“ отменено» | очистить диалог этой задачи |
| `task.timeout` | «⛔ „<title>“ — срок вышел» + исход: вернулось заказчику / закрыто / вернулось в очередь | очистить диалог |
| `task.expired` | у исполнителя задачи: «⛔ „<title>“ — закрыто: срок задания вышел»; задачу ещё никто не брал (R35): «⛔ Предложение „<title>“ закрыто: срок вышел» | очистить диалог |
| `task.disputed` | исполнителю: «⚖️ Заказчик оспорил „<title>“: <reason>. Решит диспетчер»; диспетчеру — `dispatcher.dispute_message` | человек, который и исполнитель, и диспетчер, получает оба |
| `task.refunded` | исполнителю: «⚖️ Спор по „<title>“ решён в пользу заказчика»; диспетчеру — «Спор закрыт» | — |

- «Очистить диалог» — `doc('dialog', recipient)` сбрасывается, только если `task_id` совпадает (R32: через `store.doc_get/doc_put` в своей `store.tx`, `dialog.py` не трогать).
- Кнопки старого предложения при отмене не убираются: `message_id` предложения нигде не хранится (R35).
- Отправка — без `parse_mode`; время — `clock.fmt_local(…, cfg.tz)`.


## Сигнатура рендерера и доставка (R21, R13; `contracts.md` §9)

- Каждый рендерер — `@renderer(kind)` функция **`renderer(conn, cfg, event, recipient, ctx)`** → список `(text, buttons, photos)`. `ctx` — обычный `Ctx` получателя, собранный `notify.deliver_pending` на эту доставку (T12): `ctx.executor`, `ctx.is_dispatcher`, `ctx.adapter`, синтетический `ctx.ev` из чата получателя. Через него вызывайте `dialog.start_redo(ctx, task_id, comment)` и `dispatcher.dispute_message(ctx, task)`. Старая 4-аргументная форма `(conn, cfg, event, recipient)` недействительна.
- Вид события без рендерера доставка закрывает как пропущенное с записью в лог (событие теряется): зарегистрируйте рендереры для `task.redo`, `task.timeout`, `task.expired`, `task.disputed`, `task.refunded` (сейчас их нет).
- `deliver_pending` после 5 неудач не по вине Telegram закрывает доставку как пропущенную (`notify.MAX_ATTEMPTS`); тексты ≤ 4096 символов, `callback_data` ≤ 64 байт (R13).
- Получатели `task.disputed`/`task.refunded` для диспетчеров дописывает T25, `task.timeout` при обнулённом `executor_id` — T23 (явные `recipients`).

## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- события `task.redo`, `task.timeout`, `task.disputed` и др. — `make_task` в нужном состоянии + прямой `core.events.emit(...)`; не вызывать `review`/`timers` (T24, T22 могут быть ещё не готовы).

## Тесты (`tests/test_notify.py`) — части критериев №10, №12, №15

- `test_each_event_text` (параметризованный).
- `test_redo_restarts_slots_with_comment`.
- `test_cancelled_untaken_offer_text` — у получателя без задачи: «⛔ Предложение „<title>“ отменено»; `task.expired` так же (R35).
- `test_redo_while_busy_points_to_my`.
- `test_cancel_clears_dialog_next_input_says_no_task`.
- `test_dispute_both_roles_same_person`.
- `test_restart_no_double_delivery`.

## Журнал

`docs/plan/journal/T46.md` — пишет исполнитель (карточку не правит).
