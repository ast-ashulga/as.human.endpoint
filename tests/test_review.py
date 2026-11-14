"""T24: приёмка — accept / redo / dispute (агент и принципал), решение спора, автоприёмка.

Предусловия строятся `tests/helpers.make_task` (задача сразу в `submitted`/`disputed`/`accepted`), а не
вызовами ещё не готовых функций других задач. Деньги проверяются по кошелькам и ledger мандата.
"""
from datetime import timedelta

import pytest

from hep import clock, haatpay, store
from hep.core import _task, executors, review
from hep.errors import HepError
from tests.helpers import hep_env, init_db, make_task

MND = "mnd_demo"
AGENT = "agent-1"
MERGE = "hep.dev/review_merge@0.0.1"      # redo_limit 0, награда 20
WALK = "hep.demo/walk@0.0.1"              # redo_limit 1, награда 100
RESULT = {"decision": "merged", "merge_url": "https://x/1"}
DOER = "tg3"                              # исполнитель задачи
PRINCIPAL = "tg2"                         # Telegram-аккаунт принципала мандата (@andrey)
STRANGER = "tg4"


@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, principal_tg="@andrey")
    hep_env(monkeypatch, cfg)
    for chat, name in ((2, "andrey"), (3, "doer"), (4, "stranger")):
        executors.register_executor(conn, chat_id=chat, username=name, name=name.title())
    yield cfg, conn
    conn.close()


def mk(conn, cfg, state="submitted", ref=MERGE, **over):
    if state in ("submitted", "disputed"):
        over.setdefault("ever_submitted", 1)
        over.setdefault("result", RESULT)
    return make_task(conn, template_ref=ref, state=state, executor_id=DOER, cfg=cfg, **over)


def act(conn, cfg, task, decision, comment=None, actor="agent", actor_id=AGENT, **kw):
    return review_task(conn, task_id=task["id"], decision=decision, comment=comment, actor=actor,
                       actor_id=actor_id, mandate_id=kw.pop("mandate_id", MND), cfg=cfg)


def review_task(conn, **kw):
    from hep.core import review_task as facade
    return facade(conn, **kw)


def bal(conn, account):
    return haatpay.balance(conn, account)


def ledger(conn):
    return store.doc_get(conn, "mandate", MND)["ledger"]


def load(conn, task):
    with store.tx(conn):
        return _task.load(conn, task["id"])


def events_of(conn, kind, task):
    rows = conn.execute("SELECT id, data FROM events WHERE kind = ? AND task_id = ? ORDER BY id",
                        (kind, task["id"])).fetchall()
    return [(r["id"], store.loads(r["data"])) for r in rows]


def deliveries(conn, event_id):
    return [r["recipient"] for r in conn.execute(
        "SELECT recipient FROM event_delivery WHERE event_id = ? ORDER BY recipient", (event_id,))]


def code(exc):
    return exc.value.code


def count_payouts(conn, task):
    return conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'task.settled' AND task_id = ?",
                        (task["id"],)).fetchone()[0]


def put_mandate(conn, **over):
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        m.update(over)
        store.doc_put(conn, "mandate", MND, m)


# ---------- accept ----------

def test_accept_by_agent(env):
    cfg, conn = env
    task = mk(conn, cfg)
    assert ledger(conn)["reserved"] == 20
    view = act(conn, cfg, task, "accept", "спасибо")
    assert view["state"] == "settled" and view["decided_by"] == "agent"
    net = 20 - haatpay.fee_for(20, cfg.fee_pct)
    assert bal(conn, f"executor:{DOER}") == net
    assert ledger(conn) == {"reserved": 0, "spent": 20}
    stored = load(conn, task)
    assert stored["decided_by"] == "agent" and stored["extra"]["last_comment"] == "спасибо"
    [(eid, data)] = events_of(conn, "task.settled", task)
    assert data == {"net": net, "fee": 20 - net, "decided_by": "agent"}
    assert deliveries(conn, eid) == [DOER]


def test_accept_by_principal_then_agent_nothing_to_review(env):
    cfg, conn = env
    task = mk(conn, cfg)
    view = act(conn, cfg, task, "accept", actor="principal", actor_id=PRINCIPAL)
    assert view["state"] == "settled" and view["decided_by"] == "principal"
    assert load(conn, task)["decided_by"] == "principal"
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept")
    assert code(e) == "nothing_to_review"
    assert e.value.details == {"state": "settled", "decided_by": "principal"}
    assert count_payouts(conn, task) == 1
    assert ledger(conn) == {"reserved": 0, "spent": 20}


