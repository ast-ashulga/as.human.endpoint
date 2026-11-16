---
repo: Anil-matcha/open-agent-email
url: https://github.com/Anil-matcha/open-agent-email
family: approval
status: active
stars: 2133
language: Python
license: Apache-2.0
pushed_at: 2026-10-22
first_seen: 2026-11-16
last_checked: 2026-11-16
---
# Anil-matcha/open-agent-email

> Карточка аналога. Описание — на дату `last_checked`; что менялось — в «Истории наблюдений». Правила ведения — [README.md](README.md).

**Семейство:** Шлюз одобрения. **Описание автора:** Open-source email infrastructure for AI agents: secure inboxes, REST and MCP APIs, SMTP, human approval workflows, signed webhooks, and Python and TypeScript SDKs. Self-host with Docker and PostgreSQL.

## Что это и как устроено

- **Модель.** Почтовый сервер для агентов: у каждого агента свой ящик, входящие проверяются по SPF, DKIM и DMARC и на внедрение инструкций. Исходящие можно задерживать до одобрения человеком: ссылки «одобрить» и «отклонить», срок, история. REST, SDK, вебхуки с подписью, WebSocket, MCP на 96 инструментов.
- **Сильное.** Одобрение по ссылке без входа в интерфейс — минимум действий. Срок одобрения. Проверка входящих на внедрение инструкций.
- **Слабое.** Узкая тема — почта. 96 инструментов MCP — много для агента.
- **Взять.** Проверку на внедрение инструкций — для текстовых ответов исполнителя, которые попадают обратно в контекст агента. Связано с идеей [pii-tracking](../ideas/pii-tracking.md) и модерацией.

## История наблюдений

| Дата | ★ | Последний push | Что изменилось |
| --- | ---: | --- | --- |
| 2026-11-16 | 2133 | 2026-10-22 | Первое наблюдение, обзор [surveys/2026-11-16.md](surveys/2026-11-16.md) |
