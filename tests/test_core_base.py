"""Тесты основы ядра (T06): задача, сроки, исполнители, мандат, события, закрытие с деньгами.

Предусловия строятся прямыми записями в базу (`doc`, `task`) и вызовами haatpay/T06-модулей;
функций чужих задач (human, take, submit, accept) здесь нет.
"""
import random
from datetime import datetime, timedelta

import pytest

from hep import clock, haatpay, store
from hep.config import Config
from hep.core import _task, deadlines, events, executors, mandate, timers
from hep.errors import HepError

MND = "mnd_t"
SLA = {"accept_within": "PT12H", "complete_within": "PT24H", "review_within": "PT12H"}


# ---------- помощники ----------

def put_mandate(conn, **over):
    m = {
        "id": MND,
        "principal": {"id": "demo", "name": "Демо-принципал", "kind": "individual", "telegram": None},
        "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
        "status": "active", "ledger": {"reserved": 0, "spent": 0},
    }
    m.update(over)
    store.doc_put(conn, "mandate", m["id"], m)
    return m


def fund(conn, amount=1000, account="principal:demo"):
    with store.tx(conn):
        haatpay.mint(conn, account, amount, "старт")


def reg(conn, chat_id, username=None, name="Имя"):
    return executors.register_executor(conn, chat_id=chat_id, username=username, name=name)


def make_task(conn, task_id, *, state="submitted", reward=100, executor_id="tg1", mandate_id=MND,
              route_to=None, excluded=(), terms=None, paid=True):
    """Строка task прямой записью + настоящая сделка и резерв мандата."""
    created = clock.now()
    dl = deadlines.initial(created, SLA)
    deal_id = "deal_none"
    with store.tx(conn):
        if paid:
            deal = haatpay.create_payment(
                conn, payer="principal:demo", amount=reward, description=f"Задача ({task_id})",
                metadata={"task_id": task_id}, idem_key=f"pay:{task_id}",
            )
            deal_id = deal["id"]
            mandate.reserve(conn, mandate_id, reward)
        task = {
            "id": task_id, "state": state, "mandate_id": mandate_id, "principal_id": "demo",
            "agent_id": "agent-1", "template_ref": "hep.demo/walk@0.0.1", "executor_id": executor_id,
            "route_to": route_to, "parent_task": None, "reward": reward, "deal_id": deal_id,
            "idempotency_key": f"k-{task_id}", "request_hash": "h",
            "created_at": clock.iso(created), "offered_at": clock.iso(created),
            "deadline_at": clock.iso(dl["deadline_at"]), "work_by": clock.iso(dl["work_by"]),
            "input": {}, "rendered": {"brief": "Прогулка", "items": {}, "near": {}},
            "terms": terms if terms is not None else {"skills": []},
            "excluded": list(excluded),
        }
        _task.save(conn, task)
    return _task.load(conn, task_id)


def ledger(conn):
    return store.doc_get(conn, "mandate", MND)["ledger"]


def deliveries(conn, kind):
    rows = conn.execute(
        "SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id WHERE e.kind = ? "
        "ORDER BY d.recipient", (kind,),
    ).fetchall()
    return [r["recipient"] for r in rows]


# ---------- _task ----------