def test_agent_then_principal_nothing_to_review(env):
    cfg, conn = env
    task = mk(conn, cfg)
    act(conn, cfg, task, "accept")
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "dispute", "поздно", actor="principal", actor_id=PRINCIPAL)
    assert code(e) == "nothing_to_review" and e.value.details["decided_by"] == "agent"


def test_principal_history_does_not_leak_executor_id(env):
    cfg, conn = env
    task = mk(conn, cfg)
    view = act(conn, cfg, task, "accept", actor="principal", actor_id=PRINCIPAL)
    assert PRINCIPAL not in [h["actor"] for h in view["history"]]


def test_principal_wrong_person_forbidden(env):
    cfg, conn = env
    task = mk(conn, cfg)
    for who in (STRANGER, DOER, "tg1", "", None):
        with pytest.raises(HepError) as e:
            act(conn, cfg, task, "accept", actor="principal", actor_id=who)
        assert code(e) == "forbidden"
    assert load(conn, task)["state"] == "submitted"
    assert bal(conn, f"executor:{DOER}") == 0 and ledger(conn)["reserved"] == 20


def test_principal_forbidden_hides_state(env):
    """Чужой человек не узнаёт состояние задачи: forbidden раньше nothing_to_review."""
    cfg, conn = env
    task = mk(conn, cfg, state="settled", decided_by="agent")
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", actor="principal", actor_id=STRANGER)
    assert code(e) == "forbidden"


def test_principal_without_telegram_forbidden(env):
    cfg, conn = env
    put_mandate(conn, principal={"id": "demo", "name": "Демо", "kind": "individual", "telegram": None})
    task = mk(conn, cfg)
    for who in (PRINCIPAL, None):
        with pytest.raises(HepError) as e:
            act(conn, cfg, task, "accept", actor="principal", actor_id=who)
        assert code(e) == "forbidden"
    assert load(conn, task)["state"] == "submitted"


def test_principal_unknown_task_not_found(env):
    cfg, conn = env
    with pytest.raises(HepError) as e:
        review_task(conn, task_id="tsk_nope", decision="accept", actor="principal", actor_id=PRINCIPAL, cfg=cfg)
    assert code(e) == "task_not_found"


def test_principal_of_other_mandate_forbidden(env):
    """Принципал другого мандата чужую задачу не решает, даже зная её id."""
    cfg, conn = env
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        store.doc_put(conn, "mandate", "mnd_two", {**m, "id": "mnd_two",
                                                   "principal": {**m["principal"], "id": "two",
                                                                 "telegram": "@stranger"}})
    task = mk(conn, cfg)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", actor="principal", actor_id=STRANGER)
    assert code(e) == "forbidden"


def test_bad_actor_and_decision(env):
    cfg, conn = env
    task = mk(conn, cfg)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", actor="dispatcher")
    assert code(e) == "bad_input"
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "approve")
    assert code(e) == "bad_input"
    assert load(conn, task)["state"] == "submitted"


def test_paid_once(env):
    cfg, conn = env
    task = mk(conn, cfg)
    act(conn, cfg, task, "accept")
    net = 20 - haatpay.fee_for(20, cfg.fee_pct)
    for decision, comment in (("accept", None), ("redo", "ещё"), ("dispute", "нет")):
        with pytest.raises(HepError) as e:
            act(conn, cfg, task, decision, comment)
        assert code(e) == "nothing_to_review" and e.value.details["state"] == "settled"
    assert count_payouts(conn, task) == 1
    assert bal(conn, f"executor:{DOER}") == net
    assert ledger(conn) == {"reserved": 0, "spent": 20}


@pytest.mark.parametrize("state", ["accepted", "offered", "disputed", "refunded", "cancelled"])
def test_not_submitted_nothing_to_review(env, state):
    cfg, conn = env
    task = mk(conn, cfg, state=state)
    for decision, comment in (("accept", None), ("redo", "c"), ("dispute", "c")):
        with pytest.raises(HepError) as e:
            act(conn, cfg, task, decision, comment)
        assert code(e) == "nothing_to_review" and e.value.details["state"] == state
    assert load(conn, task)["state"] == state


# ---------- мандат (R23, R24) ----------

