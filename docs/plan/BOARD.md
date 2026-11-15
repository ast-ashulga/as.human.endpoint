# Доска задач HEP 0.0

_Сгенерировано `python3 docs/plan/board.py` из frontmatter карточек `docs/plan/tasks/`. Руками не править._

**Всего:** ████████████████░░░░ 53/68 (78%)

Легенда: ⬜ todo · 🟦 готова к старту · 🟨 в работе · 🟪 на ревью · ✅ готово · 🟥 заблокирована

## По волнам

| Волна | Прогресс |
| --- | --- |
| Волна 0 — каркас и контракты | `████████████████████ 1/1 (100%)` |
| Волна 1 — ходячий скелет (этап 1) | `████████████████████ 14/14 (100%)` |
| Волна 2 — углубление (этапы 2–5) и исправления после прогона | `████████████████████ 38/38 (100%)` |
| Волна 3 — приёмочные тесты и живой прогон (этапы 2–6) | `░░░░░░░░░░░░░░░░░░░░ 0/10 (0%)` |
| Волна 4 — после живого прогона (этап 7) | `░░░░░░░░░░░░░░░░░░░░ 0/5 (0%)` |

## 🟦 Готовы к старту (5)

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| 🟦 | T63 | [Приёмочные тесты №8, №9, №13 — идемпотентность, порядок проверок, сроки, мандат](tasks/T63-ac-core.md) | sonnet | T21, T22, T43, T46, T27, T48, T71, T72 | — |
| 🟦 | T64 | [Приёмочные тесты №10–12 — отказ, приёмка, спор](tasks/T64-ac-review.md) | sonnet | T22, T43, T44, T45, T46, T27, T48, T71, T72 | — |
| 🟦 | T66 | [Приёмочный тест №17 — MCP по stdio целиком](tasks/T66-ac-mcp.md) | sonnet | T50, T40, T21, T41, T27, T48, T71, T72 | — |
| 🟦 | T67 | [Тесты этапа 5 — флаги выключены, стартовые шаблоны, граница доверия](tasks/T67-ac-config.md) | haiku | T51, T50, T27, T48, T71, T72 | — |
| 🟦 | T70 | [Документы — синхронизация с кодом, README «Запуск», examples/](tasks/T70-docs-sync.md) | haiku | T50, T51, T45, T46, T29, T27, T48, T71, T72 | — |

## 🟨 В работе (4)

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| 🟨 | T60 | [Приёмочные тесты №1–2 — прогулка целиком и засев](tasks/T60-ac-walk.md) | sonnet | T21, T22, T40, T41, T46, T51, T26, T27, T48, T71, T72 | sonnet-impl |
| 🟨 | T61 | [Приёмочные тесты №3–4 — проверка UI и ревью с мержем](tasks/T61-ac-dev.md) | sonnet | T21, T24, T42, T45, T46, T26, T40, T27, T48, T71, T72 | sonnet-impl |
| 🟨 | T62 | [Приёмочные тесты №5–7 — разовая задача, песочница, каталог](tasks/T62-ac-drafts.md) | sonnet | T21, T30, T32, T33, T45, T50, T27, T48, T71, T72 | sonnet-impl |
| 🟨 | T65 | [Приёмочные тесты №15–16 — гонки, перезапуск, разбор апдейтов](tasks/T65-ac-races.md) | sonnet + advisor | G1, T43, T46, T40, T41, T27, T48, T71, T72 | sonnet-impl |

## 🟪 На ревью (0)

—

## 🟥 Заблокированы (0)

—

## Все задачи

### Волна 0 — каркас и контракты

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| ✅ | T01 | [Каркас репозитория и контракты в коде](tasks/T01-scaffold.md) | sonnet | — | sonnet-impl |

