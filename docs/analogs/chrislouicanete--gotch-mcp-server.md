---
repo: ChrisLouiCanete/gotch-mcp-server
url: https://github.com/ChrisLouiCanete/gotch-mcp-server
family: hire-human
status: closed
stars: 0
language: TypeScript
license: none
pushed_at: 2026-04-18
first_seen: 2026-11-16
last_checked: 2026-11-16
---
# ChrisLouiCanete/gotch-mcp-server

> Карточка аналога. Описание — на дату `last_checked`; что менялось — в «Истории наблюдений». Правила ведения — [README.md](README.md).

**Семейство:** «Агент нанимает человека». **Описание автора:** MCP server for the Gotch API - let AI agents hire humans

## Что это и как устроено

- **Модель.** MCP-клиент к закрытому API Gotch. `create_task` из промпта: ИИ сам пишет заголовок и описание и выбирает маркетплейс (Serbiz, MTurk). Дальше `publish_task`, `get_task`, `send_message`, `release_payment`, `cancel_task`, `check_updates`, `search_hustlers`.
- **Сильное.** Черновик, затем явная публикация. Агрегирует чужие биржи вместо собственной базы исполнителей. Отдельный лёгкий `check_updates` для опроса.
- **Слабое.** Всё описание задачи — текст. Выплату агент делает вручную. Код сервиса закрыт.
- **Взять.** Идею «HEP как маршрутизатор на чужие биржи» стоит держать в уме для холодного старта исполнителей. Лёгкий запрос изменений — у нас `get_task` с `wait_seconds`.

## История наблюдений

| Дата | ★ | Последний push | Что изменилось |
| --- | ---: | --- | --- |
| 2026-11-16 | 0 | 2026-04-18 | Первое наблюдение, обзор [surveys/2026-11-16.md](surveys/2026-11-16.md) |
