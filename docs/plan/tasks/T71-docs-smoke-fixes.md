---
id: T71
title: После прогона — документы: решения R68–R85, тексты бота, contracts
wave: 2
stage: 5
lane: docs
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T29, T36, T37, T49, T52, T53, T54]
files: [docs/protocol.md, docs/agent-interface.md, docs/telegram-bot.md, docs/examples.md, docs/implementation-plan.md, docs/plan/contracts.md, docs/plan/rulings.md, docs/plan/coverage.md, docs/plan/tasks/T60-ac-walk.md, docs/plan/tasks/T61-ac-dev.md, docs/plan/tasks/T62-ac-drafts.md, docs/plan/tasks/T63-ac-core.md, docs/plan/tasks/T64-ac-review.md, docs/plan/tasks/T65-ac-races.md, docs/plan/tasks/T66-ac-mcp.md, docs/plan/tasks/T67-ac-config.md, docs/plan/tasks/T70-docs-sync.md]
verify: python3 docs/plan/board.py --check
---

## Цель

Документы и карточки волны 3 совпадают с кодом после исправлений R68–R85.

## Прочитать

`docs/CLAUDE.md` (правила документов), `docs/plan/rulings.md` R68–R85, журналы `docs/plan/journal/T36.md`, `T37.md`, `T49.md`, `T52.md`, `T53.md`, `T54.md` (что реально сделано), код — источник фактов.

## Сделать

1. Перенести R68–R85 в документы (protocol: `task_title`, `default` из `input_schema`, радиус, адресный отказ, R72; agent-interface: `title`, `terms.near`, `next`, `dispatcher`; telegram-bot: все новые тексты и правка карточек; contracts §6, §8, §9: новые функции и поля — по коду). Пометить решения «(перенесено в …)».
2. Карточки волны 3 (T60–T67, T70): дословные тексты и суммы, которые изменились (например, T60 «нужно минимум 3», название задачи), — по коду.
3. Это разрешённое исключение: агент документов правит `contracts.md`, `rulings.md` и карточки волны 3 (только тексты, frontmatter не трогать).

## Готово, когда

`board.py --check` чист; grep по старым текстам (из журналов T49–T54) в `docs/` ничего не находит.

## Журнал

`docs/plan/journal/T71.md`.