### Волна 1 — ходячий скелет (этап 1)

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| ✅ | G1 | [Живой прогон скелета — Telegram и Claude Code / Cursor](tasks/G1-live-skeleton.md) | human | T13 | — |
| ✅ | T02 | [Хранилище SQLite — DDL, транзакции, doc, события](tasks/T02-store.md) | sonnet | T01 | sonnet-impl |
| ✅ | T03 | [Слоты — чистые функции проверки, when, подстановка, гео](tasks/T03-slots.md) | sonnet | T01 | sonnet-impl |
| ✅ | T04 | [База шаблонов — проверка, загрузка стартовых, ссылки](tasks/T04-templates-load.md) | sonnet | T02 | sonnet-impl |
| ✅ | T05 | [ХаатПэй — сделки, двойная запись, выплата, возврат, аудит](tasks/T05-haatpay.md) | sonnet + advisor | T02 | sonnet-impl |
| ✅ | T06 | [Ядро — основа (задача, сроки, исполнители, мандат, события, закрытие с деньгами)](tasks/T06-core-base.md) | opus + advisor | T02, T05 | sonnet-impl |
| ✅ | T07 | [Консоль-скелет — init, bot, human, task, tasks](tasks/T07-cli-skeleton.md) | haiku | T14 | haiku-impl |
| ✅ | T08 | [MCP-сервер — скелет с human, get_task, review_task, cancel_task](tasks/T08-mcp-skeleton.md) | sonnet | T14, T07 | sonnet-impl |
| ✅ | T09 | [Адаптеры чата — Telegram (urllib, long polling) и фейк](tasks/T09-chat-adapters.md) | sonnet | T01 | sonnet-impl |
| ✅ | T10 | [Бот — цикл, маршрутизатор, контекст, ожидание текста](tasks/T10-bot-app.md) | sonnet | T06, T09 | sonnet-impl |
| ✅ | T11 | [Бот — движок диалога по слотам и слоты text, url, choice](tasks/T11-dialog-engine.md) | opus + advisor | T10, T14 | sonnet-impl |
| ✅ | T12 | [Бот — предложение задания, «Взять», доставка событий (скелет)](tasks/T12-offers-notify-skeleton.md) | sonnet | T10, T11, T14 | sonnet-impl |
| ✅ | T13 | [Сквозной автотест скелета — MCP по stdio + бот на фейке](tasks/T13-skeleton-e2e.md) | sonnet | T07, T08, T12 | sonnet-impl |
| ✅ | T14 | [Ядро — скелет пути review_merge от human до settled](tasks/T14-core-flow.md) | opus + advisor | T06, T03, T04 | sonnet-impl |

