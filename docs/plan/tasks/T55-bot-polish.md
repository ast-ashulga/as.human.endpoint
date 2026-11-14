---
id: T55
title: После прогона — бот: полировка счётчика фото, «Оставить как было», правки карточек
wave: 2
stage: 3
lane: bot
status: done
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T52, T54, T38]
files: [hep/bot/slot_ui/photo.py, hep/bot/slot_ui/location.py, hep/bot/dialog.py, hep/bot/notify.py, tests/test_slot_photo.py, tests/test_slot_location.py, tests/test_dialog.py, tests/test_notify.py, tests/test_slot_checklist.py]
verify: pytest -q
---

## Цель

Мелкие замечания ревью T52 и T54, которые видны человеку в Telegram (R68: одна живая кнопка, ничего не теряется).

## Прочитать

`docs/plan/rulings.md` — R68, R75, R75b, R76, R76a, R79, R83; журнал `docs/plan/journal/_ledger.md` — строки «Отложено T52» и «Отложено T54» от 2026-11-14.

## Сделать

1. Фото (`slot_ui/photo.py`): если `edit_text` счётчика не удался и отправлен новый счётчик — у старого убрать кнопки (`clear_buttons`, best-effort с логом). Ранний «Готово»/«Пропустить» при недоборе: править счётчик и слать только подсказку без кнопок — на экране одна живая «Готово».
2. «Оставить как было» (`dialog.py`): кнопка `kp` прежнего круга (до «Заново» или прошлой доработки) отвечает «Это уже неактуально» — добавить номер прохода в данные кнопки (`kp:<task>:<idx>:<pass>`; старые 3-частные `kp` тоже «неактуально»). Длина `callback_data` ≤ 64 байт.
3. Геопозиция (`slot_ui/location.py`): `on_keep` — `remove_keyboard` в try с логом, сохранение ответа не теряется.
4. Карточки (`notify.py`): `TelegramNetworkError` при `edit_text` — карточку не забывать (следующее событие попробует снова); прочие ошибки — как сейчас. Ошибка `send_photos` после отправленной карточки спора ловится отдельно (лог), карточка не отправляется повторно.

## Тесты

На каждый пункт; тест должен падать до исправления.

## Нельзя

Менять ядро, `app.py`, `executor.py`, `principal.py`, `dispatcher.py`.

## Журнал

`docs/plan/journal/T55.md`.
