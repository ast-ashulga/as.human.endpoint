---
id: T03
title: Слоты — чистые функции проверки, when, подстановка, гео
wave: 1
stage: 1
lane: core
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T01]
files: [hep/slots.py, tests/test_slots.py]
verify: pytest -q tests/test_slots.py
---

## Цель

Реализовать `hep/slots.py` (`contracts.md` §5) — все шесть типов сразу. Это чистые функции без базы: их используют ядро при `submit` и бот при каждом ответе.

## Прочитать

- `docs/plan/contracts.md` §5 `hep/slots.py`.
- `docs/protocol.md:41-64` (слоты, `when`), `:278-291` (доказательства, `lenient`).
- `spec/templates/*.yaml` — живые примеры слотов; `spec/template.schema.json:95-142` (поля слота).

## Правила

| Тип | Значение в result | Проверка |
| --- | --- | --- |
| `text` | строка | `len(value.strip()) >= min_len` (по умолчанию 0; пустая строка — только у `optional`) |
| `photo` | `[{sha256, received_at, source, bytes, path?}]` | `min ≤ len ≤ max` (по умолчанию `min=1`, `max=10`) |
| `location` | `{lat, lon, at, live, distance_m, within}` | при `near`: `distance_m = haversine`, `within = distance_m ≤ radius_m`; `strict` и не `within` и не `lenient` → ошибка; `slot.live` и не `value.live` → ошибка |
| `choice` | `value` выбранного варианта | значение есть в `options[].value` |
| `checklist` | `[{item, ok}]` | ровно пункты `rendered.items[slot.name]`, в том же порядке, `ok` — bool |
| `url` | строка | `^https?://\S+$` |

- `when: {verdict: fail}` — слот активен, только если `answers['verdict'] == 'fail'`. Неактивные слоты в `result` не попадают (`check_result` ругается на лишние).
- Тексты `SlotError` — по-русски, конкретные: «Нужно не меньше 100 символов, сейчас 42», «Вы в 3,2 км от места, нужно не дальше 1,5 км» (км с одной цифрой после запятой через запятую; меньше 1 км — в метрах: «вы в 640 м»), «Нужна ссылка, начинающаяся с http:// или https://», «Нужна живая трансляция геопозиции, а не точка».
- `render`: `{путь}` → значение по точечному пути (`place.name`); нет необязательного поля → пустая строка; значение — `clean(str(v))`; `clean` убирает символы категорий `Cc`/`Cf` кроме `\n`, обрезает до 1000. После подстановки пробелы схлопываются (`re.sub(r'[ \t]+', ' ')`), края обрезаются.
- `near.from: place` → `input['place']` = `{lat, lon, radius_m?}`; `radius_m` слота приоритетнее радиуса из input; `strict` по умолчанию `False`.
- `derive_evidence`: `'L1'`, если есть слот `location` с `near` и `near.strict is True`; иначе `'L0'` (`docs/protocol.md:134`).
- `haversine_m` — радиус Земли 6 371 000 м, результат `round()` в `int`.

## Тесты (`tests/test_slots.py`)

- `test_render_walk_brief` — `walk.yaml` + пример input из `docs/agent-interface.md:195-198` → в brief «Порт Батуми, Грузия», нет `{`.
- `test_render_missing_optional_field` — `ui_test` без `notes` → без `{notes}` и двойных пробелов.
- `test_render_strips_control_chars` — `\x1b[31m`, `‮` вырезаны.
- `test_items_from` — `ui_test.steps` → `rendered.items['steps']` равен списку шагов.
- `test_near_from_input` — `rendered.near['checkin'] == {lat, lon, radius_m: 1000, strict: True}` (радиус слота).
- `test_active_slots_when` — `review_merge`: без ответа активен только `decision`; при `changes` — `decision, comments`.
- `test_location_strict_reject_and_lenient` — 3 км при радиусе 1,5 км → `SlotError` с «3,2 км»; с `lenient=True` → `within: False`.
- `test_location_live_required`.
- `test_photo_min_max`, `test_text_min_len`, `test_url`, `test_choice_unknown_value`, `test_checklist_items_must_match`.
- `test_check_result_rejects_inactive_slot` и `test_check_result_missing_required` → `HepError('bad_result')` с `details.slot`.
- `test_derive_evidence` — walk → L1; ui_test → L0; location без `near` → L0; `near` без `strict` → L0.

## Готово, когда

`verify` зелёный; модуль не импортирует `store`, `core`, `bot`.

## Нельзя

Обращаться к базе, часам или сети.

## Журнал

`docs/plan/journal/T03.md` — пишет исполнитель (карточку не правит).