### Волна 2 — углубление (этапы 2–5) и исправления после прогона

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| ✅ | T20 | [Мандат — полный порядок проверок, ledger, get_mandate](tasks/T20-mandate.md) | sonnet | T13 | sonnet-impl |
| ✅ | T21 | [human() целиком — 9 шагов в одной транзакции, черновики, pending](tasks/T21-human-full.md) | opus + advisor | T20, T30, T31, T26 | opus-impl |
| ✅ | T22 | [Таймеры — ленивая проверка сроков и sweep](tasks/T22-timers.md) | opus + advisor | T23, T24 | opus-impl |
| ✅ | T23 | [Жизненный цикл на стороне исполнителя — take, hide, abort, переназначение, отмена](tasks/T23-lifecycle.md) | opus + advisor | T13, T20 | opus-impl |
| ✅ | T24 | [Приёмка — accept, redo, dispute (агент и принципал), решение спора, автоприёмка](tasks/T24-review.md) | sonnet + advisor | T13, T20 | sonnet-impl |
| ✅ | T25 | [События — получатели для всех видов](tasks/T25-events.md) | sonnet | T13 | sonnet-impl |
| ✅ | T26 | [Представления — задача для агента, список, задание для исполнителя, фото](tasks/T26-views.md) | sonnet | T13, T20 | sonnet-impl |
| ✅ | T27 | [Финальная волна — ядро: адресат-диспетчер, hide, work_by, порядок проверок, история](tasks/T27-fix-core.md) | opus + advisor | T21, T22, T23, T24, T26 | opus-impl |
| ✅ | T29 | [Финальная волна — документы: расхождения с кодом, перенос решений R22–R63a](tasks/T29-docs-wave2.md) | sonnet | T46 | sonnet-impl |
| ✅ | T30 | [Черновики — описание на месте → приватный черновик](tasks/T30-drafts.md) | sonnet + advisor | T04, T31 | sonnet-impl |
| ✅ | T31 | [Модерация — стоп-лист и очистка подстановок](tasks/T31-moderation.md) | haiku | T01 | haiku-impl |
| ✅ | T32 | [Каталог шаблонов — find_templates, get_template, статистика](tasks/T32-catalog.md) | sonnet | T13 | sonnet-impl |
| ✅ | T33 | [Действия диспетчера в ядре — одобрение, блокировка, verify, deprecate, навыки, споры](tasks/T33-dispatch-core.md) | sonnet | T13, T32, T24 | sonnet-impl |
| ✅ | T34 | [Стоп-лист — граница слова в начале каждого правила](tasks/T34-stoplist-bounds.md) | haiku | T31 | haiku-impl |
| ✅ | T35 | [Блокировка черновика отклоняет его задачи в pending](tasks/T35-block-rejects-pending.md) | sonnet | T33, T45, T48 | sonnet-impl |
| ✅ | T36 | [После прогона — ядро: название задачи, радиус агента, виды для бота](tasks/T36-core-title-radius.md) | opus + advisor | T27, T35, T50, T34, T37 | opus-impl |
| ✅ | T37 | [После прогона — ядро: адресный отказ закрывает задачу, получатели событий, review_by](tasks/T37-core-lifecycle-events.md) | sonnet + advisor | T27, T35 | sonnet-impl |
| ✅ | T38 | [После прогона — ядро: my_tasks отдаёт задачи в споре](tasks/T38-my-tasks-disputed.md) | haiku | T37, T36 | haiku-impl |
| ✅ | T39 | [Финальное ревью — ядро: task.submitted при возврате, получатели pending, деньги по спору](tasks/T39-core-final-review.md) | sonnet | T36, T37, T38, T55, T71 | sonnet-impl |
| ✅ | T40 | [Бот — слот photo (скачивание, sha256, счётчик, Готово/Пропустить)](tasks/T40-slot-photo.md) | sonnet | T11, T13 | sonnet-impl |
| ✅ | T41 | [Бот — слот location (строгий радиус, lenient, живая трансляция)](tasks/T41-slot-location.md) | sonnet | T11, T13 | sonnet-impl |
| ✅ | T42 | [Бот — слот checklist (пункты по одному, свои подписи кнопок)](tasks/T42-slot-checklist.md) | haiku | T11, T13, T47 | haiku-impl |
| ✅ | T43 | [Бот — команды исполнителя /tasks /my /wallet /abort с причиной](tasks/T43-executor-commands.md) | sonnet | T12, T23, T26 | sonnet-impl |
| ✅ | T44 | [Бот — приёмка принципалом (task.submitted, кнопки, /review)](tasks/T44-principal-bot.md) | sonnet | T12, T24, T25, T26 | sonnet-impl |
| ✅ | T45 | [Бот — диспетчер (одобрение черновиков, шаблоны, навыки, споры)](tasks/T45-dispatcher-bot.md) | sonnet | T12, T33, T24, T26 | sonnet-impl |
| ✅ | T46 | [Бот — сообщения исполнителю по всем событиям, доработка, очистка диалога](tasks/T46-notify-full.md) | sonnet | T12, T25, T45 | sonnet-impl |
| ✅ | T47 | [Бот — UX диалога (подписи в сводке, номер шага без знаменателя)](tasks/T47-dialog-ux.md) | haiku | T11, T13 | haiku-impl |
| ✅ | T48 | [Финальная волна — бот: единые ожидания текста, проверки состояния при доставке](tasks/T48-fix-bot.md) | opus + advisor | T43, T44, T45, T46, T40, T42 | opus-impl |
| ✅ | T49 | [После прогона — бот: правка сообщений, меню команд, баннер, реестр карточек](tasks/T49-bot-infra.md) | sonnet | T48, T35 | sonnet-impl |
| ✅ | T50 | [MCP-сервер — все десять инструментов, ожидание, фото](tasks/T50-mcp-full.md) | sonnet | G1, T20, T26, T32 | sonnet-impl |
| ✅ | T51 | [Консоль — seed-walks, просмотр, review, cancel, wallet, mandate, audit](tasks/T51-cli-full.md) | haiku | T07, T20, T26, T32 | haiku-impl |
| ✅ | T52 | [После прогона — диалог: доработка без повторных ответов, счётчик фото, чек-лист, сводка](tasks/T52-dialog-redo-keep.md) | opus + advisor | T36, T49, T41 | opus-impl |
| ✅ | T53 | [После прогона — команды исполнителя: /tasks, /my, /wallet, адресное предложение](tasks/T53-executor-commands.md) | sonnet | T36, T49 | sonnet-impl |
| ✅ | T54 | [После прогона — карточки принципала и диспетчера: правка устаревших, спор, черновик, доработка одним сообщением](tasks/T54-cards-dispute-drafts.md) | opus + advisor | T36, T37, T49 | opus-impl |
| ✅ | T55 | [После прогона — бот: полировка счётчика фото, «Оставить как было», правки карточек](tasks/T55-bot-polish.md) | sonnet | T52, T54, T38 | sonnet-impl |
| ✅ | T56 | [Финальное ревью — бот: /block правит карточки, принципал после возврата, деньги по спору, мелочи](tasks/T56-bot-final-review.md) | opus + advisor | T39 | opus-impl |
| ✅ | T71 | [После прогона — документы: решения R68–R85, тексты бота, contracts](tasks/T71-docs-smoke-fixes.md) | sonnet | T29, T36, T37, T49, T52, T53, T54 | sonnet-impl |
| ✅ | T72 | [Финальное ревью — документы: R87–R90](tasks/T72-docs-final-review.md) | sonnet | T39, T56 | sonnet-impl |

