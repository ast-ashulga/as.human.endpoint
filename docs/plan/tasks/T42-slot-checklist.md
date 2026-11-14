---
id: T42
title: Бот — слот checklist (пункты по одному, свои подписи кнопок)
wave: 2
stage: 3
lane: bot
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T11, T13, T47]
files: [hep/bot/slot_ui/checklist.py, tests/test_slot_checklist.py, hep/bot/dialog.py]
verify: pytest -q tests/test_slot_checklist.py
---

## Цель

Модуль `hep/bot/slot_ui/checklist.py` по интерфейсу «Слот в боте» (`docs/plan/contracts.md` §9). Образец кода — `hep/bot/slot_ui/choice.py` (T11): сделайте так же.

**Экспорт модуля (контракт слота, `contracts.md` §9).** Модуль экспортирует `TYPE`, `ask`, `handle`, `summary` и `BUTTON_PREFIX = 'ck'`. **Не регистрируйте `@callback` для этого префикса сами:** кнопки `ck` регистрирует `dialog.py` (T11) и передаёт в `handle(..., ev=InButton)` уже проверенными (задание, фаза, индекс, тип слота); свой `@callback` даст «callback уже зарегистрирован». Значение (`slots.check_value`) тоже проверяет движок: возвращайте `('done', значение)`, а сами шлите только подсказки о неверном типе ввода. Кнопка «⏭ Пропустить» для необязательного слота — `slot_ui.skip_row` (`sk:`), её обрабатывает движок. Кнопки `ck:<task>:<idx>:<item>:y|n` приходят в `handle` как `InButton`.

## Правила

- Пункты — `task['rendered']['items'][slot['name']]` (список строк).
- Подписи кнопок — `slot.get('labels', {})`: `yes` по умолчанию «✅ Да», `no` — «❌ Нет» (`docs/protocol.md:49`).
- `ask`: первый неотвеченный пункт: `slot_ui.header(task, idx)` + «<prompt>\nПункт 2/3: <текст пункта>» и две кнопки `ck:<task_id>:<slot_idx>:<item_idx>:y` и `…:n`.
- `handle(InButton)`: разобрать `data.split(':')`; `item_idx` не равен текущему → «Это уже неактуально», `('stay', None)`; иначе записать `state['answers'].append({'item': текст, 'ok': y == 'y'})`; если пункты кончились → `('done', state['answers'])`, иначе спросить следующий пункт и `('stay', None)`.
- Текст вместо кнопки → «Отметьте пункт кнопкой» и `('stay', None)`.
- `summary(slot, value)` → значки через пробел: `'✅ ❌ ✅'`.

## Тесты (`tests/test_slot_checklist.py`) на `FakeAdapter`

Шаблон `hep.dev/ui_test@0.0.1`, три шага из `example_input`.
- `test_items_one_by_one_with_custom_labels` — подписи «✅ Работает» / «❌ Не работает».
- `test_result_shape` — `[{item, ok}]` × 3 в порядке шагов.
- `test_stale_item_button_ignored`.
- `test_text_instead_of_button_hint`.
- `test_summary_icons`.

## Готово, когда

`pytest -q tests/test_slot_checklist.py` зелёный.

## Нельзя

Менять `dialog.py`, `slots.py` и другие слоты.

## Журнал

`docs/plan/journal/T42.md` — пишет исполнитель (карточку не правит).
