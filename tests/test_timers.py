"""T22: ленивые таймеры — `timers.apply_due` и `timers.sweep` на замороженных часах.

Шаблон `walk`: accept_within 24 ч, complete_within 12 ч, review_within 12 ч, redo_limit 1. От создания T0:
`deadline_at` = T0+48, `work_by` = T0+36, `accept_by` = T0+24. Переходы делают `lifecycle`/`review`; здесь
проверяется, когда и какая функция вызвана, и что повторный вызов ничего не двигает (деньги, события).
"""
import json
from datetime import timedelta

import pytest

from hep import clock, haatpay, store
from hep.core import _task, executors, timers
from hep.core import get_task, submit, take
from tests.helpers import hep_env, init_db, make_task

WALK = "hep.demo/walk@0.0.1"
REVIEW = "hep.dev/review_merge@0.0.1"   # навык dev.review есть у tg1; результат для submit — REVIEW_RESULT
REVIEW_RESULT = {"decision": "merged", "merge_url": "https://x/1"}
MND = "mnd_demo"
PRINCIPAL = "principal:demo"
RESULT = {"impressions": "прежний результат"}


@pytest.fixture
def env(tmp_path, frozen_clock, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    for chat in (2, 3, 4):
        executors.register_executor(conn, chat_id=chat, username=f"u{chat}", name=f"Исполнитель {chat}")
    try:
        yield cfg, conn
    finally:
        conn.close()


def mk(conn, cfg, state="offered", **kw):
    return make_task(conn, template_ref=WALK, state=state, cfg=cfg, **kw)


def load(conn, tid):
    with store.tx(conn):
        return _task.load(conn, tid)


def apply(conn, tid):
    with store.tx(conn):
        return timers.apply_due(conn, tid)


def ledger(conn):
    return store.doc_get(conn, "mandate", MND)["ledger"]


def bal(conn, account=PRINCIPAL):
    return haatpay.balance(conn, account)


def kinds(conn, tid):
    """События задачи `task.*` (без проводок `pay.*`)."""
    return [r["kind"] for r in conn.execute(
        "SELECT kind FROM events WHERE task_id = ? AND kind LIKE 'task.%' ORDER BY id", (tid,))]


def event_data(conn, tid, kind):
    rows = conn.execute("SELECT data FROM events WHERE task_id = ? AND kind = ? ORDER BY id", (tid, kind)).fetchall()
    return [json.loads(r["data"]) for r in rows]


def recipients(conn, tid, kind):
    rows = conn.execute(
        "SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.task_id = ? AND e.kind = ? ORDER BY d.recipient", (tid, kind)).fetchall()
    return [r["recipient"] for r in rows]


def snapshot(conn):
    """Всё, что двигают таймеры: состояния задач, проводки, события, доставки, мандат."""
    return {
        "tasks": [tuple(r) for r in conn.execute("SELECT id, state, decided_by, updated_at FROM task ORDER BY id")],
        "entries": conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0],
        "events": conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "deliveries": conn.execute("SELECT COUNT(*) FROM event_delivery").fetchone()[0],
        "ledger": ledger(conn),
        "principal": bal(conn),
    }


# ---------- accept_by / deadline_at для невзятых ----------

def test_accept_by_expires_and_refunds(env):
    cfg, conn = env
    before = bal(conn)
    t = mk(conn, cfg)
    assert bal(conn) == before - 100 and ledger(conn)["reserved"] == 100
    clock.advance(timedelta(hours=24) - timedelta(seconds=1))
    assert apply(conn, t["id"]) == 0
    assert load(conn, t["id"])["state"] == "offered"
    clock.advance(timedelta(seconds=1))                         # ровно accept_by
    assert apply(conn, t["id"]) == 1
    task = load(conn, t["id"])
    assert task["state"] == "expired" and task["extra"]["refund"]["amount"] == 100
    assert bal(conn) == before and ledger(conn)["reserved"] == 0
    assert kinds(conn, t["id"]) == ["task.expired"]
    assert apply(conn, t["id"]) == 0                            # повтор — ничего


def test_pending_expires_at_deadline(env):
    """У `pending` нет `accept_by` (NULL — не срок): истекает по `deadline_at`."""
    cfg, conn = env
    t = mk(conn, cfg, state="pending")
    assert t["accept_by"] is None
    clock.advance(timedelta(hours=47))
    assert timers.sweep(conn) == 0
    clock.advance(timedelta(hours=1))
    assert timers.sweep(conn) == 1
    assert load(conn, t["id"])["state"] == "expired"
    assert ledger(conn)["reserved"] == 0