@pytest.mark.parametrize("decision,comment,state", [("accept", None, "settled"), ("redo", "поправьте", "accepted"),
                                                    ("dispute", "не то", "disputed")])
@pytest.mark.parametrize("breakage", ["revoked", "expired"])
def test_revoked_or_expired_mandate_does_not_block_review(env, breakage, decision, comment, state):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK)
    if breakage == "revoked":
        put_mandate(conn, status="revoked")
    else:
        put_mandate(conn, valid_until=clock.iso(clock.now() - timedelta(days=1)))
    view = act(conn, cfg, task, decision, comment)
    assert view["state"] == state
    # принципал тоже может решить по мандату, который уже не действует
    other = mk(conn, cfg, ref=WALK)
    assert act(conn, cfg, other, decision, comment, actor="principal", actor_id=PRINCIPAL)["state"] == state


def test_review_checks_mandate_ownership(env):
    cfg, conn = env
    task = mk(conn, cfg)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", mandate_id="mnd_nope")
    assert code(e) == "no_mandate"
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        store.doc_put(conn, "mandate", "mnd_other", {**m, "id": "mnd_other"})
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", mandate_id="mnd_other")
    assert code(e) == "task_not_found"
    put_mandate(conn, agent="agent-2")
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept")
    assert code(e) == "agent_mismatch"
    assert load(conn, task)["state"] == "submitted"


# ---------- redo ----------

def test_redo_requires_comment(env):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK)
    for comment in (None, "", "   "):
        with pytest.raises(HepError) as e:
            act(conn, cfg, task, "redo", comment)
        assert code(e) == "bad_input"
    stored = load(conn, task)
    assert stored["state"] == "submitted" and stored["redo_count"] == 0
    assert events_of(conn, "task.redo", task) == []


def test_redo_limit(env):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK, redo_count=1)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "redo", "ещё раз")
    assert code(e) == "redo_limit"
    stored = load(conn, task)
    assert stored["state"] == "submitted" and stored["redo_count"] == 1
    # сверх лимита остаются accept и dispute
    assert act(conn, cfg, task, "dispute", "не то")["state"] == "disputed"


def test_review_merge_redo_limit_zero(env):
    cfg, conn = env
    task = mk(conn, cfg)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "redo", "поправьте")
    assert code(e) == "redo_limit"
    assert load(conn, task)["state"] == "submitted"


def test_redo_after_work_by_too_late(env):
    cfg, conn = env
    past = clock.iso(clock.now() - timedelta(minutes=1))
    task = mk(conn, cfg, ref=WALK, work_by=past)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "redo", "поправьте")
    assert code(e) == "too_late"
    stored = load(conn, task)
    assert stored["state"] == "submitted" and stored["redo_count"] == 0


def test_redo_exactly_at_work_by_too_late(env):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK, work_by=clock.iso(clock.now()))
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "redo", "поправьте")
    assert code(e) == "too_late"


def test_redo_limit_checked_before_too_late(env):
    cfg, conn = env
    past = clock.iso(clock.now() - timedelta(minutes=1))
    task = mk(conn, cfg, ref=WALK, redo_count=1, work_by=past)
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "redo", "поправьте")
    assert code(e) == "redo_limit"


@pytest.mark.parametrize("who", ["agent", "principal"])
def test_redo_returns_to_same_executor_with_event(env, who):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK)
    actor_id = AGENT if who == "agent" else PRINCIPAL
    view = act(conn, cfg, task, "redo", "нужно четыре фото", actor=who, actor_id=actor_id)
    assert view["state"] == "accepted" and view["redo"] == "1/1"
    stored = load(conn, task)
    assert stored["state"] == "accepted" and stored["executor_id"] == DOER
    assert stored["redo_count"] == 1 and stored["ever_submitted"] == 1
    assert stored["result"] == RESULT                         # прежний результат остаётся (abort вернёт его)
    assert stored["extra"]["last_comment"] == "нужно четыре фото"
    assert stored["decided_by"] is None
    assert stored["history"][-1]["state"] == "accepted"
    new_complete_by = clock.parse_iso(stored["complete_by"])
    assert new_complete_by == min(clock.now() + clock.parse_duration("PT12H"), clock.parse_iso(stored["work_by"]))
    [(eid, data)] = events_of(conn, "task.redo", task)
    assert data == {"comment": "нужно четыре фото", "by": who}
    assert deliveries(conn, eid) == [DOER]
    # деньги не двигались: сделка по-прежнему в резерве
    assert ledger(conn) == {"reserved": 100, "spent": 0} and bal(conn, f"executor:{DOER}") == 0


