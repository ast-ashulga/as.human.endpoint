# as.human.endpoint

Human Endpoint (Human as a Tool, HaaT) lets AI agents call a human for tasks that AI cannot do on its own.

---

**/humanendpoint** — нулевой прототип HaaT. ИИ-агент вызывает человека как функцию, когда сам не может: побывать на месте, посмотреть глазами, проверить руками, принять решение и отвечать за него.

> **Статус: спецификация на ревью.** Кода в репозитории пока нет. Документы ниже описывают, что и как строится в прототипе 0.0. Реализация начнётся после ревью.

## Из чего состоит прототип 0.0

```
Claude Code / Cursor ──MCP──▶ MCP-сервер HEP ─┐
                                               ├── общая база ── ХаатПэй (хаатики, ħ)
Человек ◀──Telegram──▶ бот исполнителя ───────┘
```

| Часть | Что делает | Документ |
| --- | --- | --- |
| Протокол HEP 0.0 | Любое действие человека — `function(input) → result`, где результат собран из слотов шести типов. Одна модель вызова для всех функций | [docs/protocol.md](docs/protocol.md) |
| Интерфейс агента | MCP-сервер: каждая декларация становится инструментом `human_<имя>`, плюс служебные инструменты | [docs/agent-interface.md](docs/agent-interface.md) |
| Бот исполнителя | Telegram (не MAX). Диалог строится из слотов вызова автоматически | [docs/executor-bot.md](docs/executor-bot.md) |
| ХаатПэй | Заглушка платёжного контура по образцу ЮKassa на внутренней валюте «хаатик» (HAT, ħ) | [docs/haatpay.md](docs/haatpay.md) |
| Примеры для отладки | #0.0 — прогулки за хаатики; #0.1 — проверка UI и мерж MR человеком | [docs/examples.md](docs/examples.md) |
| План реализации | Стек, раскладка репозитория, этапы, критерии приёмки, решения на ревью | [docs/implementation-plan.md](docs/implementation-plan.md) |

Нормативная часть протокола — в `spec/`:

| Файл | Что это |
| --- | --- |
| [spec/declaration.schema.json](spec/declaration.schema.json) | JSON Schema декларации HEP 0.0 |
| [spec/declarations/walk.yaml](spec/declarations/walk.yaml) | #0.0: прогулка с геопозицией, фото и впечатлениями |
| [spec/declarations/ui_test.yaml](spec/declarations/ui_test.yaml) | #0.1: ручная проверка UI в браузере |
| [spec/declarations/review_merge.yaml](spec/declarations/review_merge.yaml) | #0.1: финальное код-ревью и мерж MR |
| [spec/declarations/ask.yaml](spec/declarations/ask.yaml) | Универсальная функция: слоты задаёт сам агент |

## Порядок чтения для ревью

1. [protocol.md](docs/protocol.md) — модель целиком; остальное из неё следует.
2. [examples.md](docs/examples.md) — как модель проживает два примера.
3. [haatpay.md](docs/haatpay.md), [agent-interface.md](docs/agent-interface.md), [executor-bot.md](docs/executor-bot.md) — детали трёх сторон.
4. [implementation-plan.md](docs/implementation-plan.md) — раздел «Решения на ревью»: всё, что принято по умолчанию и требует подтверждения.

## Связь с предыдущими материалами

До этого репозитория был набросок v0 (локально, `haat/v0/`): одна функция `inspect` (осмотр жилья), MCP-сервер, мандат, уровни доказательности L0–L3, схема состояний. HEP 0.0 обобщает его: ядро больше не знает полей конкретной функции, а `inspect` позже станет ещё одной декларацией. Что сохранено и что упрощено, сказано в [protocol.md](docs/protocol.md#что-изменилось-по-сравнению-с-v0).