# ---------- complete_by ----------

def test_complete_by_reassigns_then_expires_after_two(env):
    cfg, conn = env
    t = mk(conn, cfg)
    tid = t["id"]
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)                 # T0, complete_by T0+12
    clock.advance(timedelta(hours=12))
    assert timers.sweep(conn) == 1
    task = load(conn, tid)
    assert task["state"] == "offered" and task["reassign_count"] == 1 and task["executor_id"] is None
    assert "tg2" in task["excluded"]
    assert event_data(conn, tid, "task.timeout") == [{"outcome": "requeued"}]
    assert recipients(conn, tid, "task.timeout") == ["tg2"]

    take(conn, executor_id="tg3", task_id=tid, cfg=cfg)                 # T0+12, complete_by T0+24
    clock.advance(timedelta(hours=12))
    assert timers.sweep(conn) == 1
    task = load(conn, tid)
    assert task["state"] == "offered" and task["reassign_count"] == 2

    take(conn, executor_id="tg4", task_id=tid, cfg=cfg)                 # T0+24, complete_by = work_by T0+36
    assert load(conn, tid)["complete_by"] == load(conn, tid)["work_by"]
    clock.advance(timedelta(hours=12))
    assert timers.sweep(conn) == 1
    task = load(conn, tid)
    assert task["state"] == "expired"
    assert [a["executor_id"] for a in task["aborts"]] == ["tg2", "tg3", "tg4"]
    assert ledger(conn)["reserved"] == 0
    assert event_data(conn, tid, "task.timeout")[-1] == {"outcome": "closed"}
    assert recipients(conn, tid, "task.expired") == []                  # R46(a): задачу брали
    assert timers.sweep(conn) == 0


def test_routed_timeout_expires_immediately(env):
    cfg, conn = env
    t = mk(conn, cfg, route_to="@u2")
    take(conn, executor_id="tg2", task_id=t["id"], cfg=cfg)
    clock.advance(timedelta(hours=12))
    assert timers.sweep(conn) == 1
    task = load(conn, t["id"])
    assert task["state"] == "expired" and task["reassign_count"] == 0
    assert event_data(conn, t["id"], "task.timeout") == [{"outcome": "closed"}]
    assert "task.offered" not in kinds(conn, t["id"])
    assert ledger(conn)["reserved"] == 0


def test_timeout_during_redo_returns_submitted(env):
    """R46(b): `complete_by` вышел во время доработки, `deadline_at` ещё нет → не автоприёмка, а правило 1
    протокола: обратно в `submitted` с прежним результатом, доработок больше нет, `review_by` заново."""
    cfg, conn = env
    t = mk(conn, cfg, state="accepted", executor_id="tg2", ever_submitted=1, redo_count=1, result=RESULT)
    entries = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    clock.advance(timedelta(hours=12))                                  # complete_by T0+12
    assert apply(conn, t["id"]) == 1
    task = load(conn, t["id"])
    assert task["state"] == "submitted" and task["decided_by"] is None
    assert task["result"] == RESULT and task["executor_id"] == "tg2"
    assert task["review_by"] == clock.iso(clock.now() + timedelta(hours=12))
    assert task["redo_count"] == 1                                      # redo_limit 1: доработок больше нет
    assert "payout" not in task["extra"]
    assert conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == entries   # денег не двигали
    assert ledger(conn)["reserved"] == 100
    assert event_data(conn, t["id"], "task.timeout") == [{"outcome": "returned"}]


def test_timeout_during_redo_emits_submitted_to_principal(tmp_path, frozen_clock, monkeypatch):
    """R87: таймаут доработки возвращает задачу в `submitted` и эмитит `task.submitted` принципалу (порядок:
    `task.submitted`, затем `task.timeout` исполнителю — оба в той же транзакции)."""
    cfg, conn = init_db(tmp_path, principal_tg="@boss")
    hep_env(monkeypatch, cfg)
    for chat, name in ((2, "u2"), (5, "boss")):
        executors.register_executor(conn, chat_id=chat, username=name, name=name)
    t = mk(conn, cfg, state="accepted", executor_id="tg2", ever_submitted=1, redo_count=1, result=RESULT)
    clock.advance(timedelta(hours=12))
    assert apply(conn, t["id"]) == 1
    assert kinds(conn, t["id"]) == ["task.submitted", "task.timeout"]
    assert recipients(conn, t["id"], "task.submitted") == ["tg5"]
    assert recipients(conn, t["id"], "task.timeout") == ["tg2"]
    assert load(conn, t["id"])["state"] == "submitted"


