---
id: T65
title: Приёмочные тесты №15–16 — гонки, перезапуск, разбор апдейтов
wave: 3
stage: 3
lane: tests
status: in_progress
model: sonnet
advisor: true
owner: sonnet-impl
depends_on: [G1, T43, T46, T40, T41, T27, T48, T71, T72]
files: [tests/test_ac_races.py]
verify: pytest -q tests/test_ac_races.py
---

## Цель

Критерии №15 и №16 (`docs/implementation-plan.md:176-177`) — самые хрупкие места: настоящая конкуренция процессов за одну базу и поведение после простоя бота. Учесть журнал G1 (что вживую вело себя не так).

## Сценарии

- `test_concurrent_take_two_processes` — два **подпроцесса** (`multiprocessing`, разные соединения) одновременно вызывают `core.take` по одной задаче через барьер → ровно один успех, у второго `task_unavailable`; задача в `accepted` ровно у одного.
- `test_restart_mid_dialog_same_slot` — бот остановлен (новый объект `Bot`, новое соединение) после второго слота; следующее сообщение — в третий слот.
- `test_stale_offer_after_downtime` — предложение доставлено → бот «выключен» → задача истекла по часам → бот «включён» → нажатие «Взять» → «Задание уже недоступно», кнопки убраны.
- `test_no_double_delivery_after_restart` — события доставлены частично (одному из двух получателей), перезапуск → второй получает ровно одно сообщение, первый — ни одного.
- `test_parse_updates_photo_location_button` — фикстуры `tests/fixtures/tg_updates.json` прогоняются через `parse_update` и бот: фото ≤ 1600 px, живая трансляция принимается в `live: true`, обычная точка в слоте `live: true` отклоняется, нажатие кнопки маршрутизируется.
- `test_wal_concurrent_writers` — MCP-сервер (подпроцесс) создаёт задачи, пока бот в цикле `step` — без `database is locked`.

## Готово, когда

Как в T60; тесты стабильны при 20 прогонах (`pytest --count` не нужен — цикл в самом тесте с `for _ in range(20)` для гонки).

## Журнал

`docs/plan/journal/T65.md` — пишет исполнитель (карточку не правит).
