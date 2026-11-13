---
id: T07
title: Консоль-скелет — init, bot, human, task, tasks
wave: 1
stage: 1
lane: cli
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T14]
files: [hep/setup.py, hep/cli/__main__.py, hep/cli/commands/init.py, hep/cli/commands/bot.py, hep/cli/commands/human.py, hep/cli/commands/tasks.py, tests/test_cli_skeleton.py]
verify: pytest -q tests/test_cli_skeleton.py
---

## Цель

`python -m hep.cli init` создаёт рабочую базу; `bot` запускает бота; `human`, `task`, `tasks` вызывают ядро от имени агента. Остальные команды — T51.

## Прочитать

- `docs/plan/contracts.md` §8 «Документы» (мандат), §9 «Консоль».
- `docs/implementation-plan.md:110-124` (команды консоли).

## Сделать

1. `hep/setup.py` → `init(conn, cfg) -> dict`: если `meta['initialized']` есть — вернуть `{'created': False}`. Иначе в одной `store.tx`: `templates.load_starters`; `haatpay.mint('principal:demo', 10000, 'стартовый бюджет')`; `doc_put('mandate', 'mnd_demo', …)` — ровно документ из контракта, `principal.telegram = cfg.principal_tg` (может быть `None`), `allow_drafts: True`, `valid_until: '2027-12-31T23:59:59+00:00'`; `meta_set('initialized', iso(now))`. Вернуть `{'created': True, 'templates': [...], 'mandate': 'mnd_demo', 'balance': 10000}`. `seed_walks` — заглушка (T51).
2. `hep/cli/__main__.py`: `argparse` с подкомандами; импортирует каждый модуль из `hep/cli/commands/` (через `pkgutil.iter_modules`) и вызывает `register(subparsers)`. Общий вывод: `print(json.dumps(obj, ensure_ascii=False, indent=2))`; `HepError` → `json` ошибки в stderr, код выхода 1.
3. `commands/init.py` — `init`. `commands/bot.py` — `bot`: `from hep.bot.app import Bot`, `from hep.bot.telegram import TelegramAdapter`; без `HEP_TG_TOKEN` → сообщение «Задайте HEP_TG_TOKEN в .env» и код 2.
4. `commands/human.py` — `human <ref> [<input json>] [--reward N] [--route @user] [--parent tsk_…] [--key KEY]`: если `ref` начинается с `@` — путь к YAML с описанием (`yaml.safe_load`; если в файле есть ключ `template`, взять из файла и `input`/`reward`/`route_to`/`idempotency_key`, как в `spec/examples/inline-template.yaml`). Без `--key` ключ = `cli-` + 8 hex.
5. `commands/tasks.py` — `tasks [--all]` (`core.list_tasks`, по умолчанию без конечных состояний) и `task <task_id>` (`core.get_task`).

## Тесты (`tests/test_cli_skeleton.py`)

Через `subprocess.run([sys.executable, '-m', 'hep.cli', …], env={…, 'HEP_DATA': tmp})`:
- `test_init_idempotent` — второй `init` → `"created": false`.
- `test_human_task_tasks` — `human hep.dev/review_merge@0.0.1 '{...}' --route @disp` → JSON с `task_id`, `state: offered`; `task <id>` и `tasks` его показывают.
- `test_error_exit_code` — `human hep.nope/x` → код 1, `template_not_found` в stderr.
- `test_no_dispatcher_commands` — в `--help` нет `approve`, `verify`, `block`, `grant`, `resolve`, `topup`.

## Нельзя

Команды диспетчера (`docs/implementation-plan.md:112`). Импорт `hep.core.dispatch`.

## Журнал

`docs/plan/journal/T07.md` — пишет исполнитель (карточку не правит).
