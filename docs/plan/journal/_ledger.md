# Журнал оркестратора

Ведёт только оркестратор. Лежит в репозитории, чтобы новая сессия могла продолжить работу. Одна строка на событие, новые снизу.
Доска показывает состояние, журнал записывает причины и ход событий.

## Настройка прогона Волны 2

- Ветка: `feat/wave2` (от main e4c29ad). Задачи: worktree `../hep-Txx` на ветке `plan/Txx` от вершины `feat/wave2`; после ревью оркестратор сливает `plan/Txx` в `feat/wave2` (`--no-ff`), удаляет worktree и ветку.
- Коммиты (владелец, 2026-11-14): все локальные коммиты без отдельного одобрения — коммиты исполнителей в `plan/Txx`, мержи и `board:`-коммиты оркестратора. Push только по команде владельца. `main` не трогать.
- Параллельность: до 4 исполнителей одновременно.
- Решения: `docs/plan/rulings.md`. Артефакты (диффы, отчёты): `docs/plan/journal/_run/` (в .gitignore). Предварительная проверка: `_run/preflight.md`.
- Тесты в worktree: `<repo>/.venv/bin/python -m pytest -q` из корня worktree.

## События

- 2026-11-14  G1 done (e4c29ad); Волна 1 закрыта. Создана ветка `feat/wave2`.
- 2026-11-14  Preflight: 18 конфликтов → R22–R39 (12c7d73); владелец: R24, R35, R38. Новая карточка T47.
- 2026-11-14  Выданы (база 9b81053): wave2-prep (R22, sonnet), T20 sonnet-impl, T31 haiku-impl, T47 haiku-impl
- 2026-11-14  wave2-prep 779ec49 (608 passed) проверен оркестратором, слит в feat/wave2
- 2026-11-14  T20 impl done 9fc2df7 (635 passed) → ревью. Выданы T25, T32 (база 6708120)
- 2026-11-14  T47 impl done 0ab4c0a (613 passed; коммит после передачи разрешения владельца) → ревью
- 2026-11-14  T47 проверен оркестратором (дифф 21 строка кода), слит; done. T31 impl done 1e4df31 (619 passed) → ревью
- 2026-11-14  T31 ревью (sonnet): Approved, 0 Critical/Important; слит, done.
- Отложенные мелочи T31 (в карточку той задачи, что следующей тронет hep/moderation.py, или в T70): (1) убирать символы Cc/Cf перед сопоставлением (обход «взл​ом» с zero-width); омоглифы — в 0.1; (2) check_description сканирует все строки под slots, включая name/type/when — сузить до prompt/labels/items/options; (3) неверный regex в стоп-листе → ValueError с path:lineno; (4) тесты: плохая строка, кэш, совпадение через перевод строки, «вооружение» не ловится, поля по одному. Вопрос владельцу: `закладк\w*` ловит «закладка в браузере», `следи за` ловит «последи за кошкой».
- 2026-11-14  T20 ревью (sonnet): Approved, 0 Critical/Important; слит, done. В contracts §8 дописаны available_now при незаданных лимитах и смысл telegram_connected. Мелочь: тест load_owned на expired+чужой агент — отложено.
- 2026-11-14  Выданы T23 opus-impl, T24 sonnet-impl (база 117a52b)
- 2026-11-14  T25 BLOCKED: 3 теста этапа 1 закрепляли поведение до R35 → R40 (только доставленные предложения; T25 правит test_offers.py::test_stale_offer_after_cancel). Fix round 1. T32 impl done 6f849cb (624 passed) → ревью. Выдана T26 sonnet-impl.
- 2026-11-14  T25 fix 1 fd0d3f4 (622 passed) → ревью. Выдана T40 sonnet-impl.
- 2026-11-14  T32 ревью (sonnet): Approved, 0 Critical/Important; слит, done.
- Отложенные мелочи T32: в промпт T50 — проверять `limit` (целое) и `status` (список строк) до вызова catalog, иначе `bad_input`; `get_template` отдаёт `describe` как есть (content вложен). В карточку следующей задачи, что тронет templates.py: тест semver 0.0.9/0.0.10, тест скрытой чужой приватной версии в каталоге, stats только после limit, offered_at при повторном предложении.
- 2026-11-14  T26 impl done 6c21e9d (657 passed), 3 оговорки → R41 (agent_id не в executor_view), R42 (лимит ядра 200, 100 в T50), R43 (extra.last_comment; сообщено T24) → ревью. Выдана T41 sonnet-impl.
- 2026-11-14  T25 ревью (sonnet): Approved; слит, done (675 passed). R44 (hep_env для тестов возврата), contracts §8 о cfg=None обновлён; сообщено T23, T24.
- 2026-11-14  T40 impl done 557c3c8 (661 passed) → ревью. Выдана T42 haiku-impl.
- 2026-11-14  T24 impl done a28ba52 (703 passed, advisor да) → ревью opus. Для T22: auto_settle принимает accepted с ever_submitted (переводит в submitted и закрывает); resolve/auto_settle/dispute_deadline без cfg — комиссия из окружения. Выдана T30 sonnet-impl.
- 2026-11-14  T26 ревью (sonnet): Approved; fix round 1 по R45 (проверка владельца до apply_due). Отложено T26: _strip_paths только верхний уровень, history.note не нормализуется, apply_due по всем открытым задачам в list_tasks.
- 2026-11-14  T40 ревью (sonnet): Approved; слит, done. Отложено T40: sk: на исходном вопросе сбрасывает собранные фото (необязательный слот, min>0); OSError при записи файла не ловится; все файлы .jpg.
- 2026-11-14  T26 fix 1 8d0e820 проверен оркестратором (R45); слит, done.
- 2026-11-14  T24 ревью (opus): Approved; слит, done. Отложено T24: cfg в resolve/auto_settle/dispute_deadline; audit().ok в тестах спора.
- 2026-11-14  T23 impl done 370cd0b (669 passed, advisor да) → fix round 1 по R46(a) до ревью. T41 impl done 7481d86 (677 passed) → ревью. T42 impl done f5ed568: найдена ошибка dialog._slot_button (ck — 5 частей) → R47, fix round 1. Выдана T33 sonnet-impl.
- 2026-11-14  T23 BLOCKED на R46(a): finish_refund заморожен и без recipients → R48 (необязательный recipients в finish_refund; _task.py в files: T23). Fix round 2 + merge feat/wave2 в plan/T23 для теста по T25.
- 2026-11-14  T41 ревью (sonnet): Approved; слит, done. Отложено T41: _dist дублирует slots._fmt_dist; «(lenient)» в сводке для strict:false; известное ограничение — живая трансляция слота 1 может закрыть второй слот location (движок не сверяет слот); sk: без remove_keyboard.
- 2026-11-14  T30 impl done 035df7c (700 passed, advisor да) → ревью opus. Вопрос: дубль-черновик в deprecated → created=False, отказ оставлен create (T21). Выдана T50 sonnet-impl.
- 2026-11-14  T23 fix 2 8e4e280 (791 passed; R46, R48) → ревью opus.
- 2026-11-14  Выдана T44 sonnet-impl (база 4ad3e26).
- 2026-11-14  T42 fix 1 4713f25 (684 passed; R47) → ревью. Выдана T51 haiku-impl.
- 2026-11-14  T30 ревью (opus): Approved; слит, done. R49 (deprecated-дубль → template_deprecated в T21). Отложено: RecursionError в templates.check_schema на input_schema глубины ~100 (T04, → bad_template /input_schema); NFC в drafts.slug и хэше (решение владельца — хэш); check_description не смотрит tags (T31).
- 2026-11-14  T42 ревью (sonnet): Approved; слит, done (812 passed). Отложено T42: summary «—» для пустого списка; пустой чек-лист закрывается любым событием, не только текстом; e2e без двойного нажатия и рестарта. Ширина 5 частей пропускает sk:… с лишними частями — on_skip их игнорирует, задача/фаза/idx проверяются.
- 2026-11-14  T23 ревью (opus): Approved; слит, done. Отложено T23: при правиле 1 (возврат в submitted) принципал не получает повторного task.submitted — кандидат в T44/T46/wave 3; hide не требует регистрации; take читает навыки только из terms.skills.
- 2026-11-14  T33 impl done a190991 (793 passed); вопрос о проверке диспетчера → R50 (dispatcher_id обязателен везде), fix round 1.
- 2026-11-14  T51 impl done 3237c49 (786 passed) → R51 (agent_id 'console'), fix round 1.
- 2026-11-14  T33 fix 1 6c49b1e (794 passed; R50) → ревью. Выдана T21 opus-impl.
- 2026-11-14  T50 impl done 4bf2696 (804/1 failed: test_mcp_skeleton::test_no_dispatcher_tools, пропущен в R22) → R52, fix round 1.
- 2026-11-14  T51 fix 1 79bf6eb (788 passed; R51) → ревью. Выдана T22 opus-impl.
- 2026-11-14  T44 impl done e250641 (803 passed) → ревью; R41a (agent_id через _task.load). Выдана T43 sonnet-impl.
- 2026-11-14  T33 ревью (sonnet): Approved; слит, done. Отложено T33: apply_due до проверки состояния откатывается вместе с ошибкой (самоисправляется); deprecate — преемник только на существование; _find использует приватный templates._semver; list_executors отдаёт полный документ — бот T45 не должен пересылать его не-диспетчерам.
- 2026-11-14  T50 fix 1 548f3c3 (806 passed; R52) → ревью. Выдана T45 sonnet-impl.
- 2026-11-14  T51 ревью (sonnet): Approved; слит, done. Отложено T51: журнал T51 ещё про 'cli' (R51 главнее); audit берёт BEGIN IMMEDIATE для чтения; wallet без проверки счёта; тест границы доверия — только по --help.
- 2026-11-14  T44 ревью (sonnet): Approved; fix round 1 по R53 (отмена/TTL ожидания комментария: владелец демо — и принципал, и исполнитель). Отложено T44: /review читает таблицу task напрямую; нет тестов на отсутствующие фото и предел 12.
- 2026-11-14  T44 fix 1 4317ade (R53) проверен оркестратором; слит, done. В волну 3: сброс ожидания комментария по чужим кнопкам/командам (нужны app.py/dialog.py).
- 2026-11-14  T50 ревью (sonnet): Needs fixes — 1 Important (типы аргументов cancel/review_task → internal), + маркер ожидания, проверка пути фото. Fix round 2.
- 2026-11-14  T43 impl done 6c1af1b (867 passed) → ревью. Занятый исполнитель не видит /tasks — по протоколу (eligible_executors).
- 2026-11-14  T50 fix 2 637ba01 проверен оркестратором (типы аргументов, маркер ожидания, путь фото); слит, done.
- 2026-11-14  T50 слит (955 passed). T67 (волна 3) стала «готовой» — не выдаём до конца волны 2. T43 ревью (sonnet): Needs fixes — Important: ожидание «Другое» перехватывает ответ на слот → R54, fix round 1 (+ параллельный диалог через my:).
- 2026-11-14  T21 impl done 43545ea (874 passed, advisor да) → ревью opus. Известное ограничение (принято): диспетчер по username + route_to='tg<id>' → черновик в pending (совпадает с views._draft_to_dispatcher); в финальное ревью.
- 2026-11-14  T43 fix 1 ca5ca97 (R54) проверен оркестратором; слит, done. Отложено T43: /tasks у занятого исполнителя — подсказка «у вас задание в работе: /my».
- 2026-11-14  T43 слит (986 passed). T22 impl done 6744a74 (859 passed, advisor да) → R55 (sweep логирует и продолжает), fix round 1. В финальную волну исправлений (lifecycle, T23): истечение work_by без сдачи идёт timeout → requeue → expire — исполнитель получает outcome 'requeued' и пишется мёртвый task.offered; должно быть сразу 'closed'/expire.
- 2026-11-14  T45 impl done 63df279 (908 passed; R50, R54) → ревью.
- 2026-11-14  T21 ревью (opus): Approved; слит, done. В финальную волну: allow_drafts проверять до resolve_inline (сейчас bad_template/template_rejected вместо drafts_denied); route_to неверного формата → bad_input; terms.lenient не виден агенту (terms_view, T26).
- 2026-11-14  T22 fix 1 370a52c (860 passed; R55) → ревью opus.
- 2026-11-14  T45 ревью (sonnet): Approved; слит, done. В финальную волну: снятый посреди ожидания диспетчер — текст в dialog.on_input, а не отказ; «Отменено» только если ожидание было; кнопки task.pending после отклонения текстом не убираются; /start и чужие кнопки не сбрасывают ожидания (нужен app.py) — общий пункт для T43/T44/T45.
- 2026-11-14  Выдана T46 sonnet-impl (последняя задача волны 2).
- 2026-11-14  T22 ревью (opus): Approved; слит, done. В финальную волну: assert вне транзакции в начале sweep; предупреждение при исчерпании _MAX_STEPS; строка в docstring про submitted без review_by.
- 2026-11-14  T46 impl done 1156f43 (1086 passed) → R56 (решивший спор диспетчер без «Спор закрыт»), ревью.
- 2026-11-14  T46 ревью (sonnet): Approved; слит, done. ВОЛНА 2: все 21 задача done. В финальную волну: render_redo и диспетчерская часть task.disputed — проверка состояния при доставке; _title без лишнего executor_view.
- 2026-11-14  Финальное ревью волны 2 (opus): 0 Critical, 2 Important (I1 ожидания стираются доставкой redo; I2 principal R54), 7 Minor, 10 docs drift; деньги/граница доверия/тесты (обычный, обратный, мусорный env) чисты. → R57–R61, карточки T48 (бот), T27 (ядро), T29 (документы); волна 3 (T60–T67, T70) зависит от них. M6, M7 — к владельцу. Выданы T48 opus, T27 opus, T29 sonnet.
- 2026-11-14  T29 done 7aa1031+5da3a67 (10/10 drift, 41/41 rulings folded) → ждёт мержа T27/T48, затем сверка документов с кодом. Решение агента: terms.lenient виден агенту только в evidence (как в коде) — показать владельцу.
- 2026-11-14  Проверка безопасности (плагин) по коммиту T27: route_is_dispatcher — подмена адресата по нику (обход модерации черновика) → R62, добавлено в fix round 1 T27.
- 2026-11-14  T48 impl done 37e4e13+1160446 (1161 passed; I1/I2 падали до) → R63 (чужие кнопки сбрасывают ожидание; принципал как диспетчер), fix round 1.
- 2026-11-14  T27 fix 1 5bc31e4 (1141 passed; пробник 14/14; R45, R62) → ревью opus.
- 2026-11-14  T48 fix 1 d1c49fe (1170 passed; R63) → ревью opus.
- 2026-11-14  T27 ревью (opus): Needs fixes — Important: R62 возвращал агенту tg<id> диспетчера в terms.offered_to → R62a, fix round 2. Отложено T27 (волна 3): views._draft_to_dispatcher перечитывает конфиг — снятый диспетчер с закреплённой задачей выполняет непроверенный черновик; take/hide/abort — apply_due до проверок (безвредно).
- 2026-11-14  T27 fix 2 93b8438 (R62a) проверен оркестратором; слит, done.
- 2026-11-14  T48 ревью (opus): Needs fixes — Important: кнопка своего потока по другой задаче/окончательное решение не сбрасывает ожидание (спор с чужим текстом) → R63a, fix round 2 (+ напоминание об ожидании при старте диалога). I1/I2 подтверждены исправленными пробником.
- 2026-11-14  T48 повторное ревью (opus): Approved (R63a; I1/I2 пробником). Слит, done. Соглашение для документов: у кнопок потока ожидания task_id на месте parts[1].
- 2026-11-14  T29 слит (45/45 решений перенесены), done. Финальная волна: T27, T48, T29 done. Прогоны: обычный 1214 passed, обратный порядок 1214 passed, мусорный env (HEP_DISPATCHERS=zzz,tg999, HEP_PRINCIPAL_TG=@zzz, HEP_GEO_LENIENT=1, HEP_FEE_PCT=20) 1214 passed.
- 2026-11-14  Сверка документов с кодом (sonnet): 20/20 совпадают; правлено оркестратором: protocol.md (ручной abort после work_by), заголовок T29. В волну 3 (T70): устаревшие комментарии views.py:29-30, :188 про лимит 100.
- 2026-11-14  Владелец: feat/wave2 слита в main (3064581) и отправлена в origin/main.
- 2026-11-14  Ветка feat/owner-decisions (от main 3064581) для правок по решениям владельца. R64 (стоп-лист ), выдана T34 haiku-impl.
- 2026-11-14  T34 5340e32 (1216 passed; новый тест падал до) проверен оркестратором; слит в feat/owner-decisions, done.
- 2026-11-14  Владелец: M6 → известное ограничение 0.0, в 0.1 (R65); документы обновлены оркестратором.
- 2026-11-14  Владелец: M7 → блокировка черновика отклоняет его pending-задачи (R66), выдана T35 sonnet-impl.
- 2026-11-14  Владелец: lenient в terms не добавлять (R67).
- 2026-11-14  T35 0786c52+3ec7ae6 (1219 passed) проверен оркестратором (деньги через finish_refund, одна tx); слит в feat/owner-decisions, done. Документы по R66 обновлены.
- 2026-11-14  Владелец: «сливай всё в main». В main слиты feat/owner-decisions и docs/ideas-folder (в ней оказались коммиты T35, т.к. рабочая копия была на этой ветке; плюс папка docs/ideas/ от владельца). 1219 passed, board --check ok. Push — ждёт подтверждения. Волну 3 не запускать (владелец).
- 2026-11-14  Живой прогон после волны 2 (владелец + агент в Claude Code): 10 сценариев пройдены, ~30 наблюдений → `journal/smoke-2026-11-14.md`. Владелец: делать волну исправлений по всем замечаниям, волну 3 не запускать.
- 2026-11-14  Порядок работы (владелец, сообщение от 2026-11-14): ветка `feat/smoke-fixes` от main f2e60c4; каждый исполнитель — свой worktree `../hep-Txx` на `plan/Txx`; оркестратор сливает в `feat/smoke-fixes`, main не трогаем; локальные коммиты без отдельного согласования; push нет; до 4 исполнителей.
- 2026-11-14  Решения владельца: R68 (удобство оператора — решать оркестратору), R69 (task_title), R70 (стартовые шаблоны правим на месте, data/ пересоздать), R71 (радиус агента), R72 (отмена не отказавшимся), R73 (адресный отказ → expired), R74 (каталог через черновики). Решения оркестратора по R68: R75–R85.
- 2026-11-14  Карточки T36, T37, T49 (фаза A), T52, T53, T54 (фаза B), T71 (документы); T60–T67, T70 зависят от T71. Название волны 2 дополнено «и исправления после прогона».
- 2026-11-14  T49 impl done df7a0a9 (1247 passed; DONE_WITH_CONCERNS: cards в {"cards": [...]}, chat_id в ctx.remember_card необязательный, __main__.py без startup) → R83a, ревью sonnet.
- 2026-11-14  T49 ревью (sonnet): Approved; fix round 1 по R79b (slot_label «1.5», forget_cards по (chat_id, message_id), __main__.startup). Отложено T49: FakeAdapter позволяет править фото/запрос геопозиции; «Готов» печатается и при сбое getMe; реестр не чистится после закрытия задачи.