### Волна 3 — приёмочные тесты и живой прогон (этапы 2–6)

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| ⬜ | G2 | [Живой прогон этапа 6 — прогулка, проверка UI и мерж, разовая задача](tasks/G2-live-run.md) | human | T60, T61, T62, T63, T64, T65, T66, T67, T70 | — |
| 🟨 | T60 | [Приёмочные тесты №1–2 — прогулка целиком и засев](tasks/T60-ac-walk.md) | sonnet | T21, T22, T40, T41, T46, T51, T26, T27, T48, T71, T72 | sonnet-impl |
| 🟨 | T61 | [Приёмочные тесты №3–4 — проверка UI и ревью с мержем](tasks/T61-ac-dev.md) | sonnet | T21, T24, T42, T45, T46, T26, T40, T27, T48, T71, T72 | sonnet-impl |
| 🟨 | T62 | [Приёмочные тесты №5–7 — разовая задача, песочница, каталог](tasks/T62-ac-drafts.md) | sonnet | T21, T30, T32, T33, T45, T50, T27, T48, T71, T72 | sonnet-impl |
| 🟦 | T63 | [Приёмочные тесты №8, №9, №13 — идемпотентность, порядок проверок, сроки, мандат](tasks/T63-ac-core.md) | sonnet | T21, T22, T43, T46, T27, T48, T71, T72 | — |
| 🟦 | T64 | [Приёмочные тесты №10–12 — отказ, приёмка, спор](tasks/T64-ac-review.md) | sonnet | T22, T43, T44, T45, T46, T27, T48, T71, T72 | — |
| 🟨 | T65 | [Приёмочные тесты №15–16 — гонки, перезапуск, разбор апдейтов](tasks/T65-ac-races.md) | sonnet + advisor | G1, T43, T46, T40, T41, T27, T48, T71, T72 | sonnet-impl |
| 🟦 | T66 | [Приёмочный тест №17 — MCP по stdio целиком](tasks/T66-ac-mcp.md) | sonnet | T50, T40, T21, T41, T27, T48, T71, T72 | — |
| 🟦 | T67 | [Тесты этапа 5 — флаги выключены, стартовые шаблоны, граница доверия](tasks/T67-ac-config.md) | haiku | T51, T50, T27, T48, T71, T72 | — |
| 🟦 | T70 | [Документы — синхронизация с кодом, README «Запуск», examples/](tasks/T70-docs-sync.md) | haiku | T50, T51, T45, T46, T29, T27, T48, T71, T72 | — |

### Волна 4 — после живого прогона (этап 7)

| | id | Задача | Модель | Зависит от | Исполнитель |
| --- | --- | --- | --- | --- | --- |
| ⬜ | T80 | [add_template и fork_template по задуманному поведению](tasks/T80-add-fork.md) | opus + advisor | G2 | — |
| ⬜ | T81 | [Поиск похожих шаблонов](tasks/T81-similar.md) | sonnet | G2 | — |
| ⬜ | T82 | [Пополнение кошелька по QR с подтверждением в боте](tasks/T82-topup-qr.md) | sonnet | G2 | — |
| ⬜ | T83 | [Чеки НПД (демо) при выплате](tasks/T83-npd-receipts.md) | haiku | G2 | — |
| ⬜ | T84 | [Возврат после выплаты (спор, открытый после settled)](tasks/T84-refund-after-payout.md) | sonnet + advisor | G2 | — |

