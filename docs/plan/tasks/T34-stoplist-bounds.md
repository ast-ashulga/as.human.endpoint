---
id: T34
title: Стоп-лист — граница слова в начале каждого правила
wave: 2
stage: 2
lane: templates
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T31]
files: [hep/stoplist.txt, tests/test_moderation.py]
verify: pytest -q tests/test_moderation.py
---

## Цель

Решение владельца R64: правила стоп-листа не срабатывают внутри слова.

## Прочитать

- `docs/plan/rulings.md` — R64.
- `hep/stoplist.txt` (11 правил), `hep/moderation.py` (`load_stoplist`, `find_violations` — только чтение).

## Сделать

1. В каждом правиле `hep/stoplist.txt` поставить `\b` в начало регулярки (после `категория: `). Если правило начинается с группы — `\b(` перед группой. Комментарии и категории не менять. `закладк\w*` остаётся (с `\b`).
2. Python `re` с `IGNORECASE` понимает `\b` для кириллицы (Unicode по умолчанию) — проверить тестом.

## Тесты (`tests/test_moderation.py`)

- `test_no_match_inside_word` — «последи за кошкой», «вооружение», «перевзрывной» (выдуманное слово) не дают нарушений.
- `test_word_start_still_matches` — «следи за ним», «оружие», «найти закладку», «Взлом» дают нарушения нужных категорий.
- Существующие тесты T31 остаются зелёными.

## Готово, когда

`pytest -q` зелёный.

## Нельзя

Менять `hep/moderation.py`, категории, добавлять или удалять правила.

## Журнал

`docs/plan/journal/T34.md`.