def test_redo_not_submitted_by_deadline_auto_settles(env):
    """R46(b): `accepted` с прежним результатом и `now >= deadline_at` (complete_by не задан) → `review.auto_settle`."""
    cfg, conn = env
    t = mk(conn, cfg, state="accepted", executor_id="tg2", ever_submitted=1, result=RESULT, complete_by=None)
    clock.advance(timedelta(hours=48) - timedelta(seconds=1))
    assert apply(conn, t["id"]) == 0
    clock.advance(timedelta(seconds=1))
    assert apply(conn, t["id"]) == 1
    task = load(conn, t["id"])
    assert task["state"] == "settled" and task["decided_by"] == "auto"
    assert task["extra"]["payout"]["gross"] == 100
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert "task.timeout" not in kinds(conn, t["id"])


def test_redo_lazy_after_deadline_settles_once(env):
    """Ленивый вызов уже после `deadline_at` (прошли и complete_by, и deadline): по порядку правил — timeout
    (обратно в submitted, review_by = deadline_at) и сразу автоприёмка. Выплата одна."""
    cfg, conn = env
    t = mk(conn, cfg, state="accepted", executor_id="tg2", ever_submitted=1, result=RESULT)
    clock.advance(timedelta(hours=50))
    assert apply(conn, t["id"]) == 1
    task = load(conn, t["id"])
    assert task["state"] == "settled" and task["decided_by"] == "auto"
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert len(event_data(conn, t["id"], "task.settled")) == 1
    assert apply(conn, t["id"]) == 0


# ---------- review_by ----------

def test_review_by_auto_settles_decided_by_auto(env):
    cfg, conn = env
    t = mk(conn, cfg, state="submitted", executor_id="tg2", ever_submitted=1, result=RESULT)
    executor_before = bal(conn, "executor:tg2")
    clock.advance(timedelta(hours=12) - timedelta(seconds=1))
    assert timers.sweep(conn) == 0
    clock.advance(timedelta(seconds=1))
    assert timers.sweep(conn) == 1
    task = load(conn, t["id"])
    assert task["state"] == "settled" and task["decided_by"] == "auto"
    payout = task["extra"]["payout"]
    assert payout["gross"] == 100 and payout["net"] + payout["fee"] == 100
    assert bal(conn, "executor:tg2") == executor_before + payout["net"]
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert event_data(conn, t["id"], "task.settled")[0]["decided_by"] == "auto"
    assert recipients(conn, t["id"], "task.settled") == ["tg2"]


def test_review_by_never_after_deadline(env):
    cfg, conn = env
    t = make_task(conn, template_ref=REVIEW, state="accepted", executor_id="tg1", complete_by=None, cfg=cfg)
    clock.advance(timedelta(hours=47))                                  # за час до deadline_at
    out = submit(conn, executor_id="tg1", task_id=t["id"], result=REVIEW_RESULT, cfg=cfg)
    assert out["state"] == "submitted"
    task = load(conn, t["id"])
    assert task["review_by"] == task["deadline_at"]
    assert clock.parse_iso(task["review_by"]) <= clock.parse_iso(task["deadline_at"])
    clock.advance(timedelta(hours=1))
    assert timers.sweep(conn) == 1
    task = load(conn, t["id"])
    assert task["state"] == "settled" and task["decided_by"] == "auto"


# ---------- accepted без сдачи ----------

def test_work_by_without_submit_expires(env):
    cfg, conn = env
    before = bal(conn)
    t = mk(conn, cfg, accept_by=clock.iso(clock.now() + timedelta(hours=36)))   # accept_by = work_by
    clock.advance(timedelta(hours=30))
    take(conn, executor_id="tg2", task_id=t["id"], cfg=cfg)            # complete_by = work_by T0+36
    clock.advance(timedelta(hours=6))
    assert timers.sweep(conn) == 1                                       # timeout → expired (R60): одна задача
    task = load(conn, t["id"])
    assert task["state"] == "expired" and task["executor_id"] is None
    assert bal(conn) == before and ledger(conn)["reserved"] == 0
    assert timers.sweep(conn) == 0


