---
id: T25
title: События — получатели для всех видов
wave: 2
stage: 2
lane: core
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T13]
files: [hep/core/events.py, tests/test_events.py, tests/test_offers.py]
verify: pytest -q tests/test_events.py
---

## Цель

`core.events.emit` знает получателей каждого события по таблице `contracts.md` §8 «События»; доставка по получателям, без дублей.

## Прочитать

- `docs/plan/contracts.md` §8 «События» (таблица — источник правды).
- `docs/protocol.md:293-308`; `docs/telegram-bot.md:34-39` (кому предлагать).

## Сделать

1. `eligible_executors(conn, task, cfg)`: все `doc('executor')`, у которых: навыки из `assessed.skills` (диспетчер — все); `route_to` не задан или совпадает (`@username` без учёта регистра или `tg<id>`); нет в `task.excluded`; нет задачи в `accepted`.
2. `dispatcher_ids(conn, cfg)` — зарегистрированные исполнители, для которых `is_dispatcher`.
3. `principal_recipient(conn, mandate)` — `principal.telegram` → зарегистрированный исполнитель; `None`, если нет телеграма или он не писал боту.
4. `emit(conn, kind, task, data, recipients=None, cfg=None)` — получатели по таблице; `store.event_insert`. Явно переданный `recipients` (в том числе пустой) всегда главнее вычисленного: так T23 шлёт `task.timeout` исполнителю, у которого уже обнулён `executor_id`.
5. Реализация T06 даёт `task.disputed` и `task.refunded` только исполнителю задачи (`task.executor_id`). Дописать **диспетчеров**: получатели обоих видов — исполнитель (если есть) и `dispatcher_ids(conn, cfg)` без дублей (`contracts.md` §8 «События»). Остальные виды (`pending`, `submitted`, `rejected`, `aborted`, `template.created`) в T06 пусты — заполнить по таблице.
6. **R35:** `task.cancelled` и `task.expired` по задаче без исполнителя (`executor_id` пуст) — получатели все `recipient` из строк `event_delivery` событий `task.offered` этой задачи с `delivered_at IS NOT NULL` (кто предложение не получил, отмену тоже не получает; R40), без дублей; при наличии исполнителя — он (и прежние адресаты предложения не нужны).


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- исполнители и задачи в нужных состояниях — `register_executor` + `make_task`.

## Тесты (`tests/test_events.py`)

- `test_offered_skills_filter` — `ui_test` не уходит исполнителю без `dev.qa`, уходит диспетчеру.
- `test_offered_route_to_only_addressee`.
- `test_offered_skips_busy_and_excluded`.
- `test_submitted_to_principal_only_if_configured` — без `principal_tg` получателей нет (критерий №11).
- `test_disputed_to_executor_and_dispatchers`.
- `test_refunded_to_executor_and_dispatchers` — и `task.disputed`, и `task.refunded`; человек, который и исполнитель, и диспетчер, получает одну доставку, а не две.
- `test_explicit_recipients_override_default`.
- `test_rejected_and_aborted_no_recipients`.
- `test_template_created_to_dispatchers`.
- `test_cancelled_untaken_goes_to_offer_recipients` — предложение доставлено двоим, отмена до «Взять» → обоим по доставке `task.cancelled`; то же для `task.expired` (R35).
- `test_cancelled_taken_goes_to_executor_only`.

## Нельзя

Тексты сообщений (это бот, T46).

## Журнал

`docs/plan/journal/T25.md` — пишет исполнитель (карточку не правит).
