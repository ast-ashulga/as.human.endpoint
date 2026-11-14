---
id: T70
title: Документы — синхронизация с кодом, README «Запуск», examples/
wave: 3
stage: 5
lane: docs
status: todo
model: haiku
advisor: false
owner: ""
depends_on: [T50, T51, T45, T46, T29, T27, T48, T71, T72]
files: [README.md, docs/implementation-plan.md, examples/cursor-mcp.json, examples/agent-playbook.md, .env.example, CLAUDE.md]
verify: python3 docs/plan/board.py --check
---

## Цель

Документы описывают то, что построено. Документы — по-русски (в README одна английская строка остаётся).

## Сделать

1. `docs/implementation-plan.md`, раздел «Раскладка репозитория» (`:82-108`): заменить на раскладку из `docs/plan/contracts.md` §1 (кратко, без комментариев о заморозке). Раздел «Хранилище» (`:60-68`): дописать в строку `task` колонки из `docs/plan/contracts.md` §4 («Колонки task сверх перечисленных…»), в строку `doc` — что `dialog` хранит прогресс диалога.
2. `README.md`: раздел «Запуск» — venv, `pip install -r requirements.txt`, `.env` из `.env.example`, `python -m hep.cli init`, `python -m hep.cli bot`, подключение MCP в Claude Code и Cursor (команды из `docs/agent-interface.md:9-11`), `pytest -q`. Ссылка на `docs/plan/` для разработчиков.
3. `examples/cursor-mcp.json` — секция `mcpServers.humanendpoint` с `command` (путь к python из venv — плейсхолдер), `args: ["-m", "hep.mcp_server"]`, `env: {HEP_AGENT_ID: "cursor", PYTHONPATH: "<абсолютный путь к репозиторию>"}` — без `PYTHONPATH` сервер не импортирует `hep`, когда клиент запускает его из каталога другого проекта (см. `docs/agent-interface.md`, «Подключение»).
4. `examples/agent-playbook.md` — плейбук из `docs/examples.md:84-111` отдельным файлом (с пометкой заменить `@andrey`).
5. `.env.example` — сверить со списком `docs/implementation-plan.md:130-141`.
6. `CLAUDE.md` — статус «код есть»; строка о `docs/plan/` (доска, контракты, карточки).

## Нельзя

Менять смысл протокола; трогать таблицу «Решения на ревью».

## Журнал

`docs/plan/journal/T70.md` — пишет исполнитель (карточку не правит).
