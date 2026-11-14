---
id: T72
title: Финальное ревью — документы: R87–R90
wave: 2
stage: 5
lane: docs
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T39, T56]
files: [docs/protocol.md, docs/agent-interface.md, docs/telegram-bot.md, docs/plan/contracts.md, docs/plan/rulings.md]
verify: python3 docs/plan/board.py --check
---

## Цель

Перенести R87–R90 в документы по коду (журналы `docs/plan/journal/T39.md`, `T56.md`): повторная `task.submitted` при возврате, получатели pending-задачи при отмене и истечении, `wallet_view.disputed` и тексты «На споре», правки карточек при `/block`, известные ограничения M1, M4, M7. Правила — `docs/CLAUDE.md`. Решения пометить «(перенесено в …)».

## Журнал

`docs/plan/journal/T72.md`.
