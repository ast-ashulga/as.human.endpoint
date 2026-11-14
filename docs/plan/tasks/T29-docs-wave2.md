---
id: T29
title: Финальная волна — документы: расхождения с кодом, перенос решений R22–R61
wave: 2
stage: 5
lane: docs
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T46]
files: [docs/protocol.md, docs/agent-interface.md, docs/telegram-bot.md, docs/plan/contracts.md, docs/plan/coverage.md, docs/plan/rulings.md]
verify: python3 docs/plan/board.py --check
---

## Цель

Документы описывают код волны 2 **после** финальной волны (T27, T48): 10 расхождений из финального ревью закрыты, решения R22–R61 перенесены в `contracts.md` и помечены «(перенесено …)».

## Прочитать

- `docs/CLAUDE.md` — правила документации (русский язык, порядок источников, `coverage.md` ↔ `implementation-plan.md`, dated `review-*.md` не переписывать).
- `docs/plan/journal/_run/final-review-wave2.md` — «Docs drift» (10 пунктов) и примечание про `LIST_LIMIT_MAX`.
- `docs/plan/rulings.md` — R22–R61; для R57–R61 описывать целевое поведение (код меняют T27/T48 параллельно).

## Сделать

1. Закрыть 10 пунктов «Docs drift» с учётом R57–R61 (ожидания текста, `decided_by`, история с «диспетчер», `hide`, `work_by`).
2. Перенести действующие решения R22–R61 в `contracts.md` (сигнатуры, коды, получатели, ожидания) и пометить каждое в `rulings.md` «(перенесено в contracts.md §…)»; отменённые/уточнённые (R29 → R41, R35 → R40) — пометить соответственно.
3. `coverage.md`: добавить T47, T48, T27, T29 туда, где они закрывают критерии.
4. M6 и M7 описать как открытые вопросы (не решения) там, где документ касается споров и блокировки черновиков.

## Нельзя

Менять код, тесты, карточки задач, `BOARD.md`, `README.md`, `implementation-plan.md` (это T70); переписывать `review-*.md`. Это санкционированное исключение: исполнителю разрешено править `contracts.md` и `rulings.md`.

## Журнал

`docs/plan/journal/T29.md`.
