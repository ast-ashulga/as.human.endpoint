---
id: T44
title: Бот — приёмка принципалом (task.submitted, кнопки, /review)
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T12, T24, T25, T26]
files: [hep/bot/principal.py, tests/test_principal_bot.py]
verify: pytest -q tests/test_principal_bot.py
---

## Цель

Принципал получает каждый сданный результат в Telegram и может принять, вернуть на доработку или оспорить — запасной путь, когда сессия агента закончилась.

## Прочитать

- `docs/telegram-bot.md:108-124` (формат сообщения, правила).
- `docs/protocol.md:231-232`.
- `docs/plan/contracts.md` §9 (`renderer`, `expect_text`, префикс `pr`).

## Сделать

1. `@renderer('task.submitted')` — сообщение:
   ```
   📥 Сдано: <title> (<task_id>)
   Агент: <agent_id> · исполнитель <alias> · <reward> ħ
   Проверить до <review_by>, иначе примется автоматически

   <краткая сводка>
   ```
   Сводка по активным слотам через « · »: location → «📍 64 м от места», photo → «📷 4 фото», text → «📝 «первые 60 символов…»», choice → подпись варианта, checklist → «✅ ❌ ✅», url → «🔗 <url>». Кнопки `✅ Принять` (`pr:<id>:acc`), `✏️ Доработать` (`pr:<id>:redo`, только если остались доработки), `⚖️ Оспорить` (`pr:<id>:disp`). Затем фото альбомом (`core.task_photos` → `adapter.send_photos`, по 10).
2. `pr:<id>:acc` → `core.review_task(decision='accept', actor='principal', actor_id=executor_id)` → «✅ Принято, исполнитель получит N ħ», кнопки убрать.
3. `pr:<id>:redo|disp` → `ctx.expect_text('principal_comment', {task_id, decision})`, «Напишите комментарий одним сообщением»; `@awaiting('principal_comment')` → `review_task(...)`.
4. `nothing_to_review` → «Агент уже принял решение: <принято | доработка | спор | закрыто автоматически>».
5. `/review` (роль `principal`) — задачи в `submitted` по мандатам, где этот человек принципал, с теми же кнопками.


## Проверка роли (R17, R18; граница доверия)

- Кнопки `pr:<id>:…` и ожидание `principal_comment` — `@callback`/`@awaiting`, маршрутизатор роль у них **не проверяет**. Первой строкой каждого обработчика проверьте `app.is_principal(ctx.conn, ctx.executor)` (диспетчер принципалом автоматически не считается) и что `<id>` — задача мандата, где этот человек принципал; иначе — «Это действие вам недоступно» и **никаких вызовов `core.review_task`**. Команда `/review` защищена `role='principal'` маршрутизатором.
- Обработчики сами ловят `HepError` (`nothing_to_review` → пункт 4, `redo_limit`, `task_not_found`, `mandate_*`) и отвечают конкретным русским сообщением.
- Рендерер `task.submitted` — функция `renderer(conn, cfg, event, recipient, ctx)` (`contracts.md` §9, R21).

## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- сданная задача с фото — `make_task(state='submitted', result=…)` с файлами в `cfg.media_dir` + `emit('task.submitted')`.

## Тесты (`tests/test_principal_bot.py`) — критерий №11

- `test_submitted_message_and_album`.
- `test_principal_accept_decided_by_principal` — затем MCP-путь `review_task` агента → `nothing_to_review`.
- `test_principal_redo_requires_comment_text`.
- `test_agent_decided_first_button_says_so`.
- `test_no_principal_tg_no_message`.
- `test_non_principal_cannot_press_pr_buttons` — посторонний исполнитель и диспетчер (не принципал) нажимают `pr:<id>:acc` / `redo` / `disp` и шлют текст в ожидании `principal_comment`: отказ, `core.review_task` не вызван, задача не изменилась.
- `test_username_looking_like_chat_id_is_not_principal` (R10) — ник `tg<id>` принципала не даёт его прав.

## Журнал

`docs/plan/journal/T44.md` — пишет исполнитель (карточку не правит).
