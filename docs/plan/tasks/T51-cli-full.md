---
id: T51
title: Консоль — seed-walks, просмотр, review, cancel, wallet, mandate, audit
wave: 2
stage: 5
lane: cli
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T07, T20, T26, T32]
files: [hep/setup.py, hep/cli/commands/seed.py, hep/cli/commands/templates.py, hep/cli/commands/review.py, hep/cli/commands/money.py, tests/test_cli_full.py]
verify: pytest -q tests/test_cli_full.py
---

## Цель

Оставшиеся команды консоли из `docs/implementation-plan.md:114-124`. Каждая — тонкая обёртка над готовой функцией ядра или ХаатПэй. Образец оформления — `hep/cli/commands/tasks.py` (T07).

## Сделать

1. `hep/setup.py` → `seed_walks(conn, cfg, route=None) -> list[dict]`: три вызова `core.human(agent_id=cfg.agent_id or 'cli', template='hep.demo/walk@0.0.1', …)` с данными из таблицы `docs/examples.md:15-19`:

   | `idempotency_key` | `place` | `focus` |
   | --- | --- | --- |
   | `seed-walk-izmailovo` | `{name: "Измайловский лес, Москва", lat: 55.7720, lon: 37.7950, radius_m: 2500}` | «Какой лес сегодня: тропы, люди, звуки, запах; что неожиданно для города» |
   | `seed-walk-taganrog` | `{name: "Пушкинская набережная, Таганрог", lat: 47.2080, lon: 38.9440, radius_m: 1500}` | «Море, ветер, кто гуляет, что изменилось на набережной» |
   | `seed-walk-batumi` | `{name: "Порт Батуми, Грузия", lat: 41.6500, lon: 41.6450, radius_m: 1500}` | «Суда, краны, променад, атмосфера; в закрытые зоны порта не заходить» |

   `route_to=route`. Повтор благодаря ключам не создаёт дублей. Функцию `init` не трогать.
2. `commands/seed.py` — `seed-walks [--route @user]`.
3. `commands/templates.py` — `templates [--status verified,draft,…]` (`core.find_templates`) и `template <ref>` (`core.get_template`).
4. `commands/review.py` — `review <task_id> accept|redo|dispute [комментарий…]` (`core.review_task(actor='agent', actor_id=agent_id)`) и `cancel <task_id> <причина…>` (`core.cancel_task`).
5. `commands/money.py` — `wallet <счёт>` (`haatpay.balance` + `history`), `mandate [id]` (`core.get_mandate`), `audit` (`haatpay.audit`; `ok: false` → код выхода 1).

## Тесты (`tests/test_cli_full.py`) через `subprocess`

- `test_seed_walks_twice_three_tasks` — после двух запусков `tasks` показывает 3 задачи (критерий №2), в `entries` три оплаты.
- `test_templates_and_template`.
- `test_review_and_cancel_errors_are_json`.
- `test_wallet_mandate_audit` — после `init`: `principal:demo` 10 000, `audit` → `ok: true`.
- `test_help_has_no_dispatcher_commands` — нет `approve`, `verify`, `block`, `grant`, `resolve`, `topup`.

## Нельзя

Команды диспетчера и импорт `hep.core.dispatch` — даже «для удобства».

## Журнал

`docs/plan/journal/T51.md` — пишет исполнитель (карточку не правит).