def test_redo_complete_by_capped_by_work_by(env):
    cfg, conn = env
    soon = clock.now() + timedelta(hours=1)
    task = mk(conn, cfg, ref=WALK, work_by=clock.iso(soon))
    act(conn, cfg, task, "redo", "поправьте")
    assert clock.parse_iso(load(conn, task)["complete_by"]) == soon


def test_redo_twice_hits_limit(env):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK)
    act(conn, cfg, task, "redo", "раз")
    with store.tx(conn):                                      # исполнитель сдаёт заново (T23): accepted → submitted
        t = _task.load(conn, task["id"])
        _task.transition(conn, t, "submitted", actor=DOER, expect="accepted")
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "redo", "два")
    assert code(e) == "redo_limit"


def test_redo_not_blocked_by_other_task_of_executor(env):
    """Исполнитель занят другим заданием — доработка всё равно возвращается к нему (бот не сбивает текущее)."""
    cfg, conn = env
    mk(conn, cfg, state="accepted", ref=WALK)
    task = mk(conn, cfg, ref=WALK)
    assert act(conn, cfg, task, "redo", "поправьте")["state"] == "accepted"


# ---------- dispute ----------

@pytest.mark.parametrize("who", ["agent", "principal"])
def test_dispute_sets_state_reason_and_event(env, who):
    cfg, conn = env
    task = mk(conn, cfg)
    actor_id = AGENT if who == "agent" else PRINCIPAL
    view = act(conn, cfg, task, "dispute", "ссылка не открывается", actor=who, actor_id=actor_id)
    assert view["state"] == "disputed"
    stored = load(conn, task)
    assert stored["state"] == "disputed"
    assert stored["extra"]["dispute"] == {"reason": "ссылка не открывается", "by": who,
                                          "at": clock.iso(clock.now())}
    [(_, data)] = events_of(conn, "task.disputed", task)
    assert data == {"reason": "ссылка не открывается", "by": who}
    assert ledger(conn) == {"reserved": 20, "spent": 0} and bal(conn, f"executor:{DOER}") == 0


def test_dispute_requires_comment(env):
    cfg, conn = env
    task = mk(conn, cfg)
    for comment in (None, "", "  "):
        with pytest.raises(HepError) as e:
            act(conn, cfg, task, "dispute", comment)
        assert code(e) == "bad_input"
    assert load(conn, task)["state"] == "submitted"
    assert events_of(conn, "task.disputed", task) == []


def test_disputed_cannot_be_reviewed_again(env):
    cfg, conn = env
    task = mk(conn, cfg)
    act(conn, cfg, task, "dispute", "не то")
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept")
    assert code(e) == "nothing_to_review" and e.value.details["state"] == "disputed"
    assert bal(conn, f"executor:{DOER}") == 0


# ---------- resolve ----------

def resolve(conn, task_id, winner, note="решение", dispatcher="tg1"):
    with store.tx(conn):
        task = _task.load(conn, task_id)
        return review.resolve(conn, task, winner, note, dispatcher)


def test_dispute_then_resolve_caller_refunded(env):
    cfg, conn = env
    before = bal(conn, "principal:demo")
    task = mk(conn, cfg)
    assert bal(conn, "principal:demo") == before - 20
    act(conn, cfg, task, "dispute", "не то")
    resolve(conn, task["id"], "caller", "заказчик прав")
    stored = load(conn, task)
    assert stored["state"] == "refunded"
    assert bal(conn, "principal:demo") == before and bal(conn, f"executor:{DOER}") == 0
    assert ledger(conn) == {"reserved": 0, "spent": 0}
    assert stored["extra"]["refund"]["amount"] == 20
    assert stored["history"][-1]["note"] == "заказчик прав"
    assert len(events_of(conn, "task.refunded", task)) == 1
    assert events_of(conn, "task.settled", task) == []