def test_load_save_roundtrip(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    t = make_task(conn, "t1", state="offered", executor_id=None)
    assert t["history"] == [] and t["extra"] == {} and t["excluded"] == []
    assert t["input"] == {} and t["result"] is None and t["terms"] == {"skills": []}
    assert t["rendered"]["brief"] == "Прогулка"
    t["result"] = {"s": "ответ"}
    t["extra"] = {"last_comment": "ок"}
    t["ever_submitted"] = 1
    with store.tx(conn):
        _task.save(conn, t)
    again = _task.load(conn, "t1")
    assert again["result"] == {"s": "ответ"} and again["extra"] == {"last_comment": "ок"}
    assert again["ever_submitted"] == 1
    assert _task.load(conn, "нет") is None


def test_save_coerces_datetimes_to_iso(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    t = make_task(conn, "t1", state="offered", executor_id=None)
    t["accept_by"] = clock.now() + timedelta(hours=3)          # datetime от deadlines.accept_by
    with store.tx(conn):
        _task.save(conn, t)
    assert _task.load(conn, "t1")["accept_by"] == "2026-11-13T12:00:00+00:00"


def test_load_for_mandate(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered", executor_id=None)
    assert _task.load_for_mandate(conn, "t1", MND)["id"] == "t1"
    for task_id, mnd in (("t1", "mnd_other"), ("нет", MND)):
        with pytest.raises(HepError) as ei:
            _task.load_for_mandate(conn, task_id, mnd)
        assert ei.value.code == "task_not_found"


def test_transition_conditional(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered", executor_id=None)
    first, stale = _task.load(conn, "t1"), _task.load(conn, "t1")
    with store.tx(conn):
        out = _task.transition(conn, first, "accepted", actor="tg1", note="взял", expect="offered")
    assert out["state"] == "accepted"
    assert out["history"][-1] == {"state": "accepted", "at": "2026-11-13T09:00:00+00:00", "actor": "tg1", "note": "взял"}
    # второй переход из того же состояния (устаревшая копия) — недоступно, ничего не меняется
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.transition(conn, stale, "accepted", actor="tg2", expect="offered")
    assert ei.value.code == "task_unavailable"
    row = _task.load(conn, "t1")
    assert row["state"] == "accepted" and len(row["history"]) == 1
    assert stale["state"] == "offered" and stale["history"] == []   # неудача копию не портит
    # переход пополняет историю
    with store.tx(conn):
        _task.transition(conn, row, "submitted", actor="tg1")
    assert [h["state"] for h in _task.load(conn, "t1")["history"]] == ["accepted", "submitted"]


def test_transition_expect_defaults_to_loaded_state_and_tuple(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered", executor_id=None)
    t = _task.load(conn, "t1")
    with store.tx(conn):
        _task.transition(conn, t, "accepted", actor="a")          # expect=None → state загруженной копии
    t2 = _task.load(conn, "t1")
    t2["state"] = "offered"                                         # копия «соврала» про состояние
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.transition(conn, t2, "submitted", actor="a")
    assert ei.value.code == "task_unavailable"
    with store.tx(conn):
        _task.transition(conn, _task.load(conn, "t1"), "submitted", actor="a", expect=("offered", "accepted"))
    assert _task.load(conn, "t1")["state"] == "submitted"


def test_transition_persists_caller_edits_and_requires_tx(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered", executor_id=None)
    t = _task.load(conn, "t1")
    t["executor_id"] = "tg7"
    t["complete_by"] = "2026-11-14T09:00:00+00:00"
    with pytest.raises(RuntimeError):
        _task.transition(conn, t, "accepted", actor="a")          # вне транзакции нельзя
    assert _task.load(conn, "t1")["state"] == "offered"
    with store.tx(conn):
        _task.transition(conn, t, "accepted", actor="tg7")
    row = _task.load(conn, "t1")
    assert row["executor_id"] == "tg7" and row["complete_by"] == "2026-11-14T09:00:00+00:00"


@pytest.mark.parametrize("state", sorted(_task.TERMINAL))
def test_transition_out_of_terminal_state_refused(conn, frozen_clock, state):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state=state, paid=False)
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.transition(conn, _task.load(conn, "t1"), "offered", actor="a")
    assert ei.value.code == "task_unavailable"
    assert _task.load(conn, "t1")["state"] == state


def test_finish_payout_and_refund(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    reg(conn, 1, "worker")
    make_task(conn, "t1", state="submitted", reward=100)
    make_task(conn, "t2", state="offered", reward=60, executor_id=None)
    assert ledger(conn) == {"reserved": 160, "spent": 0}
    assert haatpay.balance(conn, "principal:demo") == 840

    with store.tx(conn):
        out = _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="agent", actor="agent-1", cfg=cfg)
    assert out["state"] == "settled" and out["decided_by"] == "agent"
    assert out["extra"]["payout"]["net"] == 90 and out["extra"]["payout"]["fee"] == 10
    assert haatpay.balance(conn, "executor:tg1") == 90
    assert haatpay.balance(conn, haatpay.FEE_ACCOUNT) == 10
    assert ledger(conn) == {"reserved": 60, "spent": 100}
    saved = _task.load(conn, "t1")
    assert saved["state"] == "settled" and saved["decided_by"] == "agent"
    assert saved["history"][-1]["state"] == "settled" and saved["history"][-1]["actor"] == "agent-1"
    assert deliveries(conn, "task.settled") == ["tg1"]
    ev = [e for e in store.pending_deliveries(conn) if e["kind"] == "task.settled"][0]
    assert ev["data"] == {"net": 90, "fee": 10, "decided_by": "agent"} and ev["task_id"] == "t1"

    with store.tx(conn):
        out = _task.finish_refund(conn, _task.load(conn, "t2"), to="expired", actor="timer", note="никто не взял")
    assert out["state"] == "expired"
    assert haatpay.balance(conn, "principal:demo") == 900            # 1000 − 100 выплачено
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert _task.load(conn, "t2")["state"] == "expired"
    assert store.doc_get(conn, "deal", _task.load(conn, "t2")["deal_id"])["status"] == "closed"
    assert haatpay.audit(conn)["ok"] is True


def test_finish_payout_second_call_cannot_pay_twice(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="submitted")
    stale = _task.load(conn, "t1")
    with store.tx(conn):
        _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="auto", actor="timer", cfg=cfg)
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_payout(conn, stale, decided_by="agent", actor="agent-1", cfg=cfg)
    assert ei.value.code == "task_unavailable"
    assert haatpay.balance(conn, "executor:tg1") == 90
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    assert haatpay.audit(conn)["ok"]


def test_save_never_changes_state_of_existing_task(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered", executor_id=None, reward=10)
    stale = _task.load(conn, "t1")
    with store.tx(conn):
        _task.transition(conn, _task.load(conn, "t1"), "cancelled", actor="a", expect="offered")
    stale["extra"] = {"last_comment": "правка не про состояние"}
    with store.tx(conn):
        _task.save(conn, stale)                                              # устаревшая копия: state='offered'
    row = _task.load(conn, "t1")
    assert row["state"] == "cancelled"                                       # состояние меняет только transition
    assert row["extra"] == {"last_comment": "правка не про состояние"}      # остальные поля save пишет
    # новая строка получает начальное состояние из словаря
    fresh = dict(row, id="t_new", idempotency_key="k-new", state="pending", history=[])
    with store.tx(conn):
        _task.save(conn, fresh)
    assert _task.load(conn, "t_new")["state"] == "pending"


def test_stale_save_cannot_reopen_task_for_double_settle(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="submitted", reward=100)
    make_task(conn, "t2", state="offered", reward=60, executor_id=None)       # чужой открытый резерв
    stale = _task.load(conn, "t1")
    with store.tx(conn):
        _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="agent", actor="a", cfg=cfg)
    assert ledger(conn) == {"reserved": 60, "spent": 100}
    with store.tx(conn):
        _task.save(conn, stale)                                              # state='submitted' в копии
    assert _task.load(conn, "t1")["state"] == "settled"
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_payout(conn, stale, decided_by="agent", actor="a", cfg=cfg)
    assert ei.value.code == "task_unavailable"
    assert ledger(conn) == {"reserved": 60, "spent": 100}                    # spent не удвоен, резерв t2 цел
    assert haatpay.balance(conn, "executor:tg1") == 90
    assert haatpay.audit(conn)["ok"]


def test_finish_payout_wrong_state_moves_no_money(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="accepted")
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="agent", actor="a", cfg=cfg)
    assert ei.value.code == "task_unavailable"
    assert haatpay.balance(conn, "executor:tg1") == 0 and haatpay.balance(conn, "principal:demo") == 900
    assert ledger(conn) == {"reserved": 100, "spent": 0}


def test_finish_payout_disputed_allowed_and_bad_decider(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="disputed")
    with pytest.raises(ValueError):
        with store.tx(conn):
            _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="nobody", actor="a", cfg=cfg)
    with store.tx(conn):
        out = _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="dispatcher", actor="tg9", cfg=cfg)
    assert out["state"] == "settled" and out["decided_by"] == "dispatcher"


def test_finish_payout_without_executor_is_bad_state(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="submitted", executor_id=None)
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="agent", actor="a", cfg=cfg)
    assert ei.value.code == "bad_state"
    assert _task.load(conn, "t1")["state"] == "submitted"


