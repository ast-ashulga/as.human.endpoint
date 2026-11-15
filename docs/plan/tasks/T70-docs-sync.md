---
id: T70
title: Документы — синхронизация с кодом, README «Запуск», examples/
wave: 3
stage: 5
lane: docs
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T50, T51, T45, T46, T29, T27, T48, T71, T72]
files: [README.md, docs/implementation-plan.md, examples/cursor-mcp.json, examples/agent-playbook.md, .env.example, CLAUDE.md, hep/core/views.py]
verify: python3 docs/plan/board.py --check
---

## Цель

Документы описывают то, что построено. Документы — по-русски (в README одна английская строка остаётся).

## Сделать

1. `docs/implementation-plan.md`, раздел «Раскладка репозитория» (`:82-109`): заменить на раскладку из `docs/plan/contracts.md` §1 (кратко, без комментариев о заморозке). Раздел «Хранилище» (`:60-68`): дописать в строку `task` колонки из `docs/plan/contracts.md` §4 («Колонки task сверх перечисленных…»), в строку `doc` — что `dialog` хранит прогресс диалога, и виды `idem`, `cards` (R76, R83a); `receipt` не пишется — убрать, если упомянут как существующий (полный список видов в коде: `mandate, executor, dialog, deal, payment, payout, refund, idem, cards`).
2. `README.md`: убрать «Статус: спецификация на ревью. Кода в репозитории пока нет» и подобные — код есть (прототип 0.0, волна 3). Раздел «Запуск» — venv, `pip install -r requirements.txt`, `.env` из `.env.example`, `python -m hep.cli init`, `python -m hep.cli bot`, подключение MCP в Claude Code и Cursor (команды из `docs/agent-interface.md:9-11`), `pytest -q`. Ссылка на `docs/plan/` для разработчиков.
3. `examples/cursor-mcp.json` — секция `mcpServers.humanendpoint` с `command` (путь к python из venv — плейсхолдер), `args: ["-m", "hep.mcp_server"]`, `env: {HEP_AGENT_ID: "cursor", PYTHONPATH: "<абсолютный путь к репозиторию>"}` — без `PYTHONPATH` сервер не импортирует `hep`, когда клиент запускает его из каталога другого проекта (см. `docs/agent-interface.md`, «Подключение»).
4. `examples/agent-playbook.md` — плейбук из `docs/examples.md:84-111` отдельным файлом (с пометкой заменить `@andrey`).
5. `.env.example` — сверить со списком `docs/implementation-plan.md:131-142`; при совпадении ничего не менять. Строку `HEP_GEO_LENIENT=0` не трогать (её проверяет T67). В таблице настроек `implementation-plan.md` дописать умолчания `HEP_AGENT_ID`: MCP — `mcp-agent`, консоль — `console` (R51).
6. `CLAUDE.md` (корневой, по-английски) — статус «код есть» вместо «no code yet»; «Planned implementation» → «Implementation»; `hep/core.py` → пакет `hep/core/`; фраза «add `data/` when code lands» → `data/` уже в `.gitignore`; строка о `docs/plan/` (доска, контракты, карточки).
7. `hep/core/views.py` (R92) — только комментарии, код не менять: `:34-36` (про «CLI-заглушка T07 просит 200, T51 переведёт на 100») и докстринг около `:211` («1..100») привести к факту: граница `limit` 1..200, консоль (`hep/cli/commands/tasks.py`) просит 200, MCP — до 100; см. `docs/plan/contracts.md:654-659`.

Правила документов — `docs/CLAUDE.md` (прочитать до правок).

## Нельзя

Менять смысл протокола; трогать таблицу «Решения на ревью».

## Журнал

`docs/plan/journal/T70.md` — пишет исполнитель (карточку не правит).