def test_dispute_then_resolve_executor_paid(env):
    cfg, conn = env
    before = bal(conn, "principal:demo")
    task = mk(conn, cfg)
    act(conn, cfg, task, "dispute", "не то")
    resolve(conn, task["id"], "executor", "исполнитель прав")
    stored = load(conn, task)
    net = 20 - haatpay.fee_for(20, cfg.fee_pct)
    assert stored["state"] == "settled" and stored["decided_by"] == "dispatcher"
    assert bal(conn, f"executor:{DOER}") == net and bal(conn, "principal:demo") == before - 20
    assert ledger(conn) == {"reserved": 0, "spent": 20}
    [(_, data)] = events_of(conn, "task.settled", task)
    assert data == {"net": net, "fee": 20 - net, "decided_by": "dispatcher"}


@pytest.mark.parametrize("state", ["submitted", "accepted", "settled", "refunded"])
@pytest.mark.parametrize("winner", ["executor", "caller"])
def test_resolve_only_disputed_and_money_stays(env, state, winner):
    cfg, conn = env
    task = mk(conn, cfg, state=state)
    reserved = ledger(conn)["reserved"]
    with pytest.raises(HepError) as e:
        resolve(conn, task["id"], winner)
    assert code(e) == "task_unavailable"
    assert load(conn, task)["state"] == state
    assert bal(conn, f"executor:{DOER}") == 0 and ledger(conn)["reserved"] == reserved
    assert events_of(conn, "task.refunded", task) == [] and events_of(conn, "task.settled", task) == []


def test_resolve_bad_winner(env):
    cfg, conn = env
    task = mk(conn, cfg, state="disputed")
    for winner in ("both", None, "dispatcher"):
        with pytest.raises(HepError) as e:
            resolve(conn, task["id"], winner)
        assert code(e) == "bad_input"
    assert load(conn, task)["state"] == "disputed"


def test_resolve_twice_pays_once(env):
    cfg, conn = env
    task = mk(conn, cfg, state="disputed")
    resolve(conn, task["id"], "executor")
    for winner in ("executor", "caller"):
        with pytest.raises(HepError) as e:
            resolve(conn, task["id"], winner)
        assert code(e) == "task_unavailable"
    assert count_payouts(conn, task) == 1 and ledger(conn) == {"reserved": 0, "spent": 20}


# ---------- автоприёмка и срок спора ----------

def test_auto_settle_submitted(env):
    cfg, conn = env
    task = mk(conn, cfg)
    with store.tx(conn):
        review.auto_settle(conn, _task.load(conn, task["id"]))
    stored = load(conn, task)
    net = 20 - haatpay.fee_for(20, cfg.fee_pct)
    assert stored["state"] == "settled" and stored["decided_by"] == "auto"
    assert bal(conn, f"executor:{DOER}") == net and ledger(conn) == {"reserved": 0, "spent": 20}
    [(_, data)] = events_of(conn, "task.settled", task)
    assert data["decided_by"] == "auto"


def test_auto_settle_accepted_with_result_after_redo(env):
    """Доработка зависла после последней сдачи: к deadline_at результат принимается (T22 вызывает auto_settle)."""
    cfg, conn = env
    task = mk(conn, cfg, state="accepted", ever_submitted=1, result=RESULT)
    with store.tx(conn):
        review.auto_settle(conn, _task.load(conn, task["id"]))
    stored = load(conn, task)
    assert stored["state"] == "settled" and stored["decided_by"] == "auto"
    assert [h["state"] for h in stored["history"][-2:]] == ["submitted", "settled"]
    assert ledger(conn) == {"reserved": 0, "spent": 20}


@pytest.mark.parametrize("state,over", [("accepted", {}), ("disputed", {"ever_submitted": 1}),
                                        ("settled", {}), ("offered", {})])
def test_auto_settle_refuses_other_states(env, state, over):
    cfg, conn = env
    task = mk(conn, cfg, state=state, **over)
    with pytest.raises(HepError) as e:
        with store.tx(conn):
            review.auto_settle(conn, _task.load(conn, task["id"]))
    assert code(e) == "task_unavailable"
    assert load(conn, task)["state"] == state
    assert bal(conn, f"executor:{DOER}") == 0 and ledger(conn)["reserved"] == (
        20 if state in ("accepted", "disputed", "offered", "settled") else 0)


def test_dispute_deadline_settles_for_executor(env):
    cfg, conn = env
    task = mk(conn, cfg, state="disputed")
    with store.tx(conn):
        review.dispute_deadline(conn, _task.load(conn, task["id"]))
    stored = load(conn, task)
    assert stored["state"] == "settled" and stored["decided_by"] == "auto"
    assert stored["history"][-1]["note"] == "спор не решён к сроку"
    assert bal(conn, f"executor:{DOER}") == 20 - haatpay.fee_for(20, cfg.fee_pct)
    assert ledger(conn) == {"reserved": 0, "spent": 20}