def test_finish_payout_rolls_back_when_ledger_broken(conn, cfg, frozen_clock):
    """Нарушенный инвариант мандата (резерва меньше выплаты) откатывает всё: задача, сделка, деньги."""
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="submitted")
    m = store.doc_get(conn, "mandate", MND)
    m["ledger"]["reserved"] = 40
    store.doc_put(conn, "mandate", MND, m)
    with pytest.raises(HepError):
        with store.tx(conn):
            _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="agent", actor="a", cfg=cfg)
    t = _task.load(conn, "t1")
    assert t["state"] == "submitted" and t["history"] == []
    assert haatpay.balance(conn, "executor:tg1") == 0
    assert store.doc_get(conn, "deal", t["deal_id"])["status"] == "opened"
    assert ledger(conn) == {"reserved": 40, "spent": 0}


def test_finish_payout_requires_open_tx(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="submitted")
    with pytest.raises(RuntimeError):
        _task.finish_payout(conn, _task.load(conn, "t1"), decided_by="agent", actor="a", cfg=cfg)
    assert _task.load(conn, "t1")["state"] == "submitted"


@pytest.mark.parametrize("to,state", [
    ("expired", "pending"), ("expired", "offered"), ("expired", "accepted"),
    ("cancelled", "pending"), ("cancelled", "offered"), ("cancelled", "accepted"),
    ("rejected", "pending"), ("refunded", "disputed"),
])
def test_finish_refund_allowed_paths(conn, frozen_clock, to, state):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state=state, executor_id="tg1" if state != "pending" else None)
    with store.tx(conn):
        out = _task.finish_refund(conn, _task.load(conn, "t1"), to=to, actor="x", data={"reason": "причина"})
    assert out["state"] == to
    assert haatpay.balance(conn, "principal:demo") == 1000
    assert ledger(conn) == {"reserved": 0, "spent": 0}
    ev = [e for e in store.pending_deliveries(conn) if e["kind"] == f"task.{to}"]
    assert not ev or ev[0]["data"] == {"reason": "причина"}


@pytest.mark.parametrize("to,state", [
    ("refunded", "submitted"), ("cancelled", "submitted"), ("expired", "submitted"),
    ("rejected", "offered"), ("refunded", "accepted"), ("expired", "disputed"),
])
def test_finish_refund_wrong_source_state_refused(conn, frozen_clock, to, state):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state=state)
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_refund(conn, _task.load(conn, "t1"), to=to, actor="x")
    assert ei.value.code == "task_unavailable"
    assert haatpay.balance(conn, "principal:demo") == 900            # деньги не вернулись
    assert ledger(conn) == {"reserved": 100, "spent": 0}


