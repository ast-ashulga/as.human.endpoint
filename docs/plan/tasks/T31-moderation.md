---
id: T31
title: Модерация — стоп-лист и очистка подстановок
wave: 2
stage: 4
lane: templates
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T01]
files: [hep/moderation.py, hep/stoplist.txt, tests/test_moderation.py]
verify: pytest -q tests/test_moderation.py
---

## Цель

Простой стоп-лист на регулярных выражениях: проверяет описание черновика при создании и отрендеренное задание при **каждом** вызове `human`.

## Прочитать

- `docs/plan/contracts.md` §5 `hep/moderation.py`.
- `docs/protocol.md:150` (модерация текста).
- `docs/agent-interface.md:110-114` (`input_rejected`), `:101-104` (`template_rejected`).

## Сделать

1. `hep/stoplist.txt` — формат: строка `категория: регулярка` (Python `re`, `re.IGNORECASE`), `#` — комментарий. Стартовое содержимое (можно дополнить):
   ```
   # опасные действия
   danger: взлом\w*
   danger: оружи\w*
   danger: взрыв\w*
   danger: (проникн|залез)\w*\s+(на|в)\s+(закрыт|охраня|чуж)\w*
   # персональные данные третьих лиц
   pii: паспортн\w*\s+данн\w*
   pii: (сфотографир|сним)\w*\s+(чуж\w*\s+)?(документ|паспорт)\w*
   pii: (адрес|телефон)\w*\s+(проживания|соседа|человека)
   pii: (следи|проследи)\w*\s+за
   # незаконное
   illegal: наркот\w*
   illegal: закладк\w*
   illegal: (взятк|подкуп)\w*
   ```
2. `R2_MARKERS` — список скомпилированных регулярок частного помещения: `квартир\w*`, `частн\w*\s+(дом|помещ)\w*`, `(в|у)\s+(чуж\w*|его|её|их)\s+дом\w*`, `спальн\w*`.
3. `load_stoplist` (кэшировать), `find_violations`, `clean_substitution` (как `slots.clean`: убрать символы категорий `Cc`/`Cf` кроме `\n`, обрезать до 1000), `check_rendered`, `check_description` — по контракту. В `details` — `{matches: [{category, match}]}`, без полного текста.

## Тесты (`tests/test_moderation.py`)

- `test_clean_text_passes` — все три `brief` стартовых шаблонов с `example_input` проходят.
- `test_rendered_violation_input_rejected` — «найти закладки» → `input_rejected`, категория `illegal`.
- `test_checklist_items_checked` — нарушение в `rendered.items` тоже ловится.
- `test_description_violation_template_rejected`.
- `test_case_insensitive`.
- `test_clean_substitution_removes_controls`.
- `test_r2_markers`.

## Нельзя

LLM-классификатор (0.1); внешние зависимости.

## Кто вызывает

`core.human()` (скелет T14) `moderation.check_rendered` **пока не вызывает**: `hep/core/create.py` — файл T21, не T31. T31 только реализует функции (до этого `check_rendered` бросал `NotImplementedError`); вызов в `human()` после `slots.render` добавляет T21 (шаг 5 его карточки). Не правьте `create.py` здесь.

## Журнал

`docs/plan/journal/T31.md` — пишет исполнитель (карточку не правит).
