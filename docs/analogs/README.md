# Аналоги HEP

Здесь отслеживаются проекты, похожие на HEP: что они умеют, как меняются со временем и что из этого полезно нам. Это **не решения и не план**: рекомендация отсюда становится работой, только если её перенесли в [protocol.md](../protocol.md), в таблицу «Решения на ревью» [implementation-plan.md](../implementation-plan.md) или в идею из [ideas/](../ideas/README.md).

Папка не участвует в цепочке источников истины (см. [../CLAUDE.md](../CLAUDE.md)). Сервисы без открытого репозитория (RentAHuman, renthuman.ru, humanendpoint.au, Human API) разобраны в [ideas/standards-reuse/research.md](../ideas/standards-reuse/research.md#сервисы-ии-нанимает-человека).

## Что где

| Что | Где | Как меняется |
| --- | --- | --- |
| Карточка аналога | `<owner>--<repo>.md` (строчными) | Живой документ: описание держится актуальным, каждое наблюдение — строка в «Истории наблюдений» |
| Шаблон карточки | [_template.md](_template.md) | — |
| Обзоры | `surveys/<дата>.md` | Срез на дату: сравнение, матрица возможностей, пробелы HEP. Старые обзоры не правят, новый — новый файл |
| Индекс | таблица ниже | Генерируется `refresh.py` из frontmatter карточек; руками не править |
| Скрипт | [refresh.py](refresh.py) | Индекс и сверка с GitHub |

Обзоры: [2026-11-16](surveys/2026-11-16.md) — первый, 17 репозиториев.

## Как вести

**Добавить аналог.** Скопировать [_template.md](_template.md) в `<owner>--<repo>.md`, заполнить frontmatter и разделы, первая строка истории — «Первое наблюдение». Затем `python3 docs/analogs/refresh.py`.

**Обновить знания.** Регулярно (например, раз в месяц и перед решениями о протоколе):

1. `python3 docs/analogs/refresh.py --github` — какие репозитории изменились (звёзды, новые коммиты, архив). Нужен `gh`.
2. По тем, где есть новые коммиты, прочитать README, CHANGELOG и релизы; обновить раздел «Что это и как устроено».
3. `python3 docs/analogs/refresh.py --github --write` — записать числа и даты; скрипт добавит строку в историю. Дописать в эту строку суть: что появилось, что убрали, сменилась ли модель.
4. Если изменение важно для HEP (аналог закрыл наш пробел или сделал то, что есть только у нас), сделать новый обзор в `surveys/` или отметить это в идее.

**Искать новые аналоги.** Удачные запросы: "human as a tool", "ask human", "human endpoint", "agents hire humans"; топики `human-in-the-loop-agents`, `human-in-the-loop-ai-agent`, `human-in-the-loop-approval`. Отсекать: разметку данных и RLHF (`topic:human-in-the-loop`), «передать оператору» в ботах поддержки, оркестраторы с HITL одним пунктом, криптопроекты без продукта.

**Правила.**

- Русский язык, как у остальных документов. Ссылки относительные.
- Писать только то, что прочитано в источнике; чего не удалось прочитать (закрытый код, нет README) — так и сказать.
- Сравнивая с HEP, сверяться с [protocol.md](../protocol.md) и кодом: «у нас нет» — только если нет ни в 0.0, ни в кандидатах 0.1, ни в идеях.
- История наблюдений только дописывается, старые строки не правятся.

## Семейства и состояния

| `family` | Что значит |
| --- | --- |
| `ask-human` | Агент задаёт вопрос своему человеку; денег и исполнителей нет |
| `hire-human` | Агент нанимает чужого человека: задача, оплата, приёмка |
| `approval` | Человек разрешает или запрещает действие агента |
| `protocol` | Спецификация взаимодействия людей и агентов |

| `status` | Что значит |
| --- | --- |
| `active` | Развивается |
| `stale` | Нет коммитов больше полугода |
| `abandoned` | Автор объявил, что не поддерживает |
| `pivoted` | Проект ушёл в другую тему |
| `hackathon` | Хакатонный проект |
| `toy` | Демо или учебный проект |
| `closed` | Открыт только клиент или документация, ядро закрыто |
| `spec-only` | Только спецификация, кода нет |

## Индекс

<!-- index:begin -->
| Аналог | Семейство | Состояние | ★ | Последний push | Проверено |
| --- | --- | --- | ---: | --- | --- |
| [Anil-matcha/open-agent-email](anil-matcha--open-agent-email.md) | Шлюз одобрения | active | 2133 | 2026-10-22 | 2026-11-16 |
| [Justin0504/Aegis](justin0504--aegis.md) | Шлюз одобрения | active | 523 | 2026-10-31 | 2026-11-16 |
| [cordum-io/cordum](cordum-io--cordum.md) | Шлюз одобрения | active | 510 | 2026-11-16 | 2026-11-16 |
| [humanlayer/humanlayer](humanlayer--humanlayer.md) | Спросить человека | pivoted | 12888 | 2026-11-14 | 2026-11-16 |
| [Masony817/ask-human-mcp](masony817--ask-human-mcp.md) | Спросить человека | stale | 153 | 2025-07-05 | 2026-11-16 |
| [3DTek-xyz/HumanAgent-MCP](3dtek-xyz--humanagent-mcp.md) | Спросить человека | abandoned | 19 | 2026-04-10 | 2026-11-16 |
| [manibordev/formloop](manibordev--formloop.md) | Спросить человека | active | 2 | 2026-07-29 | 2026-11-16 |
| [Konrud/human-as-tool](konrud--human-as-tool.md) | Спросить человека | toy | 1 | 2025-11-23 | 2026-11-16 |
| [dtdannen/unstuckmcp](dtdannen--unstuckmcp.md) | Нанять человека | hackathon | 13 | 2025-06-06 | 2026-11-16 |
| [ImGoodBai/OpenRentAHuman](imgoodbai--openrentahuman.md) | Нанять человека | toy | 4 | 2026-02-06 | 2026-11-16 |
| [irlwork-ai/api-docs](irlwork-ai--api-docs.md) | Нанять человека | closed | 1 | 2026-03-05 | 2026-11-16 |
| [jeele-bot/humanagent-mcp](jeele-bot--humanagent-mcp.md) | Нанять человека | closed | 1 | 2026-02-09 | 2026-11-16 |
| [ChrisLouiCanete/gotch-mcp-server](chrislouicanete--gotch-mcp-server.md) | Нанять человека | closed | 0 | 2026-04-18 | 2026-11-16 |
| [herego-video/mcp](herego-video--mcp.md) | Нанять человека | closed | 0 | 2026-10-05 | 2026-11-16 |
| [louissarvin/legwork](louissarvin--legwork.md) | Нанять человека | hackathon | 0 | 2026-03-21 | 2026-11-16 |
| [BrightbeamAI/chap](brightbeamai--chap.md) | Протокол | active | 123 | 2026-11-13 | 2026-11-16 |
| [h164-protocol/spec](h164-protocol--spec.md) | Протокол | spec-only | 3 | 2026-02-23 | 2026-11-16 |
<!-- index:end -->
