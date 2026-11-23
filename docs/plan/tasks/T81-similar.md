---
id: T81
title: Поиск похожих шаблонов
wave: 4
stage: 7
lane: templates
status: done
model: sonnet
advisor: false
owner: claude
depends_on: [T30, T36]
files: [hep/similar.py, hep/drafts.py, tests/test_similar.py]
verify: pytest -q tests/test_similar.py
---

> **Запущено по прямому указанию владельца до закрытия G2** (в чек-листе G2 пройден только #0.0, 2026-11-15); зависимость от G2 снята ради доски. Предпосылка «после живого прогона обоих примеров» не выполнена: владелец принял это решение сам.

## Цель

`similar(conn, principal_id, inline) -> list[{ref, score, why}]` для `add_template` (T80) и подсказки в `human`: без поискового индекса (решение №20а), простым сравнением — пересечение типов слотов, тегов и слов `title`/`brief` (нижний регистр, без стоп-слов, обрезка окончаний до 5 букв).

## Правила

- Кандидаты — видимые принципалу шаблоны (`templates.visible_to`), кроме `blocked`.
- Порог и веса — константы в модуле; `why` — по-русски, что совпало.
- Работает на десятках шаблонов за миллисекунды; FTS5 не использовать.

## Тесты

`test_same_slots_and_tags_ranked_first`, `test_blocked_and_foreign_private_excluded`, `test_russian_word_forms_match` («прогулка»/«прогуляться»).

## Журнал

`docs/plan/journal/T81.md` — пишет исполнитель (карточку не правит).