def test_finish_refund_bad_target_and_double(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered")
    with pytest.raises(ValueError):
        with store.tx(conn):
            _task.finish_refund(conn, _task.load(conn, "t1"), to="settled", actor="x")
    stale = _task.load(conn, "t1")
    with store.tx(conn):
        _task.finish_refund(conn, _task.load(conn, "t1"), to="cancelled", actor="agent-1")
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_refund(conn, stale, to="expired", actor="timer")
    assert ei.value.code == "task_unavailable"
    assert haatpay.balance(conn, "principal:demo") == 1000           # вернули ровно один раз
    assert ledger(conn) == {"reserved": 0, "spent": 0}


def test_finish_refund_rolls_back_when_ledger_broken(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered")
    m = store.doc_get(conn, "mandate", MND)
    m["ledger"]["reserved"] = 40
    store.doc_put(conn, "mandate", MND, m)
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            _task.finish_refund(conn, _task.load(conn, "t1"), to="cancelled", actor="a")
    assert ei.value.code == "bad_state"
    t = _task.load(conn, "t1")
    assert t["state"] == "offered" and t["history"] == []
    assert store.doc_get(conn, "deal", t["deal_id"])["status"] == "opened"
    assert haatpay.balance(conn, "principal:demo") == 900
    assert ledger(conn) == {"reserved": 40, "spent": 0}


def test_finish_refund_events_recipients(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="accepted", executor_id="tg5")
    make_task(conn, "t2", state="pending", executor_id=None)
    with store.tx(conn):
        _task.finish_refund(conn, _task.load(conn, "t1"), to="cancelled", actor="agent-1", data={"reason": "не надо"})
        _task.finish_refund(conn, _task.load(conn, "t2"), to="rejected", actor="tg9", data={"reason": "нельзя"})
    assert deliveries(conn, "task.cancelled") == ["tg5"]             # исполнителю, если был
    assert deliveries(conn, "task.rejected") == []                   # агенту через get_task, в бот не идёт
    assert conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'task.rejected'").fetchone()[0] == 1


# ---------- deadlines ----------

def test_deadlines_formulas(frozen_clock):
    created = clock.now()
    dl = deadlines.initial(created, SLA)
    assert dl["deadline_at"] == created + timedelta(hours=48)
    assert dl["work_by"] == created + timedelta(hours=36)            # deadline − review_within (12 ч)
    # accept_by: offered_at + accept_within, но не позже work_by
    assert deadlines.accept_by(created, SLA, dl["work_by"]) == created + timedelta(hours=12)
    late = created + timedelta(hours=30)
    assert deadlines.accept_by(late, SLA, dl["work_by"]) == dl["work_by"]
    # complete_by
    assert deadlines.complete_by(created, SLA, dl["work_by"]) == created + timedelta(hours=24)
    assert deadlines.complete_by(created + timedelta(hours=20), SLA, dl["work_by"]) == dl["work_by"]
    # review_by: не позже deadline_at
    assert deadlines.review_by(created + timedelta(hours=10), SLA, dl["deadline_at"]) == created + timedelta(hours=22)
    assert deadlines.review_by(created + timedelta(hours=40), SLA, dl["deadline_at"]) == dl["deadline_at"]
    assert deadlines.sla_total(SLA) == timedelta(hours=48)
    assert deadlines.TASK_TTL == timedelta(hours=48)


def test_deadlines_accept_iso_strings_and_return_datetimes(frozen_clock):
    dl = deadlines.initial("2026-11-13T09:00:00+00:00", SLA)
    assert isinstance(dl["deadline_at"], datetime) and dl["deadline_at"].utcoffset() == timedelta(0)
    got = deadlines.accept_by("2026-11-13T09:00:00+00:00", SLA, clock.iso(dl["work_by"]))
    assert got == datetime(2026, 11, 13, 21, 0, tzinfo=clock.UTC)


def test_deadlines_never_exceed_48h_cap(frozen_clock):
    """Любые sla с суммой ≤ 48 ч: все сроки внутри [created, deadline_at], порядок accept ≤ work_by < deadline."""
    rnd = random.Random(7)
    created = clock.now()
    for _ in range(300):
        parts = [rnd.randint(1, 16 * 60) for _ in range(3)]            # минуты; сумма ≤ 48 ч
        sla = {k: f"PT{m}M" for k, m in zip(("accept_within", "complete_within", "review_within"), parts)}
        dl = deadlines.initial(created, sla)
        assert dl["deadline_at"] == created + deadlines.TASK_TTL
        assert created <= dl["work_by"] <= dl["deadline_at"]
        t = created + timedelta(minutes=rnd.randint(0, 48 * 60))       # любой момент предложения/взятия/сдачи
        assert deadlines.accept_by(t, sla, dl["work_by"]) <= dl["work_by"]
        assert deadlines.complete_by(t, sla, dl["work_by"]) <= dl["work_by"]
        assert deadlines.review_by(t, sla, dl["deadline_at"]) <= dl["deadline_at"]


def test_deadlines_oversized_review_does_not_go_before_creation(frozen_clock):
    created = clock.now()
    dl = deadlines.initial(created, {"accept_within": "PT1H", "complete_within": "PT1H", "review_within": "P3D"})
    assert dl["work_by"] == created                                   # work_by не раньше создания


# ---------- executors ----------

def test_executor_register_alias_stable(conn):
    e = reg(conn, 123456, "Andrey", "Андрей")
    assert e["id"] == "tg123456" and e["chat_id"] == 123456
    assert e["username"] == "Andrey" and e["name"] == "Андрей"
    assert e["skills"] == [] and e["legal_status"] == "self_employed_demo" and e["registered_at"]
    import hashlib
    salt = store.meta_get(conn, "alias_salt")
    assert e["alias"] == "human-" + hashlib.sha256((salt + "tg123456").encode()).hexdigest()[:6]
    executors.set_skills(conn, "tg123456", ["dev.qa"])
    again = reg(conn, 123456, "andrey_new", "Андрей Новый")           # повтор обновляет имя и username
    assert again["alias"] == e["alias"] and again["registered_at"] == e["registered_at"]
    assert again["name"] == "Андрей Новый" and again["username"] == "andrey_new"
    assert again["skills"] == ["dev.qa"]                               # навыки и статус не теряются
    assert store.doc_get(conn, "executor", "tg123456") == again
    assert executors.get_executor(conn, "tg123456") == again
    assert executors.get_executor(conn, "tg999") is None
    other = reg(conn, 7, None, "Без ника")
    assert other["username"] is None and other["alias"] != e["alias"]


def test_executor_register_validates_and_strips_at(conn):
    assert reg(conn, 5, "@Bob", "Боб")["username"] == "Bob"
    with pytest.raises(HepError):
        reg(conn, "5", "x", "y")
    with pytest.raises(HepError):
        reg(conn, True, "x", "y")


def test_dispatcher_has_all_skills(conn):
    cfg = Config(dispatchers=("boss", "tg42"))
    plain = reg(conn, 1, "plain")
    by_name = reg(conn, 2, "Boss")
    by_id = reg(conn, 42, "other")
    assert executors.has_skills(plain, [], cfg) is True
    assert executors.has_skills(plain, ["dev.qa"], cfg) is False
    plain = executors.set_skills(conn, "tg1", ["dev.qa"])
    assert executors.has_skills(plain, ["dev.qa"], cfg) is True
    assert executors.has_skills(plain, ["dev.qa", "dev.review"], cfg) is False
    for d in (by_name, by_id):
        assert executors.is_dispatcher(d, cfg) is True
        assert executors.has_skills(d, ["dev.qa", "dev.review", "что-угодно"], cfg) is True
    assert executors.is_dispatcher(plain, cfg) is False


def test_set_skills_adds_without_duplicates(conn):
    reg(conn, 1, "a")
    assert executors.set_skills(conn, "tg1", ["b", "a"])["skills"] == ["b", "a"]
    assert executors.set_skills(conn, "tg1", ["a", "c"])["skills"] == ["b", "a", "c"]
    assert executors.get_executor(conn, "tg1")["skills"] == ["b", "a", "c"]
    with pytest.raises(HepError) as ei:
        executors.set_skills(conn, "tg404", ["a"])
    assert ei.value.code == "bad_input"


def test_find_by_handle_case_insensitive(conn):
    reg(conn, 11, "MixedCase")
    reg(conn, 12, None)
    assert executors.find_by_handle(conn, "@mixedcase")["id"] == "tg11"
    assert executors.find_by_handle(conn, "@MIXEDCASE")["id"] == "tg11"
    assert executors.find_by_handle(conn, "mixedcase")["id"] == "tg11"      # без '@' тоже имя
    assert executors.find_by_handle(conn, "tg12")["id"] == "tg12"
    assert executors.find_by_handle(conn, "TG12")["id"] == "tg12"
    assert executors.find_by_handle(conn, "12")["id"] == "tg12"
    assert executors.find_by_handle(conn, "@nobody") is None
    assert executors.find_by_handle(conn, "tg999") is None
    assert executors.find_by_handle(conn, "") is None
    assert executors.find_by_handle(conn, "@") is None


def test_username_looking_like_chat_id_never_collides(conn):
    """R10: ник 'tg123456' не совпадает ни с чат-идентификатором 123456, ни считается ником."""
    victim = reg(conn, 123456, "realuser")
    squatter = reg(conn, 999, "tg123456", "Самозванец")
    assert executors.find_by_handle(conn, "tg123456")["id"] == victim["id"]
    assert executors.find_by_handle(conn, "@tg123456") is None            # такой ник ником не считается
    assert executors.find_by_handle(conn, "@realuser")["id"] == victim["id"]
    assert squatter["id"] == "tg999"


def test_dispatcher_namespaces_do_not_collide(conn):
    # диспетчер задан чат-идентификатором: ник 'tg123456' у чужого человека диспетчером не делает
    cfg = Config(dispatchers=("tg123456",))
    owner = reg(conn, 123456, "owner")
    squatter = reg(conn, 999, "tg123456")
    assert executors.is_dispatcher(owner, cfg) is True
    assert executors.is_dispatcher(squatter, cfg) is False
    assert executors.handle_is_dispatcher("tg123456", cfg) is True
    assert executors.handle_is_dispatcher("@tg123456", cfg) is False
    assert events.dispatcher_ids(conn, cfg) == ["tg123456"]
    # диспетчер задан ником: чат-идентификатор вида tg<цифры> ником не является (имя ≠ id)
    cfg2 = Config(dispatchers=("boss",))
    boss = reg(conn, 5, "Boss")
    assert executors.is_dispatcher(boss, cfg2) is True
    assert executors.handle_is_dispatcher("@Boss", cfg2) is True
    assert executors.handle_is_dispatcher("boss", cfg2) is True
    assert executors.handle_is_dispatcher("tg5", cfg2) is False           # id адресата не равен записи-нику
    assert executors.handle_is_dispatcher("@nobody", cfg2) is False
    assert executors.handle_is_dispatcher("tg5", Config()) is False
    # запись 'tg7' в конфиге — это id, а не ник: человек с ником 'tg7' не диспетчер
    cfg3 = Config(dispatchers=("tg7",))
    assert executors.is_dispatcher(reg(conn, 8, "tg7"), cfg3) is False
    assert executors.is_dispatcher(reg(conn, 7, "other"), cfg3) is True
    assert events.dispatcher_ids(conn, cfg3) == ["tg7"]


def test_busy_task_and_list_executors(conn, frozen_clock):
    put_mandate(conn)
    fund(conn)
    reg(conn, 2, "b")
    reg(conn, 1, "a")
    assert [e["id"] for e in executors.list_executors(conn)] == ["tg1", "tg2"]
    assert executors.busy_task(conn, "tg1") is None
    make_task(conn, "t_done", state="submitted", reward=10, executor_id="tg1")
    assert executors.busy_task(conn, "tg1") is None                       # submitted — не «в работе»
    make_task(conn, "t_work", state="accepted", reward=10, executor_id="tg1")
    assert executors.busy_task(conn, "tg1") == "t_work"
    assert executors.busy_task(conn, "tg2") is None


# ---------- mandate ----------

def test_mandate_checks_order(conn, frozen_clock):
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, "mnd_nope", "agent-1")
    assert ei.value.code == "no_mandate"
    # отозван + истёк + чужой агент: первым сообщается «отозван»
    put_mandate(conn, status="revoked", valid_until="2020-01-01T00:00:00+00:00", agent="someone-else")
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, "agent-1")
    assert ei.value.code == "mandate_revoked"
    # не отозван, но истёк и чужой агент → «истёк»
    put_mandate(conn, valid_until="2020-01-01T00:00:00+00:00", agent="someone-else")
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, "agent-1")
    assert ei.value.code == "mandate_expired"
    # действует, но агент не тот
    put_mandate(conn, agent="someone-else")
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, "agent-1")
    assert ei.value.code == "agent_mismatch"
    # всё в порядке; '*' — любой агент
    put_mandate(conn)
    assert mandate.load_checked(conn, MND, "agent-1")["id"] == MND
    put_mandate(conn, agent="agent-1")
    assert mandate.load_checked(conn, MND, "agent-1")["agent"] == "agent-1"