## Граф зависимостей

```mermaid
flowchart LR
  G1["G1 Живой прогон скелета — Telegram и Clau"]
  G2["G2 Живой прогон этапа 6 — прогулка, прове"]
  T01["T01 Каркас репозитория и контракты в коде"]
  T02["T02 Хранилище SQLite — DDL, транзакции, do"]
  T03["T03 Слоты — чистые функции проверки, when,"]
  T04["T04 База шаблонов — проверка, загрузка ста"]
  T05["T05 ХаатПэй — сделки, двойная запись, выпл"]
  T06["T06 Ядро — основа (задача, сроки, исполнит"]
  T07["T07 Консоль-скелет — init, bot, human, tas"]
  T08["T08 MCP-сервер — скелет с human, get_task,"]
  T09["T09 Адаптеры чата — Telegram (urllib, long"]
  T10["T10 Бот — цикл, маршрутизатор, контекст, о"]
  T11["T11 Бот — движок диалога по слотам и слоты"]
  T12["T12 Бот — предложение задания, «Взять», до"]
  T13["T13 Сквозной автотест скелета — MCP по std"]
  T14["T14 Ядро — скелет пути review_merge от hum"]
  T20["T20 Мандат — полный порядок проверок, ledg"]
  T21["T21 human() целиком — 9 шагов в одной тран"]
  T22["T22 Таймеры — ленивая проверка сроков и sw"]
  T23["T23 Жизненный цикл на стороне исполнителя "]
  T24["T24 Приёмка — accept, redo, dispute (агент"]
  T25["T25 События — получатели для всех видов"]
  T26["T26 Представления — задача для агента, спи"]
  T27["T27 Финальная волна — ядро: адресат-диспет"]
  T29["T29 Финальная волна — документы: расхожден"]
  T30["T30 Черновики — описание на месте → приват"]
  T31["T31 Модерация — стоп-лист и очистка подста"]
  T32["T32 Каталог шаблонов — find_templates, get"]
  T33["T33 Действия диспетчера в ядре — одобрение"]
  T34["T34 Стоп-лист — граница слова в начале каж"]
  T35["T35 Блокировка черновика отклоняет его зад"]
  T36["T36 После прогона — ядро: название задачи,"]
  T37["T37 После прогона — ядро: адресный отказ з"]
  T38["T38 После прогона — ядро: my_tasks отдаёт "]
  T39["T39 Финальное ревью — ядро: task.submitted"]
  T40["T40 Бот — слот photo (скачивание, sha256, "]
  T41["T41 Бот — слот location (строгий радиус, l"]
  T42["T42 Бот — слот checklist (пункты по одному"]
  T43["T43 Бот — команды исполнителя /tasks /my /"]
  T44["T44 Бот — приёмка принципалом (task.submit"]
  T45["T45 Бот — диспетчер (одобрение черновиков,"]
  T46["T46 Бот — сообщения исполнителю по всем со"]
  T47["T47 Бот — UX диалога (подписи в сводке, но"]
  T48["T48 Финальная волна — бот: единые ожидания"]
  T49["T49 После прогона — бот: правка сообщений,"]
  T50["T50 MCP-сервер — все десять инструментов, "]
  T51["T51 Консоль — seed-walks, просмотр, review"]
  T52["T52 После прогона — диалог: доработка без "]
  T53["T53 После прогона — команды исполнителя: /"]
  T54["T54 После прогона — карточки принципала и "]
  T55["T55 После прогона — бот: полировка счётчик"]
  T56["T56 Финальное ревью — бот: /block правит к"]
  T60["T60 Приёмочные тесты №1–2 — прогулка целик"]
  T61["T61 Приёмочные тесты №3–4 — проверка UI и "]
  T62["T62 Приёмочные тесты №5–7 — разовая задача"]
  T63["T63 Приёмочные тесты №8, №9, №13 — идемпот"]
  T64["T64 Приёмочные тесты №10–12 — отказ, приём"]
  T65["T65 Приёмочные тесты №15–16 — гонки, перез"]
  T66["T66 Приёмочный тест №17 — MCP по stdio цел"]
  T67["T67 Тесты этапа 5 — флаги выключены, старт"]
  T70["T70 Документы — синхронизация с кодом, REA"]
  T71["T71 После прогона — документы: решения R68"]
  T72["T72 Финальное ревью — документы: R87–R90"]
  T80["T80 add_template и fork_template по задума"]
  T81["T81 Поиск похожих шаблонов"]
  T82["T82 Пополнение кошелька по QR с подтвержде"]
  T83["T83 Чеки НПД (демо) при выплате"]
  T84["T84 Возврат после выплаты (спор, открытый "]
  T13 --> G1
  T60 --> G2
  T61 --> G2
  T62 --> G2
  T63 --> G2
  T64 --> G2
  T65 --> G2
  T66 --> G2
  T67 --> G2
  T70 --> G2
  T01 --> T02
  T01 --> T03
  T02 --> T04
  T02 --> T05
  T02 --> T06
  T05 --> T06
  T14 --> T07
  T14 --> T08
  T07 --> T08
  T01 --> T09
  T06 --> T10
  T09 --> T10
  T10 --> T11
  T14 --> T11
  T10 --> T12
  T11 --> T12
  T14 --> T12
  T07 --> T13
  T08 --> T13
  T12 --> T13
  T06 --> T14
  T03 --> T14
  T04 --> T14
  T13 --> T20
  T20 --> T21
  T30 --> T21
  T31 --> T21
  T26 --> T21
  T23 --> T22
  T24 --> T22
  T13 --> T23
  T20 --> T23
  T13 --> T24
  T20 --> T24
  T13 --> T25
  T13 --> T26
  T20 --> T26
  T21 --> T27
  T22 --> T27
  T23 --> T27
  T24 --> T27
  T26 --> T27
  T46 --> T29
  T04 --> T30
  T31 --> T30
  T01 --> T31
  T13 --> T32
  T13 --> T33
  T32 --> T33
  T24 --> T33
  T31 --> T34
  T33 --> T35
  T45 --> T35
  T48 --> T35
  T27 --> T36
  T35 --> T36
  T50 --> T36
  T34 --> T36
  T37 --> T36
  T27 --> T37
  T35 --> T37
  T37 --> T38
  T36 --> T38
  T36 --> T39
  T37 --> T39
  T38 --> T39
  T55 --> T39
  T71 --> T39
  T11 --> T40
  T13 --> T40
  T11 --> T41
  T13 --> T41
  T11 --> T42
  T13 --> T42
  T47 --> T42
  T12 --> T43
  T23 --> T43
  T26 --> T43
  T12 --> T44
  T24 --> T44
  T25 --> T44
  T26 --> T44
  T12 --> T45
  T33 --> T45
  T24 --> T45
  T26 --> T45
  T12 --> T46
  T25 --> T46
  T45 --> T46
  T11 --> T47
  T13 --> T47
  T43 --> T48
  T44 --> T48
  T45 --> T48
  T46 --> T48
  T40 --> T48
  T42 --> T48
  T48 --> T49
  T35 --> T49
  G1 --> T50
  T20 --> T50
  T26 --> T50
  T32 --> T50
  T07 --> T51
  T20 --> T51
  T26 --> T51
  T32 --> T51
  T36 --> T52
  T49 --> T52
  T41 --> T52
  T36 --> T53
  T49 --> T53
  T36 --> T54
  T37 --> T54
  T49 --> T54
  T52 --> T55
  T54 --> T55
  T38 --> T55
  T39 --> T56
  T21 --> T60
  T22 --> T60
  T40 --> T60
  T41 --> T60
  T46 --> T60
  T51 --> T60
  T26 --> T60
  T27 --> T60
  T48 --> T60
  T71 --> T60
  T72 --> T60
  T21 --> T61
  T24 --> T61
  T42 --> T61
  T45 --> T61
  T46 --> T61
  T26 --> T61
  T40 --> T61
  T27 --> T61
  T48 --> T61
  T71 --> T61
  T72 --> T61
  T21 --> T62
  T30 --> T62
  T32 --> T62
  T33 --> T62
  T45 --> T62
  T50 --> T62
  T27 --> T62
  T48 --> T62
  T71 --> T62
  T72 --> T62
  T21 --> T63
  T22 --> T63
  T43 --> T63
  T46 --> T63
  T27 --> T63
  T48 --> T63
  T71 --> T63
  T72 --> T63
  T22 --> T64
  T43 --> T64
  T44 --> T64
  T45 --> T64
  T46 --> T64
  T27 --> T64
  T48 --> T64
  T71 --> T64
  T72 --> T64
  G1 --> T65
  T43 --> T65
  T46 --> T65
  T40 --> T65
  T41 --> T65
  T27 --> T65
  T48 --> T65
  T71 --> T65
  T72 --> T65
  T50 --> T66
  T40 --> T66
  T21 --> T66
  T41 --> T66
  T27 --> T66
  T48 --> T66
  T71 --> T66
  T72 --> T66
  T51 --> T67
  T50 --> T67
  T27 --> T67
  T48 --> T67
  T71 --> T67
  T72 --> T67
  T50 --> T70
  T51 --> T70
  T45 --> T70
  T46 --> T70
  T29 --> T70
  T27 --> T70
  T48 --> T70
  T71 --> T70
  T72 --> T70
  T29 --> T71
  T36 --> T71
  T37 --> T71
  T49 --> T71
  T52 --> T71
  T53 --> T71
  T54 --> T71
  T39 --> T72
  T56 --> T72
  G2 --> T80
  G2 --> T81
  G2 --> T82
  G2 --> T83
  G2 --> T84
  style G1 fill:#c8f7c5
  style G2 fill:#eeeeee
  style T01 fill:#c8f7c5
  style T02 fill:#c8f7c5
  style T03 fill:#c8f7c5
  style T04 fill:#c8f7c5
  style T05 fill:#c8f7c5
  style T06 fill:#c8f7c5
  style T07 fill:#c8f7c5
  style T08 fill:#c8f7c5
  style T09 fill:#c8f7c5
  style T10 fill:#c8f7c5
  style T11 fill:#c8f7c5
  style T12 fill:#c8f7c5
  style T13 fill:#c8f7c5
  style T14 fill:#c8f7c5
  style T20 fill:#c8f7c5
  style T21 fill:#c8f7c5
  style T22 fill:#c8f7c5
  style T23 fill:#c8f7c5
  style T24 fill:#c8f7c5
  style T25 fill:#c8f7c5
  style T26 fill:#c8f7c5
  style T27 fill:#c8f7c5
  style T29 fill:#c8f7c5
  style T30 fill:#c8f7c5
  style T31 fill:#c8f7c5
  style T32 fill:#c8f7c5
  style T33 fill:#c8f7c5
  style T34 fill:#c8f7c5
  style T35 fill:#c8f7c5
  style T36 fill:#c8f7c5
  style T37 fill:#c8f7c5
  style T38 fill:#c8f7c5
  style T39 fill:#c8f7c5
  style T40 fill:#c8f7c5
  style T41 fill:#c8f7c5
  style T42 fill:#c8f7c5
  style T43 fill:#c8f7c5
  style T44 fill:#c8f7c5
  style T45 fill:#c8f7c5
  style T46 fill:#c8f7c5
  style T47 fill:#c8f7c5
  style T48 fill:#c8f7c5
  style T49 fill:#c8f7c5
  style T50 fill:#c8f7c5
  style T51 fill:#c8f7c5
  style T52 fill:#c8f7c5
  style T53 fill:#c8f7c5
  style T54 fill:#c8f7c5
  style T55 fill:#c8f7c5
  style T56 fill:#c8f7c5
  style T60 fill:#fff3b0
  style T61 fill:#fff3b0
  style T62 fill:#fff3b0
  style T63 fill:#cfe3ff
  style T64 fill:#cfe3ff
  style T65 fill:#fff3b0
  style T66 fill:#cfe3ff
  style T67 fill:#cfe3ff
  style T70 fill:#cfe3ff
  style T71 fill:#c8f7c5
  style T72 fill:#c8f7c5
  style T80 fill:#eeeeee
  style T81 fill:#eeeeee
  style T82 fill:#eeeeee
  style T83 fill:#eeeeee
  style T84 fill:#eeeeee
```
