# Матрица покрытия

_Каждое требование документов → задача, которая его строит, и задача, которая его проверяет. Пустая клетка = дыра в плане. Обновляет оркестратор при изменении карточек._

## Критерии приёмки (`docs/implementation-plan.md:198-216`)

| № | Критерий | Строят | Проверяет |
| --- | --- | --- | --- |
| 1 | Прогулка целиком | T21, T22, T40, T41, T46, T26, T47 (подписи сводки, «Шаг k»), T36 (`task_title`, радиус из `input`, R69, R71), T49–T53 (`slot_label`, счётчик фото, `/my`, `/wallet`, R75–R80) | T60 |
| 2 | Засев прогулок без дублей | T51, T14 | T60, T51 |
| 3 | Проверка UI | T42, T24, T45, T36 (`task_title` `ui_test`), T52 (доработка: «Было», «Оставить как было») | T61 |
| 4 | Ревью и мерж | T14, T11, T24 | T61, T13 |
| 5 | Разовая задача: черновики, одобрение, блокировка | T30, T21, T33, T45, T23, T27 (адресат-диспетчер, порядок `allow_drafts`) | T62 |
| 6 | Песочница и модерация | T30, T31, T21, T03 | T62 |
| 7 | Каталог, `add_template`/`fork_template` (0.1; до него `not_implemented`), `/verify`, `/deprecate` | T32, T50, T80, T33, T45 | T62, T80 |
| 8 | Идемпотентность и порядок проверок | T14, T20, T21 | T63 |
| 9 | Отмена и сроки | T23, T22, T06 (`deadlines`), T27 (`work_by` закрывает сразу, `hide` адресата) | T63 |
| 10 | Отказ | T23, T43, T48 (ожидание причины «Другое»: «✖️ Отмена», 10 минут), T37 (R72: отказавшиеся не получают отмену; R73: адресный отказ → `expired`) | T64 |
| 11 | Приёмка: молчание, принципал | T22, T24, T44, T25, T32 (статистика), T48 (ожидание комментария), T27 (`decided_by`), T37 (принципал получает решения, R76, R84), T54 (правка карточек, R81) | T64 |
| 12 | Спор | T24, T33, T45, T46, T22, T27 (`decided_by: dispatcher`), T36 (`dispatcher` в истории, R77), T54 (карточка спора, R77), T38 (`my_tasks` со спором, R86), T29 (открытый вопрос M6) | T64 |
| 13 | Мандат | T20, T05 | T63 |
| 14 | ХаатПэй | T05 | T05 |
| 15 | Гонки и сбои | T06 (`transition`), T23, T11, T12, T02, T48 (единый механизм ожиданий, проверка состояния при доставке `task.redo`), T27 (`sweep` вне транзакции) | T65 |
| 16 | Разбор апдейтов Telegram | T09, T41 | T65, T09 |
| 17 | MCP по stdio | T08, T50 | T66 |

## Этапы — «Готово, когда» (`docs/implementation-plan.md:182-196`)

