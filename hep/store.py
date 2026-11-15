"""SQLite: DDL, соединение, транзакции, doc, события и доставка, id (T02).

Низкоуровневые функции этого модуля (всё, кроме `tx`) транзакцию не открывают:
их зовут внутри `with tx(conn):` публичные функции `hep.core.*`
(contracts.md §2). Три процесса (MCP, бот, консоль) общаются только через эту базу.
"""
import json
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from hep import clock

DDL = """\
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
  route_to        TEXT,                  -- как передал агент: '@user' или 'tg123'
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
  terms           TEXT NOT NULL,                -- JSON {risk, evidence, skills, offered_to, lenient, net_to_executor}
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
  kind TEXT NOT NULL,   -- mandate, executor, dialog, deal, payment, payout, refund, idem, cards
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
"""


class _Conn(sqlite3.Connection):
    """Соединение со счётчиком глубины `tx` (у sqlite3.Connection нет __dict__ без подкласса)."""

    _tx_depth = 0


def connect(path=None) -> sqlite3.Connection:
    """path по умолчанию — load_config().db_path; создаёт каталог; isolation_level=None;
    row_factory=sqlite3.Row; busy_timeout 5000; применяет DDL (идемпотентно)."""
    if path is None:
        from hep.config import load_config

        path = load_config().db_path
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False, factory=_Conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")  # до DDL: переключение в WAL тоже берёт блокировку
    conn.executescript(DDL)
    with tx(conn):
        # OR IGNORE: два процесса, стартующие вместе, получат одну и ту же соль
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('alias_salt', ?)", (secrets.token_hex(8),)
        )
    return conn


@contextmanager
def tx(conn):
    """BEGIN IMMEDIATE … COMMIT / ROLLBACK при исключении. Вложенный вызов — без новой транзакции.

    Вложенный `tx` отдельной точки отката не создаёт: ошибка во внутреннем блоке, пойманная
    внешним кодом внутри внешнего блока, транзакцию не откатывает — откат только при выходе
    исключения из внешнего блока."""
    if conn._tx_depth > 0:
        conn._tx_depth += 1
        try:
            yield conn
        finally:
            conn._tx_depth -= 1
        return
    conn.execute("BEGIN IMMEDIATE")
    conn._tx_depth = 1
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn._tx_depth = 0


def new_id(prefix: str) -> str:
    """f"{prefix}_{secrets.token_hex(5)}" → 'tsk_3f2a9c1b0d'."""
    return f"{prefix}_{secrets.token_hex(5)}"


def dumps(obj) -> str:
    """json.dumps(obj, ensure_ascii=False, sort_keys=True)."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def loads(s: str | None):
    return None if s is None else json.loads(s)


def meta_get(conn, key, default=None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def meta_set(conn, key, value) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def doc_get(conn, kind, id) -> dict | None:
    row = conn.execute("SELECT data FROM doc WHERE kind = ? AND id = ?", (kind, id)).fetchone()
    return loads(row["data"]) if row else None


def doc_put(conn, kind, id, data: dict) -> None:
    """Upsert."""
    conn.execute(
        "INSERT INTO doc (kind, id, data) VALUES (?, ?, ?) ON CONFLICT(kind, id) DO UPDATE SET data = excluded.data",
        (kind, id, dumps(data)),
    )


def doc_list(conn, kind) -> list[dict]:
    """Все документы вида, по id."""
    return [loads(r["data"]) for r in conn.execute("SELECT data FROM doc WHERE kind = ? ORDER BY id", (kind,))]


def event_insert(conn, kind, task_id, data: dict, recipients: list[str]) -> int:
    """Вставка в events + по строке event_delivery на каждого получателя (без дублей). Возвращает id."""
    cur = conn.execute(
        "INSERT INTO events (kind, task_id, data, created_at) VALUES (?, ?, ?, ?)",
        (kind, task_id, dumps({} if data is None else data), clock.iso(clock.now())),
    )
    event_id = cur.lastrowid
    for recipient in dict.fromkeys(recipients or ()):
        conn.execute(
            "INSERT OR IGNORE INTO event_delivery (event_id, recipient) VALUES (?, ?)", (event_id, recipient)
        )
    return event_id


def pending_deliveries(conn, limit=100) -> list[dict]:
    """[{event_id, recipient, kind, task_id, data, created_at}] где delivered_at IS NULL, по event_id."""
    rows = conn.execute(
        "SELECT d.event_id, d.recipient, e.kind, e.task_id, e.data, e.created_at "
        "FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE d.delivered_at IS NULL ORDER BY d.event_id, d.recipient LIMIT ?",
        (limit,),
    )
    return [
        {
            "event_id": r["event_id"],
            "recipient": r["recipient"],
            "kind": r["kind"],
            "task_id": r["task_id"],
            "data": loads(r["data"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def mark_delivered(conn, event_id, recipient) -> None:
    conn.execute(
        "UPDATE event_delivery SET delivered_at = ? WHERE event_id = ? AND recipient = ? AND delivered_at IS NULL",
        (clock.iso(clock.now()), event_id, recipient),
    )
