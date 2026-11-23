---
id: T85
title: Версия прототипа 0.1
wave: 4
stage: 7
lane: docs
status: done
model: sonnet
advisor: false
owner: claude
depends_on: [T80, T81, T70]
files: [hep/__init__.py, hep/mcp_server.py, hep/cli/__main__.py, hep/bot/app.py, .env.example, CLAUDE.md, tests/test_mcp_skeleton.py, tests/conftest.py]
verify: pytest -q
---

## Цель

Поднять версию прототипа до 0.1 после T80 и T81: `hep.__version__`, приветствие бота, описание консоли, инструкции MCP-сервера, заголовок `.env.example`, строка статуса в `CLAUDE.md`.

## Правила

- Версия **формата шаблона** остаётся `0.0` (`spec/template.schema.json`, поле `hep`, стартовые шаблоны, база): формат не менялся, миграции нет (решение №33, **на ревью**).
- Пункты, которые документы относят к «0.1» (сервер на отдельной машине, LLM-классификатор), этой задачей не делаются.

## Тесты

`pytest -q` целиком; `test_mcp_skeleton` проверяет, что инструкции начинаются с «Human Endpoint (HEP 0.1)».

## Журнал

`docs/plan/journal/T85.md` — пишет исполнитель (карточку не правит).
