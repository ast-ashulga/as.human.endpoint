---
id: T01
title: Каркас репозитория и контракты в коде
wave: 0
stage: 1
lane: foundation
status: done
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: []
files: [requirements.txt, .gitignore, .env.example, pytest.ini, hep/__init__.py, hep/config.py, hep/errors.py, hep/clock.py, hep/store.py, hep/slots.py, hep/templates.py, hep/drafts.py, hep/moderation.py, hep/stoplist.txt, hep/haatpay.py, hep/setup.py, hep/core/__init__.py, hep/core/_task.py, hep/core/deadlines.py, hep/core/mandate.py, hep/core/create.py, hep/core/lifecycle.py, hep/core/review.py, hep/core/timers.py, hep/core/events.py, hep/core/views.py, hep/core/executors.py, hep/core/dispatch.py, hep/mcp_server.py, hep/mcp_tools/__init__.py, hep/mcp_tools/common.py, hep/mcp_tools/human.py, hep/mcp_tools/tasks.py, hep/mcp_tools/templates.py, hep/mcp_tools/mandate.py, hep/cli/__init__.py, hep/cli/__main__.py, hep/cli/commands/__init__.py, hep/bot/__init__.py, hep/bot/__main__.py, hep/bot/adapter.py, hep/bot/telegram.py, hep/bot/app.py, hep/bot/dialog.py, hep/bot/slot_ui/__init__.py, hep/bot/executor.py, hep/bot/principal.py, hep/bot/dispatcher.py, hep/bot/notify.py, tests/__init__.py, tests/conftest.py, tests/test_scaffold.py, tests/test_trust_boundary.py]
verify: pytest -q tests/test_scaffold.py tests/test_trust_boundary.py
---

## Цель

Создать пакет `hep/` по раскладке из контрактов: три замороженных модуля написаны полностью, все остальные — заглушки с сигнатурами, которые бросают `NotImplementedError`. После этой задачи любая следующая работает в своём файле и импортирует чужие модули без ошибок.

## Прочитать

- `docs/plan/contracts.md` целиком: это и есть задание.
- `docs/implementation-plan.md:43-56` (стек), `:126-141` (настройки).

## Сделать

1. `requirements.txt`: `mcp>=2` (установленный `mcp` 2.x не совместим с кодом под 1.x; R20), `jsonschema>=4.18`, `pyyaml>=6`, `pytest>=8`. `pytest.ini`: `testpaths = tests`.
2. `.gitignore`: добавить строки `data/` и `.venv/` (если их нет). Существующее содержимое не трогать.
3. `.env.example`: все переменные из `docs/implementation-plan.md:130-141` с значениями по умолчанию и комментарием по-русски; `HEP_GEO_LENIENT=0`.
4. `hep/config.py`, `hep/errors.py`, `hep/clock.py` — **полностью** по `contracts.md` §3 (код дан там почти целиком; допишите тела функций).
5. Все прочие файлы из `files:` — заглушки: сигнатуры и докстринги из `contracts.md` §4–§9, тела `raise NotImplementedError`. Константы (`SLOT_TYPES`, `TERMINAL`, `AGENT_CODES`, `HANDLER_MODULES`, `TOOLS = []`) — настоящие. `hep/stoplist.txt` — пустой файл с комментарием о формате.
6. `hep/core/__init__.py` реэкспортирует публичные функции фасада (`contracts.md` §8) из подмодулей; `dispatch` **не** реэкспортирует.
7. `hep/bot/adapter.py`: датаклассы входящих событий, `Button`, `ChatAdapter` (Protocol) — полностью; `FakeAdapter` — заглушка (его пишет T09).
8. `tests/conftest.py`, фикстуры:
   - `cfg(tmp_path)` → `Config(data_dir=tmp_path, dispatchers=('disp',), principal_tg=None)`; выставляет `HEP_DATA` в `monkeypatch`.
   - `frozen_clock` → `clock.freeze(datetime(2026, 11, 13, 9, 0, tzinfo=UTC))`, после теста `clock.freeze(None)`.
   - `conn(cfg)` → `store.connect(cfg.db_path)` (заработает после T02; до этого — `pytest.skip`, если `NotImplementedError`).
9. `tests/test_scaffold.py`: все модули импортируются; `load_config` по умолчанию даёт `geo_lenient is False`, `fee_pct == 10`, `data_dir == REPO_ROOT/'data'`; относительный `HEP_DATA=x` → `REPO_ROOT/'x'`; `HEP_DRAFT_REWARD=5-50:7` разбирается; `parse_duration('PT12H') == timedelta(hours=12)`, `parse_duration('P1DT2H30M')`; `iso()` без микросекунд и с `+00:00`; `HepError('bad_input','x').to_dict()`.
10. `tests/test_trust_boundary.py`: ни один файл в `hep/cli/` и `hep/mcp_tools/` не содержит `core.dispatch`, `from hep.core import dispatch`, `import hep.core.dispatch`; в `hep/core/__init__.py` нет `dispatch`.

## Правила

- Все флаги по умолчанию выключены (`~/.claude/CLAUDE.md`, решение №31).
- `HEP_DATA` относителен пакету, а не текущему каталогу (`docs/implementation-plan.md:80`).

## Готово, когда

- `pip install -r requirements.txt && pytest -q tests/test_scaffold.py tests/test_trust_boundary.py` зелёный.
- `python -c "import hep.core, hep.bot.app, hep.mcp_server, hep.cli.__main__"` без ошибок.

## Нельзя

- Реализовывать логику заглушек: её пишут следующие задачи.
- Добавлять зависимости сверх четырёх.

## Журнал

`docs/plan/journal/T01.md` — пишет исполнитель (карточку не правит).