def test_dispute_deadline_only_disputed(env):
    cfg, conn = env
    task = mk(conn, cfg)                                      # submitted
    with pytest.raises(HepError) as e:
        with store.tx(conn):
            review.dispute_deadline(conn, _task.load(conn, task["id"]))
    assert code(e) == "task_unavailable"
    assert load(conn, task)["state"] == "submitted" and bal(conn, f"executor:{DOER}") == 0


# ---------- T27 ----------

def test_principal_forbidden_runs_no_timers_m3(env, monkeypatch):
    """M3/R45: у принципала ленивые таймеры — только после проверки `forbidden`."""
    from hep.core import timers
    cfg, conn = env
    task = mk(conn, cfg)
    calls = []
    real = timers.apply_due
    monkeypatch.setattr(timers, "apply_due", lambda conn, tid: calls.append(tid) or real(conn, tid))
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", actor="principal", actor_id=STRANGER)
    assert code(e) == "forbidden" and calls == []
    assert act(conn, cfg, task, "accept", actor="principal", actor_id=PRINCIPAL)["state"] == "settled"
    assert calls == [task["id"]]


def test_principal_review_sees_timer_result_m3(env):
    """После проверки принципала таймеры применяются и задача перечитывается: просроченная приёмка уже
    закрыта автоматически → `nothing_to_review` с `decided_by: auto`."""
    cfg, conn = env
    task = mk(conn, cfg)
    clock.advance(clock.parse_iso(task["review_by"]) - clock.now())
    with pytest.raises(HepError) as e:
        act(conn, cfg, task, "accept", actor="principal", actor_id=PRINCIPAL)
    assert code(e) == "nothing_to_review" and e.value.details == {"state": "settled", "decided_by": "auto"}


@pytest.mark.parametrize("winner,state", [("executor", "settled"), ("caller", "refunded")])
def test_resolve_decided_by_dispatcher_and_agent_history_r61(env, winner, state):
    """R61: `decided_by='dispatcher'` при любом исходе спора; агент видит действие как «диспетчер»,
    в базе остаётся сырой идентификатор (на нём держится R56)."""
    from hep.core import get_task
    cfg, conn = env
    task = mk(conn, cfg)
    act(conn, cfg, task, "dispute", "не то")
    resolve(conn, task["id"], winner, "решено", dispatcher="tg1")
    stored = load(conn, task)
    assert stored["state"] == state and stored["decided_by"] == "dispatcher"
    assert stored["history"][-1]["actor"] == "tg1"
    view = get_task(conn, agent_id=AGENT, task_id=task["id"], mandate_id=MND)
    assert view["decided_by"] == "dispatcher"
    assert view["history"][-1]["actor"] == "dispatcher"
    alias = executors.get_executor(conn, "tg1")["alias"]
    assert "tg1" not in str(view["history"]) and alias not in str(view["history"])


def test_agent_foreign_task_not_found_before_timers_r45(env, monkeypatch):
    """R45: агент с чужим (другого мандата) или неизвестным task_id → task_not_found, таймеры не трогаются."""
    from hep.core import timers
    cfg, conn = env
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        store.doc_put(conn, "mandate", "mnd_other", {**m, "id": "mnd_other"})
    task = mk(conn, cfg)
    clock.advance(clock.parse_iso(task["review_by"]) - clock.now())   # автоприёмка «должна»
    calls = []
    real = timers.apply_due
    monkeypatch.setattr(timers, "apply_due", lambda conn, tid: calls.append(tid) or real(conn, tid))
    for task_id in (task["id"], "tsk_nope"):
        with pytest.raises(HepError) as e:
            review_task(conn, task_id=task_id, decision="accept", actor="agent", actor_id=AGENT,
                        mandate_id="mnd_other", cfg=cfg)
        assert code(e) == "task_not_found"
    assert calls == []
    assert load(conn, task)["state"] == "submitted"
    with pytest.raises(HepError) as e:                                # своя: таймер применён, задача перечитана
        act(conn, cfg, task, "accept")
    assert code(e) == "nothing_to_review" and e.value.details == {"state": "settled", "decided_by": "auto"}
    assert calls == [task["id"]]


