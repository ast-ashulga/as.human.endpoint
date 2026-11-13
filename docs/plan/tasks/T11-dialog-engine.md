---
id: T11
title: Бот — движок диалога по слотам и слоты text, url, choice
wave: 1
stage: 1
lane: bot
status: in_progress
model: opus
advisor: true
owner: sonnet-impl
depends_on: [T10, T14]
files: [hep/bot/dialog.py, hep/bot/slot_ui/__init__.py, hep/bot/slot_ui/text.py, hep/bot/slot_ui/url.py, hep/bot/slot_ui/choice.py, tests/test_dialog.py]
verify: pytest -q tests/test_dialog.py
---

## Цель

Движок, который ведёт человека по активным слотам задачи, хранит прогресс в базе (перезапуск ничего не теряет), показывает сводку и сдаёт результат. Плюс три простых типа слотов — их хватает скелету (`review_merge`). Фото, геопозиция и чек-лист — T40–T42 в отдельных модулях по тому же интерфейсу.

## Прочитать

- `docs/plan/contracts.md` §9 «Слот в боте», «Бот», таблица префиксов (`sk`, `sub`, `rst`, `ch`).
- `docs/telegram-bot.md:66-83` (выполнение, сводка, «Сдать», «Заново»), `:185-189`.
- `docs/protocol.md:41-64` (слоты, `when`).

## Сделать

1. `dialog.py`:
   - `SLOT_UI`: собирается из `hep.bot.slot_ui.<type>` для всех шести типов; модуль, которого ещё нет, — пропуск с предупреждением.
   - `start(ctx, task_id)`: `doc('dialog', executor_id) = {task_id, phase: 'slots', index: 0, answers: {}, scratch: {}, await: None}`; сообщение с полным заданием (`core.executor_view`: `brief`, срок сдачи `clock.fmt_local(complete_by, cfg.tz)`) и первый слот.
   - Текущий слот = `slots.active_slots(content.slots, answers)[index]`; номер `[k/n]` считается по активным слотам на этот момент.
   - `on_input(ctx)`: нет диалога → «Сейчас у вас нет задания. /tasks»; `phase == 'summary'` → «Нажмите „Сдать“ или „Заново“»; иначе `SLOT_UI[type].handle(...)`: `stay` — ничего; `done` — `slots.check_value(...)` ещё раз (ошибка → текст ошибки и остаёмся), запись в `answers`, `index += 1`, следующий слот или сводка; `skip` — только для `optional`, ответ не записывается.
   - Кнопки движка: `sk:<task>:<idx>` (пропустить необязательный `text`/`url`), `sub:<task>` → `core.submit(result=answers)` → «📤 Сдано! Заказчик проверит до <review_by>; если не успеет — результат примется автоматически. Награду пришлю сюда»; `rst:<task>` → очистить ответы и начать слоты заново.
   - После каждого `handle` движок сохраняет `scratch[slot_name]` (то, что модуль слота положил в `state`) в `doc('dialog')`: фото и пункты чек-листа переживают перезапуск.
   - `InLocation(live=True)`, пришедшая не на слоте `location` (это обновления живой трансляции), молча игнорируется.
   - Кнопка со старым `task_id` или индексом слота ≠ текущему → «Это уже неактуально» без изменений.
   - Сводка: `summary(slot, value)` каждого активного слота построчно + «Нажимая „Сдать“, вы подтверждаете, что сделали это сами и ничего не нарушили» + кнопки `📤 Сдать`, `↩️ Заново`.
   - `resume(ctx)` — повторить вопрос текущего слота (для «▶️ Продолжить» в `/my`).
   - `start_redo(ctx, task_id, comment)` — то же, что `start`, но с текстом «✏️ Заказчик просит доработать…» (использует T46/T43).
   - `submit` вернул `bad_result` → показать ошибку и вернуть человека к слоту из `details.slot`.
2. `slot_ui/text.py`: `ask` — prompt (+ «⏭ Пропустить» у `optional`); `handle` — `InText` → `('done', text)`, иначе подсказка «Нужен текст». Короткий текст — сообщение вида «Нужно не меньше 20 символов, сейчас 7» (из `SlotError`).
3. `slot_ui/url.py`: как text, проверка `^https?://`.
4. `slot_ui/choice.py`: `ask` — кнопка на каждый вариант `ch:<task>:<idx>:<opt>`; `handle` — `InButton` → `('done', options[opt].value)`; текст вместо кнопки → «Выберите вариант кнопкой».

## Тесты (`tests/test_dialog.py`) на `FakeAdapter` + настоящая база

- `test_review_merge_merged_path` — choice `merged` → url «abc» отклонён → `https://…` принят → сводка → «Сдать» → задача `submitted`, `result == {decision, merge_url}`.
- `test_when_skips_inactive` — `changes` → спрашивается только `comments`.
- `test_restart_mid_dialog_resumes_same_slot` — новый `Bot` и новое соединение посреди слотов; следующий текст попадает в тот же слот (критерий №15).
- `test_restart_button_clears_answers`.
- `test_stale_button_ignored`.
- `test_wrong_input_type_hint` — фото на слоте `text` → подсказка, состояние не меняется.

## Нельзя

Логика фото, геопозиции и чек-листа (T40–T42); выбор задач, «Взять», `/my` (T12, T43).

## Журнал

`docs/plan/journal/T11.md` — пишет исполнитель (карточку не правит).
