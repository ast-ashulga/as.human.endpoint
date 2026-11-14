---
id: T40
title: Бот — слот photo (скачивание, sha256, счётчик, Готово/Пропустить)
wave: 2
stage: 3
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T11, T13]
files: [hep/bot/slot_ui/photo.py, tests/test_slot_photo.py]
verify: pytest -q tests/test_slot_photo.py
---

## Цель

Модуль `hep/bot/slot_ui/photo.py` по интерфейсу «Слот в боте» (`contracts.md` §9). Движок (T11) подхватит его сам.

**Экспорт модуля (контракт слота, `contracts.md` §9).** Модуль экспортирует `TYPE`, `ask`, `handle`, `summary` и `BUTTON_PREFIX = 'ph'`. **Не регистрируйте `@callback` для этого префикса сами:** кнопки `ph` регистрирует `dialog.py` (T11) и передаёт в `handle(..., ev=InButton)` уже проверенными (задание, фаза, индекс, тип слота); свой `@callback` даст «callback уже зарегистрирован». Значение (`slots.check_value`) тоже проверяет движок: возвращайте `('done', значение)`, а сами шлите только подсказки о неверном типе ввода. Кнопка «⏭ Пропустить» для необязательного слота — `slot_ui.skip_row` (`sk:`), её обрабатывает движок. Кнопки `ph:<task>:<idx>:done|skip` приходят в `handle` как `InButton`.

## Прочитать

- `docs/plan/contracts.md` §9 «Слот в боте», префикс `ph`.
- `docs/telegram-bot.md:73` (поведение слота), `:189` (хранение фото).
- `docs/protocol.md:46` (артефакт фото), `:284-286`.

## Правила

- `min` по умолчанию 1, `max` по умолчанию 10.
- `InPhoto` → `adapter.download(file_id)` → `sha256` → файл `cfg.media_dir/<task_id>/<sha256>.jpg` (каталог создать). Артефакт: `{sha256, received_at: clock.iso(datetime.fromtimestamp(ev.date, UTC)), source: ev.source, bytes: len(data), path: str(путь)}`. `path` агенту не показывается (это делает `views`).
- Одно и то же фото (тот же `sha256`) второй раз не считается: «Это фото уже есть».
- После каждого фото: меньше минимума → «Фото 2, нужно минимум 3»; иначе «Фото 4/10» и кнопка «✅ Готово» (`ph:<task>:<idx>:done`). На максимуме — `('done', список)` сразу.
- `min == 0` → в `ask` кнопка «⏭ Пропустить» (`ph:<task>:<idx>:skip`) → `('skip', None)` для `optional`, иначе `('done', [])`.
- Прогресс — в `state['photos']` (движок сохраняет `scratch` в базу): перезапуск бота не теряет уже присланные фото.
- Текст, геопозиция, стикер → «Сейчас нужно фото: <prompt>».
- `summary` → «3 фото» / «без фото».

## Тесты (`tests/test_slot_photo.py`) на `FakeAdapter` с `files`

- `test_counts_until_min_then_done_button`.
- `test_auto_advance_at_max`.
- `test_duplicate_photo_ignored`.
- `test_skip_when_min_zero`.
- `test_files_saved_with_sha256`.
- `test_restart_keeps_collected_photos`.
- `test_document_image_accepted` (`source='telegram_document'`).

## Журнал

`docs/plan/journal/T40.md` — пишет исполнитель (карточку не правит).
