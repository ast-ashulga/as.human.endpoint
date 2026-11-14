---
id: T47
title: Бот — UX диалога (подписи в сводке, номер шага без знаменателя)
wave: 2
stage: 3
lane: bot
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T11, T13]
files: [hep/bot/dialog.py, hep/bot/slot_ui/__init__.py, tests/test_dialog.py]
verify: pytest -q tests/test_dialog.py
---

## Цель

Два неудобства живого прогона G1 (`docs/plan/journal/G1.md`, «Неудобства» п. 3 и 4), решения R38 и R39 (`docs/plan/rulings.md`).

## Прочитать

- `docs/plan/journal/G1.md` — «Неудобства», п. 3–4.
- `docs/plan/rulings.md` — R38, R39.
- `hep/bot/dialog.py` — `_summary` (≈ строка 219); `hep/bot/slot_ui/__init__.py` — `header` (≈ строка 20).
- `docs/telegram-bot.md`, раздел «Выполнение» — «с номером шага: «Шаг 2»».

## Сделать

1. `slot_ui.header(task, idx)` возвращает `f"Шаг {k}. "`, где `k` — номер шага среди уже показанных (как сейчас `progress['k']`, по умолчанию `idx + 1`). Знаменатель `/n` убрать полностью. Сигнатуру не менять.
2. `_summary`: вместо `• {name}: …` — `• {one_line(prompt, 40)}: …`, где `one_line` — первая строка `slot['prompt']`, обрезанная до 40 символов с «…» на конце при обрезке. Если `prompt` пуст — имя слота.
3. Обновить тесты T11 в `tests/test_dialog.py`, которые проверяют `[k/n]` и `• <name>:`.

## Тесты (`tests/test_dialog.py`)

- `test_step_header_has_no_total` — шаблон с условным слотом (`review_merge`): первый вопрос начинается с «Шаг 1. », второй — с «Шаг 2. »; в текстах нет `/`-знаменателя вида `[1/1]`.
- `test_summary_uses_prompt_not_slot_name` — в сводке `review_merge` есть «Ваше решение по MR?» и нет `decision:`/`merge_url:`.
- `test_summary_long_prompt_truncated` — prompt длиннее 40 символов обрезан с «…».

## Готово, когда

`pytest -q tests/test_dialog.py` и полный `pytest -q` зелёные.

## Нельзя

Менять слот-модули (`slot_ui/*.py`, кроме `__init__.py`), `slots.py`, сигнатуру `header`, тексты вопросов шаблонов.

## Журнал

`docs/plan/journal/T47.md` — пишет исполнитель (карточку не правит).