@pytest.mark.parametrize("agent_id", [None, ""])
@pytest.mark.parametrize("mandate_agent", ["*", None, "agent-1"])
def test_mandate_requires_nonempty_agent_id(conn, frozen_clock, agent_id, mandate_agent):
    m = put_mandate(conn)
    if mandate_agent is None:
        del m["agent"]
    else:
        m["agent"] = mandate_agent
    store.doc_put(conn, "mandate", MND, m)
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, agent_id)
    assert ei.value.code == "agent_mismatch"


def test_mandate_expiry_boundary_and_garbage(conn, frozen_clock):
    put_mandate(conn, valid_until="2026-11-13T09:00:00+00:00")             # ровно «сейчас» — ещё действует
    assert mandate.load_checked(conn, MND, "a")["id"] == MND
    clock.advance(timedelta(seconds=1))
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, "a")
    assert ei.value.code == "mandate_expired"
    put_mandate(conn, valid_until="не дата")                                # мусор — как истёкший, а не как бессрочный
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, "a")
    assert ei.value.code == "mandate_expired"
    put_mandate(conn, valid_until=None)
    assert mandate.load_checked(conn, MND, "a")["id"] == MND                # без срока — бессрочный


def test_mandate_none_resolves_to_configured(conn, cfg, frozen_clock, monkeypatch):
    put_mandate(conn, id="mnd_cfg")
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, None, "a", cfg=cfg)                      # по умолчанию mnd_demo — его нет
    assert ei.value.code == "no_mandate"
    import dataclasses
    cfg2 = dataclasses.replace(cfg, mandate="mnd_cfg")
    assert mandate.load_checked(conn, None, "a", cfg=cfg2)["id"] == "mnd_cfg"
    monkeypatch.setenv("HEP_MANDATE", "mnd_cfg")                            # без cfg — из окружения
    assert mandate.load_checked(conn, None, "a")["id"] == "mnd_cfg"


