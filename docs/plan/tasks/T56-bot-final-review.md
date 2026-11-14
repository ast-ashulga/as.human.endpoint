---
id: T56
title: Финальное ревью — бот: /block правит карточки, принципал после возврата, деньги по спору, мелочи
wave: 2
stage: 3
lane: bot
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T39]
files: [hep/bot/dispatcher.py, hep/bot/notify.py, hep/bot/principal.py, hep/bot/dialog.py, hep/bot/executor.py, hep/bot/slot_ui/photo.py, hep/bot/slot_ui/location.py, hep/bot/slot_ui/checklist.py, tests/test_dispatcher_bot.py, tests/test_notify.py, tests/test_principal_bot.py, tests/test_dialog.py, tests/test_executor_commands.py, tests/test_slot_checklist.py, tests/test_slot_location.py, tests/test_slot_photo.py, tests/test_bot_waits.py]
verify: pytest -q
---

## Цель

Бот по находкам финального ревью (`docs/plan/journal/_run/smoke/final-review.md`: I1, I2 — бот, M2, M3, M5, M6).

## Прочитать

`docs/plan/rulings.md` — **R87, R88, R89, R90**; R57, R63, R63a, R75, R76, R76a, R80; отчёт ревью (сценарии и пробники в нём).

## Сделать

1. **R88/I1.** `/block`: для каждого `rejected_tasks` закрыть pending-карточки строкой «⛔ Отклонено: черновик заблокирован». `task.cancelled|expired` для диспетчера по pending-задаче — только правка карточки.
2. **R87/I2.** Повторная `task.submitted` по той же задаче: принципал получает новую карточку (старая к этому времени уже закрыта строкой доработки); проверить, что дублей нет при обычной первой сдаче.
3. **R89.** `/wallet`: «На споре: N ħ» при `disputed > 0`; «Ожидается» без спора. `/my` для спора: «⚖️ спор — решит диспетчер; в вашу пользу — N ħ».
4. **R90.** M2 — текст после «Доработать», когда задача уже не `submitted`, уходит в диалог; M3 — кнопки слота убираются после ответа не кнопкой, старый пункт чек-листа после «Продолжить» без кнопок; M6 — альбом фото задачи в один чат не более раза за шаг доставки.

## Тесты

На каждый пункт сценарием из отчёта ревью (тест падает до исправления). Владелец во всех трёх ролях — отдельный сквозной тест: прогулка → доработка → отказ во время доработки → принципал получает новую карточку → агент принимает → карточка правится; `/block` черновика с pending-задачей → карточка закрыта.

## Нельзя

Менять ядро, `app.py`, адаптеры.

## Журнал

`docs/plan/journal/T56.md`.
