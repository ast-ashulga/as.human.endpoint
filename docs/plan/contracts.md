# Контракты кода HEP 0.0

_Единый источник интерфейсов для параллельной работы агентов. Модель предметной области — в [docs/protocol.md](../protocol.md); здесь — как она ложится на код._

**Правило:** контракт меняет только оркестратор (см. [README.md](README.md#роли)). Исполнитель, которому не хватает функции или поля, не добавляет их в чужой файл, а пишет в свой журнал `docs/plan/journal/<id>.md` «нужно изменение контракта: …» и отвечает оркестратору «ЗАБЛОКИРОВАНО <id>: …».

## 1. Раскладка и владение файлами

Раскладка уточняет `docs/implementation-plan.md#раскладка-репозитория`: `core.py`, `mcp_server.py`, `cli.py` разбиты на пакеты, чтобы параллельные задачи не правили один файл. Карточка задачи перечисляет свои файлы в `files:`; чужие файлы не трогать.

```
hep/
├── __init__.py
├── config.py            ← настройки из окружения и .env (T01, заморожен)
├── errors.py            ← HepError и коды ошибок (T01, заморожен)
├── clock.py             ← now(), ISO-время, длительности, заморозка часов в тестах (T01, заморожен)
├── store.py             ← SQLite: DDL, соединение, транзакции, doc, события и доставка, id
├── slots.py             ← чистые функции: слоты, when, подстановка, гео, проверка значений
├── templates.py         ← база шаблонов: проверка содержимого, загрузка, ссылки, каталог, статистика
├── similar.py           ← поиск похожих шаблонов для add_template (T81)
├── drafts.py            ← описание на месте → черновик: хэш, дубль, имя, оценка, песочница
├── moderation.py        ← стоп-лист и очистка подстановок
├── stoplist.txt         ← данные стоп-листа
├── haatpay.py           ← ХаатПэй
├── setup.py             ← init, seed_walks
├── core/
│   ├── __init__.py      ← фасад: реэкспорт публичных функций (кроме dispatch)
│   ├── _task.py         ← задача: загрузка, переход состояния, история, закрытие с деньгами (T06, заморожен)
│   ├── deadlines.py     ← чистая арифметика сроков (T06, заморожен)
│   ├── mandate.py       ← проверки мандата, ledger, get_mandate
│   ├── create.py        ← human()
│   ├── lifecycle.py     ← take, hide, abort, submit, cancel, переназначение, истечение
│   ├── review.py        ← accept, redo, dispute, resolve, автоприёмка, выплата/возврат
│   ├── timers.py        ← sweep и ленивые таймеры
│   ├── events.py        ← emit и получатели
│   ├── views.py         ← представления задачи, списка, мандата
│   ├── authoring.py     ← add_template, fork_template: черновик без задачи (T80)
│   ├── executors.py     ← регистрация исполнителя, навыки, псевдоним, роли
│   └── dispatch.py      ← действия диспетчера (импортирует только бот!)
├── mcp_server.py        ← python -m hep.mcp_server: Server, list_tools, call_tool
├── mcp_tools/
│   ├── __init__.py      ← реестр TOOLS
│   ├── common.py        ← ответы, ошибки, разбор template
│   ├── human.py         ← human
│   ├── tasks.py         ← get_task, list_tasks, review_task, cancel_task
│   ├── templates.py     ← find_templates, get_template, add_template, fork_template
│   └── mandate.py       ← get_mandate
├── cli/
│   ├── __init__.py
│   ├── __main__.py      ← python -m hep.cli: argparse, реестр команд
│   └── commands/        ← по модулю на группу команд, у каждого register(subparsers)
└── bot/
    ├── __init__.py
    ├── __main__.py      ← python -m hep.bot (то же, что hep.cli bot)
    ├── adapter.py       ← протокол чата, входящие события, FakeAdapter
    ├── telegram.py      ← TelegramAdapter (urllib, long polling, разбор апдейтов)
    ├── app.py           ← цикл, маршрутизатор, контекст, ожидание текста
    ├── dialog.py        ← движок диалога по слотам
    ├── slot_ui/         ← по модулю на тип слота: text, url, choice, checklist, photo, location
    ├── executor.py      ← /start /help /tasks /my /wallet /abort, предложение, Взять/Скрыть
    ├── principal.py     ← приёмка принципалом, /review
    ├── dispatcher.py    ← команды и кнопки диспетчера
    └── notify.py        ← доставка событий и реестр рендереров
tests/                   ← по файлу на задачу: tests/test_<что>.py
examples/                ← mcp.json для Cursor, плейбук агента (T70)
```

**Заморожено** после своей задачи: `config.py`, `errors.py`, `clock.py`, `core/_task.py`, `core/deadlines.py`, сигнатуры в разделах 4–9. Менять — только через оркестратора.

## 2. Общие правила кода

- Python 3.10+, зависимости только `mcp>=2`, `jsonschema`, `pyyaml`, `pytest`. Нижняя граница `mcp>=2` (в `requirements.txt`) — не формальность: установленный `mcp` 2.x имеет другой низкоуровневый API (`Server(..., on_list_tools=, on_call_tool=)`, типы в `mcp.types`, поля snake_case), код под 1.x не запустится (R20). Без ORM, без async (кроме `mcp_server.py`).
- Все времена — `datetime` с `tzinfo=UTC` внутри, строки ISO 8601 с `+00:00` в базе и ответах. Текущее время — **только** `hep.clock.now()`: никогда `datetime.now()` напрямую.
- Все суммы — `int` хаатиков. `float` для денег запрещён.
- Ошибки предметной области — только `raise HepError(code, message_ru, details)`. Сообщения — по-русски.
- JSON в базе: `json.dumps(obj, ensure_ascii=False, sort_keys=True)`.
- **Транзакции.** Публичные функции `hep.core.*` и `hep.core.dispatch.*` сами открывают транзакцию: `with store.tx(conn): …`. Функции нижнего уровня (`store.*` кроме `tx`, `templates.*`, `drafts.*`, `haatpay.*`, `core.events.emit`, `core._task.*`) **не** открывают транзакцию и ожидают, что вызваны внутри неё. Вложенный `store.tx` внутри открытой транзакции не открывает новую (счётчик глубины): **савепойнтов нет**, поэтому в коде ядра и бота нельзя ловить и глотать исключение из вложенного вызова ядра внутри внешней транзакции и продолжать — записи вложенного вызова уйдут в коммит (R11).
- **Нижний уровень вне транзакции — `RuntimeError`.** `_task.save`, `_task.transition`, `_task.finish_payout`, `_task.finish_refund`, `events.emit`, `mandate.reserve/settle/release` и все `haatpay.*` бросают `RuntimeError`, если соединение не в `store.tx` (R14, R16): это ошибка программиста, а не `HepError`. Вызывающий (ядро) и тесты оборачивают вызовы в `with store.tx(conn):`.
- Ленивые таймеры: любая публичная функция ядра, которая читает или меняет конкретную задачу, вызывает `timers.apply_due(conn, task_id)` внутри своей транзакции, но **только после** проверки, что задача принадлежит вызывающему (мандат агента, роль принципала или диспетчера): чужой или неизвестный `task_id` → `task_not_found` / `forbidden` без побочных эффектов (R45, R46c).
- Граница доверия: `hep.core.dispatch` импортируют только модули `hep/bot/`. В `hep/cli/` и `hep/mcp_tools/` его импорт запрещён; тест `tests/test_trust_boundary.py` (T01) проверяет это по исходникам.
- Тексты бота — по-русски, сообщения отправляются **без** `parse_mode`: подстановки из `input` всегда простой текст.
- **Тесты.** В тестах, где смешиваются `tests/helpers.make_draft` и настоящие `drafts`/`resolve_inline`, `ref` берут из возвращённой записи, а не сверяют по slug: `make_draft` не транслитерирует (R33). Тесты, которые идут через возврат или спор и проверяют доставку `task.refunded`/`task.disputed` диспетчерам, вызывают `tests.helpers.hep_env(monkeypatch, cfg)`: `emit` с `cfg=None` читает окружение и `.env`, и без этого результат зависит от файла разработчика (R44). Тест этапа 1, закрепляющий поведение заглушки, убирает отдельный служебный коммит, а не карточка волны: если такой тест падает от нового поведения, это `ЗАБЛОКИРОВАНО`, а не правка чужого файла (R22).

## 3. Настройки, ошибки, часы (T01 пишет дословно)

### `hep/config.py`

```python
from dataclasses import dataclass, field
from pathlib import Path
import os

PACKAGE_DIR = Path(__file__).resolve().parent          # .../hep
REPO_ROOT = PACKAGE_DIR.parent

@dataclass(frozen=True)
class Config:
    tg_token: str | None = None
    dispatchers: tuple[str, ...] = ()        # нормализованы: '@user' → 'user' (lower), 'tg123'/'123' → 'tg123'
    principal_tg: str | None = None
    mandate: str = "mnd_demo"
    fee_pct: int = 10
    draft_reward_min: int = 1
    draft_reward_max: int = 100
    draft_reward_default: int = 10
    geo_lenient: bool = False                # флаг: по умолчанию выключен
    tz: str = "Europe/Moscow"
    data_dir: Path = REPO_ROOT / "data"
    agent_id: str | None = None

    @property
    def db_path(self) -> Path: return self.data_dir / "hep.sqlite3"
    @property
    def media_dir(self) -> Path: return self.data_dir / "media"

def load_config(env: dict[str, str] | None = None, dotenv: Path | None = REPO_ROOT / ".env") -> Config:
    """Читает .env (KEY=VALUE, # комментарии; не перекрывает уже заданные переменные), затем env.
    HEP_DATA: относительный путь считается от REPO_ROOT, а не от cwd.
    HEP_DRAFT_REWARD: 'min-max:default', по умолчанию '1-100:10'.
    HEP_GEO_LENIENT: только '1' включает; всё остальное — выключено."""
```

### `hep/errors.py`

```python
class HepError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message); self.code = code; self.message = message; self.details = details or {}
    def to_dict(self) -> dict:
        d = {"error": self.code, "message": self.message}
        if self.details: d["details"] = self.details
        return d

# Коды для агента (docs/agent-interface.md#ошибки) — полный список:
AGENT_CODES = {
    "bad_input", "input_rejected", "bad_template", "template_rejected", "template_not_found",
    "template_deprecated", "template_blocked", "risk_not_allowed", "bad_reward", "not_eligible",
    "idempotency_conflict", "no_mandate", "mandate_revoked", "mandate_expired", "agent_mismatch",
    "template_denied", "drafts_denied", "over_limit", "no_budget", "insufficient_funds",
    "task_not_found", "nothing_to_review", "redo_limit", "too_late", "not_implemented",
}
# Внутренние коды (бот, ХаатПэй); агенту не показываются как есть:
INTERNAL_CODES = {
    "task_unavailable",   # задание уже взято/закрыто — «Задание уже недоступно»
    "executor_busy",      # у исполнителя уже есть задание в работе
    "forbidden",          # действие не по роли
    "bad_result",         # результат не прошёл проверку слотов при submit
    "bad_amount", "bad_state",   # ХаатПэй
}
```

### `hep/clock.py`

```python
from datetime import datetime, timedelta, timezone
UTC = timezone.utc
_frozen: datetime | None = None

def now() -> datetime: ...                 # _frozen или datetime.now(UTC)
def freeze(dt: datetime | None) -> None: ...   # только для тестов
def advance(delta: timedelta) -> None: ...      # только для тестов; требует freeze
def iso(dt: datetime) -> str: ...          # '2026-11-13T09:00:00+00:00', без микросекунд
def parse_iso(s: str) -> datetime: ...
def parse_duration(s: str) -> timedelta:   # 'PT12H', 'P1DT2H30M', 'PT45S'; иначе ValueError
    ...
def fmt_local(dt: datetime, tz: str) -> str: ...   # '14.11 12:00' в часовом поясе бота (zoneinfo)
```

## 4. Хранилище — `hep/store.py`

### DDL (дословно)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS template (
  id          TEXT PRIMARY KEY,          -- 'hep.demo/walk', 'p.demo/ocenka-kapuchino'
  owner       TEXT NOT NULL,             -- 'platform' или id принципала
  created_by  TEXT,                      -- агент, создавший черновик
  parent      TEXT,                      -- для fork (этап 7)
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS template_version (
  id             TEXT NOT NULL REFERENCES template(id),
  version        TEXT NOT NULL,
  content        TEXT NOT NULL,          -- JSON по template.schema.json (неизменяемо)
  content_hash   TEXT NOT NULL,          -- неизменяемо
  status         TEXT NOT NULL CHECK (status IN ('draft','verified','deprecated','blocked')),
  screened       INTEGER NOT NULL DEFAULT 0,
  blocked_reason TEXT,
  visibility     TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private','public')),
  assessed       TEXT NOT NULL,          -- JSON {risk, evidence, skills, reward}
  successor      TEXT,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  PRIMARY KEY (id, version)
);
CREATE INDEX IF NOT EXISTS ix_tv_hash ON template_version (content_hash);

CREATE TABLE IF NOT EXISTS task (
  id              TEXT PRIMARY KEY,      -- 'tsk_…'
  state           TEXT NOT NULL CHECK (state IN ('pending','offered','accepted','submitted','settled',
                                                 'disputed','refunded','rejected','cancelled','expired')),
  mandate_id      TEXT NOT NULL,
  principal_id    TEXT NOT NULL,
  agent_id        TEXT NOT NULL,
  template_ref    TEXT NOT NULL,         -- всегда 'id@version'
  executor_id     TEXT,                  -- 'tg<chat_id>'
  route_to        TEXT,                  -- внутренний адрес: как передал агент ('@user' или 'tg123'); при коротком пути к диспетчеру закреплён за 'tg<id>' (R62)
  parent_task     TEXT,
  reward          INTEGER NOT NULL,
  deal_id         TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  request_hash    TEXT NOT NULL,         -- для idempotency_conflict
  created_at      TEXT NOT NULL,
  offered_at      TEXT,
  deadline_at     TEXT NOT NULL,
  work_by         TEXT NOT NULL,
  accept_by       TEXT,
  complete_by     TEXT,
  review_by       TEXT,
  submitted_at    TEXT,                  -- последняя сдача
  ever_submitted  INTEGER NOT NULL DEFAULT 0,
  redo_count      INTEGER NOT NULL DEFAULT 0,
  reassign_count  INTEGER NOT NULL DEFAULT 0,
  decided_by      TEXT CHECK (decided_by IS NULL OR decided_by IN ('agent','principal','auto','dispatcher')),
  input           TEXT NOT NULL DEFAULT '{}',   -- JSON
  rendered        TEXT NOT NULL,                -- JSON {brief, items:{slot:[…]}, near:{slot:{lat,lon,radius_m,strict}}}
  terms           TEXT NOT NULL,                -- JSON {risk, evidence, skills, offered_to (ровно переданное агентом, R62a), lenient, net_to_executor}
  result          TEXT,                         -- JSON {slot_name: value}; фото — с внутренним полем path
  history         TEXT NOT NULL DEFAULT '[]',   -- JSON [{state, at, actor, note}]
  aborts          TEXT NOT NULL DEFAULT '[]',   -- JSON [{executor_id, alias, reason, at}]
  excluded        TEXT NOT NULL DEFAULT '[]',   -- JSON [executor_id] — отказались или скрыли
  extra           TEXT NOT NULL DEFAULT '{}',   -- JSON: rejection, dispute, payout, last_comment
  updated_at      TEXT NOT NULL,
  UNIQUE (mandate_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_task_accept   ON task (state, accept_by);
CREATE INDEX IF NOT EXISTS ix_task_complete ON task (state, complete_by);
CREATE INDEX IF NOT EXISTS ix_task_review   ON task (state, review_by);
CREATE INDEX IF NOT EXISTS ix_task_deadline ON task (state, deadline_at);
CREATE INDEX IF NOT EXISTS ix_task_mandate  ON task (mandate_id, created_at);
CREATE INDEX IF NOT EXISTS ix_task_executor ON task (executor_id, state);

CREATE TABLE IF NOT EXISTS doc (
  kind TEXT NOT NULL,   -- mandate, executor, dialog, deal, payment, payout, refund, receipt
  id   TEXT NOT NULL,
  data TEXT NOT NULL,   -- JSON
  PRIMARY KEY (kind, id)
);

CREATE TABLE IF NOT EXISTS entries (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  txn        TEXT NOT NULL,      -- id операции ХаатПэй: pay_…, po_…, rf_…, mint_…
  account    TEXT NOT NULL,      -- principal:<id>, executor:<id>, deal:<id>, fee:haat, emission
  amount     INTEGER NOT NULL,   -- целые ħ; ноги одной txn в сумме 0
  memo       TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_entries_account ON entries (account);

CREATE TABLE IF NOT EXISTS events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  kind       TEXT NOT NULL,
  task_id    TEXT,
  data       TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_delivery (
  event_id     INTEGER NOT NULL REFERENCES events(id),
  recipient    TEXT NOT NULL,     -- 'tg<chat_id>'
  delivered_at TEXT,
  PRIMARY KEY (event_id, recipient)
);
CREATE INDEX IF NOT EXISTS ix_delivery_pending ON event_delivery (delivered_at, event_id);
```

Колонки `task` сверх перечисленных в `implementation-plan.md` (`principal_id`, `agent_id`, `request_hash`, `offered_at`, `submitted_at`, `ever_submitted`, `rendered`, `terms`, `aborts`, `excluded`, `extra`, `updated_at`) — детали реализации; T70 переносит их в документ.

### API

```python
import sqlite3
from contextlib import contextmanager

def connect(path=None) -> sqlite3.Connection:
    """path по умолчанию — load_config().db_path; создаёт каталог; isolation_level=None;
    row_factory=sqlite3.Row; busy_timeout 5000; применяет DDL (идемпотентно)."""

@contextmanager
def tx(conn):  """BEGIN IMMEDIATE … COMMIT / ROLLBACK при исключении. Вложенный вызов — без новой транзакции."""

def new_id(prefix: str) -> str:            # f"{prefix}_{secrets.token_hex(5)}"  → 'tsk_3f2a9c1b0d'
def dumps(obj) -> str; def loads(s: str | None)

def meta_get(conn, key, default=None) -> str | None
def meta_set(conn, key, value) -> None

def doc_get(conn, kind, id) -> dict | None
def doc_put(conn, kind, id, data: dict) -> None          # upsert
def doc_list(conn, kind) -> list[dict]

def event_insert(conn, kind, task_id, data: dict, recipients: list[str]) -> int
    """Вставка в events + по строке event_delivery на каждого получателя (без дублей). Возвращает id."""
def pending_deliveries(conn, limit=100) -> list[dict]
    """[{event_id, recipient, kind, task_id, data, created_at}] где delivered_at IS NULL, по event_id."""
def mark_delivered(conn, event_id, recipient) -> None
```

## 5. Чистые модули

### `hep/slots.py` (без базы, без времени, кроме переданного)

```python
SLOT_TYPES = ("text", "photo", "location", "choice", "checklist", "url")

class SlotError(Exception):
    """Ошибка значения слота; .message — готовый текст для человека по-русски."""

def get_path(obj: dict, path: str):           # 'place.name' → obj['place']['name']; нет — KeyError
TITLE_MAX_LEN = 120                           # отрендеренное название задачи (R69a)
def render(template_content: dict, input: dict) -> dict:
    """{brief, title, items: {slot: [str…]}, near: {slot: {lat, lon, radius_m, strict}}}.
    {путь} в brief заменяется clean(str(значение)); отсутствующее необязательное поле → ''.
    title — название задачи (R69, R69a): `task_title` шаблона с той же подстановкой и очисткой, что brief, затем все пробельные
    символы (и `\n`) — один пробел, длиннее 120 — обрезка с «…»; без `task_title` — `title` шаблона как есть (без подстановки).
    Несколько пробелов подряд схлопываются. items берутся из items или get_path(input, items_from).
    near: из near.from (путь к {lat, lon, radius_m?}) или near.lat/lon; radius_m из near или из объекта (радиус слота приоритетнее;
    радиус из input даёт `default` схемы, подставленный `human` до рендера, R71); strict по умолчанию False."""
def clean(value: str) -> str:                 # убрать управляющие символы, обрезать до 1000; см. moderation.clean_substitution
def active_slots(slots: list[dict], answers: dict) -> list[dict]:
    """Слоты, у которых when нет или выполнен по уже данным ответам. Порядок шаблона."""
def haversine_m(lat1, lon1, lat2, lon2) -> int
def derive_evidence(slots: list[dict]) -> str:  # 'L1', если есть location с near.strict == True, иначе 'L0'
def check_value(slot: dict, value, *, rendered: dict, lenient: bool = False):
    """Проверить одно значение слота в форме result (см. protocol.md#слоты); вернуть нормализованное или SlotError.
    location: value {lat, lon, at, live}; дополняет distance_m, within; strict и не lenient и не within → SlotError
      «Вы в 3,2 км от места, нужно не дальше 1,5 км»; slot.live и not value.live → SlotError.
    photo: список артефактов; len в [min, max]. text: len(strip) ≥ min_len. url: ^https?://\\S+$.
    choice: value среди options[].value. checklist: [{item, ok}] — ровно по пунктам rendered.items[slot]."""
def check_result(template_content: dict, rendered: dict, result: dict, *, lenient: bool = False) -> dict:
    """Весь результат при submit: все активные необязательные/обязательные слоты, неактивных нет.
    Ошибка → HepError('bad_result', …, {'slot': name})."""
```

### `hep/moderation.py`

```python
def load_stoplist(path=None) -> list[tuple[str, re.Pattern]]   # hep/stoplist.txt: 'категория: регулярка' построчно, # комментарии
def find_violations(texts: list[str]) -> list[dict]           # [{category, match, text_index}]
def clean_substitution(value: str) -> str                      # то же, что slots.clean
def check_rendered(rendered: dict) -> None                     # brief + все items; нарушения → HepError('input_rejected', …, {matches}); `human` зовёт его ещё раз по {"brief": rendered["title"]} (название задачи, R69)
def check_description(inline: dict) -> None                   # title, task_title (R69a), brief, description, prompts, labels, items → HepError('template_rejected')
R2_MARKERS: list[re.Pattern]                                   # частное помещение → risk_not_allowed для черновика
```

## 6. Шаблоны и черновики

### `hep/templates.py`

```python
SCHEMA_PATH = REPO_ROOT / "spec" / "template.schema.json"
STARTERS_DIR = REPO_ROOT / "spec" / "templates"

def validate_content(content: dict, *, inline: bool = False) -> None:
    """jsonschema (весь документ или $defs/inline_template) + семантика:
    уникальные имена слотов; when ссылается на РАНЕЕ стоящий choice и на его value; items_from/near.from — строка;
    photo: min ≤ max; сумма sla ≤ 48 ч; reward range: min ≤ default ≤ max.
    Ошибка → HepError('bad_template', msg, {'path': '/slots/2/when', 'schema': фрагмент})."""
def content_hash(obj: dict) -> str               # sha256 от json.dumps(sort_keys, ensure_ascii=False, separators=(',',':'))
def assess_verified(content: dict) -> dict       # {risk: safety.risk_class, evidence: evidence.level, skills: requires.skills or [], reward: content.reward}
def insert_version(conn, content: dict, *, status: str, visibility: str, owner: str, created_by: str | None,
                   assessed: dict, content_hash: str, screened: bool = False) -> dict   # создаёт template при необходимости
def load_starters(conn, directory=STARTERS_DIR) -> list[str]
    """Каждый *.yaml: validate_content, description ≥ 40 символов (иначе bad_template), вставка verified/public/owner 'platform'.
    Уже загруженная версия пропускается. Возвращает refs."""
def parse_ref(ref: str) -> tuple[str, str | None]  # ('hep.demo/walk', '0.0.1' | None); неверный формат → template_not_found
def get_version(conn, id: str, version: str) -> dict | None   # запись: см. «Запись версии» ниже
def visible_to(record: dict, principal_id: str) -> bool        # public verified/deprecated или owner == principal_id
def resolve(conn, ref: str, principal_id: str, *, for_new_task: bool = True) -> dict
    """Точная версия или последняя доступная (verified выше draft, затем по semver).
    Невидимая → template_not_found. for_new_task: deprecated → template_deprecated {successor}; blocked → template_blocked {reason}."""
def set_status(conn, id, version, **fields) -> None            # status, screened, visibility, blocked_reason, successor; updated_at
def catalog(conn, principal_id, *, tags=None, status=None, slot_types=None, own_only=False, limit=50) -> list[dict]   # T32
def describe(conn, ref, principal_id) -> dict                                                                       # T32
def stats(conn, id, version) -> dict                                                                                # T32
def find_for_mandate(conn, *, agent_id, mandate_id=None, **filters) -> list[dict]   # T32; своя tx; мандат проверяется первым
def get_for_mandate(conn, *, agent_id, ref, mandate_id=None) -> dict               # T32; своя tx
```
`hep.core.find_templates = templates.find_for_mandate`, `hep.core.get_template = templates.get_for_mandate` (фасад реэкспортирует; `hep.core.mandate` импортируется внутри функций, чтобы не было циклического импорта).

**Запись версии** (что возвращают `get_version`/`resolve`):
`{id, version, ref: 'id@version', content: dict, content_hash, status, screened: bool, blocked_reason, visibility, owner, created_by, parent, assessed: dict, successor}`.

### `hep/drafts.py`

```python
def resolve_inline(conn, *, principal_id: str, agent_id: str, inline: dict, cfg: Config) -> tuple[dict, bool]:
    """Описание на месте → (запись версии, created).
    1) templates.validate_content(inline, inline=True); 2) moderation.check_description(inline);
    3) hash = templates.content_hash(inline); существующая версия этого принципала с тем же хэшем:
       blocked → template_blocked {reason}; иначе вернуть (её, False);
    4) R2_MARKERS → risk_not_allowed; 5) id = f'p.{principal_id}/{slug(title)}' с суффиксом -2, -3 при занятости;
    6) content = expand(inline) — полный шаблон (см. ниже); insert_version(status='draft', visibility='private', owner=principal_id,
       created_by=agent_id, assessed={risk:'R1', evidence: slots.derive_evidence, skills: [], reward: sandbox}, content_hash=hash).
    Событие template.created шлёт вызывающий (core.create)."""
def slug(title: str) -> str          # транслитерация (таблица в карточке T30), [a-z0-9-], до 40 символов
def expand(inline: dict, principal_id: str, id: str, cfg: Config) -> dict
    """{hep:'0.0', id, version:'0.0.1', title, task_title?, brief, slots, input_schema?, example_input?, description?, tags?,
        reward:{currency:'HAT', model:'range', min, max, default из cfg}, sla: inline.sla или {PT12H, PT24H, PT12H},
        evidence:{level}, safety:{risk_class:'R1', executor_may_abort:true, prohibited:[]}, redo_limit: 1}"""
```

## 7. ХаатПэй — `hep/haatpay.py`

Все функции — внутри транзакции вызывающего: собственную `store.tx` они **не** открывают, а вне транзакции бросают `RuntimeError` (R14). Объекты — как в `docs/haatpay.md`, хранятся в `doc` (`deal`, `payment`, `payout`, `refund`). Суммы в объектах — `{"value": int, "currency": "HAT"}`, `test: true`.

```python
FEE_ACCOUNT = "fee:haat"; EMISSION = "emission"
def balance(conn, account: str) -> int
def history(conn, account: str, limit: int = 10) -> list[dict]          # [{txn, amount, memo, created_at}] новые сверху
def fee_for(gross: int, pct: int) -> int                                # gross * pct // 100
def mint(conn, account: str, amount: int, memo: str) -> str             # txn id; emission −amount, account +amount
def create_payment(conn, *, payer: str, amount: int, description: str, metadata: dict, idem_key: str) -> dict
    """Открыть сделку и оплатить: payer −amount, deal:<id> +amount. Повтор idem_key → тот же deal.
    amount < 1 → bad_amount; balance(payer) < amount → insufficient_funds. Событие pay.deal.opened."""
def create_payout(conn, *, deal_id: str, payee: str, fee_pct: int, idem_key: str, seller=None, buyer=None) -> dict
    """Весь баланс сделки: deal −gross, payee +net, fee:haat +fee. Сделка closed. status 'succeeded', receipt None.
    Сделка не opened → bad_state (кроме повтора по idem_key). События pay.payout.succeeded, pay.deal.closed."""
def create_refund(conn, *, deal_id: str, reason: str, idem_key: str) -> dict
    """Весь баланс сделки обратно плательщику. Сделка closed. События pay.refund.succeeded, pay.deal.closed."""
def get_deal(conn, deal_id) -> dict
def audit(conn) -> dict
    """{ok, total, negative: [account…] (кроме emission), open_mismatch: [...], closed_nonzero: [deal…]}"""
```

`pay.*` события пишутся через `store.event_insert(..., recipients=[])` — в бот не доставляются.

**Ключи идемпотентности — по виду операции (R14):** оплата `pay:<task_id>` (её делает `core.human`), выплата `payout:<task_id>`, возврат `refund:<task_id>` (их — `_task.finish_*`). Повтор того же ключа с теми же параметрами возвращает прежний объект; тот же ключ с другим видом операции или параметрами → `HepError('idempotency_conflict')`. Кошельки — только `principal:<id>` и `executor:<id>` (иначе `bad_state`); сумма операции ≤ 10**12; комиссия `gross * pct // 100`.

## 8. Ядро — `hep/core`

### Документы

```jsonc
// doc(kind='mandate', id='mnd_demo')
{"id": "mnd_demo",
 "principal": {"id": "demo", "name": "Демо-принципал HaaT", "kind": "individual", "telegram": "@andrey"},  // telegram может быть null
 "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": true,
 "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
 "status": "active", "ledger": {"reserved": 0, "spent": 0}}

// doc(kind='executor', id='tg123456')
{"id": "tg123456", "chat_id": 123456, "username": "andrey", "name": "Андрей",
 "alias": "human-3f9a1c", "skills": ["dev.qa"], "legal_status": "self_employed_demo",
 "registered_at": "…"}

// doc(kind='dialog', id='tg123456') — прогресс диалога, переживает перезапуск бота
{"task_id": "tsk_…", "phase": "slots" | "summary", "index": 0, "answers": {}, "scratch": {},
 "live": [<message_id>],   // R90 (M3): сообщения вопроса слота с inline-кнопками; движок убирает их кнопки, когда ответ пришёл текстом, ссылкой или геопозицией; нет поля — []
 "pass": 1731576000,   // T55: номер прохода — целое, время старта прохода в секундах, строго больше прежнего (`_next_pass`); обновляется при start, start_redo, resume и «Заново»; `_forget` оставляет его вместе с `await`; документ без поля — проход 0
 "prev": {"<слот>": <прежнее значение>},   // R75b: прежний результат при доработке (из executor_view.previous_result); {} вне доработки; в scratch фото — `counter` (message_id сообщения-счётчика, R79)
 "await": null | {"kind": "abort_other" | "principal_comment" | "reject_reason",
                  "payload": {"task_id": "tsk_…", "until": "<ISO, clock.now() + 10 мин>", …}}}
// `abort_other` — причина «Другое» при отказе исполнителя (executor), `principal_comment` — комментарий принципала
// к «Доработать»/«Оспорить» (principal), `reject_reason` — причина отклонения черновика (dispatcher).
// Одно ожидание на человека; правила сроков и сброса — «Ожидания текста» в разделе 9 (R53, R54, R57).
```

```jsonc
// doc(kind='cards', id='tsk_…') — реестр карточек задачи (R76, R83a, R76a); store.doc_put принимает только словарь, поэтому список в ключе cards
{"cards": [{"chat_id": 123456, "message_id": 42, "role": "executor" | "principal" | "dispatcher",
            "kind": "offer" | "submitted" | "pending" | "dispute",
            "text": "<исходный текст карточки>",      // нужен edit_text (Telegram правит текст целиком); нет — карточка закрывается только clear_buttons
            "lines": ["✅ Принято агентом"],        // строки исхода, уже дописанные правками
            "album": "<submitted_at>"}]}          // R90a: у карточки «Сдано» — метка сдачи, альбом которой ушёл с ней (`notify.mark_album`); карточка спора в этот чат альбом той же сдачи не шлёт
```

Псевдоним: `'human-' + sha256(meta['alias_salt'] + id)[:6]`; соль создаёт `store.connect` при первом запуске.

### `core/_task.py` (T06, заморожен)

```python
TERMINAL = {"settled", "refunded", "rejected", "cancelled", "expired"}
def load(conn, task_id) -> dict | None       # строка task с JSON-полями, разобранными в dict/list
def load_for_mandate(conn, task_id, mandate_id) -> dict   # чужая/нет → task_not_found
def save(conn, task: dict) -> None           # upsert: пишет все поля, updated_at = now; у существующей строки НЕ меняет state
def transition(conn, task: dict, to: str, *, actor: str, note: str = "", expect: str | tuple | None = None) -> dict
    """UPDATE … SET state=? WHERE id=? AND state IN (expect) — условный; 0 строк → HepError('task_unavailable').
    expect=None → состояние словаря на момент загрузки. Выход из конечного состояния → task_unavailable.
    Пишет все поля словаря (поэтому T23 меняет executor_id, accept_by вместе с переходом); добавляет запись в history.
    Возвращает обновлённую задачу."""
def finish_payout(conn, task: dict, *, decided_by: str, actor: str, cfg, note: str = "") -> dict
    """Конечный переход в settled из submitted | disputed. Порядок (R15), всё в одной tx:
    1) условный transition('settled') → 2) haatpay.create_payout(idem_key=f'payout:{task_id}') →
    3) mandate.settle(gross из ответа ХаатПэй) → decided_by, extra.payout {id, gross, fee, net} →
    событие task.settled {net, fee, decided_by}. Нет executor_id → bad_state."""
def finish_refund(conn, task: dict, *, to: str, actor: str, note: str = "", data: dict | None = None,
                  recipients: list[str] | None = None) -> dict   # recipients — T23, R48: передаётся в emit как есть (None — по таблице)
    """Конечный переход с возвратом: to ∈ {expired, cancelled, rejected, refunded}. Откуда: expired/cancelled — из
    pending | offered | accepted; rejected — из pending; refunded — из disputed; иначе task_unavailable (деньги не двигаются).
    Порядок (R15), одна tx: 1) условный transition(to) → 2) haatpay.create_refund(idem_key=f'refund:{task_id}') →
    3) mandate.release(amount из ответа) → extra.refund {id, amount} → событие task.<to> (data).
    У finish_refund нет cfg: получатели события берутся из окружения (HEP_*); тест с нестандартным Config
    передаёт recipients явно или выставляет HEP_* (R16)."""
```

**Правила `_task` (R15, R16).** Порядок «сначала условный переход, потом деньги, потом `mandate.settle/release`» — внутри одной транзакции эквивалентен прежнему «деньги → переход», но повторный или запоздалый вызов падает с `task_unavailable` до движения денег. `save` не меняет `state` существующей строки: состояние двигают только `transition`/`finish_*` (иначе `save` устаревшей копии «открывал» бы закрытую задачу и позволял второй `settle`). Словарь задачи нужно загружать в той же `store.tx`, где он сохраняется или переводится; копию из прежней транзакции использовать нельзя. `settle`/`release` двигают ledger ровно на сумму, фактически ушедшую из сделки; расхождение с резервом → `bad_state` и откат.

### `core/executors.py` (T06)

```python
def register_executor(conn, *, chat_id, username, name) -> dict
def get_executor(conn, executor_id) -> dict | None
def find_by_handle(conn, handle: str) -> dict | None     # '@user' (без учёта регистра) или 'tg123'
def is_dispatcher(executor: dict, cfg) -> bool
def handle_is_dispatcher(handle: str, cfg) -> bool       # для route_to, даже если адресат не зарегистрирован
def has_skills(executor: dict, skills: list[str], cfg) -> bool   # диспетчер — все навыки
def set_skills(conn, executor_id, skills: list[str]) -> dict     # добавляет к имеющимся
def list_executors(conn) -> list[dict]
def busy_task(conn, executor_id) -> str | None           # id задачи в accepted
def route_is_dispatcher(conn, route_to: str, cfg) -> bool   # R58: адресат route_to — диспетчер (по id чата или нику, даже незарегистрированный)
```

### `core/mandate.py` (T06; `get_mandate` — T20)

```python
load_checked(conn, mandate_id, agent_id, *, cfg=None) -> dict      # документ мандата
    # mandate_id=None → cfg.mandate (HEP_MANDATE; без cfg окружение читает load_config())
    # порядок: no_mandate → mandate_revoked (status != 'active') → mandate_expired → agent_mismatch
    # пустой/нестроковый agent_id и мандат без поля agent → agent_mismatch (даже при agent == '*')
load_owned(conn, mandate_id, agent_id, *, cfg=None) -> dict        # T20 (R23): только no_mandate → agent_mismatch;
    # для чтения и закрытия: get_task/list_tasks (T26), cancel_task (T23), review_task агента (T24, R24)
check_template(mandate: dict, template_id: str, is_draft: bool) -> None   # template_denied → drafts_denied
check_budget(mandate: dict, reward: int) -> None                          # over_limit → no_budget
reserve(conn, mandate_id: str | None, amount: int, *, cfg=None) -> dict   # reserved += amount
settle(conn, mandate_id: str | None, amount: int, *, cfg=None) -> dict    # reserved -= amount, spent += amount; reserved < amount → bad_state
release(conn, mandate_id: str | None, amount: int, *, cfg=None) -> dict   # reserved -= amount; reserved < amount → bad_state
```

`mandate_id=None` во всех четырёх последних — мандат из `HEP_MANDATE`. `amount` — целое ≥ 1 (иначе `bad_amount`). `reserve/settle/release` требуют открытой `store.tx` (иначе `RuntimeError`), статус и срок мандата не проверяют (открытые сделки закрываются всегда) и сами **лимиты не проверяют**: вызывающий делает `check_budget`, затем `reserve` в одной транзакции (R16). `load_checked`, `load_owned` и `check_*` ничего не пишут. `get_mandate` (T20): `available_now` не учитывает незаданные лимиты (как `check_budget`; без лимитов — только кошелёк); `telegram_connected` — у принципала указан Telegram **и** он зарегистрирован как исполнитель (`events.principal_recipient` не `None`). `valid_until` включительно (`now > valid_until` → истёк; непонятное значение — как истёкший, `None` — бессрочный); не заданный лимит не ограничивает; нет масок `templates` — ничего не разрешено; `allow_drafts` не `True` — черновики запрещены.

### `core/deadlines.py` (T06, заморожен) — `docs/protocol.md#сроки`

```python
TASK_TTL = timedelta(hours=48)
def initial(created_at, sla) -> dict          # {deadline_at, work_by}
def accept_by(offered_at, sla, work_by)       # min(offered_at + accept_within, work_by)
def complete_by(started_at, sla, work_by)     # min(started_at + complete_within, work_by)
def review_by(submitted_at, sla, deadline_at) # min(submitted_at + review_within, deadline_at)
def sla_total(sla) -> timedelta
```

### Фасад `hep/core/__init__.py` — публичные функции

Все принимают `conn` первым аргументом и открывают транзакцию сами.

```python
# агент (MCP, консоль)
def human(conn, *, agent_id, template, input=None, reward=None, route_to=None, parent_task=None,
          mandate_id=None, idempotency_key=None, cfg=None) -> dict          # create.py
def get_task(conn, *, agent_id, task_id, mandate_id=None) -> dict          # views.py (вид для агента)
def list_tasks(conn, *, agent_id, mandate_id=None, state=None, template=None, limit=20) -> list[dict]   # R27/R42: limit ≤ views.LIST_LIMIT_MAX (200)
def review_task(conn, *, task_id, decision, comment=None, actor="agent", actor_id, mandate_id=None, cfg=None) -> dict   # review.py
def cancel_task(conn, *, agent_id, task_id, reason, mandate_id=None) -> dict                     # lifecycle.py
def get_mandate(conn, *, agent_id, mandate_id=None) -> dict                                      # mandate.py
def find_templates(conn, *, agent_id, mandate_id=None, **filters) -> list[dict]                  # templates.catalog через мандат
def get_template(conn, *, agent_id, ref, mandate_id=None) -> dict
def task_photos(conn, task_id) -> list[Path]   # внутреннее: пути фото для include_photos, до 12

# исполнитель (бот)
def register_executor(conn, *, chat_id, username, name) -> dict           # executors.py; повтор обновляет username/name
def get_executor(conn, executor_id) -> dict | None
def is_dispatcher(executor: dict, cfg) -> bool
def available_tasks(conn, executor_id, cfg=None) -> list[dict]             # offered, подходящие, не скрытые
def my_tasks(conn, executor_id) -> list[dict]                              # accepted, submitted и disputed этого исполнителя (R86)
def take(conn, *, executor_id, task_id, cfg=None) -> dict                  # task_unavailable, executor_busy, forbidden
def hide(conn, *, executor_id, task_id) -> dict
def abort(conn, *, executor_id, task_id, reason, cfg=None) -> str          # 'returned' | 'closed' | 'requeued'
def submit(conn, *, executor_id, task_id, result, cfg=None) -> dict        # bad_result
def executor_view(conn, task_id) -> dict                                   # задание для бота: title, brief, слоты, rendered, сроки, пометки
def wallet_view(conn, executor_id) -> dict                                 # R78, R89: {balance, pending, disputed, movements: [{amount, title, memo, at}]}; views.py

# таймеры
def sweep(conn, cfg=None) -> int                                           # timers.py; число изменённых задач
```

**Уточнения по реализации T14 (этап 1).**

- `human()`: `idempotency_key` не передан → ядро само генерирует `uuid.uuid4().hex` (колонка `task.idempotency_key` `NOT NULL`, а MCP-аргумент необязателен; R3). Область идемпотентности — мандат `(mandate_id, idempotency_key)`, не агент. Ключ оплаты ХаатПэй — `pay:<task_id>` (не `task:<id>`; R14). Порядок: проверка конверта (типы) → одна `store.tx`: `mandate.load_checked` → идемпотентность → шаблон → `mandate.check_template` → `input_schema` → `slots.render` → награда → `route_to` → `parent_task` → `mandate.check_budget` → `haatpay.create_payment` → строка `task` → `mandate.reserve` → `events.emit('task.offered')`. Шаг `moderation.check_rendered` (стоп-лист по отрендеренному тексту) в `human()` вызывается (T21): нарушение → `input_rejected`. Шаблон-черновик и описание на месте поддерживаются (T21/T30/T23): чужой или недоступный — `template_not_found`, `blocked` — `template_blocked`, `deprecated` — `template_deprecated`; `not_implemented` до 0.1 отвечали `add_template`/`fork_template`; с T80 они создают черновики (`core/authoring.py`, `drafts.add_inline`/`fork_inline`, `similar.similar`), код ошибки зарезервирован.
- `cancel_task` допустима и из `pending` (`protocol.md` старше карточки T14); повторная отмена уже отменённой задачи идемпотентна, другое закрытое или сданное состояние → `too_late`.
- `executor_view(conn, task_id)` и `views.view_for_executor` **не делают авторизации** (R19): они только собирают вид. Бот показывает текст задания только исполнителю, которому оно предложено (`available_tasks` / `eligible_executors`) или которому оно принадлежит (`my_tasks`); «Взять» обязан идти через `core.take` (он проверяет навыки, `route_to`, занятость) и не рендерит детали недоступному. Функции без `cfg` (`get_task`, `cancel_task`, `executor_view`) читают `HEP_*` из окружения.
- `get_task`/`list_tasks`/`cancel_task` проходят `mandate.load_owned` (R23), а не `load_checked`: отозванный или истёкший мандат не мешает читать и закрывать открытые задачи. `available_tasks` открывает write-транзакцию и стоит O(задач × исполнителей) — для прототипа допустимо.
- `wallet_view(conn, executor_id)` (R78; `views.py`, без авторизации, как `executor_view`): `balance` — баланс `executor:<id>`; `pending` — сумма `terms.net_to_executor` задач исполнителя в `accepted | submitted`; `disputed` — та же сумма по задачам в `disputed` (деньги по спору не обещаны, R89); `movements` — последние `views.WALLET_ROWS = 5` движений счёта, новые сверху (`haatpay.history`, только чтение): `amount` (со знаком), `title` — название задачи по сделке выплаты (`payout.deal.id` → задача; у эмиссии и прочего `None`), `memo`, `at`. Деньги и `haatpay.py` не меняются.
- Имена исполнителей наружу — только псевдонимом. В базе `history.actor` пишется как есть: агент — `agent_id`, принципал — `principal`, таймеры — `система` / `auto`, исполнитель — свой псевдоним, диспетчер — сырой `tg<id>` (`dispatch.py`, `review.resolve`; на нём держится R56, поэтому его не заменяют в базе). `views._history` (вид для агента) на всякий случай подменяет `tg<цифры>` псевдонимом, а действия диспетчера показывает как `dispatcher` (латиницей, `views.DISPATCHER_ACTOR`; R61, R77). `decided_by` — `agent | principal | auto | dispatcher`; `dispatcher` ставится и при решении спора в пользу исполнителя (`settled`), и в пользу заказчика (`refunded`, R61).

`hep/core/dispatch.py` (**не** реэкспортируется фасадом):

```python
# R50: каждая функция требует ключевой dispatcher_id (и принимает cfg=None) и первой проверяет,
# что это диспетчер (executors.is_dispatcher) → иначе forbidden. Ни одна не доступна из CLI/MCP.
def list_pending(conn, *, dispatcher_id, cfg=None) -> list[dict]
def approve_pending(conn, *, task_id, dispatcher_id, cfg=None) -> dict      # pending → offered; черновик screened; task.offered
def reject_pending(conn, *, task_id, dispatcher_id, reason, cfg=None) -> dict   # → rejected, возврат, черновик blocked
def verify_template(conn, *, ref, dispatcher_id, visibility=None, cfg=None) -> dict   # draft → verified; description ≥ 40
def deprecate_template(conn, *, ref, dispatcher_id, successor=None, cfg=None) -> dict
def block_template(conn, *, ref, reason, dispatcher_id, cfg=None) -> dict
def grant_skills(conn, *, who, skills, dispatcher_id, cfg=None) -> dict     # who: '@user' или 'tg123'
def list_drafts(conn, *, dispatcher_id, cfg=None) -> list[dict]
def list_executors(conn, *, dispatcher_id, cfg=None) -> list[dict]
def list_open_tasks(conn, *, dispatcher_id, cfg=None) -> list[dict]
def describe_template(conn, ref, *, dispatcher_id, cfg=None) -> dict       # R31: любой черновик любого принципала
def resolve_dispute(conn, *, task_id, winner, note=None, dispatcher_id, cfg=None) -> dict   # winner: 'executor' | 'caller'
```

### Правила ядра волн 2 и финальной (R22–R63a)

Решения оркестратора и владельца, действующие для кода `hep/core`. Номер в скобках — в [rulings.md](rulings.md).

**Мандат и доступ.**
- Чтение и закрытие — `mandate.load_owned` (R23): `get_task`, `list_tasks`, `cancel_task`; `review_task(actor='agent')` тоже (R24): принять, вернуть или оспорить уже сданную работу можно и при отозванном или истёкшем мандате. Создание задачи — `load_checked`.
- `timers.apply_due` — только после проверки принадлежности задачи (R45); для `review_task` принципала — после проверки `forbidden`, затем задача перечитывается (R46c, M3).
- `get_mandate(conn, *, agent_id, mandate_id=None)` — только ключевые аргументы (R30).
- Имя агента консоли — `cfg.agent_id` или `'console'` (R51); код выхода `audit` = 1 при `ok: false`.

**Создание задачи (`human`).**
- `lenient` для геопозиции берётся из снимка условий (`terms.lenient`; в боте — `task['lenient']` из `executor_view`), а не из `cfg.geo_lenient` (R25). Снимок ставит только создание: `True` лишь при L1 и включённом флаге, при этом `terms.evidence` сразу `L0`.
- Описание на месте: `drafts.resolve_inline` возвращает дубль в любом статусе, кроме `blocked`, как `(rec, False)`, в том числе `deprecated`; `core.create` применяет к нему ту же проверку годности для новой задачи, что и к ссылке: `deprecated` → `template_deprecated` с преемником (R49).
- Получатели `task.offered` и проверка навыков — по снимку `terms.skills`, запасной путь — `assessed.skills` (R34).
- «Адресат `route_to` — диспетчер» решает `executors.dispatcher_route(conn, route_to, cfg) -> str | None` (во что закрепить адрес, или `None`); `executors.route_is_dispatcher(conn, route_to, cfg) -> bool` — `dispatcher_route(...) is not None`. Их используют `create.py` (`offered` против `pending`) и `views._draft_to_dispatcher` (R58, M4): иначе задача, адресованная по `tg<id>` диспетчера, ушла бы в `pending`, а после «Взять» всё равно считалась проверенной диспетчером.
- Закрепление адреса (R62, R62a). `dispatcher_route`: ровно один зарегистрированный исполнитель с этим адресом (id или ник) и он диспетчер → его `tg<id>`; адрес совпал у нескольких зарегистрированных (одинаковый ник) → `None`, короткого пути нет, задача `pending`; никто не зарегистрирован, но адрес есть в `HEP_DISPATCHERS` → сам адрес (закреплять некого, маршрутизация по нику как раньше). При коротком пути (непроверенный черновик адресован диспетчеру, задача сразу `offered`) `create.py` записывает во **внутреннее** поле `task.route_to` это закреплённое значение: `take` и получатели сверяются по нему, и ник не достанется тому, кто займёт его позже. `terms.offered_to` (ответ `human`, `get_task`, `list_tasks`) остаётся **ровно тем, что передал агент** (`@disp`): `tg<id>` исполнителя, которого агент сам не называл, ему не показывается.
- `route_to` в проверке конверта (`bad_input`): только `@username` (`[A-Za-z0-9_]+`) или `tg<цифры>` строчными, полное совпадение; `TG123`, `123`, голое имя без `@`, пробелы и не-ASCII отклоняются. Для описания на месте `allow_drafts` проверяется **до** `drafts.resolve_inline` и до маски `template_denied`: без права на черновики → `drafts_denied`, черновик не создаётся (для шаблона по ссылке порядок прежний: маска → черновики).

**Жизненный цикл.**
- `take` при несовпадении адресата `route_to` → `forbidden`; порядок проверок — как в коде этапа 1: навыки раньше `route_to` (R26).
- `hide` адресатом `route_to` закрывает задачу через `expire(..., recipients=[])`: адресат уже получил «Скрыто», «срок вышел» ему не шлётся (R59, M2). Не адресат попадает в `excluded`, задача остаётся.
- Закрытие по `expired` после того, как задачу уже брали (лимит переназначений, адресная задача, abort/timeout), передаёт `recipients=[]`: исполнитель уже получил `task.timeout` или ответ на abort (R46a). Для этого `_task.finish_refund` принимает `recipients` (R48).
Таймаут по `work_by` без `ever_submitted` закрывает задачу сразу как `expired` с исходом `closed`: без `requeue` и без мёртвого `task.offered`; `task.timeout` исполнителю — `outcome: 'closed'` (R60). Правило живёт в `lifecycle._after_abort` (адресная задача или `now >= work_by` → `expired`/`closed`, получатели `[]`), поэтому тот же исход получает и ручной `abort`, нажатый уже после `work_by`. С `ever_submitted` — по-прежнему «вернуть в `submitted`, `review_by` заново»; `complete_by` до `work_by` — как abort.
- `timers.apply_due` вызывает `review.auto_settle` для `accepted` с `ever_submitted` только при `now >= deadline_at` (R46b).
`timers.sweep` обрабатывает каждую задачу в своей транзакции; исключение по одной задаче логируется (`log.exception` с `task_id`) и обход идёт дальше, откат только этой задачи (R55). `apply_due` исключения пропускает. `sweep`, вызванный внутри открытой транзакции, → `RuntimeError`; при исчерпании `_MAX_STEPS` в `apply_due` — предупреждение в логе.
- Комментарий доработки (`review_task` с `decision='redo'`, агент или принципал) хранится как `extra.last_comment` (перезаписывается при каждом redo); `executor_view.redo_comment` читает его оттуда (R43).

**Виды.**
- `executor_view` только дополняется полями (`redo_comment`, `is_draft`, `draft_to_dispatcher`, `executor_alias`, `is_routed`, `previous_result`); `agent_id` в него **не** входит: исполнитель не видит, какой агент заказал задачу (R41; R29 в части `agent_id` отменено). Боту принципала `agent_id` дают `hep.core._task.load(conn, task_id)` (R41a), не документ задачи.
- Вид для агента: `history.actor` диспетчера — `dispatcher`; `decided_by` — `agent | principal | auto | dispatcher`, `dispatcher` и после спора в пользу заказчика (`refunded`) (R61, M5). Сырой `tg<id>` остаётся в базе: R56 сравнивает с ним получателя.
- `list_tasks`: ядро принимает `limit` до `views.LIST_LIMIT_MAX = 200` (по умолчанию 20; консоль этапа 1 вызывает с 200). Агенту `limit` 1..100: границу проверяет MCP-слой (`bad_input`), `state` — строка или список, краткий вид (R27, R42). Примечание финального ревью: комментарий у `LIST_LIMIT_MAX` обещает перевести консоль на 100 (T51), но `hep/cli/commands/tasks.py` по-прежнему передаёт 200; граница остаётся 200.

**Граница доверия.** Каждая функция `hep/core/dispatch.py` (включая чтение: `list_*`, `describe_template`) принимает ключевой `dispatcher_id` и `cfg=None` и первой проверяет `executors.is_dispatcher` → иначе `forbidden`, до любого чтения и записи (R50). `describe_template(conn, ref, *, dispatcher_id, cfg=None)` видит приватный черновик любого принципала и зовёт `templates.describe` с `principal_id` владельца записи (R31).

**Открытые вопросы (не решения; нужны решения владельца).**
- M6 — **известное ограничение 0.0, исправление в 0.1 (R65)**: при решении спора в пользу исполнителя (`task.settled`, `decided_by: dispatcher`) остальные диспетчеры не получают «Спор закрыт» (`render_refunded` шлёт его при решении в пользу заказчика). Их кнопки спора остаются живыми; нажатие отвечает «Спор уже решён». Решение меняет таблицу получателей событий.
- M7 — **решено (R66)**: `dispatch.block_template` в той же транзакции отклоняет задачи этой версии в `pending` (`extra.rejection.reason = «черновик заблокирован: …»`, `_task.finish_refund(to='rejected', actor=dispatcher_id)`) и возвращает запись версии с полем `rejected_tasks: [task_id, …]`.

### Правила ядра после живого прогона (R68–R86)

Исправления по `journal/smoke-2026-11-14.md`; номера — в [rulings.md](rulings.md).

**Название задачи (R69, R69a, R70).** Необязательное поле шаблона `task_title` (схема `$defs/task_title`: строка 3–120, есть в корне и в `inline_template`). `slots.render` отдаёт `title`; `human` кладёт его в `task.rendered.title` и проверяет стоп-листом (второй вызов `moderation.check_rendered({"brief": title})`). `views.task_title(task, content) -> str` — `rendered.title` или (старые задачи без него) `title` шаблона; его берут `executor_view.title`, `agent_view.title` (поле `title` есть в ответе `human` и `get_task`, в `list_tasks` нет), `dispatch.list_pending` (`title` — название задачи, новое `template_title` — название шаблона). `drafts.expand` переносит `task_title` из описания на месте, `drafts._r2_texts` и `moderation.check_description` проверяют его. Стартовые шаблоны `@0.0.1` правились на месте (R70): `walk` → `"Прогулка: {place.name}"`, `ui_test` → `"Проверка: {feature}"`, `review_merge` → `"{title}"`.

**Значения по умолчанию и радиус (R71).** `create._fill_defaults(schema, input)` — копия `input` со значениями `default` из `input_schema` (рекурсивно по `properties` объектов, которые агент передал; только для отсутствующих ключей; переданное, в том числе `null`, не перетирается) — до `_validate_input` и рендера. `request_hash` считается по исходному `input` агента, в задаче хранится `input` с подставленными значениями. `walk.checkin.near` без `radius_m`: радиус — `place.radius_m` агента или `default: 1000`. `views.terms_view` добавляет `terms.near = {слот: radius_m}` (из `rendered.near`; слоты без радиуса не попадают; ключа нет, если не осталось ни одного).

**Адресный отказ и получатели (R72, R73, R76, R84).**
- `events._offer_recipients(conn, task_id, excluded=())` вычитает `task.excluded` (отказавшихся) из получателей `task.cancelled` / `task.expired` невзятой задачи (R72); текущий исполнитель получает их как раньше.
- Отказ адресата (`route_to`) закрывает задачу сразу (`lifecycle._after_abort` → `expire(..., recipients=[])`, `finish_refund`, резерв снят, исход `closed`, всё в транзакции `abort`) — это уже было (R59/R60); R73 закреплён тестами. `views.next_hint` для `offered` с непустым `aborts` — нейтральная формулировка (R75a): в `aborts` пишут и отказ, и таймаут. «исполнитель не завершил задачу (причина в aborts): ждите другого исполнителя или отмените cancel_task». Для `expired` — «задача завершена».
- Принципал, которому доставлен `task.submitted` этой задачи (`delivered_at IS NOT NULL`), добавляется к получателям `task.redo`, `task.settled`, `task.disputed`, `task.refunded` (`events.PRINCIPAL_DECISION_KINDS`, `_principal_after_submitted`); порядок: исполнитель, диспетчеры, принципал; `_unique`.
- `review._redo` ставит `review_by = None`; следующая сдача (`lifecycle.submit`) и возврат в `submitted` (`_after_abort`) ставят новый (R84).

**Прежний результат (R75, R75a).** `view_for_executor` добавляет `previous_result` (результат задачи), только если `state == accepted`, `redo_count > 0` и последняя запись `submitted` в `history` сделана текущим исполнителем (`actor` — его псевдоним, `views._submitted_by_current`). В вид для агента поле **не** входит. `is_routed = bool(task.route_to)` (R78).

**`my_tasks` и `disputed` (R86).** `lifecycle.my_tasks` отдаёт `accepted`, `submitted`, `disputed` (порядок прежний). Всё, что в боте решает по `my_tasks`, можно ли продолжать диалог, работает только с `accepted` (`dialog._accepted`, `_resolve`).

### Правила после финального ревью (R87–R90a)

**Ядро.**
- R87: `lifecycle._after_abort`, ветка возврата в `submitted` (отказ исполнителя или таймаут во время доработки), после перехода эмитит `task.submitted` (`events.emit(conn, "task.submitted", task, {}, cfg=cfg)`, получатели по обычному правилу) в той же транзакции. Порядок событий: `task.aborted` → `task.submitted`; `task.submitted` → `task.timeout`. Состояния и деньги не меняются.
- R88: `events._default_recipients` для `task.cancelled|expired` без исполнителя: адресаты доставленного `task.offered` (за вычетом `excluded`); если `task.offered` не доставлялся никому — диспетчеры с доставленным (`delivered_at` не NULL) `task.pending` этой задачи (`_pending_recipients`, `_offer_delivered`). После рассылки предложения `task.pending` не учитывается.
- R89: `views.wallet_view` → `{balance, pending, disputed, movements}`: `pending` считает `accepted | submitted` (`views._HOLD_STATES`), `disputed` — сумма `terms.net_to_executor` по `disputed`.

**Бот.**
- R88: `notify.render_cancelled|expired` возвращают `[]` (`_card_only`), когда получатель не брал задачу, ему доставлено `task.pending` и не доставлено `task.offered`: карточку правит `_refresh_cards` («⛔ Отменено» / «⏰ Срок вышел»), доставка отмечается. `dispatcher.cmd_block` → `_close_blocked`: pending-карточки задач из `rejected_tasks` во всех чатах реестра получают `notify.LINE_BLOCKED` = «⛔ Отклонено: черновик заблокирован» (`notify.close_card`, best-effort: сбой — WARNING, блокировка уже состоялась).
- R89: `/my` для `disputed` — одна строка `executor.TEXT_MY_DISPUTED` «⚖️ спор — решит диспетчер; в вашу пользу — {n} ħ» (вместо состояния и «💰 придёт»); `/wallet` — `TEXT_WALLET_DISPUTED` «На споре: {disputed} ħ» после «Ожидается», только если > 0.
- R90 (M2) и R90a: `principal.on_comment` — задача уже не `submitted` → текст уходит в `dialog.on_input`, только если у человека есть диалог по заданию (`_has_dialog`: документ диалога с `task_id` или взятая `accepted` задача); иначе кнопки карточки убираются и бот отвечает `_decided_text` («Агент уже принял решение: …» / «Вы уже приняли решение: …»). `dialog._begin` молча снимает ожидание `principal_comment`, чья задача существует и уже не `submitted` (`_stale_comment_wait`), и не показывает по нему напоминание R63a.
- R90 (M3): `dialog._Recorder` (обёртка `ctx` для `ui.ask`) запоминает `message_id` сообщений вопроса с inline-кнопками в `dialog.live`; `_next` при ответе `InText | InLocation` убирает их кнопки, при ответе кнопкой — как раньше. Чек-лист: `state['shown']` — сообщения с кнопками текущего пункта (вопрос, следующий пункт, подсказки); ответ на пункт и повторный `ask` (`/my → Продолжить`) убирают их кнопки (best-effort).
- R90 (M6), R90a: `notify.deliver_pending` — в один чат по одной задаче не больше одного альбома за шаг (`albums`) и не больше одной карточки `(роль, вид)`, которая ещё открыта в реестре (`_open_card_from_step`; карточку, закрытую событием между двумя, повторно шлют). Метка сдачи — `task.submitted_at`: `notify.mark_album` кладёт её в запись карточки «📥 Сдано» (`album`), когда с ней ушёл альбом (при доставке и в `/review`); `render_disputed` не кладёт фото в карточку спора, если в чате есть карточка «Сдано» с той же меткой (`_album_shown`).

**Известные ограничения 0.0** (финальное ревью; исправление — в 0.1).
- Карточки спора у других диспетчеров остаются живыми после `settled` в пользу исполнителя (решение другого диспетчера или таймер): `task.settled` идёт только исполнителю и принципалу, следующего события нет (M1 финального ревью; то же, что M6/R65 в «Открытых вопросах»; в демо диспетчер один и он же принципал).
- `notify.close_card` при `TelegramNetworkError` оставляет карточку в реестре, ожидая следующего события задачи; для терминальных событий (`settled`, `refunded`, `cancelled`) следующего нет, кнопки остаются живыми до нажатия.
- Модерация (R93): стоп-лист не чистит невидимые символы (Cc/Cf) и не ловит омоглифы; `moderation.check_description` сканирует все строки под `slots`; ошибка неверного regex в стоп-листе — без пути и номера строки.
- `views._draft_to_dispatcher` читает `HEP_DISPATCHERS` из окружения в момент вызова (R94): исполнитель, снятый из диспетчеров, с уже закреплённой за ним адресной задачей-черновиком продолжает её выполнять.
- `executor._forget_dialog` и `notify._clear_dialog` по-прежнему сбрасывают документ диалога до `{await}` и стирают `pass`: безвредно, следующий проход считается по времени, а отказавшийся или отменённый то же задание не возобновляет.

### События — `core/events.py`

```python
def emit(conn, kind: str, task: dict | None, data: dict | None = None, *, recipients: list[str] | None = None, cfg=None) -> int
    """Если recipients не передан — вычисляется по таблице ниже. Пишет через store.event_insert."""
def eligible_executors(conn, task: dict, cfg) -> list[str]
def dispatcher_ids(conn, cfg) -> list[str]     # зарегистрированные исполнители, совпадающие с HEP_DISPATCHERS
def principal_recipient(conn, mandate: dict) -> str | None   # principal.telegram → зарегистрированный исполнитель
```

| `kind` | `data` | Получатели |
| --- | --- | --- |
| `task.pending` | `{}` | диспетчеры |
| `task.offered` | `{}` | подходящие исполнители (навыки — по снимку `terms.skills`, запасной путь `assessed.skills`; R34): есть навыки шаблона (у диспетчера все), совпадает `route_to` (если задан), не в `excluded`, нет задачи в `accepted` |
| `task.submitted` | `{}` | принципал, если `principal_recipient` не `None`; эмитится при каждой сдаче (`lifecycle.submit`) и повторно при возврате в `submitted` после отказа или таймаута доработки (`_after_abort`, R87) |
| `task.redo` | `{comment, by}` | исполнитель задачи; принципал, если ему доставлен `task.submitted` этой задачи (R76) |
| `task.settled` | `{net, fee, decided_by}` | исполнитель задачи; принципал — как у `task.redo` (R76) |
| `task.cancelled` | `{reason}` | исполнитель, если был; задачу никто не взял — все, кому `task.offered` этой задачи уже доставлен (`delivered_at` задан; R35, R40), кроме `task.excluded` (R72); задача не дошла до `offered` (ни одно `task.offered` не доставлено) — диспетчеры, которым доставлен `task.pending` этой задачи, `excluded` на них не действует (R88) |
| `task.timeout` | `{outcome}` (`returned`/`closed`/`requeued`; по `work_by` без сдачи всегда `closed`, R60) | исполнитель, у которого вышел срок |
| `task.expired` | `{}` | исполнитель, если был; задачу никто не взял — все, кому `task.offered` этой задачи уже доставлен (`delivered_at` задан; R35, R40), кроме `task.excluded` (R72); задача не дошла до `offered` (ни одно `task.offered` не доставлено) — диспетчеры, которым доставлен `task.pending` этой задачи, `excluded` на них не действует (R88). Явные `recipients=[]`: адресат нажал «Скрыть» (R59), задача закрыта после abort/timeout исполнителя, уже получившего своё уведомление (R46a) |
| `task.disputed` | `{reason, by}` | исполнитель и диспетчеры; принципал — как у `task.redo` (R76) |
| `task.refunded` | `{}` | исполнитель и диспетчеры, кроме того, кто сам решил спор (последний `history.actor` = получатель; он уже получил подтверждение от бота; R56); принципал — как у `task.redo` (R76) |
| `task.rejected`, `task.aborted` | `{reason}` | никому (видно через `get_task`) |
| `template.created` | `{ref, agent_id}` | диспетчеры |
| `pay.*` | объект ХаатПэй | никому |

Реализация T06 даёт `task.redo|settled|cancelled|timeout|expired|disputed|refunded` только исполнителю задачи (если он есть), а `pending`, `submitted`, `rejected`, `aborted`, `template.created` — пустой список до T25. **Диспетчеров для `task.disputed`/`task.refunded` добавляет T25**; **T23, обнуляя `executor_id` до `task.timeout`, передаёт `recipients` явно** (иначе получатель пропадёт; R16). `emit` вне `store.tx` — `RuntimeError`; `cfg=None` читается из окружения (`load_config()`, в том числе `.env`) только когда нужен: `task.offered`, `task.pending`, `template.created`, `task.disputed`, `task.refunded` (T25). `_task.finish_refund` передаёт `cfg=None`, поэтому тесты, которые проверяют получателей `task.refunded` после возврата, обязаны выставить окружение через `tests.helpers.hep_env` (R44).

### Вид задачи для агента

Ровно как `docs/agent-interface.md#задача-в-ответе`, включая `title` (название задачи, R69). Плюс для ответа `human`: блоки `terms` (с `terms.near`, R71), `notices`, а в `template` — `screened` и `created` (`agent-interface.md#ответ`). Что убирать: `path` у фото, `executor_id`, `chat_id`, `username` исполнителя; `result` и `evidence` — только начиная с `submitted`.

## 9. Транспорт

### Чат — `hep/bot/adapter.py`

```python
from dataclasses import dataclass, field
Button = tuple[str, str]                    # (подпись, callback_data ≤ 64 байт)

@dataclass
class Incoming:
    chat_id: int; username: str | None = None; name: str | None = None
@dataclass
class InText(Incoming):     text: str = ""
@dataclass
class InButton(Incoming):   data: str = ""; message_id: int = 0; callback_id: str = ""
@dataclass
class InLocation(Incoming): lat: float = 0; lon: float = 0; live: bool = False; accuracy_m: float | None = None; date: int = 0
@dataclass
class InPhoto(Incoming):    file_id: str = ""; unique_id: str = ""; date: int = 0; caption: str | None = None; source: str = "telegram_photo"
@dataclass
class InUnsupported(Incoming): kind: str = ""

class ChatAdapter(Protocol):
    def poll(self, timeout: int) -> list[Incoming]: ...
    def send(self, chat_id: int, text: str, buttons: list[list[Button]] | None = None) -> int: ...   # message_id
    def request_location(self, chat_id: int, text: str) -> int: ...
    def remove_keyboard(self, chat_id: int, text: str) -> int: ...
    def clear_buttons(self, chat_id: int, message_id: int) -> None: ...
    def answer_button(self, callback_id: str, text: str | None = None) -> None: ...
    def send_photos(self, chat_id: int, photos: list[bytes]) -> None: ...      # альбом до 10
    def download(self, file_id: str) -> bytes: ...
    def edit_text(self, chat_id: int, message_id: int, text: str, buttons: list[list[Button]] | None = None) -> None: ...   # R76/R79: правка текста и кнопок (None — без кнопок)
    def set_commands(self, commands: list[tuple[str, str]]) -> None: ...      # R83: меню «/» (setMyCommands)
    def get_me(self) -> dict: ...                                            # R83: getMe — {id, username, first_name, …}

class FakeAdapter:
    """Для тестов: inbox — очередь входящих (push_text/push_button/push_location/push_photo);
    outbox — список {'chat_id','text','buttons','kind','message_id'}; files: {file_id: bytes};
    last(chat_id) — последнее сообщение; buttons(chat_id) — плоский список кнопок последнего сообщения с кнопками.
    edit_text правит запись outbox на месте и пишет в edits [{chat_id, message_id, text, buttons}]; history(chat_id, message_id) —
    тексты сообщения по порядку правок; неизвестное сообщение — TelegramError («message to edit not found»), как у Telegram.
    commands — последний set_commands; me — ответ get_me (по умолчанию username 'fake_bot').
    TelegramAdapter.edit_text: buttons=None → {"inline_keyboard": []}; «message is not modified» глотается, остальные ошибки поднимаются."""
```

### Бот — `hep/bot/app.py`

```python
@dataclass
class Ctx:
    conn: sqlite3.Connection; adapter: ChatAdapter; cfg: Config
    executor: dict; is_dispatcher: bool
    ev: Incoming
    def reply(self, text, buttons=None) -> int
    def remember_card(self, task_id, role, kind, message_id, chat_id=None) -> None   # R76/R83a: chat_id по умолчанию — чат события
    def cards(self, task_id) -> list[dict]                                           # карточки задачи (документ cards, раздел 8)
    def forget_cards(self, task_id, targets) -> None                                 # R79b: targets — пары (chat_id, message_id) или словари с этими ключами; совпадение только по паре
    def expect_text(self, kind: str, payload: dict) -> None    # следующий InText этого чата уйдёт обработчику @awaiting(kind); payload обязан содержать until (R54, R57)

def drop_wait(ctx, kind: str | None = None, task_id: str | None = None) -> bool   # R57: снять текущее ожидание, если оно совпадает по виду/задаче; True — если что-то снято

def command(name: str, role: str = "any")      # role: any | principal | dispatcher; чужая роль → «Команда недоступна»
def callback(prefix: str)                      # InButton с data 'prefix:…'; роль НЕ проверяется (см. ниже)
def awaiting(kind: str)                        # обработчик ожидаемого текста; роль НЕ проверяется
def renderer(kind: str)                        # notify: рендер события для получателя
# renderer(kind)-функция: fn(conn, cfg, event, recipient, ctx) -> [(text, buttons, photos[, (role, kind)]), …]   (R21, R76a)
#   Необязательный 4-й элемент `(role, kind)` — карточка: `notify.deliver_pending` после отправки запоминает её в реестре
#   (`app.remember_card` + поля `text`, `lines` записи, раздел 8), и следующее событие задачи правит её (`edit_text`: строка исхода,
#   кнопок нет). Карточки: executor/offer, principal/submitted (рендерер и /review), dispatcher/pending, dispatcher/dispute.
#   3-элементные кортежи работают как раньше.
#   event — строка store.pending_deliveries (event_id, kind, task_id, data, created_at); recipient — 'tg<chat_id>';
#   ctx — обычный Ctx получателя, собранный notify.deliver_pending на эту доставку (executor из базы или минимальный
#   словарь, is_dispatcher по R10, ev — синтетический Incoming из его чата, adapter — адаптер бота); благодаря ему
#   T46 вызывает dialog.start_redo(ctx, …), а T45/T46 — dispatcher.dispute_message(ctx, task).
#   Пустой список — слать нечего (доставка закрывается). Нет рендерера у вида события — доставка закрывается как
#   пропущенная с записью в лог: рендерер должен быть зарегистрирован до первого шага бота с такой строкой в очереди.

class Bot:
    def __init__(self, adapter, cfg, conn=None): ...
    def step(self, poll_timeout: int = 25) -> None:
        """poll → для каждого входящего: register_executor; await → @awaiting; InButton → @callback;
        '/cmd' → @command (перед обработкой `drop_wait`); иначе → dialog.on_input. Просроченное ожидание (`until` прошёл)
        снимается, а текст уходит в dialog.on_input (R54, R57). Затем core.sweep, затем notify.deliver_pending.
        Исключение в обработчике логируется и не роняет цикл."""
    def startup(self, out=None) -> None                    # R83: getMe + setMyCommands(MENU_COMMANDS) + баннер в out (по умолчанию stdout; цвет — только если out.isatty()); сбой Telegram — WARNING одной строкой
    def banner(self, me: dict | None, color: bool = False) -> str   # имя бота, база, диспетчеры, мандат и баланс, число verified-шаблонов, «Готов, жду сообщений»; токен не печатается
    def run_forever(self) -> None                          # TelegramNetworkError — WARNING одной строкой без traceback, пауза ERROR_SLEEP
MENU_COMMANDS = [("tasks", "Доступные задачи"), ("my", "Мои задачи"), ("wallet", "Кошелёк и заработок"), ("help", "Справка")]   # команды диспетчера в меню не входят
# `python -m hep.cli bot` и `python -m hep.bot` зовут `bot.startup()` перед `run_forever()` (R83a, R79b).
# app.remember_card(conn, task_id, chat_id, role, kind, message_id) / cards_of(conn, task_id) / forget_cards(conn, task_id, targets) — те же функции модулем (их же зовёт notify).
HANDLER_MODULES = ["hep.bot.executor", "hep.bot.dialog", "hep.bot.principal", "hep.bot.dispatcher", "hep.bot.notify"]
```

**Роли и ошибки в обработчиках (R17, R18).** Маршрутизатор проверяет роль только у `@command(name, role)`. Обработчики `@callback` и `@awaiting` **обязаны проверять роль сами**, первой строкой: `ctx.is_dispatcher` (кнопки диспетчера `dp`, `dr`, `tv`; ожидания `reject_reason` и т. п.) и `app.is_principal(ctx.conn, ctx.executor)` (`pr`, `principal_comment`); `take`/`hide` — исполнитель, их проверяет `core.take`. Диспетчер принципалом автоматически не считается. На каждую такую кнопку нужен тест с пользователем без роли. Обработчики сами ловят `HepError` и отвечают конкретным русским сообщением («Задание уже занято»); маршрутизатор покажет только общее «Что-то пошло не так» и запишет ERROR с трейсбеком. Неизвестный префикс кнопки — всплывающая подсказка «Кнопка устарела». (На этап 2 возможно расширение `callback(prefix, role='any')`, обратно совместимое.) Условия доставки: `Bot.run_forever` ловит `TelegramError` (в т. ч. 409 Conflict) и `sqlite3.OperationalError`; апдейты после перезапуска могут повториться — обработчики терпят повтор текста, кнопки и фото; `callback_data` ≤ 64 байт; текст сообщения ≤ 4096 символов.

Префиксы `callback_data` (уникальны, владелец — в скобках):

| Префикс | Данные | Владелец |
| --- | --- | --- |
| `take`, `hide` | `take:<task_id>` | executor (T12) |
| `my` | `my:<task_id>` — «▶️ Продолжить»; при активном диалоге другого задания — «Сначала завершите текущее задание или откажитесь: /my», второй диалог не запускается (R54) | executor (T43) |
| `abort`, `abr` | `abort:<task_id>`, `abr:<task_id>:<0-3>` — причина; `abr:<task_id>:x` — «✖️ Отмена» под вопросом «Другое» | executor (T43) |
| `ch` | `ch:<task_id>:<slot_idx>:<option_idx>` | slot_ui/choice (T11); регистрирует dialog |
| `ck` | `ck:<task_id>:<slot_idx>:<item_idx>:<y\|n>` | slot_ui/checklist (T42); регистрирует dialog |
| `ph` | `ph:<task_id>:<slot_idx>:done\|skip\|reset` — «✅ Готово», «⏭ Пропустить», «🗑 Переснять» (R75b) | slot_ui/photo (T40); регистрирует dialog |
| `sk` | `sk:<task_id>:<slot_idx>` — «⏭ Пропустить» | dialog (T11) |
| `kp` | `kp:<task_id>:<slot_idx>:<pass>` — «↩️ Оставить как было» при доработке; `<pass>` — целое, номер прохода из `dialog.pass` (время старта прохода в секундах, строго возрастает, `_next_pass`); кнопка срабатывает, только если `parts[3] == str(dlg["pass"])`; кнопка прошлого круга (после «Заново» или прежней доработки), другого прохода и старая 3-частная форма отвечают «Это уже неактуально» (R75b, T55) | dialog (T52) |
| `sub`, `rst` | `sub:<task_id>`, `rst:<task_id>` — «📤 Сдать», «↩️ Заново» | dialog (T11) |
| `pr` | `pr:<task_id>:acc\|redo\|disp`; `pr:<task_id>:cancel` — «✖️ Отмена» под запросом комментария | principal (T44) |
| `dp` | `dp:<task_id>:ok\|no`; `dp:<task_id>:cx` — «✖️ Отмена» под запросом причины отклонения | dispatcher (T45) |
| `dr` | `dr:<task_id>:executor\|caller` | dispatcher (T45) |
| `tv` | `tv:<ref>` — «Посмотреть» | dispatcher (T45) |

### Правила бота волн 2 и финальной (R32, R38–R39, R47, R53–R57, R63, R63a)

**Ожидания текста — единый механизм (R53, R54, R57).** Три вида: `abort_other` (причина «Другое», executor), `principal_comment` (комментарий к «Доработать»/«Оспорить», principal), `reject_reason` (причина отклонения черновика, dispatcher); документ `dialog` хранит одно ожидание на человека (`await`, раздел 8).
1. У каждого запроса есть кнопка «✖️ Отмена», `payload.until = clock.now() + 10 мин` (ISO; сравнение по `clock.now()`), одинаково у всех трёх видов.
2. Текст после `until` не считается ответом: ожидание снимается, текст уходит в `dialog.on_input(ctx)` (чтобы не потерять ответ на слот) — в том числе в `principal.py`. Снятая роль диспетчера посреди ожидания: текст тоже идёт в `dialog.on_input`, а не «Действие недоступно».
3. `dialog._begin` и любой старт или рестарт диалога (`start`, `start_redo`, `resume`) **сохраняют** чужое ожидание, как `_save`/`_forget`; сбрасывается только `abort_other` той же задачи, что стартует. Так доставленное уведомление `task.redo` не стирает комментарий принципала, начатый по другой кнопке.
4. `app.drop_wait` — единственный способ снять ожидание. Его зовут все «✖️ Отмена» (principal/executor/dispatcher), `/start` и любая другая команда перед своей обработкой. «Отменено» отвечаем только если ожидание действительно снято, иначе «Кнопка устарела».
5. `ctx.expect_text` из любого модуля заменяет ожидание целиком (ожидание одно). Старая «Отмена» из другого потока не оставляет новое ожидание живым: это чужая кнопка (см. «Кнопки и ожидание»), роутер сначала снимает текущее ожидание, и бот отвечает «Отменено». Ожидание живёт до `until`, до `/start` или любой команды, до кнопки не из своего потока и до окончательного решения.
6. **Кнопки и ожидание (R63, R63a).** Каждый вид ожидания объявляет свой поток через `app.wait_flow(kind, what=…, cancel=…, buttons={префикс: окончательные действия})`: `principal_comment` → `pr:` (окончательное `acc`), `abort_other` → `abr:` (окончательные — причины кнопкой `0..2`) и `abort:`, `reject_reason` → `dp:` (окончательное `ok`). Роутер `app.py` перед обработкой любой кнопки при живом ожидании зовёт `drop_wait`, кроме случая, когда `app.keeps_wait(wait, data)`: префикс принадлежит потоку этого вида, `data.split(':')[1] == payload.task_id` и последняя часть не окончательное действие. Значит, слоты (`ch:`/`ph:`/`ck:`/`sk:`), `sub:`/`rst:`, `my:`, предложения, кнопки другой задачи и окончательные решения (`pr:<id>:acc`, `dp:<id>:ok`, `abr:<id>:0..2`, `abort:<другая задача>`) сначала снимают ожидание. Направление ошибки безопасное: потерянная причина лучше, чем открытый спор или снятая задача. Снятый посреди ожидания принципал, как и диспетчер, — текст уходит в `dialog.on_input`. «Отменено» отвечают только если ожидание действительно снято (роутером или `drop_wait`), иначе «Кнопка устарела».
7. **Соглашение о кнопках.** Каждая кнопка потока ожидания несёт `task_id` на позиции `parts[1]`: `<prefix>:<task_id>[:…]`; от этого зависит `keeps_wait`. Новая кнопка такого потока обязана следовать формату.
8. Если диалог стартует или перезапускается (`start`, `start_redo`, `resume`), пока жив ожидающий текст другой роли, бот добавляет строку «Жду <что> по „<title>“ — ✖️ Отмена» с кнопкой отмены этого ожидания (`wait_flow.cancel`).

**Диалог.**
- Сводка «Проверьте ответы», карточка черновика (`task.pending`) и карточка спора подписывают слот `slot_ui.slot_label(slot) -> str` (R79, R79a, R79b; пишет T49, зовут T52 и T54): первая фраза `prompt` — до `.`, `?` или `!`, за которыми пробел или конец строки (точка в «1.5» не конец), не короче 3 и не длиннее 40 знаков (`LABEL_MIN`, `LABEL_LIMIT`); иначе `one_line(prompt, 40)`; пустой `prompt` — имя слота. Номер шага — «Шаг k. » без знаменателя (условные слоты не дают прыжков `[1/1]` → `[2/2]`). Префикс формирует только `slot_ui.header(task, idx)`; слот-модули зовут `header`, сами номер не пишут, их тесты текст префикса не проверяют (R38, R39). У чек-листа «Шаг k.» стоит только в вопросе слота (первый пункт), следующие пункты — «Пункт n/N: …» (R79).
- **Доработка (R75, R75b, R80).** Диалог берёт `executor_view["previous_result"]` при старте любым путём (`start`, `start_redo`, `resume`; старый документ без `prev` дополняется из вида в `_resolve`) и хранит в `dialog.prev`. Слоту с прежним ответом движок кладёт `task["previous"] = {value, text: "Было: <summary>", keep: [кнопка kp:<task>:<idx>:<pass>]}`; кнопка `kp` (регистрирует `dialog`) записывает копию прежнего значения в `answers` без новой проверки (её сделает `core.submit`) и идёт дальше. «↩️ Заново» (`rst`) и возврат к слоту после `bad_result` `prev` не трогают. Шапка доработки — `dialog.TEXT_REDO` «✏️ Заказчик просит доработать: <комментарий>» (комментарий вставляется как есть, без добавленной точки; точку по условию, `_sentence`, ставит только уведомление `notify.render_redo` для занятого исполнителя) и сразу под ней `TEXT_UNTIL` «⏰ Сдать до …»; `notify.render_redo` сам ничего не шлёт, когда диалог стартует (отдельное уведомление — только если человек занят другим заданием).
- **Диалог и `disputed` (R86).** `dialog._resolve` продолжает диалог только по `accepted`; для `submitted` — «Задание уже сдано», `disputed` — «Задание на рассмотрении у диспетчера», прочее — «Задание уже недоступно»; диалог очищается, ожидание остаётся.
- `dialog._slot_button` принимает кнопки слота из 3–5 частей (`ck:<task>:<idx>:<item>:y|n` — пять) (R47).
- Очистка диалога после `abort` (T43) и при `task.cancelled`/`timeout`/`expired` (T46) делается в собственной `store.tx`: `store.doc_get('dialog', executor_id)`, и если его `task_id` совпадает с задачей события — удалить или сбросить через `store.doc_put`; сам `hep/bot/dialog.py` для этого не меняют (R32).

**Уведомления.**
`task.redo`: диалог доработки стартует сразу (`dialog.start_redo`) и сам несёт комментарий и срок, рендерер возвращает `[]` (R80; R56 о порядке сообщений устарел). Занят другим заданием — одно сообщение с комментарием, сроком и «Вернитесь к доработке через /my». При доставке задача должна быть `accepted` у этого получателя, иначе `[]` (принципалу тоже — ему только правка карточки, R76); диспетчерская часть `task.disputed` шлётся, только пока задача ещё `disputed`.
- **Правка карточек (R76, R76a).** После успешной отправки (или пустого рендера) и до `mark_delivered` `notify._refresh_cards` правит карточки задачи в чате получателя по виду события: `task.cancelled|expired` — предложение у не бравших, присланное рассылкой `task.offered` («⛔ Отменено» / «⏰ Срок вышел»; у взявшего предложение молча забывается; предложения из `/start` и `/tasks` в реестр не попадают и остаются с кнопками); для «📥 Сдано» — «✅ Принято агентом|вами|автоматически», «✏️ Возвращено на доработку», «⚖️ Открыт спор» (карточка остаётся до решения спора), «⚖️ Спор решён в пользу исполнителя|заказчика», «⛔ Отменено», «⏰ Срок вышел»; черновик в `pending` — «✅ Одобрено», «⛔ Отклонено», «⛔ Отменено» / «⏰ Срок вышел» (R88; `/block` — «⛔ Отклонено: черновик заблокирован»); спор — «⚖️ Спор решён в пользу …». Кнопки диспетчера (`dp`, `dr`, `/resolve`) правят свою карточку сразу (`notify.close_pressed`, `close_cards`); кнопки принципала — `clear_buttons`, текст правит событие. Принципал по `task.redo|settled|disputed|refunded` **ничего не получает, кроме правки**. Сбой `edit_text`: `TelegramNetworkError` — WARNING, карточка остаётся в реестре без изменений (следующее событие задачи попробует снова); любая другая ошибка — WARNING, карточка забыта; доставка в обоих случаях идёт дальше. Длинный текст обрезается так, чтобы строка исхода осталась видна. Известное ограничение 0.0: предложения у тех, кто не взял задачу, остаются с кнопками, когда её взял другой (кнопка отвечает «Задание уже недоступно»; как R65, в 0.1).
- Рендерер `task.refunded` исполнителю: «⚖️ Спор по „<название>“ решён в пользу заказчика: <причина спора>. Награды не будет — хаатики вернулись заказчику» (R77). Карточка спора диспетчеру: `dispatcher.dispute_message(ctx, task)` + `dispute_photos(ctx, task)` (бриф, комментарии доработок из `history`, причина, результат по `slot_label` с расстоянием, фото альбомом).
- **Старт и кнопки (R81, R82).** Кнопки принципала проверяют лимит доработок и `work_by` **до** запроса текста. Карточка `task.pending` содержит слоты с вопросами и вариантами и строку «Название: …»; `template.created` не шлётся, если в том же шаге доставки получателю уже доставлена карточка `task.pending` той же версии (`template.created` разбирается в конце шага). В карточке шаблона `screened` называется «одобрен диспетчером».
- `task.refunded` «Спор закрыт» не шлётся тому диспетчеру, который сам решил спор (последний `history.actor` = получатель), остальным шлётся (R56). Для решения в пользу исполнителя такого сообщения нет — открытый вопрос M6 (раздел 8).
- `task.cancelled`/`task.expired` по невзятой задаче получают только те, кому `task.offered` доставлен (R35, R40), а у задачи, не дошедшей до `offered`, — диспетчеры с доставленным `task.pending`, им только правка карточки (R88); текст «⛔ Предложение „<title>“ отменено» / «закрыто: срок вышел», кроме отказавшихся (R72); само предложение правится (см. «Правка карточек»; прежняя фраза R35 об оставшихся кнопках устарела). Для адресата, нажавшего «Скрыть», получателей нет (R59).

### Слот в боте — `hep/bot/slot_ui/<type>.py`

```python
TYPE = "photo"
BUTTON_PREFIX = "ph"      # необязательно: префикс callback_data кнопок слота ('ch' — choice, 'ck' — checklist, 'ph' — photo)
def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None
    """Показать prompt с префиксом шага `header(task, idx)` («Шаг k. ») и кнопками. state — dialog['scratch'] этого слота (можно менять)."""
def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]
    """('stay', None) — ждём дальше (ответ человеку отправлен); ('done', value) — значение в форме result;
    ('skip', None) — пропуск необязательного. Неподходящий ввод → подсказка и ('stay', None)."""
def summary(slot: dict, value) -> str          # '3 фото', '4/4 ✅' или '3/4 ✅ · ❌ <пункт>', '📍 64 м от места', 'merged', начало текста…
# необязательные хуки (R75b): can_keep(state: dict) -> bool — «Оставить как было» ещё актуальна (checklist: пока нет новых отметок);
#                              on_keep(ctx, slot: dict, value) -> None — действие при «Оставить» (location убирает reply-клавиатуру)
```

**Экспорт модуля слота (контракт для T40–T42).** Модуль экспортирует `TYPE`, `ask`, `handle`, `summary` и, если у слота есть свои кнопки, необязательный `BUTTON_PREFIX`. **Модуль не регистрирует `@callback` для своего префикса**: это делает `dialog.py` (при загрузке слот-модулей `callback(BUTTON_PREFIX)`), иначе будет `ValueError: callback уже зарегистрирован`. Движок сам проверяет задание, фазу, индекс и тип слота, отсеивает устаревшие и чужие кнопки («Это уже неактуально») и передаёт нажатие в `handle(..., ev=InButton)`. Формат кнопки — `<prefix>:<task_id>:<slot_idx>[:…]`, `slot_idx` — номер среди активных слотов (`dialog['index']`). Значение проверяет движок (`slots.check_value`), поэтому модуль возвращает `('done', значение)` как есть и сам шлёт только подсказки о неверном типе ввода. Помощники в `slot_ui/__init__.py`: `header(task, idx)` («Шаг k. », без знаменателя; R38, R39), `skip_row(task, idx)` (кнопка `sk:<task_id>:<idx>` для любого необязательного слота), `one_line(text, limit)`, `slot_label(slot)` (R79a). В доработке (R75) `task["previous"]` — `{value, text, keep}` текущего слота (ключа нет вне доработки или без прежнего ответа): модуль дописывает `previous["text"]` и ряд `previous["keep"]`; фото слот-модуль засевает набор из `previous["value"]`. Фото-слот (R79): одно сообщение-счётчик на слот (`state["counter"]` — его `message_id`), на каждое фото — `ctx.adapter.edit_text`; правка не удалась или `message_id` нет — новое сообщение; на `max` — счётчик без кнопок, «Это максимум — N фото» и `('done', …)`. Кнопки `sk`, `sub`, `rst` и `ch` регистрирует `dialog.py` (R7).

`dialog.py` (T11): `start(ctx, task_id)`, `start_redo(ctx, task_id, comment)`, `on_input(ctx)`, `resume(ctx)`, реестр `SLOT_UI = {type: module}`; `on_input` проверяет значение ещё раз через `slots.check_value` перед записью в `answers`. Каждый ввод и кнопка перепроверяют задачу через `core.my_tasks` (только свои, R19).

### Безопасность и границы доверия

- **Диспетчеры и ники (R10).** `Config.dispatchers` смешивает идентификаторы чата (`tg<цифры>`) и ники. Вид адреса не смешивается: идентификатор чата исполнителя `tg<id>` сравнивается **только** с записями, подходящими под `^tg\d+$`; ник исполнителя — **только** с записями, под этот шаблон не подходящими; ник, сам подходящий под `^tg\d+$` (`@tg123`), ником не считается нигде — в `is_dispatcher`, `handle_is_dispatcher`, `dispatcher_ids`, `find_by_handle`, `route_to`, `eligible_executors`, `principal_recipient`, `app.is_principal`. Иначе пользователь с ником `tg123456` получил бы права владельца чата 123456.
- **Только личные чаты (R12).** `TelegramAdapter.parse_update` принимает сообщения, правки и нажатия кнопок только из чатов `chat.type == "private"`; группы и каналы игнорируются. Личность — числовой `from.id` (в личном чате равен `chat.id`; при расхождении апдейт отбрасывается). Исполнитель, диспетчер и принципал определяются по числовому идентификатору `tg<id>`; ник — только по правилу выше.
- **Граница диспетчера** — как в разделе 2: `hep.core.dispatch` импортирует только `hep/bot/`; в CLI и MCP его нет.

### MCP — `hep/mcp_tools/`

```python
@dataclass
class Tool:
    name: str; description: str; input_schema: dict
    handler: Callable[[sqlite3.Connection, dict, "ToolCtx"], "ToolResult"]
@dataclass
class ToolCtx:  agent_id: str; cfg: Config
@dataclass
class ToolResult: data: dict; images: list[tuple[bytes, str]] = field(default_factory=list)   # (bytes, mime)
TOOLS: list[Tool]                     # __init__.py собирает из human, tasks, templates, mandate по порядку
```

`Tool`, `ToolCtx`, `ToolResult` и `TOOLS` живут в `hep/mcp_tools/__init__.py`; модули-инструменты импортируют их оттуда (R6).

`mcp_server.py`: низкоуровневый `mcp.server.lowlevel.Server("humanendpoint", instructions=INSTRUCTIONS)` (`mcp>=2`: обработчики передаются в конструктор — `on_list_tools=`, `on_call_tool=`; R20); `list_tools` → `TOOLS`; `call_tool` → handler в отдельном потоке (`anyio.to_thread`) со своим соединением; неизвестные аргументы инструмента и неизвестное имя инструмента → `bad_input` (результат `isError`, не протокольная ошибка); `template` разбирает `mcp_tools.common.parse_template`: объект как есть, строка с `{` после пробелов — `json.loads`, иная строка — ссылка; строка, которая после пробелов начинается с `"{` или `"\"{` (двойная сериализация) → `bad_input` с подсказкой «template похоже закодирован в JSON дважды: передайте объект или строку JSON один раз» (R36); `HepError` → `CallToolResult(isError=True, content=[TextContent(json)])`; успех → `TextContent(json)` + `ImageContent` на каждую картинку. `agent_id = cfg.agent_id or 'mcp-agent'`.

**Правила MCP-слоя (R27, R36, R37, R42, R52).** `get_task` с `wait_seconds` (0–55) держит запрос и просыпается при смене `state` **или** `updated_at` (опрос раз в секунду, одиночный SELECT без транзакции), `include_photos` отдаёт настоящие фото через `core.task_photos` (до 12). `list_tasks`: `limit` 1..100 (по умолчанию 20), вне диапазона → `bad_input`; ядро принимает до 200 (R42). Списки в ответах — объект с ключом: `{"templates": [...]}`, `{"tasks": [...]}`; `find_templates.limit` вне 1..100 каталог зажимает. Инструмент `human` имеет `additionalProperties: false` в схеме. В наборе инструментов нет инструментов диспетчера (проверка «нет таких», а не «ровно четыре»).

### Консоль — `hep/cli/`

`python -m hep.cli <команда>`. `__main__.py` собирает подкоманды из модулей `hep/cli/commands/*.py`, у каждого `register(subparsers)`; обработчик печатает JSON (`ensure_ascii=False, indent=2`) или короткую таблицу, `HepError` → JSON ошибки в stderr и код выхода 1. `agent_id` консоли — `cfg.agent_id or 'console'` (R51). Команд диспетчера нет и не будет.