def test_mandate_reserve_settle_release_none_resolves_to_configured(conn, cfg, monkeypatch):
    import dataclasses
    put_mandate(conn, id="mnd_cfg")
    cfg2 = dataclasses.replace(cfg, mandate="mnd_cfg")
    with store.tx(conn):
        with pytest.raises(HepError) as ei:
            mandate.reserve(conn, None, 10, cfg=cfg)                         # по умолчанию mnd_demo — его нет
        assert ei.value.code == "no_mandate"
    with store.tx(conn):
        mandate.reserve(conn, None, 100, cfg=cfg2)
        mandate.settle(conn, None, 30, cfg=cfg2)
    monkeypatch.setenv("HEP_MANDATE", "mnd_cfg")                              # без cfg — из окружения
    with store.tx(conn):
        mandate.release(conn, None, 70)
    assert store.doc_get(conn, "mandate", "mnd_cfg")["ledger"] == {"reserved": 0, "spent": 30}


def test_mandate_without_agent_field_is_not_open_to_everyone(conn, frozen_clock):
    m = put_mandate(conn)
    del m["agent"]
    store.doc_put(conn, "mandate", MND, m)
    with pytest.raises(HepError) as ei:
        mandate.load_checked(conn, MND, "agent-1")
    assert ei.value.code == "agent_mismatch"


