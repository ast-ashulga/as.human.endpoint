# as.human.endpoint

Human Endpoint (Human as a Tool, HaaT) lets AI agents call a human for tasks that AI cannot do on its own.

---

**/humanendpoint** — нулевой прототип HaaT. ИИ-агент вызывает человека, когда сам не может: побывать на месте, посмотреть глазами, проверить руками, принять решение и отвечать за него.

> **Статус: спецификация на ревью.** Кода в репозитории пока нет. Документы ниже описывают, что и как строится в прототипе 0.0. Реализация начнётся после ревью.

## Протокол в одной строке

```
human(template, input) → задача
```

`template` — ссылка на шаблон из базы шаблонов или описание задачи на месте. Шаблон описывает, что человек вернёт, набором слотов шести типов: текст, фото, геопозиция, выбор, чек-лист, ссылка. Разовые задачи сохраняются как черновики и после проверки диспетчером становятся частью каталога.

## Из чего состоит прототип 0.0

```
Claude Code / Cursor ──MCP──▶ MCP-сервер HEP ─┐
                                               ├── база: шаблоны, задачи ── ХаатПэй (хаатики, ħ)
Человек, диспетчер ◀──Telegram──▶ бот ────────┘
```

| Часть | Что делает | Документ |
| --- | --- | --- |
| Протокол HEP 0.0 | Шаблоны и база шаблонов, слоты, задачи и их жизненный цикл, мандат, доказательства | [docs/protocol.md](docs/protocol.md) |
| Интерфейс агента | MCP: `human` плюс инструменты для шаблонов, задач и мандата | [docs/agent-interface.md](docs/agent-interface.md) |
| Бот в Telegram | Исполнитель проходит слоты задачи; диспетчер одобряет черновики, проверяет шаблоны, решает споры | [docs/telegram-bot.md](docs/telegram-bot.md) |
| ХаатПэй | Заглушка платёжного контура по образцу ЮKassa на внутренней неделимой валюте «хаатик» (HAT, ħ) | [docs/haatpay.md](docs/haatpay.md) |
| Примеры | #0.0 — прогулки за хаатики; #0.1 — проверка UI и мерж MR человеком; разовая задача на пути в каталог | [docs/examples.md](docs/examples.md) |
| План реализации | Стек, хранилище, раскладка, этапы, критерии приёмки, решения на ревью | [docs/implementation-plan.md](docs/implementation-plan.md) |

## Инструменты агента

| Инструмент | Что делает |
| --- | --- |
| `human` | Вызвать человека: создать задачу по шаблону или по описанию |
| `find_templates`, `get_template`, `add_template`, `fork_template` | Найти, посмотреть, добавить, доработать шаблон |
| `get_task`, `list_tasks`, `review_task`, `cancel_task` | Следить за задачей, принять результат, отменить |
| `get_mandate` | Полномочия и остаток бюджета |

## Нормативная часть — `spec/`

| Файл | Что это |
| --- | --- |
| [spec/template.schema.json](spec/template.schema.json) | JSON Schema шаблона; `$defs/inline_template` — описание задачи на месте |
| [spec/templates/walk.yaml](spec/templates/walk.yaml) | `hep.demo/walk` — #0.0: прогулка с геопозицией, фото и впечатлениями |
| [spec/templates/ui_test.yaml](spec/templates/ui_test.yaml) | `hep.dev/ui_test` — #0.1: ручная проверка UI в браузере |
| [spec/templates/review_merge.yaml](spec/templates/review_merge.yaml) | `hep.dev/review_merge` — #0.1: финальное код-ревью и мерж MR |
| [spec/examples/inline-template.yaml](spec/examples/inline-template.yaml) | Пример `human` с описанием задачи на месте |

## Порядок чтения для ревью

1. [protocol.md](docs/protocol.md) — модель целиком; остальное из неё следует.
2. [examples.md](docs/examples.md) — как модель проживает три примера.
3. [agent-interface.md](docs/agent-interface.md), [telegram-bot.md](docs/telegram-bot.md), [haatpay.md](docs/haatpay.md) — детали трёх сторон.
4. [implementation-plan.md](docs/implementation-plan.md) — таблица «Решения на ревью»: что уже принято и что ещё ждёт решения.

## Связь с предыдущими материалами

До этого репозитория был набросок v0 (локально, `haat/v0/`): одна функция `inspect` (осмотр жилья), MCP-сервер, мандат, уровни доказательности L0–L3, схема состояний. HEP 0.0 обобщает его: одна функция `human` вместо инструмента на каждую задачу и база шаблонов вместо деклараций в коде. `inspect` позже станет проверенным шаблоном. Что сохранено и что упрощено — в [protocol.md](docs/protocol.md#что-изменилось-по-сравнению-с-v0).
