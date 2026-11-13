"""Тесты hep/store.py (T02): схема, транзакции, doc, события и доставка."""
import re
import sqlite3
import threading
from pathlib import Path

import pytest

from hep import store

CONTRACTS = Path(__file__).resolve().parent.parent / "docs" / "plan" / "contracts.md"
TABLES = {"meta", "template", "template_version", "task", "doc", "entries", "events", "event_delivery"}
INDEXES = {
    "ix_tv_hash", "ix_task_accept", "ix_task_complete", "ix_task_review", "ix_task_deadline",
    "ix_task_mandate", "ix_task_executor", "ix_entries_account", "ix_delivery_pending",
}


def _task_row(task_id, mandate_id="m1", key="k1"):
    return dict(
        id=task_id, state="pending", mandate_id=mandate_id, principal_id="p", agent_id="a",
        template_ref="hep.demo/walk@0.0.1", reward=10, deal_id="d_" + task_id, idempotency_key=key,
        request_hash="h", created_at="2026-11-13T09:00:00+00:00", deadline_at="x", work_by="x",
        rendered="{}", terms="{}", updated_at="2026-11-13T09:00:00+00:00",
    )


def _insert_task(conn, **kw):
    row = _task_row(**kw)
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO task ({cols}) VALUES ({marks})", list(row.values()))


def _schema(conn):
    """{таблица: [(name, type, notnull, default, pk)]} и множество индексов."""
    tables = {}
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        tables[name] = [tuple(r)[1:6] for r in conn.execute(f"PRAGMA table_info({name})")]
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")}
    return tables, idx