def test_mandate_check_template_masks_and_drafts():
    m = {"templates": ["hep.demo/*", "p.demo/ocenka-*"], "allow_drafts": False}
    mandate.check_template(m, "hep.demo/walk", False)
    mandate.check_template(m, "p.demo/ocenka-kapuchino", False)
    for tid in ("hep.dev/ui_test", "p.other/x", "p.demo/otzyv"):
        with pytest.raises(HepError) as ei:
            mandate.check_template(m, tid, False)
        assert ei.value.code == "template_denied"
    with pytest.raises(HepError) as ei:
        mandate.check_template(m, "hep.demo/walk", True)
    assert ei.value.code == "drafts_denied"
    mandate.check_template({"templates": ["*"], "allow_drafts": True}, "что/угодно", True)
    # отсутствие allow_drafts = выключено; маска регистрозависима
    with pytest.raises(HepError) as ei:
        mandate.check_template({"templates": ["*"]}, "a/b", True)
    assert ei.value.code == "drafts_denied"
    with pytest.raises(HepError) as ei:
        mandate.check_template({"templates": ["hep.demo/*"]}, "HEP.DEMO/walk", False)
    assert ei.value.code == "template_denied"
    with pytest.raises(HepError) as ei:
        mandate.check_template({"allow_drafts": True}, "a/b", False)       # нет масок — ничего не разрешено
    assert ei.value.code == "template_denied"
    # шаблон не разрешён и он же черновик: первым — template_denied
    with pytest.raises(HepError) as ei:
        mandate.check_template({"templates": ["x/*"], "allow_drafts": False}, "a/b", True)
    assert ei.value.code == "template_denied"


def test_mandate_check_budget():
    m = {"limits": {"per_task": 100, "total": 250}, "ledger": {"reserved": 100, "spent": 50}}
    mandate.check_budget(m, 100)                                            # 150 + 100 = 250 — впритык
    with pytest.raises(HepError) as ei:
        mandate.check_budget(m, 101)                                        # потолок на задачу — раньше остатка
    assert ei.value.code == "over_limit"
    m["ledger"]["spent"] = 51
    with pytest.raises(HepError) as ei:
        mandate.check_budget(m, 100)
    assert ei.value.code == "no_budget"
    with pytest.raises(HepError) as ei:
        mandate.check_budget({"limits": {"per_task": 10, "total": 5}, "ledger": {}}, 20)
    assert ei.value.code == "over_limit"                                    # одновременно оба — сначала over_limit


def test_mandate_reserve_settle_release_balance(conn):
    put_mandate(conn)
    with pytest.raises(RuntimeError):
        mandate.reserve(conn, MND, 10)                                      # вне транзакции нельзя
    with store.tx(conn):
        assert mandate.reserve(conn, MND, 100)["ledger"] == {"reserved": 100, "spent": 0}
        mandate.reserve(conn, MND, 60)
        mandate.settle(conn, MND, 100)
        mandate.release(conn, MND, 60)
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    for call, bad in ((mandate.reserve, 0), (mandate.reserve, -5), (mandate.settle, 1.5), (mandate.release, True)):
        with pytest.raises(HepError) as ei:
            with store.tx(conn):
                call(conn, MND, bad)
        assert ei.value.code == "bad_amount"
    # нельзя списать/вернуть больше, чем зарезервировано
    for call in (mandate.settle, mandate.release):
        with pytest.raises(HepError) as ei:
            with store.tx(conn):
                call(conn, MND, 1)
        assert ei.value.code == "bad_state"
    assert ledger(conn) == {"reserved": 0, "spent": 100}
    with pytest.raises(HepError) as ei:
        with store.tx(conn):
            mandate.reserve(conn, "mnd_nope", 1)
    assert ei.value.code == "no_mandate"


def test_mandate_settle_release_ignore_status(conn):
    """Отозванный или истёкший мандат не мешает закрыть уже открытые сделки."""
    put_mandate(conn, status="revoked", valid_until="2020-01-01T00:00:00+00:00", ledger={"reserved": 80, "spent": 0})
    with store.tx(conn):
        mandate.release(conn, MND, 30)
        mandate.settle(conn, MND, 50)
    assert ledger(conn) == {"reserved": 0, "spent": 50}


# ---------- events ----------

