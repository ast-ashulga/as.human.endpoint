---
id: T21
title: human() целиком — 9 шагов в одной транзакции, черновики, pending
wave: 2
stage: 2
lane: core
status: in_progress
model: opus
advisor: true
owner: opus-impl
depends_on: [T20, T30, T31, T26]
files: [hep/core/create.py, tests/test_human.py]
verify: pytest -q tests/test_human.py
---

## Цель

Полный `core.human()`: оба режима (`template` строкой и объектом), все проверки в документированном порядке, песочница черновиков, `pending` для первой задачи непроверенного черновика, ответ с `terms`, `notices`, `next`.

## Прочитать

- `docs/agent-interface.md:49-204` целиком — главный источник; особенно порядок проверок `:153-167` и ответ `:169-188`.
- `docs/protocol.md:127-150` (статусы и права, черновики), `:178-196` (порядок обработки).
- `docs/plan/contracts.md` §6 (`templates.resolve`, `drafts.resolve_inline`), §5 (`moderation.check_rendered`), §8.

## Порядок (каждый шаг — свой код ошибки)

1. Конверт: типы аргументов; `template` строка или объект; `reward` — целое; иначе `bad_input`.
2. `mandate.load_checked` (T20).
3. Идемпотентность: `idempotency_key` нет → `uuid.uuid4().hex` (как в T14, R3; колонка `NOT NULL UNIQUE`); существующая задача мандата с этим ключом: тот же `request_hash` → вернуть её вид (`template.created: False`), иначе `idempotency_conflict`.
4. Шаблон: строка → `templates.resolve(…, for_new_task=True)`; объект → `drafts.resolve_inline` (если черновик создан — событие `template.created` в конце). Затем `mandate.check_template(mandate, id, is_draft=status == 'draft')`.
5. `input`: нет `input_schema` и `input` непустой → `bad_input` («у шаблона нет input_schema»); иначе `jsonschema` → `bad_input` с `details: {path, schema}`; `slots.render`; `moderation.check_rendered` → `input_rejected`. **Этот вызов нужно добавить в `human()`**: скелет T14 его не делает (заглушка T31 бросает `NotImplementedError`), поэтому без него стоп-лист не работает ни для одного `human`. T21 зависит от T31, так что к этому моменту `check_rendered` реализован; добавьте вызов и проверьте `test_stoplist_in_input_rejected` на шаблоне по ссылке.
6. Условия:
   - награда: `fixed` — `reward` нет или равен `amount`, иначе `bad_reward`; `range` — без `reward` → `default`, вне `min..max` → `bad_reward`; черновик — коридор `cfg.draft_reward_*`;
   - риск черновика > R1 → `risk_not_allowed`;
   - `route_to`: исполнитель найден, а у шаблона есть навыки, которых у него нет → `not_eligible`; не найден — задача создаётся, в `notices` «исполнитель не зарегистрирован, предложение придёт после /start»;
   - `parent_task`: задача этого же мандата, иначе `task_not_found`.
7. `mandate.check_budget`.
8. `haatpay.create_payment` (`insufficient_funds`).
9. Состояние: черновик не `screened` и `route_to` не диспетчер → `pending` (событие `task.pending`); иначе `offered` (`offered_at`, `accept_by`, событие `task.offered`). `terms.evidence` = `assessed.evidence`, а при `cfg.geo_lenient` и L1 → `L0` и `terms.lenient = True`.

Шаги 3–9 — одна `store.tx`: при любой ошибке не остаётся ни черновика, ни сделки, ни события.

## Ответ

Вид задачи (T26 `views.agent_view`) + `template: {ref, status, screened, created}` + `terms: {reward, net_to_executor, risk, evidence, offered_to, accept_by, deadline_at}` + `notices` (при `created: True` всегда: «Для следующих задач этого вида передавайте template: "<ref>"»; при черновике, адресованном диспетчеру: «Задача адресована диспетчеру: взяв её, он одобрит черновик.») + `next`.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- проверенный (`screened`) и заблокированный черновики — `make_draft(screened=True)` / `make_draft(status='blocked', blocked_reason=…)`; одобрение диспетчером (T33) не вызывать.

## Тесты (`tests/test_human.py`) — части критериев №5, №6, №8, №13

- `test_inline_creates_draft_pending` — описание без `route_to` → `created: True`, `pending`, событие `task.pending`.
- `test_inline_to_dispatcher_offered` — `route_to='@disp'` → `offered` и нужная `notice`.
- `test_same_inline_reuses_draft` — `created: False`.
- `test_ref_after_screened_goes_offered` — черновик с `screened=1` → `offered`.
- `test_blocked_draft_by_ref_and_by_inline` → `template_blocked`.
- `test_sandbox_reward_150_bad_reward`, `test_fixed_reward_mismatch`.
- `test_stoplist_in_input_rejected` — walk с `focus` из стоп-листа → `input_rejected`, ни сделки, ни задачи.
- `test_drafts_denied_mandate`.
- `test_revoked_mandate_masks_foreign_private_ref` → `mandate_revoked`, а не `template_not_found`; `test_revoked_mandate_masks_not_eligible` → `mandate_revoked`.
- `test_not_eligible_without_skill` — `ui_test` с `route_to` исполнителя без `dev.qa`.
- `test_insufficient_funds_after_mandate_ok`.
- `test_atomic_no_leftovers_on_error` — ошибка на шаге 7 после создания черновика → черновика нет.
- `test_lenient_downgrades_evidence` — `geo_lenient=True`, walk → `terms.evidence == 'L0'`, `lenient: True`.
- `test_parent_task_foreign` → `task_not_found`.

## Нельзя

Менять `drafts.py`, `templates.py`, `mandate.py` — только вызывать. Ловить и глушить `HepError` из них.

## Журнал

`docs/plan/journal/T21.md` — пишет исполнитель (карточку не правит).
