---
id: T26
title: Представления — задача для агента, список, задание для исполнителя, фото
wave: 2
stage: 2
lane: core
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T13, T20]
files: [hep/core/views.py, tests/test_views.py]
verify: pytest -q tests/test_views.py
---

## Цель

Точное представление задачи из `docs/agent-interface.md:329-370` во всех состояниях, с подсказкой `next` и без утечки личности исполнителя.

## Прочитать

- `docs/agent-interface.md:271-291` (`get_task`, `list_tasks`), `:329-370` (вид задачи и правила), `:422-426` (тон подсказок).
- `docs/protocol.md:278-291` (конверт доказательств).

## Сделать

1. `agent_view(conn, task)` — поля как в образце; `terminal`; `redo: "<redo_count>/<redo_limit>"`; `executor` — alias или `None`; `result` (фото без `path`) и `evidence` `{level, channel: 'telegram', lenient, executor: {alias, legal_status}, accepted_at, submitted_at}` — только начиная с `submitted`; `aborts` — `[{alias, reason, at}]`; `decided_by`; `payout` `{id, status, net, fee, receipt}` в `settled`; `rejection: {reason}` в `rejected`; `history`.
2. `next` по состоянию:
   - `pending` — «ждите одобрения диспетчером через get_task (wait_seconds до 55)»;
   - `offered`/`accepted` — «ждите через get_task (wait_seconds до 55)»;
   - `submitted` — «проверьте result (фото — get_task с include_photos: true) и вызовите review_task: accept, redo (только если результат неполный) или dispute»; если доработок не осталось — без `redo`;
   - `disputed` — «спор решает диспетчер до <deadline_at>»;
   - конечные — «задача завершена».
3. `get_task`, `list_tasks(state=str|list, template=id, limit≤100)` — краткий вид `{task_id, template: {ref}, state, reward, parent_task, created_at, updated_at, deadline_at, executor}`. Мандат проверяется вариантом без шагов «отозван»/«истёк» (T20): отозванный или истёкший мандат не мешает читать свои задачи.
4. `executor_view(conn, task_id)` — для бота: `title`, `brief`, `slots`, `rendered`, `reward`, `net`, `accept_by`, `complete_by`, `review_by`, `principal_name`, `prohibited`, флаги `is_draft`, `draft_to_dispatcher`, `parent_task`, `redo_comment`.
5. `task_photos(conn, task_id) -> list[Path]` — пути всех фото результата, не больше 12.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- `aborts`, `rejection`, `payout`, исчерпанные доработки — `make_task(..., extra=…, redo_count=…)` с нужными полями; не вызывать `abort`/`reject`/`redo`.

## Тесты (`tests/test_views.py`)

- `test_view_before_submit_has_no_result`.
- `test_view_hides_paths_and_identity` — в JSON нет `path`, `tg`, `username`, имени; при `route_to` поле `terms.offered_to` равно переданному.
- `test_next_hint_per_state`, `test_next_without_redo_when_exhausted`.
- `test_aborts_and_rejection_and_payout_shapes`.
- `test_list_tasks_filters_and_order`.
- `test_task_photos_max_12`.

## Журнал

`docs/plan/journal/T26.md` — пишет исполнитель (карточку не правит).