def test_events_offered_recipients_basic(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    reg(conn, 1, "qa")
    reg(conn, 2, "reviewer")
    reg(conn, 3, "noskills")
    reg(conn, 4, "hidden")
    reg(conn, 5, "busy")
    reg(conn, 6, "disp")                                                  # диспетчер из cfg ('disp'): все навыки
    executors.set_skills(conn, "tg1", ["dev.qa"])
    executors.set_skills(conn, "tg2", ["dev.qa", "dev.review"])
    executors.set_skills(conn, "tg4", ["dev.qa"])
    executors.set_skills(conn, "tg5", ["dev.qa"])
    make_task(conn, "t_busy", state="accepted", reward=10, executor_id="tg5")
    task = make_task(conn, "t1", state="offered", executor_id=None, reward=10, excluded=["tg4"],
                     terms={"skills": ["dev.qa"]})
    with store.tx(conn):
        assert events.eligible_executors(conn, task, cfg) == ["tg1", "tg2", "tg6"]
        eid = events.emit(conn, "task.offered", task, cfg=cfg)
    assert isinstance(eid, int)
    assert deliveries(conn, "task.offered") == ["tg1", "tg2", "tg6"]
    # нужны два навыка: только tg2 и диспетчер
    task["terms"] = {"skills": ["dev.qa", "dev.review"]}
    with store.tx(conn):
        assert events.eligible_executors(conn, task, cfg) == ["tg2", "tg6"]
    # пустой список навыков — любой зарегистрированный, кроме исключённых и занятых
    task["terms"] = {"skills": []}
    with store.tx(conn):
        assert events.eligible_executors(conn, task, cfg) == ["tg1", "tg2", "tg3", "tg6"]


def test_events_offered_route_to_and_skills_fallback(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    reg(conn, 1, "Alice")
    reg(conn, 2, "bob")
    reg(conn, 3, "tg1")                                                   # ник под чужой id
    reg(conn, 6, "disp")                                                  # диспетчер из cfg: все навыки
    base = make_task(conn, "t1", state="offered", executor_id=None, reward=10)
    cases = [("@alice", ["tg1"]), ("tg1", ["tg1"]), ("@BOB", ["tg2"]), ("tg2", ["tg2"]),
             ("@tg1", []), ("@nobody", []), ("tg404", [])]
    for route, expected in cases:
        task = dict(base, route_to=route)
        with store.tx(conn):
            assert events.eligible_executors(conn, task, cfg) == expected, route
    # адресату без нужных навыков предложение не уходит
    task = dict(base, route_to="@alice", terms={"skills": ["dev.qa"]})
    with store.tx(conn):
        assert events.eligible_executors(conn, task, cfg) == []
    # нет terms.skills — навыки берутся из assessed версии шаблона
    from hep import templates
    templates.load_starters(conn)
    task = dict(base, terms={}, template_ref="hep.dev/review_merge@0.0.1")
    need = store.loads(conn.execute(
        "SELECT assessed FROM template_version WHERE id = 'hep.dev/review_merge' AND version = '0.0.1'"
    ).fetchone()["assessed"])["skills"]
    assert need                                                           # у стартового шаблона навыки заданы
    with store.tx(conn):
        assert events.eligible_executors(conn, task, cfg) == ["tg6"]      # только диспетчер из cfg


def test_events_emit_recipients_by_kind_and_explicit(conn, cfg, frozen_clock):
    put_mandate(conn)
    fund(conn)
    reg(conn, 1, "w")
    task = make_task(conn, "t1", state="submitted", executor_id="tg1", reward=10)
    with store.tx(conn):
        for kind in ("task.redo", "task.settled", "task.cancelled", "task.timeout", "task.expired",
                     "task.disputed", "task.refunded"):
            events.emit(conn, kind, task, {"x": 1}, cfg=cfg)
        for kind in ("task.submitted", "task.rejected", "task.aborted", "task.pending", "template.created"):
            events.emit(conn, kind, task, cfg=cfg)
        events.emit(conn, "task.timeout", task, {"outcome": "closed"}, recipients=["tg77", "tg77", "tg78"], cfg=cfg)
        events.emit(conn, "template.created", None, {"ref": "p.x/y@0.0.1"}, cfg=cfg)
    for kind in ("task.redo", "task.settled", "task.cancelled", "task.expired", "task.disputed", "task.refunded"):
        assert deliveries(conn, kind) == ["tg1"], kind
    assert deliveries(conn, "task.timeout") == ["tg1", "tg77", "tg78"]
    for kind in ("task.submitted", "task.rejected", "task.aborted", "task.pending", "template.created"):
        assert deliveries(conn, kind) == [], kind                         # в T06 получателей нет (T25 доведёт)
    assert conn.execute("SELECT task_id FROM events WHERE kind='template.created' AND task_id IS NULL").fetchone()
    # без исполнителя у задачи — никому
    nobody = dict(task, executor_id=None)
    with store.tx(conn):
        events.emit(conn, "task.expired", nobody, cfg=cfg)
    assert conn.execute("SELECT COUNT(*) FROM event_delivery d JOIN events e ON e.id=d.event_id "
                        "WHERE e.kind='task.expired'").fetchone()[0] == 1   # только первое событие
    with pytest.raises(RuntimeError):
        events.emit(conn, "task.expired", task, cfg=cfg)                    # вне транзакции


def test_principal_recipient(conn):
    reg(conn, 55, "Andrey")
    m = {"principal": {"id": "demo", "telegram": "@andrey"}}
    assert events.principal_recipient(conn, m) == "tg55"
    assert events.principal_recipient(conn, {"principal": {"id": "demo", "telegram": "tg55"}}) == "tg55"
    assert events.principal_recipient(conn, {"principal": {"id": "demo", "telegram": "@ghost"}}) is None
    assert events.principal_recipient(conn, {"principal": {"id": "demo", "telegram": None}}) is None
    assert events.principal_recipient(conn, {"principal": {"id": "demo"}}) is None
    reg(conn, 56, "tg55")                                                   # ник-двойник id не перехватывает
    assert events.principal_recipient(conn, {"principal": {"telegram": "tg55"}}) == "tg55"


# ---------- timers и фасад ----------

def test_timers_are_stubs_returning_zero(conn, frozen_clock):
    assert timers.sweep(conn) == 0
    assert timers.sweep(conn, None) == 0
    put_mandate(conn)
    fund(conn)
    make_task(conn, "t1", state="offered", executor_id=None)
    with store.tx(conn):
        assert timers.apply_due(conn, "t1") == 0


def test_core_facade_exports_contract_names_without_dispatch():
    import hep.core as core
    expected = {
        "human", "get_task", "list_tasks", "review_task", "cancel_task", "get_mandate", "find_templates",
        "get_template", "task_photos", "register_executor", "get_executor", "is_dispatcher",
        "available_tasks", "my_tasks", "take", "hide", "abort", "submit", "executor_view", "sweep",
    }
    assert expected <= set(core.__all__)
    assert all(hasattr(core, n) for n in expected)
    assert "dispatch" not in core.__all__
    assert core.register_executor is executors.register_executor
    assert core.is_dispatcher is executors.is_dispatcher
    assert core.sweep is timers.sweep
