---
id: T30
title: Черновики — описание на месте → приватный черновик
wave: 2
stage: 4
lane: templates
status: in_progress
model: sonnet
advisor: true
owner: sonnet-impl
depends_on: [T04, T31]
files: [hep/drafts.py, tests/test_drafts.py]
verify: pytest -q tests/test_drafts.py
---

## Цель

`drafts.resolve_inline` превращает описание задачи от агента в приватный черновик `p.<принципал>/<имя>@0.0.1` или находит точный дубль. Риск, доказательность и коридор награды назначает платформа, а не агент.

## Прочитать

- `docs/plan/contracts.md` §6 `hep/drafts.py` (шаги и `expand`).
- `docs/agent-interface.md:86-108` (описание на месте и что с ним делает платформа).
- `docs/protocol.md:127-150` (права черновика, повтор и дубли).
- `spec/examples/inline-template.yaml` — эталон: должен дать `p.demo/ocenka-kapuchino@0.0.1`, R1, L0.

## Правила

- Хэш — от **исходного** описания (`templates.content_hash(inline)`), а не от расширенного: одно и то же описание всегда даёт один хэш.
- Дубль ищется только среди шаблонов этого принципала (`template.owner == principal_id`). Дубль `blocked` → `template_blocked`, `details: {reason}`.
- Риск: `moderation.R2_MARKERS` в `title`/`brief`/`prompt` → `risk_not_allowed`; иначе `R1` (решение «на ревью» №9; отметить в журнале, если найдёте лучший простой критерий R0).
- Доказательность: `slots.derive_evidence(slots)`.
- Навыков у черновика нет. Награда: `{model: 'range', min, max, default}` из `cfg.draft_reward_*` (1–100, 10).
- `sla` по умолчанию: `accept_within: PT12H`, `complete_within: PT24H`, `review_within: PT12H` (`docs/agent-interface.md:99`).
- `slug(title)`: нижний регистр; транслитерация `а a, б b, в v, г g, д d, е e, ё e, ж zh, з z, и i, й y, к k, л l, м m, н n, о o, п p, р r, с s, т t, у u, ф f, х h, ц c, ч ch, ш sh, щ sch, ъ —, ы y, ь —, э e, ю yu, я ya`; всё, кроме `[a-z0-9]`, → `-`; повторы `-` схлопнуть, края обрезать; до 40 символов; пусто → `task`. «Оценка капучино» → `ocenka-kapuchino`.
- Имя занято (любым шаблоном с таким `id`) → `-2`, `-3`, …
- `principal_id` в `id` должен подходить под `^[a-z0-9.]+` — `demo` подходит.

## Тесты (`tests/test_drafts.py`)

- `test_inline_example_creates_ocenka_kapuchino` — ref, `status: draft`, `visibility: private`, `assessed.risk == 'R1'`, `assessed.evidence == 'L0'`, награда-коридор, `created: True`.
- `test_same_inline_returns_existing` — `created: False`.
- `test_name_collision_suffix` — другое описание с тем же `title` → `-2`.
- `test_other_principal_no_dedupe` — у другого принципала тот же хэш создаёт свой черновик.
- `test_blocked_duplicate` → `template_blocked`.
- `test_r2_marker_risk_not_allowed`.
- `test_location_strict_gives_l1`.
- `test_bad_inline_schema_bad_template`, `test_stoplist_description_template_rejected`.
- `test_slug_examples` — «Оценка капучино», «Проверь: щи & ёлки!!!», пустая строка.

## Нельзя

Создавать задачу или сделку; слать события (это делает `create.py`); искать похожие шаблоны (этап 7).

## Журнал

`docs/plan/journal/T30.md` — пишет исполнитель (карточку не правит).