def test_connect_creates_schema_and_wal(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert TABLES <= names
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert conn.row_factory is sqlite3.Row
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert INDEXES <= idx


def test_ddl_matches_contract(conn):
    """Схема совпадает с блоком ```sql в contracts.md §4 по таблицам, колонкам, индексам."""
    text = CONTRACTS.read_text(encoding="utf-8")
    block = re.search(r"### DDL \(дословно\)\s+```sql\n(.*?)```", text, re.S).group(1)
    ref = sqlite3.connect(":memory:")
    ref.executescript(block)
    assert _schema(conn) == _schema(ref)


def test_connect_creates_directory_and_is_idempotent(tmp_path):
    path = tmp_path / "deep" / "dir" / "hep.sqlite3"
    c1 = store.connect(path)
    salt = store.meta_get(c1, "alias_salt")
    assert salt and re.fullmatch(r"[0-9a-f]{16}", salt)
    c1.close()
    c2 = store.connect(path)  # повторный connect: DDL идемпотентен, соль не меняется
    assert store.meta_get(c2, "alias_salt") == salt
    c2.close()


def test_connect_default_path_from_config(cfg):
    c = store.connect()
    try:
        assert cfg.db_path.exists()
    finally:
        c.close()


def test_tx_commit(conn):
    with store.tx(conn):
        store.meta_set(conn, "k", "v")
        assert conn.in_transaction
    assert not conn.in_transaction
    assert store.meta_get(conn, "k") == "v"


def test_tx_rollback_on_error(conn):
    with pytest.raises(RuntimeError, match="boom"):
        with store.tx(conn):
            store.meta_set(conn, "k", "v")
            raise RuntimeError("boom")
    assert not conn.in_transaction
    assert store.meta_get(conn, "k") is None
    with store.tx(conn):  # соединение пригодно после отката, глубина сброшена
        store.meta_set(conn, "k", "v2")
    assert store.meta_get(conn, "k") == "v2"


def test_nested_tx_single_transaction(conn):
    with pytest.raises(RuntimeError):
        with store.tx(conn):
            store.meta_set(conn, "outer", "1")
            with store.tx(conn):
                store.meta_set(conn, "inner", "1")
                assert conn.in_transaction
            assert conn.in_transaction  # внутренний выход не закоммитил
            raise RuntimeError("fail outer")
    assert store.meta_get(conn, "outer") is None
    assert store.meta_get(conn, "inner") is None


def test_nested_tx_inner_error_rolls_back_all(conn):
    with pytest.raises(ValueError):
        with store.tx(conn):
            store.meta_set(conn, "outer", "1")
            with store.tx(conn):
                store.meta_set(conn, "inner", "1")
                raise ValueError("inner")
    assert store.meta_get(conn, "outer") is None
    assert store.meta_get(conn, "inner") is None


def test_nested_tx_commits_once(conn):
    with store.tx(conn):
        with store.tx(conn):
            store.meta_set(conn, "a", "1")
        store.meta_set(conn, "b", "2")
    assert not conn.in_transaction
    assert store.meta_get(conn, "a") == "1" and store.meta_get(conn, "b") == "2"


def test_tx_depth_is_per_connection(cfg, conn):
    other = store.connect(cfg.db_path)
    try:
        with store.tx(conn):
            # у второго соединения своя глубина: его tx начнёт собственную транзакцию
            assert not other.in_transaction
        with store.tx(other):
            assert other.in_transaction and not conn.in_transaction
    finally:
        other.close()


def test_unique_idempotency(conn):
    _insert_task(conn, task_id="tsk_1", mandate_id="m1", key="same")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_task(conn, task_id="tsk_2", mandate_id="m1", key="same")
    _insert_task(conn, task_id="tsk_3", mandate_id="m2", key="same")  # другой мандат — можно


def test_new_id_format():
    a, b = store.new_id("tsk"), store.new_id("tsk")
    assert re.fullmatch(r"tsk_[0-9a-f]{10}", a)
    assert a != b


def test_dumps_loads():
    assert store.dumps({"b": "Привет", "a": 1}) == '{"a": 1, "b": "Привет"}'
    assert store.loads(None) is None
    assert store.loads('{"a": [1, 2]}') == {"a": [1, 2]}


def test_meta_roundtrip(conn):
    assert store.meta_get(conn, "nope") is None
    assert store.meta_get(conn, "nope", "dflt") == "dflt"
    store.meta_set(conn, "k", "1")
    store.meta_set(conn, "k", "2")  # upsert
    assert store.meta_get(conn, "k") == "2"


def test_doc_roundtrip_unicode(conn):
    data = {"name": "Андрей", "skills": ["dev.qa"], "n": 3}
    store.doc_put(conn, "executor", "tg1", data)
    assert store.doc_get(conn, "executor", "tg1") == data
    raw = conn.execute("SELECT data FROM doc WHERE kind='executor' AND id='tg1'").fetchone()[0]
    assert "Андрей" in raw  # кириллица хранится как есть, без \u-экранов
    assert store.doc_get(conn, "executor", "missing") is None


def test_doc_put_upserts_and_list(conn):
    store.doc_put(conn, "executor", "tg2", {"v": 1})
    store.doc_put(conn, "executor", "tg1", {"v": 1})
    store.doc_put(conn, "executor", "tg2", {"v": 2})
    store.doc_put(conn, "mandate", "m", {"x": 1})
    assert store.doc_get(conn, "executor", "tg2") == {"v": 2}
    assert store.doc_list(conn, "executor") == [{"v": 1}, {"v": 2}]  # по id
    assert store.doc_list(conn, "nothing") == []


def test_event_fanout_and_delivery(conn, frozen_clock):
    with store.tx(conn):
        eid = store.event_insert(conn, "task.offered", "tsk_1", {"a": "б"}, ["tg1", "tg2", "tg3"])
    assert isinstance(eid, int)
    pend = store.pending_deliveries(conn)
    assert [(p["event_id"], p["recipient"]) for p in pend] == [(eid, "tg1"), (eid, "tg2"), (eid, "tg3")]
    assert pend[0]["kind"] == "task.offered" and pend[0]["task_id"] == "tsk_1"
    assert pend[0]["data"] == {"a": "б"}
    assert pend[0]["created_at"] == "2026-11-13T09:00:00+00:00"
    store.mark_delivered(conn, eid, "tg2")
    assert [p["recipient"] for p in store.pending_deliveries(conn)] == ["tg1", "tg3"]
    stamp = conn.execute("SELECT delivered_at FROM event_delivery WHERE recipient='tg2'").fetchone()[0]
    assert stamp == "2026-11-13T09:00:00+00:00"
    store.mark_delivered(conn, eid, "tg2")  # повтор не меняет метку и не падает
    assert len(store.pending_deliveries(conn)) == 2


def test_event_duplicate_recipient_ok(conn):
    eid = store.event_insert(conn, "task.offered", "tsk_1", {}, ["tg1", "tg1", "tg2", "tg1"])
    assert len(store.pending_deliveries(conn)) == 2
    assert conn.execute("SELECT COUNT(*) FROM events WHERE id=?", (eid,)).fetchone()[0] == 1


def test_event_no_recipients_and_no_task(conn):
    eid = store.event_insert(conn, "pay.deal.opened", None, {"x": 1}, [])
    assert conn.execute("SELECT COUNT(*) FROM events WHERE id=?", (eid,)).fetchone()[0] == 1
    assert store.pending_deliveries(conn) == []


def test_pending_deliveries_order_and_limit(conn):
    e1 = store.event_insert(conn, "k", None, {}, ["tg2", "tg1"])
    e2 = store.event_insert(conn, "k", None, {}, ["tg1"])
    assert e2 > e1
    got = [(p["event_id"], p["recipient"]) for p in store.pending_deliveries(conn)]
    assert got == [(e1, "tg1"), (e1, "tg2"), (e2, "tg1")]
    assert len(store.pending_deliveries(conn, limit=2)) == 2


def test_two_connections_see_same_db(cfg, conn):
    other = store.connect(cfg.db_path)
    try:
        store.doc_put(conn, "executor", "tg1", {"name": "Иван"})
        assert store.doc_get(other, "executor", "tg1") == {"name": "Иван"}
        with store.tx(other):
            store.meta_set(other, "k", "v")
        assert store.meta_get(conn, "k") == "v"
        assert store.meta_get(other, "alias_salt") == store.meta_get(conn, "alias_salt")
    finally:
        other.close()


def test_connection_usable_from_other_thread(conn):
    """check_same_thread=False: MCP отдаёт соединение рабочему потоку."""
    out = []
    t = threading.Thread(target=lambda: out.append(store.meta_get(conn, "alias_salt")))
    t.start()
    t.join()
    assert out and out[0]