def test_accepted_without_result_expires_at_deadline(env):
    """Правило `accepted` + `deadline_at` без результата → `lifecycle.expire` (complete_by не задан)."""
    cfg, conn = env
    t = mk(conn, cfg, state="accepted", executor_id="tg2", complete_by=None)
    clock.advance(timedelta(hours=48))
    assert apply(conn, t["id"]) == 1
    task = load(conn, t["id"])
    assert task["state"] == "expired" and ledger(conn)["reserved"] == 0
    assert recipients(conn, t["id"], "task.expired") == ["tg2"]
    assert "task.timeout" not in kinds(conn, t["id"])


# ---------- disputed ----------

def test_dispute_unresolved_settles_for_executor(env):
    cfg, conn = env
    t = mk(conn, cfg, state="disputed", executor_id="tg2", ever_submitted=1, result=RESULT)
    clock.advance(timedelta(hours=47, minutes=59))
    assert timers.sweep(conn) == 0                                       # review_by прошёл, но спор ждёт deadline_at
    assert load(conn, t["id"])["state"] == "disputed"
    clock.advance(timedelta(minutes=1))
    assert timers.sweep(conn) == 1
    task = load(conn, t["id"])
    assert task["state"] == "settled" and task["decided_by"] == "auto"
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert recipients(conn, t["id"], "task.settled") == ["tg2"]


# ---------- ленивость, идемпотентность, мандат ----------

def test_lazy_on_get_task(env):
    cfg, conn = env
    t = mk(conn, cfg)
    clock.advance(timedelta(hours=24))
    view = get_task(conn, agent_id="test-agent", task_id=t["id"])
    assert view["state"] == "expired"
    assert load(conn, t["id"])["state"] == "expired"
    assert ledger(conn)["reserved"] == 0


def test_apply_due_unknown_or_closed_task_is_noop(env):
    cfg, conn = env
    assert apply(conn, "tsk_nope") == 0
    t = mk(conn, cfg, state="expired")
    clock.advance(timedelta(hours=100))
    before = snapshot(conn)
    assert apply(conn, t["id"]) == 0
    assert snapshot(conn) == before


def test_apply_due_outside_transaction_opens_its_own(env):
    cfg, conn = env
    t = mk(conn, cfg)
    clock.advance(timedelta(hours=24))
    assert timers.apply_due(conn, t["id"]) == 1
    assert not conn.in_transaction
    assert load(conn, t["id"])["state"] == "expired"


def test_sweep_idempotent(env):
    cfg, conn = env
    offered = mk(conn, cfg)
    submitted = mk(conn, cfg, state="submitted", executor_id="tg2", ever_submitted=1, result=RESULT)
    disputed = mk(conn, cfg, state="disputed", executor_id="tg3", ever_submitted=1, result=RESULT)
    fresh_clock = clock.now()
    clock.advance(timedelta(hours=40))
    fresh = mk(conn, cfg)                                               # создана в T0+40: accept_by T0+64 ещё не вышел
    clock.freeze(fresh_clock + timedelta(hours=48))
    assert timers.sweep(conn) == 3
    states = {tid: load(conn, tid)["state"] for tid in (offered["id"], submitted["id"], disputed["id"], fresh["id"])}
    assert states == {offered["id"]: "expired", submitted["id"]: "settled", disputed["id"]: "settled",
                      fresh["id"]: "offered"}
    before = snapshot(conn)
    assert timers.sweep(conn) == 0
    for tid in states:
        assert apply(conn, tid) == 0
    assert snapshot(conn) == before
    assert ledger(conn) == {"reserved": 100, "spent": 200}               # одна выплата на задачу


@pytest.mark.parametrize("closed", [{"status": "revoked"}, {"valid_until": "2026-11-01T00:00:00+00:00"}],
                         ids=["revoked", "expired"])
def test_revoked_mandate_does_not_block_timers(env, closed):
    cfg, conn = env
    before = bal(conn)
    offered = mk(conn, cfg)
    submitted = mk(conn, cfg, state="submitted", executor_id="tg2", ever_submitted=1, result=RESULT)
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        store.doc_put(conn, "mandate", MND, {**m, **closed})
    clock.advance(timedelta(hours=24))
    view = get_task(conn, agent_id="test-agent", task_id=offered["id"])
    assert view["state"] == "expired"
    assert timers.sweep(conn) == 1                                      # submitted: review_by T0+12 уже прошёл
    assert load(conn, submitted["id"])["decided_by"] == "auto"
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert bal(conn) == before - 100
    m = store.doc_get(conn, "mandate", MND)
    assert all(m[k] == v for k, v in closed.items())