| Этап | Пункт | Задачи |
| --- | --- | --- |
| 1 | Таблица `task`, книга (оплата, выплата, возврат), мандат по умолчанию | T02, T05, T07 |
| 1 | `review_merge@0.0.1` проверенный | T04 |
| 1 | MCP: `human` по ссылке, `get_task`, `review_task`, `cancel_task` | T08 |
| 1 | Бот на настоящем токене: предложение, «Взять», слоты, «Сдать» | T09, T10, T11, T12 |
| 1 | Исполнитель скелета — диспетчер со всеми навыками | T06 (`executors`) |
| 1 | Живой прогон до `settled` и «+18 ħ»; `template` строкой/объектом в Claude Code и Cursor | T13, **G1** |
| 2 | Все переходы и сроки 48 ч | T06 (`deadlines`), T14, T22, T23, T24, T27 |
| 2 | Мандат первым; идемпотентность с конфликтом | T20, T21 |
| 2 | Отмена только до первой сдачи; отказ и просрочка в доработке → `submitted` | T23 |
| 2 | ХаатПэй с двойной записью, сделками и аудитом | T05 |
| 2 | События с доставкой по получателям | T02, T25, T12 |
| 3 | Шесть типов слотов, `when`, живая геопозиция | T03, T11, T40, T41, T42, T47, T48 (чек-лист, фото) |
| 3 | Доработка, отказ с причиной, закрытие адресной задачи | T24, T43, T23, T46, T27, T48 |
| 3 | Приёмка принципалом | T44, T48 |
| 3 | Диспетчер: одобрение, отклонение с блокировкой, `verify`, `deprecate`, `block`, `grant`, споры | T33, T45, T48 (ожидание причины), T27 (`route_is_dispatcher`) |
| 3 | Перезапуск посреди диалога, старые кнопки, гонка «Взять» | T11, T12, T23, T48, T65 |
| 4 | Стартовые шаблоны по схеме | T04 |
| 4 | Описание на месте → черновик; точный дубль | T30, T21 |
| 4 | Стоп-лист на описании и на отрендеренном тексте с экранированием | T31, T03, T21 |
| 4 | `pending`, `blocked`, автопроверка черновика, адресованного диспетчеру | T21, T23, T33, T27 |
| 4 | `find_templates`, `get_template`; `add_template`/`fork_template` → `not_implemented` (этап 4; с 0.1 — T80); все десять инструментов | T32, T50 |
| 5 | `init`, `seed-walks`, просмотр | T07, T51 |
| 5 | Флаги выключены; `description` стартовых ≥ 40 | T01, T04, T67 |
| 6 | Живой прогон #0.0, #0.1 (Claude Code + Cursor), разовая задача до `verified` | **G2** |
| 7 | `add_template`, `fork_template` | T80 |
| 7 | Поиск похожих | T81 |
| 7 | Пополнение по QR | T82 |
| 7 | Чеки НПД | T83 |
| 7 | Возврат после выплаты | T84 |

## Инструменты MCP (`docs/agent-interface.md:27-38`)

| Инструмент | Ядро | Инструмент MCP | Тест |
| --- | --- | --- | --- |
| `human` | T14 → T21 | T08 | T13, T66 |
| `find_templates` | T32 | T50 | T62, T66 |
| `get_template` | T32 | T50 | T50 |
| `add_template` | T80, T81 | T50, T80 | T62, T66 |
| `fork_template` | T80 | T50, T80 | T62 |
| `get_task` (`wait_seconds`, `include_photos`) | T14 → T26 | T08 → T50 | T50, T66 |
| `list_tasks` | T26 | T50 | T66 |
| `review_task` | T14 → T24 | T08 | T13, T66 |
| `cancel_task` | T14 → T23 | T08 | T63 |
| `get_mandate` | T20 | T50 | T50 |

## Команды консоли (`docs/implementation-plan.md:149-163`)

| Команда | Задача |
| --- | --- |
| `init` | T07 |
| `bot` | T07 |
| `seed-walks [--route]` | T51 |
| `human <ref или @описание.yaml> …` | T07 |
| `templates`, `template <ref>` | T51 |
| `tasks [--all]`, `task <id>` | T07 |
| `review <id> accept\|redo\|dispute` | T51 |
| `cancel <id> <причина>` | T51 |
| `wallet`, `mandate`, `audit` | T51 |
| Отсутствие команд диспетчера | T01 (`test_trust_boundary`), T07, T51, T67 |

## Команды бота (`docs/telegram-bot.md:172-190`)

| Команда | Задача |
| --- | --- |
| `/start`, `/help` | T12, T43 |
| `/tasks`, `/my`, `/wallet`, `/abort` | T43 |
| `/review` (принципал) | T44 |
| `/pending`, `/drafts`, `/template`, `/verify`, `/deprecate`, `/block`, `/grant`, `/executors`, `/all`, `/resolve` | T45 |
| `/topup` (этап 7) | T82 |

