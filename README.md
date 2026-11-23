# as.human.endpoint

Human Endpoint (Human as a Tool, HaaT) lets AI agents call a human for tasks that AI cannot do on its own.

---

**/humanendpoint** — нулевой прототип HaaT. ИИ-агент вызывает человека, когда сам не может: побывать на месте, посмотреть глазами, проверить руками, принять решение и отвечать за него.

> **Статус: прототип 0.0.** Код есть: ядро, MCP-сервер, консоль, бот и тесты (`pytest -q`). Документы ниже описывают построенное.

## Запуск

Нужен Python 3.10+. Команды выполняются из корня репозитория.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # затем задать HEP_TG_TOKEN, HEP_DISPATCHERS и HEP_PRINCIPAL_TG — до init: принципал записывается в мандат при init; все флаги по умолчанию выключены
.venv/bin/python -m hep.cli init            # база и стартовые шаблоны; повтор ничего не меняет
.venv/bin/python -m hep.cli bot             # бот Telegram, отдельный терминал; нужен HEP_TG_TOKEN
.venv/bin/python -m pytest -q               # тесты
```

Подключение MCP-сервера к агенту (сервер запускается клиентом по stdio, база общая с ботом):

- **Claude Code**: `claude mcp add humanendpoint -s user -e PYTHONPATH=<репозиторий> -- <репозиторий>/.venv/bin/python -m hep.mcp_server`
- **Cursor**: секция `mcpServers.humanendpoint` в `~/.cursor/mcp.json` по образцу [examples/cursor-mcp.json](examples/cursor-mcp.json); путь к репозиторию подставить абсолютный.

`PYTHONPATH` обязателен: без него сервер не найдёт пакет `hep`, если клиент запускает его из другого проекта. Переменные сервера и другие клиенты — в [docs/agent-interface.md](docs/agent-interface.md#подключение). Плейбук для агента — [examples/agent-playbook.md](examples/agent-playbook.md).

Для разработчиков: план работ, карточки задач и доска — в [docs/plan/README.md](docs/plan/README.md); проверка доски — `python3 docs/plan/board.py --check`.

## Протокол в одной строке

```
human(template, input) → задача
```

`template` — ссылка на шаблон из базы шаблонов или описание задачи на месте. Шаблон описывает, что человек вернёт, набором слотов шести типов: текст, фото, геопозиция, выбор, чек-лист, ссылка. Разовые задачи сохраняются как черновики и после проверки диспетчером становятся частью каталога. Любая задача живёт не дольше 48 часов.

## Из чего состоит прототип 0.0

```
Claude Code / Cursor ──MCP──────▶ MCP-сервер HEP ─┐
                                                  ├── база: шаблоны, задачи ── ХаатПэй (хаатики, ħ)
Исполнитель, принципал,                           │
диспетчер            ◀──Telegram──▶ бот ──────────┘
```

| Часть | Что делает | Документ |
| --- | --- | --- |
| Протокол HEP 0.0 | Шаблоны и база шаблонов, слоты, задачи и их жизненный цикл, мандат, доказательства | [docs/protocol.md](docs/protocol.md) |
| Интерфейс агента | MCP: `human` плюс инструменты для шаблонов, задач и мандата | [docs/agent-interface.md](docs/agent-interface.md) |
| Бот в Telegram | Исполнитель проходит слоты задачи; принципал может принять сданный результат; диспетчер одобряет черновики, проверяет шаблоны, решает споры — только здесь, не в консоли | [docs/telegram-bot.md](docs/telegram-bot.md) |
| ХаатПэй | Заглушка платёжного контура по образцу «Безопасной сделки» ЮKassa на внутренней неделимой валюте «хаатик» (HAT, ħ) | [docs/haatpay.md](docs/haatpay.md) |
| Примеры | #0.0 — прогулки за хаатики; #0.1 — проверка UI и мерж MR человеком; разовая задача на пути в каталог | [docs/examples.md](docs/examples.md) |
| План реализации | Стек, хранилище, раскладка, этапы, критерии приёмки, решения на ревью | [docs/implementation-plan.md](docs/implementation-plan.md) |
| План работ для агентов | Разбивка на карточки задач, контракты модулей, доска, матрица покрытия | [docs/plan/README.md](docs/plan/README.md) |
| Идеи | Идеи развития вне текущего бэклога; не решения и не часть спецификации | [docs/ideas/README.md](docs/ideas/README.md) |

## Инструменты агента

| Инструмент | Что делает |
| --- | --- |
| `human` | Вызвать человека: создать задачу по шаблону или по описанию |
| `find_templates`, `get_template` | Каталог шаблонов и полный шаблон |
| `add_template`, `fork_template` | Добавить черновик без задачи (похожие шаблоны — кандидатами) и доработать шаблон (форк). В 0.0 отвечали `not_implemented` |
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

## Порядок чтения

1. [protocol.md](docs/protocol.md) — модель целиком; остальное из неё следует.
2. [examples.md](docs/examples.md) — как модель проживает три примера.
3. [agent-interface.md](docs/agent-interface.md), [telegram-bot.md](docs/telegram-bot.md), [haatpay.md](docs/haatpay.md) — детали трёх сторон.
4. [implementation-plan.md](docs/implementation-plan.md) — таблица «Решения на ревью»: что уже принято и что ещё ждёт решения.
5. [plan/README.md](docs/plan/README.md) — как реализация раскладывается на задачи для параллельной работы агентов.

## Связь с предыдущими материалами

До этого репозитория был набросок v0 (локально, `haat/v0/`): одна функция `inspect` (осмотр жилья), MCP-сервер, мандат, уровни доказательности L0–L3, схема состояний. HEP 0.0 обобщает его: одна функция `human` вместо инструмента на каждую задачу и база шаблонов вместо деклараций в коде. `inspect` позже станет проверенным шаблоном. Что сохранено и что упрощено — в [protocol.md](docs/protocol.md#что-изменилось-по-сравнению-с-v0).