def test_sweep_logs_and_skips_failing_task(env, monkeypatch, caplog):
    """R55: ошибка таймера одной задачи откатывает только её транзакцию и пишется в лог; sweep идёт дальше."""
    from hep.core import lifecycle

    cfg, conn = env
    first = mk(conn, cfg)
    second = mk(conn, cfg)
    bad, good = sorted([first["id"], second["id"]])                     # sweep идёт по id: падает первая
    real_expire = lifecycle.expire

    def expire(conn_, task, note, **kw):
        if task["id"] == bad:
            real_expire(conn_, task, note, **kw)                        # переход и возврат успели записаться…
            raise RuntimeError("boom")                                  # …и откатываются вместе с транзакцией
        return real_expire(conn_, task, note, **kw)

    monkeypatch.setattr(lifecycle, "expire", expire)
    clock.advance(timedelta(hours=24))
    with caplog.at_level("ERROR", logger="hep.timers"):
        assert timers.sweep(conn) == 1
    assert not conn.in_transaction
    assert load(conn, good)["state"] == "expired"
    task = load(conn, bad)
    assert task["state"] == "offered" and "refund" not in task["extra"]
    assert kinds(conn, bad) == []
    assert ledger(conn)["reserved"] == 100                              # вернулись деньги только второй
    assert any(bad in r.getMessage() and r.exc_info for r in caplog.records)


# ---------- T27 ----------

def test_work_by_timeout_closes_directly_r60(env):
    """R60: таймаут по `work_by` без сдачи — сразу `expired`, `task.timeout {outcome: closed}`, без
    промежуточного `offered` и без `task.offered`."""
    cfg, conn = env
    t = mk(conn, cfg, accept_by=clock.iso(clock.now() + timedelta(hours=36)))
    clock.advance(timedelta(hours=30))
    take(conn, executor_id="tg2", task_id=t["id"], cfg=cfg)            # complete_by = work_by T0+36
    clock.advance(timedelta(hours=6))
    assert timers.sweep(conn) == 1
    task = load(conn, t["id"])
    assert task["state"] == "expired" and task["reassign_count"] == 0
    # make_task событий не пишет: задача без task.offered до и после таймаута
    assert kinds(conn, t["id"]) == ["task.expired", "task.timeout"]
    assert event_data(conn, t["id"], "task.timeout") == [{"outcome": "closed"}]
    assert recipients(conn, t["id"], "task.timeout") == ["tg2"]
    assert recipients(conn, t["id"], "task.expired") == []


def test_sweep_inside_transaction_raises(env):
    cfg, conn = env
    with pytest.raises(RuntimeError):
        with store.tx(conn):
            timers.sweep(conn)


def test_apply_due_warns_when_steps_exhausted(env, monkeypatch, caplog):
    cfg, conn = env
    t = mk(conn, cfg)
    monkeypatch.setattr(timers, "_step", lambda conn, task, now: True)
    with caplog.at_level("WARNING", logger="hep.timers"):
        assert apply(conn, t["id"]) == 1
    assert any(t["id"] in r.getMessage() and r.levelname == "WARNING" for r in caplog.records)


# ---------- R84: review_by после redo ----------

def test_redo_clears_review_by_and_timeout_sets_it_again(env):
    """После `redo` у `accepted` нет `review_by` (R84): sweep её не трогает; `complete_by` вышел →
    обратно в `submitted` с новым `review_by` (правило 1 протокола), и только он закрывает автоприёмкой."""
    from hep.core import review_task
    cfg, conn = env
    t = mk(conn, cfg, state="submitted", executor_id="tg2", ever_submitted=1, result=RESULT)
    assert t["review_by"] is not None
    review_task(conn, task_id=t["id"], decision="redo", comment="поправьте", actor="agent",
                actor_id="agent-1", mandate_id=MND, cfg=cfg)
    task = load(conn, t["id"])
    assert task["state"] == "accepted" and task["review_by"] is None
    clock.advance(timedelta(hours=11))
    assert timers.sweep(conn) == 0 and load(conn, t["id"])["review_by"] is None
    clock.advance(timedelta(hours=1))                                   # complete_by
    assert timers.sweep(conn) == 1
    task = load(conn, t["id"])
    assert task["state"] == "submitted" and task["review_by"] == clock.iso(clock.now() + timedelta(hours=12))
