---
id: T45
title: Бот — диспетчер (одобрение черновиков, шаблоны, навыки, споры)
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T12, T33, T24, T26]
files: [hep/bot/dispatcher.py, tests/test_dispatcher_bot.py]
verify: pytest -q tests/test_dispatcher_bot.py
---

## Цель

Все действия диспетчера — только здесь, в боте, через `hep.core.dispatch`. Консоль и MCP их не содержат.

## Прочитать

- `docs/telegram-bot.md:126-157` (сообщения и правила), `:169-181` (команды).
- `docs/plan/contracts.md` §8 `dispatch.py`, §9 префиксы `dp`, `dr`, `tv`.

## Сделать

1. `@renderer('task.pending')` — сообщение по образцу `docs/telegram-bot.md:130-140` (шаблон и кто создал, задание, слоты с условиями `why (text, если rating = bad)`, награда, риск «(оценка платформы)», доказательность, «Адресовано: всем исполнителям | @user») + `✅ Одобрить` (`dp:<id>:ok`), `⛔ Отклонить` (`dp:<id>:no`).
2. `dp:ok` → `dispatch.approve_pending` → «Одобрено, задание разослано». `dp:no` → `expect_text('reject_reason', {task_id})`, «Напишите причину одним сообщением» → `dispatch.reject_pending`.
3. `@renderer('template.created')` — «🧪 Новый черновик <ref> от <agent_id>» + «Посмотреть» (`tv:<ref>`; если `callback_data` длиннее 64 байт — без кнопки, с подсказкой `/template <ref>`).
4. `dispute_message(ctx, task) -> (text, buttons)` — публичная функция для T46: причина спора, краткий результат, «решить до <deadline_at>», кнопки «В пользу исполнителя» (`dr:<id>:executor`) / «В пользу заказчика» (`dr:<id>:caller`). `dr:*` → `dispatch.resolve_dispute`.
5. Команды, все `role='dispatcher'`: `/pending`, `/drafts`, `/template <ref>`, `/verify <ref> [public|private]`, `/deprecate <ref> [преемник]`, `/block <ref> <причина…>`, `/grant <@user> <навыки…>`, `/executors`, `/all`, `/resolve <task_id> executor|caller [заметка…]`. Ошибки `HepError` → текст `message`. Неверные аргументы → строка использования.


## Проверка роли (R17, R18; граница доверия)

- Кнопки `dp`, `dr`, `tv` и ожидание `reject_reason` — `@callback`/`@awaiting`: маршрутизатор роль у них **не проверяет** (только у `@command(role='dispatcher')`). Первой строкой каждого такого обработчика проверьте `ctx.is_dispatcher` (он учитывает R10: ник `tg<цифры>` диспетчером не считается); не диспетчер — «Действие недоступно» и **ни одного вызова `hep.core.dispatch`**. `callback_data` нельзя считать доказательством роли: пересланную кнопку нажмёт кто угодно.
- Обработчики сами ловят `HepError` и отвечают его `message` (или конкретным русским текстом: «Задание уже обработано» для `task_unavailable`).

## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- задача в `pending` и событие `task.pending` — `make_draft` + `make_task(state='pending')` + `core.events.emit('task.pending', …)`;
- задача в `disputed` — `make_task(state='disputed', …)` + `emit('task.disputed')`.

## Тесты (`tests/test_dispatcher_bot.py`) — части критериев №3, №5, №7, №12

- `test_pending_approve_flow`.
- `test_pending_reject_asks_reason_then_blocks`.
- `test_non_dispatcher_cannot_use_commands`.
- `test_grant_then_offer_arrives` — `/grant @qa dev.qa` → `ui_test` предлагается этому человеку.
- `test_verify_and_deprecate_commands`.
- `test_resolve_command_and_buttons`.
- `test_non_dispatcher_cannot_press_dispatcher_buttons` — обычный исполнитель нажимает `dp:<id>:ok`, `dp:<id>:no`, `dr:<id>:executor`, `tv:<ref>` и шлёт текст в ожидании `reject_reason`: отказ, задача и шаблон не изменились, `hep.core.dispatch` не вызывался.
- `test_username_looking_like_chat_id_is_not_dispatcher` (R10).

## Нельзя

Рендереры `task.disputed`/`task.refunded` (их владелец — T46, он вызывает `dispute_message`).

## Журнал

`docs/plan/journal/T45.md` — пишет исполнитель (карточку не правит).
