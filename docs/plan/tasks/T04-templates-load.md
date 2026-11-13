---
id: T04
title: База шаблонов — проверка, загрузка стартовых, ссылки
wave: 1
stage: 1
lane: templates
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T02]
files: [hep/templates.py, tests/test_templates_load.py]
verify: pytest -q tests/test_templates_load.py
---

## Цель

Реализовать в `hep/templates.py` всё, кроме каталога (`catalog`, `describe`, `stats` — задача T32; оставить заглушки): проверку содержимого по схеме и семантике, хэш, загрузку трёх стартовых шаблонов, разбор и разрешение ссылок, смену статуса.

## Прочитать

- `docs/plan/contracts.md` §6 `hep/templates.py` и «Запись версии».
- `docs/protocol.md:66-143` (шаблон, ссылка и версии, запись в базе, статусы).
- `docs/agent-interface.md:75-84` (ссылки, ошибки).
- `spec/template.schema.json` (Draft 2020-12, `$defs/inline_template`).

## Сделать

1. `validate_content(content, inline=False)`: `jsonschema.Draft202012Validator`; для `inline` — схема `{"$ref": "#/$defs/inline_template"}` с тем же `$defs` (собрать через `referencing` или вложить корневую схему с `$ref`). Первая ошибка → `HepError('bad_template', msg_ru, {'path': '/' + '/'.join(map(str, err.absolute_path)), 'schema': err.schema})`. Потом семантика (список — в контракте). Для `sla` — `clock.parse_duration`, сумма > 48 ч → `bad_template` с путём `/sla`.
2. `content_hash`, `assess_verified`, `insert_version`, `parse_ref`, `get_version`, `visible_to`, `resolve`, `set_status` — по контракту.
3. `load_starters(conn)`: для каждого `spec/templates/*.yaml` — `yaml.safe_load`, `validate_content`, `description` ≥ 40 символов, вставка `status='verified', visibility='public', owner='platform'`. Повторный вызов ничего не дублирует.
4. `resolve`: без версии — среди видимых принципалу версий шаблона: сначала `verified`, затем `draft`, затем остальные; внутри — максимальная по semver (`tuple(map(int, v.split('.')))`).

## Правила

- Приватный шаблон чужого принципала → `template_not_found`, а не «нет доступа» (`docs/agent-interface.md:83`).
- `deprecated` → `template_deprecated`, `details: {successor}`; `blocked` → `template_blocked`, `details: {reason}` (`:84`).
- Видимость: `public` видна всем (только у `verified`/`deprecated`), иначе — только `owner == principal_id`.

## Тесты (`tests/test_templates_load.py`)

- `test_load_starters_three_verified_public` — три ref'а, повторный вызов → по-прежнему три строки.
- `test_starter_short_description_rejected` — временный YAML с описанием 20 символов → `bad_template`.
- `test_bad_slot_type_has_path` — `type: video` → `bad_template`, `details.path == '/slots/0/type'`.
- `test_duplicate_slot_names`, `test_when_must_reference_earlier_choice` (ссылка на более поздний choice и на text → ошибка; несуществующее value → ошибка).
- `test_sla_over_48h` — `PT24H+PT24H+PT1H` → `bad_template`.
- `test_inline_schema_rejects_risk_fields` — `inline` с `safety` → `bad_template` (additionalProperties).
- `test_content_hash_stable_key_order`.
- `test_resolve_exact_and_latest` — две версии, `verified` 0.0.1 и `draft` 0.0.2 одного владельца → без версии выбирается verified 0.0.1.
- `test_resolve_private_foreign_not_found`, `test_resolve_deprecated_and_blocked_codes`.

## Готово, когда

`verify` зелёный.

## Нельзя

Реализовывать `catalog/describe/stats` (T32); писать в чужие таблицы, кроме `template`/`template_version`.

## Журнал

`docs/plan/journal/T04.md` — пишет исполнитель (карточку не правит).