## Ошибки (`docs/agent-interface.md:378-403`)

| Код | Где возникает | Тест |
| --- | --- | --- |
| `bad_input` | T14, T21, T24, T23, T27 (`route_to` неверного формата) | T14, T21, T61 |
| `input_rejected` | T31, T21 | T21, T62 |
| `bad_template` | T04, T30, T33 | T04, T62 |
| `template_rejected` | T31, T30 | T30, T62 |
| `template_not_found` | T04, T32 | T04, T62 |
| `template_deprecated` | T04, T33 | T33, T62 |
| `template_blocked` | T04, T30 | T21, T62 |
| `risk_not_allowed` | T30 | T30 |
| `bad_reward` | T21 | T21, T62 |
| `not_eligible` | T21 | T21 |
| `idempotency_conflict` | T14, T21 | T14, T63 |
| `no_mandate`, `mandate_revoked`, `mandate_expired`, `agent_mismatch` | T20 | T20, T63 |
| `template_denied`, `drafts_denied`, `over_limit`, `no_budget` | T20, T27 (`drafts_denied` до `resolve_inline`) | T20, T63 |
| `insufficient_funds` | T05 | T05, T21, T63 |
| `task_not_found` | T06 (`_task`), T21 (`parent_task`) | T21 |
| `nothing_to_review` | T24 | T24, T64, T66 |
| `redo_limit` | T24 | T24, T61 |
| `too_late` | T23, T24 | T23, T63 |
| `not_implemented` | T50 (зарезервирован: с T80 ни один инструмент так не отвечает) | — |

## События (`docs/protocol.md:304-316`)

| Событие | Порождает | Получатели | Сообщение в боте |
| --- | --- | --- | --- |
| `task.pending` | T21 | T25 | T45 |
| `task.offered` | T14, T21, T23, T33 | T06 → T25 | T12 |
| `task.submitted` | T14, T23 | T25 | T44 |
| `task.redo` | T24 | T25 | T46, T48 (проверка состояния при доставке) |
| `task.settled` | T06 (`finish_payout`) | T25 | T12, T46 |
| `task.cancelled`, `task.timeout`, `task.expired` | T23, T27 (`hide` адресата — без получателей; `work_by` → `closed`) | T25 | T46 |
| `task.disputed`, `task.refunded` | T24 | T25 | T46 (+ T45 `dispute_message`) |
| `task.rejected`, `task.aborted` | T33, T23 | никому | — |
| `template.created` | T21 | T25 | T45 |
| `pay.*` | T05 | никому | — |

## Флаги и инварианты (`CLAUDE.md`, решение №31)

| Инвариант | Строит | Проверяет |
| --- | --- | --- |
| `HEP_GEO_LENIENT=0` по умолчанию; lenient понижает до L0 | T01, T03, T41, T21 | T67, T21, T41 |
| `include_photos=false` по умолчанию | T50 | T50, T67, T66 |
| `allow_drafts=false` по умолчанию, `mnd_demo` включает явно | T20, T07 | T20, T67 |
| Действия диспетчера только в боте | T33, T45 | T01, T67 |
| `HEP_DATA` относительно пакета; `data/` и `.env` вне git | T01 | T01, T67 |
| Сообщения без `parse_mode`, подстановки — простой текст | T09, T03, T31 | T09, T62 |

## Документы и решения (T29)

| Что | Строит | Проверяет |
| --- | --- | --- |
| Расхождения документов с кодом волны 2 (10 пунктов финального ревью) закрыты в `protocol.md`, `agent-interface.md`, `telegram-bot.md`, `plan/contracts.md` | T29 | T70 (сверка), ревью T29 |
| Решения R22–R63a перенесены в `plan/contracts.md` и помечены в `plan/rulings.md` | T29 | ревью T29 |
| Открытые вопросы M6 (спор в пользу исполнителя), M7 (`/block` и `pending`-задачи) описаны как вопросы, не решения | T29 | решение владельца |
