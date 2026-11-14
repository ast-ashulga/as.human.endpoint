# wave2-prep: снятие тестов этапа 1, закрепляющих заглушки (R22)

Ветка `plan/wave2-prep`. Правились только тесты; код, карточки, контракты и BOARD.md не тронуты. Строки указаны по состоянию до правки.

## Убрано

- `tests/test_core_skeleton.py::test_inline_description_not_implemented_yet` (~218): убран assert «описание на месте → `bad_template`». Вторая половина (мандат проверяется раньше шаблона → `no_mandate`) осталась; тест переименован в `test_inline_description_mandate_checked_first`.
- `tests/test_core_skeleton.py::test_draft_template_not_implemented` (~228): убран assert «черновик → `not_implemented`». Проверка `drafts_denied` при `allow_drafts=False` осталась; тест переименован в `test_draft_template_denied_without_allow_drafts`.
- `tests/test_core_skeleton.py::test_review_redo_dispute_not_implemented_and_money_stays` (~542): убраны `redo`/`dispute` → `not_implemented` и принципал → `not_implemented`. Остались `decision="bogus"` → `bad_input` и «состояние `submitted`, деньги на месте»; тест переименован в `test_review_bad_decision_and_money_stays`.
- `tests/test_core_base.py::test_events_emit_recipients_by_kind_and_explicit` (~848-856): `task.disputed`/`task.refunded` убраны из проверки «только `tg1»`; пустые получатели для `task.submitted`/`task.pending`/`template.created` убраны. Сами `emit` этих видов остались.
- `tests/test_templates_load.py::test_catalog_stubs_remain` (~451-455): удалён целиком вместе с заголовком секции «заглушки T32».
- `tests/test_e2e_skeleton.py::test_template_stringified_object_rejected_cleanly` (~114-120): убран кусок «объект строкой → `bad_template`»; тест переименован в `test_template_broken_json_rejected_cleanly`, остались сломанный JSON → `bad_input` и «сервер отвечает после ошибок».
- `tests/test_mcp_skeleton.py::test_stringified_object_template_is_parsed` (~198-204): удалён целиком (единственная проверка — `bad_template`/`not_implemented`; разбор строки-объекта отдельно покрыт `parse_template` на ~286).
- `tests/test_mcp_skeleton.py::test_list_tools_skeleton` (~89): `names == [4 инструмента]` заменено на `{4 инструмента} <= set(names)`.

## Оставлено

- `tests/test_core_base.py::test_timers_are_stubs_returning_zero` (`sweep`/`apply_due == 0`) — по R22.
- В `test_events_emit_recipients_by_kind_and_explicit` осталось: `task.redo/settled/cancelled/expired` → `tg1`, `task.timeout` с явными получателями, пустые получатели для `task.rejected`/`task.aborted` (карточка T25 оставляет их пустыми, не заглушка), проверка `template.created` с `task_id IS NULL`, «без исполнителя — никому».
- Из списка поручения не оставлено ничего: все пункты закрепляли заглушки.

## pytest

До: 610 passed. После: 608 passed (удалены `test_catalog_stubs_remain` и `test_stringified_object_template_is_parsed`; остальное — правки внутри тестов).
