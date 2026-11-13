---
id: T12
title: Бот — предложение задания, «Взять», доставка событий (скелет)
wave: 1
stage: 1
lane: bot
status: done
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T10, T11, T14]
files: [hep/bot/executor.py, hep/bot/notify.py, tests/test_offers.py]
verify: pytest -q tests/test_offers.py
---

## Цель

Человек получает предложение задания, нажимает «✅ Взять» и попадает в диалог; после приёмки получает «+N ħ». Доставка событий идёт по таблице `event_delivery` и не повторяется после перезапуска.

## Прочитать

- `docs/plan/contracts.md` §8 «События», §9 «Бот» (`renderer`), префиксы `take`, `hide`.
- `docs/telegram-bot.md:32-64` (предложение: обязательные части, пометки, старые кнопки), `:94-106` (сообщения потом), `:159-183` (`/start`, `/help`).

## Сделать

1. `notify.py`:
   - `deliver_pending(bot)`: `store.pending_deliveries`; для каждой строки — `RENDERERS[kind](conn, cfg, event, recipient, ctx)` (R21; `ctx` — `Ctx` получателя, собранный `deliver_pending`) → список сообщений `(text, buttons, photos)`; отправить; `mark_delivered`. Нет рендерера → `mark_delivered` без отправки (лог). Ошибка отправки → не отмечать, повторить на следующем шаге.
   - Рендереры скелета: `task.offered` (текст предложения — функция `executor.offer_text` + кнопки), `task.settled` («✅ „<title>“ принято! +<net> ħ на кошелёк.»), `task.cancelled` («⛔ „<title>“ — отменено агентом: <reason>»).
2. `executor.py`:
   - `offer_text(conn, task, cfg) -> str` — эмодзи-заголовок `🧭 <title>`, отрендеренный `brief`, «Награда: N ħ (на кошелёк M ħ после комиссии)», «Взять до: <accept_by по cfg.tz>», «Заказчик — ИИ-агент от имени: <principal.name>», «Нельзя: …» из `safety.prohibited` (если есть); пометки «🧪 новый тип задания», «🧪 Взяв задание, вы одобряете черновик», «🔁 продолжение задания tsk_…» по `docs/telegram-bot.md:57-60`.
   - Кнопки `✅ Взять` (`take:<id>`), `🙈 Скрыть` (`hide:<id>`).
   - `@callback('take')`: `core.take`; успех → `clear_buttons` и `dialog.start`; `task_unavailable` → «Задание уже недоступно» и `clear_buttons`; `executor_busy` → «Сначала сдайте текущее задание или откажитесь от него: /my».
   - `@callback('hide')`: `core.hide` (до T23 может бросать `NotImplementedError` → «Скрыто»), `clear_buttons`.
   - `@command('start')`: приветствие (прототип HaaT, задания дают ИИ-агенты, хаатики — внутренняя валюта, не деньги) + список доступных заданий кнопками. `@command('help')` — то же без списка.

## Тесты (`tests/test_offers.py`) на `FakeAdapter`

- `test_offer_contains_required_parts` — «ИИ-агент», имя принципала, «90 ħ» для walk / «18 ħ» для review_merge, срок, запреты.
- `test_take_starts_dialog`.
- `test_take_race_second_sees_unavailable` — два исполнителя, оба нажимают «Взять» → первый в диалоге, второй «Задание уже недоступно».
- `test_stale_offer_after_cancel` — отмена задачи, затем нажатие → «Задание уже недоступно».
- `test_settled_message_and_no_double_delivery` — после `accept` одно сообщение «+18 ħ»; новый `Bot` на той же базе ничего не шлёт повторно.

## Нельзя

`/tasks`, `/my`, `/abort`, `/wallet` (T43); рендереры принципала и диспетчера (T44, T45).

## Журнал

`docs/plan/journal/T12.md` — пишет исполнитель (карточку не правит).
