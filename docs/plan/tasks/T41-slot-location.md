---
id: T41
title: Бот — слот location (строгий радиус, lenient, живая трансляция)
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T11, T13]
files: [hep/bot/slot_ui/location.py, tests/test_slot_location.py]
verify: pytest -q tests/test_slot_location.py
---

## Цель

Модуль `hep/bot/slot_ui/location.py` по интерфейсу «Слот в боте».

**Экспорт модуля (контракт слота, `contracts.md` §9).** Модуль экспортирует `TYPE`, `ask`, `handle`, `summary`. У слота `location` нет собственных кнопок (`BUTTON_PREFIX` не нужен); `@callback` для `sk`/`ch`/`ck`/`ph` не регистрируйте — их регистрирует `dialog.py` (T11). Значение (`slots.check_value`) тоже проверяет движок: возвращайте `('done', значение)`, а сами шлите только подсказки о неверном типе ввода. Кнопка «⏭ Пропустить» для необязательного слота — `slot_ui.skip_row` (`sk:`), её обрабатывает движок.

## Прочитать

- `docs/telegram-bot.md:72` (поведение), `docs/protocol.md:47`, `:285`, `:289` (lenient).
- `docs/plan/contracts.md` §5 `slots.check_value` (тексты ошибок там), §9.

## Правила

- `ask`: `adapter.request_location(chat, slot_ui.header(task, idx) + prompt (номер шага не формировать самому и в тестах не проверять, R39))`; при `slot.live` добавить подсказку: «Нужна живая трансляция: 📎 → Геопозиция → „Транслировать геопозицию“».
- `handle(InLocation)`: значение `{lat, lon, at: iso(date), live}` → `slots.check_value(slot, value, rendered=task.rendered, lenient=cfg.geo_lenient)`:
  - `SlotError` → текст ошибки («Вы в 3,2 км от места, нужно не дальше 1,5 км») и `('stay', None)`;
  - успех → `adapter.remove_keyboard(chat, '📍 Принято: 64 м от места')` (или «📍 Принято» без `near`; при `within: False` и lenient — «📍 Принято с пометкой: вне радиуса») и `('done', value)`.
- Не геопозиция → «Сейчас нужна геопозиция: нажмите кнопку „📍 Отправить геопозицию“».
- `summary` → «📍 64 м от места» / «📍 вне радиуса (lenient)» / «📍 отмечено».

## Тесты (`tests/test_slot_location.py`)

- `test_far_rejected_with_distance_text` — Порт Батуми, точка в 3,2 км, радиус 1,5 км.
- `test_near_accepted_distance_and_within`.
- `test_lenient_accepts_far_with_flag` — `cfg.geo_lenient=True` → `within: False`.
- `test_live_required_rejects_static_point` (критерий №16).
- `test_text_instead_of_location_hint`.

## Журнал

`docs/plan/journal/T41.md` — пишет исполнитель (карточку не правит).
