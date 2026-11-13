---
id: G1
title: Живой прогон скелета — Telegram и Claude Code / Cursor
wave: 1
stage: 1
lane: live
status: todo
model: human
advisor: false
owner: ""
depends_on: [T13]
files: []
verify: ручной чек-лист ниже
---

## Цель

Проверить вживую то, чего не проверит автотест: настоящий бот в Telegram, настоящий человек, настоящие MCP-клиенты. Выполняет человек (владелец), агент может помогать с командами.

## Подготовка

1. `python -m venv .venv && .venv/bin/pip install -r requirements.txt`.
2. Бот у @BotFather, токен в `.env`: `HEP_TG_TOKEN`, `HEP_DISPATCHERS=<твой username>`, `HEP_PRINCIPAL_TG=@<ты>`.
3. `.venv/bin/python -m hep.cli init`; `.venv/bin/python -m hep.cli bot` в отдельном терминале; написать боту `/start`.
4. `claude mcp add humanendpoint -s user -- $(pwd)/.venv/bin/python -m hep.mcp_server`; для Cursor — `~/.cursor/mcp.json` (`docs/agent-interface.md:9-11`).

## Чек-лист

- [ ] В Claude Code: «попроси человека сделать ревью и мерж MR <ссылка>» → агент вызвал `human` с `hep.dev/review_merge@0.0.1`, `route_to` — ты.
- [ ] В Telegram пришло предложение: есть «ИИ-агент», «от имени», награда 20 ħ / 18 ħ.
- [ ] «Взять» → choice → url → «Сдать».
- [ ] Агент через `get_task` увидел `submitted`, принял; в Telegram «+18 ħ».
- [ ] Перезапуск бота посреди слотов — диалог продолжился.
- [ ] **Claude Code**: как пришёл `template` строкой; объектом; объектом, сериализованным в строку (попросить агента передать описание на месте) — записать в журнал.
- [ ] **Cursor**: то же самое — записать в журнал.
- [ ] Записать всё, что неудобно или непонятно человеку или агенту.

## Готово, когда

Все пункты отмечены, журнал заполнен. Если поведение `oneOf` в клиентах требует изменить схему `human` — оркестратор правит контракт до старта T50.

## Журнал

`docs/plan/journal/G1.md` — пишет исполнитель (карточку не правит).