# ---------- R84: review_by после redo ----------

def merge_with_redo(conn) -> str:
    """Копия review_merge с redo_limit 1 (у стартовой доработок нет)."""
    from hep import templates
    with store.tx(conn):
        content = dict(templates.get_version(conn, "hep.dev/review_merge", "0.0.1")["content"])
        content.update(id="hep.test/merge-redo", redo_limit=1)
        templates.insert_version(conn, content, status="verified", visibility="public", owner="platform",
                                 created_by=None, assessed=templates.assess_verified(content),
                                 content_hash=templates.content_hash(content))
    return f"hep.test/merge-redo@{content['version']}"


def test_redo_clears_review_by_until_resubmit(env):
    from datetime import timedelta
    from hep.core import submit
    cfg, conn = env
    ref = merge_with_redo(conn)
    task = mk(conn, cfg, ref=ref)
    assert task["review_by"] is not None
    act(conn, cfg, task, "redo", "поправьте")
    stored = load(conn, task)
    assert stored["state"] == "accepted" and stored["review_by"] is None
    clock.advance(timedelta(hours=1))
    view = submit(conn, executor_id=DOER, task_id=task["id"], result=RESULT, cfg=cfg)
    resubmitted = load(conn, task)
    assert resubmitted["state"] == "submitted" and resubmitted["review_by"] is not None
    assert resubmitted["review_by"] == view["review_by"]
    assert resubmitted["review_by"] != task["review_by"]            # новый срок от новой сдачи


def test_redo_by_principal_also_clears_review_by(env):
    cfg, conn = env
    task = mk(conn, cfg, ref=WALK)
    act(conn, cfg, task, "redo", "ещё", actor="principal", actor_id=PRINCIPAL)
    assert load(conn, task)["review_by"] is None


# ---------- R76: принципал получает решение, если ему доставлено «Сдано» ----------

def submitted_through_core(conn, cfg, *, delivered):
    """Задача `accepted` → настоящая сдача (`task.submitted` принципалу); доставка — по флагу."""
    from hep.core import submit
    ref = merge_with_redo(conn)
    task = make_task(conn, template_ref=ref, state="accepted", executor_id=DOER, cfg=cfg)
    submit(conn, executor_id=DOER, task_id=task["id"], result=RESULT, cfg=cfg)
    [(event_id, _)] = events_of(conn, "task.submitted", task)
    assert deliveries(conn, event_id) == [PRINCIPAL]
    if delivered:
        with store.tx(conn):
            store.mark_delivered(conn, event_id, PRINCIPAL)
    return task


@pytest.mark.parametrize("decision,comment,kind,extra", [
    ("accept", None, "task.settled", []), ("redo", "поправьте", "task.redo", []),
    ("dispute", "не то", "task.disputed", ["tg1"])])
def test_principal_notified_of_agent_decision_after_delivered_submitted(env, decision, comment, kind, extra):
    cfg, conn = env
    task = submitted_through_core(conn, cfg, delivered=True)
    act(conn, cfg, task, decision, comment)
    [(event_id, _)] = events_of(conn, kind, task)
    assert deliveries(conn, event_id) == sorted([DOER, PRINCIPAL, *extra])


@pytest.mark.parametrize("decision,comment,kind,extra", [
    ("accept", None, "task.settled", []), ("redo", "поправьте", "task.redo", []),
    ("dispute", "не то", "task.disputed", ["tg1"])])
def test_principal_not_notified_if_submitted_not_delivered(env, decision, comment, kind, extra):
    cfg, conn = env
    task = submitted_through_core(conn, cfg, delivered=False)
    act(conn, cfg, task, decision, comment)
    [(event_id, _)] = events_of(conn, kind, task)
    assert deliveries(conn, event_id) == sorted([DOER, *extra])


def test_principal_notified_when_dispatcher_refunds_dispute(env):
    cfg, conn = env
    task = submitted_through_core(conn, cfg, delivered=True)
    act(conn, cfg, task, "dispute", "не то")
    with store.tx(conn):
        review.resolve(conn, _task.load(conn, task["id"]), "caller", "в пользу заказчика", "tg1")
    [(event_id, _)] = events_of(conn, "task.refunded", task)
    assert deliveries(conn, event_id) == sorted([DOER, "tg1", PRINCIPAL])
