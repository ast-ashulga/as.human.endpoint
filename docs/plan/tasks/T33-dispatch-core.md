---
id: T33
title: Действия диспетчера в ядре — одобрение, блокировка, verify, deprecate, навыки, споры
wave: 2
stage: 4
lane: templates
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T13, T32, T24]
files: [hep/core/dispatch.py, tests/test_dispatch_core.py]
verify: pytest -q tests/test_dispatch_core.py
---

## Цель

`hep/core/dispatch.py` по контракту §8. Эти функции вызывает **только бот** (T45): граница доверия — Telegram.

## Прочитать

- `docs/protocol.md:127-166` (статусы, права, путь шаблона), `:227-228` (одобрение черновика).
- `docs/telegram-bot.md:126-157` (диспетчер), `:170-179` (команды).
- `docs/plan/contracts.md` §8 `dispatch.py`, `_task.finish_refund`.

## Правила

- `approve_pending(task_id, dispatcher_id)`: только `pending` (иначе `task_unavailable`); → `offered`, `offered_at = now`, `accept_by = deadlines.accept_by(now, …)`; версия шаблона `screened = 1`; событие `task.offered`.
- `reject_pending(task_id, dispatcher_id, reason)`: причина обязательна (`bad_input`); `extra.rejection = {reason}`; `finish_refund(to='rejected', data={'reason': reason})`; версия → `blocked`, `blocked_reason = reason`.
- `verify_template(ref, visibility=None)`: только `draft` (иначе `bad_template` «можно проверить только черновик»); `description` не короче 40 символов (иначе `bad_template`); → `verified`; `visibility` — переданная или прежняя (`private`).
- `deprecate_template(ref, successor=None)`: из `verified`; `successor` (если задан) должен существовать.
- `block_template(ref, reason)`: только `draft`; → `blocked`, `blocked_reason`.
- `grant_skills(who, skills)`: `executors.find_by_handle`; не найден → `bad_input` «исполнитель не найден — пусть напишет боту /start».
- `resolve_dispute(task_id, winner, note, dispatcher_id)` → `review.resolve` (T24 — до его готовности вызов падает; тест пометить `xfail` с причиной, если T24 ещё не смержен).
- `list_pending`, `list_drafts` (`ref`, `screened`, `status`, `tasks`, доли явных/авто из `templates.stats`), `list_executors`, `list_open_tasks`.
- Каждая публичная функция — своя `store.tx`.


## Предусловия из незавершённых задач

Строить через `tests/helpers.make_task` / `make_draft` (T13), а не вызовом ещё не готовых функций:
- задача в `pending` по черновику — `make_draft` + `make_task(state='pending')` (настоящий `pending` создаёт только T21);
- задача в `disputed` — `make_task(state='disputed', ever_submitted=1, result=…)`.

## Тесты (`tests/test_dispatch_core.py`) — части критериев №5 и №7

- `test_approve_pending_offers_and_screens`.
- `test_reject_pending_refunds_and_blocks` — деньги вернулись, версия `blocked`, по `ref` — `template_blocked` (путь «тем же описанием» проверяет T62).
- `test_verify_requires_description_40`.
- `test_verify_keeps_private_by_default_and_public_option`.
- `test_deprecate_new_tasks_get_successor` — `human` по нему → `template_deprecated` с `details.successor`.
- `test_grant_skills_unknown_user`.
- `test_not_reexported_by_facade` — `'approve_pending' not in dir(hep.core)`.

## Нельзя

Импортировать этот модуль где-либо, кроме тестов и `hep/bot/`.

## Журнал

`docs/plan/journal/T33.md` — пишет исполнитель (карточку не правит).
