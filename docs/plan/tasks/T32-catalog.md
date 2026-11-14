---
id: T32
title: Каталог шаблонов — find_templates, get_template, статистика
wave: 2
stage: 4
lane: templates
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T13]
files: [hep/templates.py, tests/test_catalog.py]
verify: pytest -q tests/test_catalog.py
---

## Цель

Дописать в `hep/templates.py` `catalog`, `describe`, `stats` (остальное в файле не трогать) и фасадные `core.find_templates`/`core.get_template` через них.

## Прочитать

- `docs/agent-interface.md:208-249` (формат каталога и полного шаблона).
- `docs/protocol.md:109-125` (запись в базе, `stats`).
- `docs/plan/contracts.md` §6.

## Правила

- Видны: `public` (`verified`/`deprecated`) всем и любые версии своего принципала. `blocked` в каталоге нет никогда; чужой приватный — нет.
- Фильтры: `tags` — все указанные есть у шаблона; `status` по умолчанию `['verified', 'draft']`; `slot_types` — все указанные типы есть среди слотов; `own_only`; `limit` по умолчанию 50, не больше 100.
- В каталоге одна строка на шаблон (`id`) — последняя видимая версия по правилу `resolve`.
- Порядок: `verified` выше `draft`, затем по числу задач по убыванию, затем по `id`.
- Элемент каталога — ровно поля образца `docs/agent-interface.md:226-239`; `slots` — список типов по порядку; `risk`/`evidence`/`skills` — из `assessed`; `example` — `{template: ref, input: example_input}` или без `input`, если `example_input` нет.
- `stats(id, version)`: `tasks` — всего задач по версии; `accepted_explicit_pct` — `settled` с `decided_by ∈ {agent, principal, dispatcher}` от всех задач; `accepted_auto_pct` — `decided_by == 'auto'`; `disputed_pct` — задачи, побывавшие в `disputed` (по `history`); `median_take_minutes`; `avg_reward`. Проценты — целые, при 0 задач — 0.
- `describe(ref)` — полное содержимое + запись (`status, screened, blocked_reason, visibility, own, parent, successor, assessed, stats`) + `versions: [{version, status}]`. Невидимый → `template_not_found`.
- `find_for_mandate`/`get_for_mandate` (фасад уже реэкспортирует их как `core.find_templates`/`core.get_template`): своя `store.tx`, сначала `hep.core.mandate.load_checked` (импорт внутри функции), потом `catalog`/`describe` для `principal.id`.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- задачи со статистикой (`decided_by` = `agent`/`principal`/`auto`, побывавшие в `disputed`) — `make_task(state='settled', extra=…)` с нужными `decided_by` и `history`; таймеры (T22) не нужны.

## Тесты (`tests/test_catalog.py`) — критерий №7 частично

- `test_find_templates_default_three_starters` — три, компактные, у каждого `example`.
- `test_foreign_private_draft_hidden_and_not_found`.
- `test_blocked_never_listed`.
- `test_filters_tags_slot_types_own_only`.
- `test_order_verified_before_draft_then_by_tasks`.
- `test_stats_explicit_vs_auto` — 2 явных, 1 автоматическая → 67 / 33.
- `test_describe_versions`.

## Журнал

`docs/plan/journal/T32.md` — пишет исполнитель (карточку не правит).
