"""Тесты скелета пути review_merge (T14): human → offered → take → submit → accept → settled.

Предусловия: прямые записи в базу (`doc`) и функции T02-T06 (mint, register_executor, set_skills).
Окружение (HEP_DISPATCHERS, HEP_MANDATE) выставлено так же, как `cfg`, чтобы пути без `cfg`
(get_task, list_tasks, cancel_task, executor_view, finish_refund) не читали чужой `.env`.
"""
import json
import re
from datetime import timedelta

import pytest

from hep import clock, haatpay, store, templates
from hep.core import _task, events, executors
from hep.core import (available_tasks, cancel_task, executor_view, get_task, human, list_tasks, my_tasks,
                      review_task, submit, take)
from hep.errors import HepError

MND = "mnd_demo"
REF = "hep.dev/review_merge@0.0.1"
AGENT = "agent-1"
INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов.",
}
RESULT = {"decision": "merged", "merge_url": "https://x/1"}


def put_mandate(conn, **over):
    m = {
        "id": MND,
        "principal": {"id": "demo", "name": "Демо-принципал HaaT", "kind": "individual", "telegram": None},
        "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
        "status": "active", "ledger": {"reserved": 0, "spent": 0},
    }
    m.update(over)
    store.doc_put(conn, "mandate", m["id"], m)
    return m


@pytest.fixture
def env(conn, cfg, frozen_clock, monkeypatch):
    monkeypatch.setenv("HEP_DISPATCHERS", "disp")
    monkeypatch.setenv("HEP_MANDATE", MND)
    templates.load_starters(conn)
    put_mandate(conn)
    with store.tx(conn):
        haatpay.mint(conn, "principal:demo", 10000, "старт")
    executors.register_executor(conn, chat_id=1, username="disp", name="Диспетчер")
    return conn


def mk(conn, cfg, **over):
    args = dict(agent_id=AGENT, template=REF, input=INPUT, route_to="@disp", idempotency_key="k1", cfg=cfg)
    args.update(over)
    return human(conn, **args)


def ledger(conn):
    return store.doc_get(conn, "mandate", MND)["ledger"]


def bal(conn, account):
    return haatpay.balance(conn, account)


def deliveries(conn, kind):
    rows = conn.execute(
        "SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id WHERE e.kind = ? "
        "ORDER BY d.recipient", (kind,)).fetchall()
    return [r["recipient"] for r in rows]


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def code(excinfo):
    return excinfo.value.code


# ---------- путь целиком ----------

def test_review_merge_happy_path(env, cfg):
    conn = env
    r = mk(conn, cfg)
    tid = r["task_id"]
    assert r["state"] == "offered" and r["terminal"] is False
    assert r["template"] == {"ref": REF, "status": "verified", "screened": False, "created": False}
    assert r["terms"]["reward"] == 20 and r["terms"]["net_to_executor"] == 18
    assert r["terms"]["risk"] == "R0" and r["terms"]["evidence"] == "L0"
    assert r["terms"]["offered_to"] == "@disp"
    assert r["terms"]["deadline_at"] and r["terms"]["accept_by"]
    assert isinstance(r["notices"], list) and r["next"]
    row = _task.load(conn, tid)
    assert haatpay.get_deal(conn, row["deal_id"])["balance"]["value"] == 20
    assert bal(conn, "principal:demo") == 9980
    assert ledger(conn) == {"reserved": 20, "spent": 0}
    assert deliveries(conn, "task.offered") == ["tg1"]

    t = take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    assert t["task_id"] == tid and t["state"] == "accepted"
    row = _task.load(conn, tid)
    assert row["executor_id"] == "tg1" and row["complete_by"] == "2026-11-13T21:00:00+00:00"

    s = submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    assert s["state"] == "submitted"
    row = _task.load(conn, tid)
    assert row["ever_submitted"] == 1 and row["result"] == RESULT
    assert row["submitted_at"] == "2026-11-13T09:00:00+00:00"
    assert row["review_by"] == "2026-11-13T21:00:00+00:00"
    assert ledger(conn) == {"reserved": 20, "spent": 0}     # деньги в сделке до приёмки

    done = review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    assert done["state"] == "settled" and done["terminal"] is True
    assert done["decided_by"] == "agent"
    assert done["payout"]["net"] == 18 and done["payout"]["fee"] == 2 and done["payout"]["status"] == "succeeded"
    assert bal(conn, "executor:tg1") == 18
    assert bal(conn, "fee:haat") == 2
    assert ledger(conn) == {"reserved": 0, "spent": 20}
    assert haatpay.audit(conn)["ok"]
    assert [h["state"] for h in done["history"]] == ["offered", "accepted", "submitted", "settled"]
    assert deliveries(conn, "task.settled") == ["tg1"]
    assert deliveries(conn, "task.submitted") == []          # принципал без Telegram: получателей нет


# ---------- human: идемпотентность и порядок проверок ----------

def test_idempotent_human(env, cfg):
    conn = env
    a = mk(conn, cfg)
    b = mk(conn, cfg)
    assert a["task_id"] == b["task_id"]
    assert count(conn, "task") == 1 and bal(conn, "principal:demo") == 9980
    assert ledger(conn)["reserved"] == 20 and count(conn, "events") >= 1
    assert len(deliveries(conn, "task.offered")) == 1


def test_idempotent_replay_returns_current_state(env, cfg):
    conn = env
    a = mk(conn, cfg)
    take(conn, executor_id="tg1", task_id=a["task_id"], cfg=cfg)
    b = mk(conn, cfg)
    assert b["task_id"] == a["task_id"] and b["state"] == "accepted"


def test_idempotency_conflict(env, cfg):
    conn = env
    mk(conn, cfg)
    for over in ({"input": {**INPUT, "title": "Другой заголовок"}}, {"route_to": None}, {"reward": 20 + 1}):
        with pytest.raises(HepError) as e:
            mk(conn, cfg, **over)
        assert code(e) in ("idempotency_conflict",)
    assert count(conn, "task") == 1 and ledger(conn)["reserved"] == 20


def test_same_key_other_mandate_is_independent(env, cfg):
    conn = env
    put_mandate(conn, id="mnd_other")
    a = mk(conn, cfg)
    b = mk(conn, cfg, mandate_id="mnd_other")
    assert a["task_id"] != b["task_id"]


def test_missing_key_generates_unique_keys(env, cfg):
    conn = env
    a = mk(conn, cfg, idempotency_key=None)
    b = mk(conn, cfg, idempotency_key=None)
    assert a["task_id"] != b["task_id"]
    keys = [r["idempotency_key"] for r in conn.execute("SELECT idempotency_key FROM task")]
    assert len(set(keys)) == 2 and all(len(k) == 32 for k in keys)


def test_mandate_checked_before_template_and_input(env, cfg):
    conn = env
    with pytest.raises(HepError) as e:       # ничего о шаблонах: сначала мандат
        mk(conn, cfg, mandate_id="mnd_nope", template="hep.dev/net-takogo@0.0.1")
    assert code(e) == "no_mandate"
    put_mandate(conn, id="mnd_rev", status="revoked")
    with pytest.raises(HepError) as e:
        mk(conn, cfg, mandate_id="mnd_rev", input={})
    assert code(e) == "mandate_revoked"
    put_mandate(conn, id="mnd_old", valid_until="2026-01-01T00:00:00+00:00")
    with pytest.raises(HepError) as e:
        mk(conn, cfg, mandate_id="mnd_old", input={})
    assert code(e) == "mandate_expired"
    put_mandate(conn, id="mnd_mine", agent="agent-2")
    with pytest.raises(HepError) as e:
        mk(conn, cfg, mandate_id="mnd_mine", template="hep.dev/net-takogo@0.0.1")
    assert code(e) == "agent_mismatch"
    assert count(conn, "task") == 0


def test_envelope_is_checked_first(env, cfg):
    conn = env
    for over in ({"input": "строка"}, {"reward": "20"}, {"reward": True}, {"template": 5},
                 {"route_to": ""}, {"idempotency_key": ""}, {"parent_task": 3}):
        with pytest.raises(HepError) as e:
            mk(conn, cfg, mandate_id="mnd_nope", **over)
        assert code(e) == "bad_input", over


def test_unknown_template_and_mask(env, cfg):
    conn = env
    for ref in ("hep.dev/net-takogo@0.0.1", "hep.dev/review_merge@9.9.9", "мусор"):
        with pytest.raises(HepError) as e:
            mk(conn, cfg, template=ref)
        assert code(e) == "template_not_found"
    put_mandate(conn, templates=["hep.demo/*"])
    with pytest.raises(HepError) as e:
        mk(conn, cfg)
    assert code(e) == "template_denied"
    assert count(conn, "task") == 0 and bal(conn, "principal:demo") == 10000


def test_inline_description_not_implemented_yet(env, cfg):
    with pytest.raises(HepError) as e:
        mk(env, cfg, template={"title": "x"})
    assert code(e) == "bad_template"
    put_mandate(env)
    with pytest.raises(HepError) as e:       # мандат всё равно первым
        mk(env, cfg, mandate_id="mnd_nope", template={"title": "x"})
    assert code(e) == "no_mandate"


def test_draft_template_not_implemented(env, cfg):
    conn = env
    content = json.loads(json.dumps(templates.get_version(conn, "hep.dev/review_merge", "0.0.1")["content"]))
    content["id"] = "p.demo/chernovik"
    h = templates.content_hash(content)
    with store.tx(conn):
        templates.insert_version(conn, content, status="draft", visibility="private", owner="demo",
                                 created_by=AGENT, assessed=templates.assess_verified(content), content_hash=h)
    with pytest.raises(HepError) as e:
        mk(conn, cfg, template="p.demo/chernovik@0.0.1")
    assert code(e) == "not_implemented"
    put_mandate(conn, allow_drafts=False)
    with pytest.raises(HepError) as e:       # мандат раньше «не реализовано»
        mk(conn, cfg, template="p.demo/chernovik@0.0.1")
    assert code(e) == "drafts_denied"


def test_bad_input_has_path(env, cfg):
    bad = {k: v for k, v in INPUT.items() if k != "mr_url"}
    with pytest.raises(HepError) as e:
        mk(env, cfg, input=bad)
    assert code(e) == "bad_input"
    assert e.value.details["path"] == "/mr_url"
    with pytest.raises(HepError) as e:
        mk(env, cfg, input={**INPUT, "title": "ab"})
    assert code(e) == "bad_input" and e.value.details["path"] == "/title"
    assert "schema" in e.value.details
    with pytest.raises(HepError) as e:
        mk(env, cfg, input={**INPUT, "lishnee": 1})
    assert code(e) == "bad_input" and e.value.details["path"] == "/lishnee"
    assert count(env, "task") == 0 and bal(env, "principal:demo") == 10000


def test_reward_rules_fixed(env, cfg):
    mk(env, cfg, reward=20, idempotency_key="a")          # равна цене — можно
    with pytest.raises(HepError) as e:
        mk(env, cfg, reward=25, idempotency_key="b")
    assert code(e) == "bad_reward"


def test_budget_limits_and_wallet(env, cfg):
    conn = env
    put_mandate(conn, limits={"per_task": 10, "total": 5000})
    with pytest.raises(HepError) as e:
        mk(conn, cfg)
    assert code(e) == "over_limit"
    put_mandate(conn, limits={"per_task": 500, "total": 30})
    mk(conn, cfg, idempotency_key="a")
    with pytest.raises(HepError) as e:
        mk(conn, cfg, idempotency_key="b")
    assert code(e) == "no_budget"
    put_mandate(conn, id="mnd_poor", account="principal:poor")
    with pytest.raises(HepError) as e:
        mk(conn, cfg, mandate_id="mnd_poor")
    assert code(e) == "insufficient_funds"
    assert count(conn, "task") == 1 and ledger(conn)["reserved"] == 20
    assert store.doc_get(conn, "mandate", "mnd_poor")["ledger"]["reserved"] == 0


def test_human_is_atomic_when_a_late_step_fails(env, cfg, monkeypatch):
    conn = env

    def boom(*a, **k):
        raise RuntimeError("сбой после оплаты и резерва")

    monkeypatch.setattr(events, "emit", boom)
    with pytest.raises(RuntimeError):
        mk(conn, cfg)
    assert count(conn, "task") == 0
    assert store.doc_list(conn, "deal") == [] and store.doc_list(conn, "payment") == []
    assert bal(conn, "principal:demo") == 10000
    assert ledger(conn) == {"reserved": 0, "spent": 0}
    assert haatpay.audit(conn)["ok"]


def test_route_to_and_eligibility(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=2, username="bob", name="Боб")
    with pytest.raises(HepError) as e:       # адресат без навыка dev.review
        mk(conn, cfg, route_to="@bob")
    assert code(e) == "not_eligible"
    assert count(conn, "task") == 0
    executors.set_skills(conn, "tg2", ["dev.review"])
    r = mk(conn, cfg, route_to="@bob")
    assert r["terms"]["offered_to"] == "@bob" and deliveries(conn, "task.offered") == ["tg2"]
    r2 = mk(conn, cfg, route_to="@nikto", idempotency_key="k2")     # не писал боту: предупреждение
    assert any("не зарегистрирован" in n for n in r2["notices"])
    assert deliveries(conn, "task.offered") == ["tg2"]


def test_offer_goes_to_everyone_with_the_skill(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=2, username="bob", name="Боб")
    executors.register_executor(conn, chat_id=3, username="eve", name="Ева")
    executors.set_skills(conn, "tg2", ["dev.review"])
    mk(conn, cfg, route_to=None)
    assert deliveries(conn, "task.offered") == ["tg1", "tg2"]    # диспетчер и носитель навыка


def test_parent_task(env, cfg):
    conn = env
    first = mk(conn, cfg)
    r = mk(conn, cfg, parent_task=first["task_id"], idempotency_key="k2")
    assert r["parent_task"] == first["task_id"]
    with pytest.raises(HepError) as e:
        mk(conn, cfg, parent_task="tsk_net", idempotency_key="k3")
    assert code(e) == "task_not_found"
    put_mandate(conn, id="mnd_other")
    with pytest.raises(HepError) as e:       # задача чужого мандата
        mk(conn, cfg, mandate_id="mnd_other", parent_task=first["task_id"], idempotency_key="k4")
    assert code(e) == "task_not_found"


# ---------- take ----------

def test_take_race_second_gets_unavailable(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=2, username="bob", name="Боб")
    executors.set_skills(conn, "tg2", ["dev.review"])
    tid = mk(conn, cfg, route_to=None)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert code(e) == "task_unavailable"
    with pytest.raises(HepError) as e:       # и повтор тем же исполнителем
        take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    assert code(e) == "task_unavailable"
    assert _task.load(conn, tid)["executor_id"] == "tg1"
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg2", task_id="tsk_net", cfg=cfg)
    assert code(e) == "task_unavailable"


def test_take_checks_skills_route_busy(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=2, username="bob", name="Боб")
    tid = mk(conn, cfg, route_to=None)["task_id"]
    with pytest.raises(HepError) as e:       # нет навыка
        take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert code(e) == "forbidden"
    with pytest.raises(HepError) as e:       # не зарегистрирован
        take(conn, executor_id="tg99", task_id=tid, cfg=cfg)
    assert code(e) == "forbidden"
    executors.set_skills(conn, "tg2", ["dev.review"])
    routed = mk(conn, cfg, route_to="@disp", idempotency_key="k2")["task_id"]
    with pytest.raises(HepError) as e:       # адресована другому
        take(conn, executor_id="tg2", task_id=routed, cfg=cfg)
    assert code(e) == "forbidden"
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    third = mk(conn, cfg, route_to=None, idempotency_key="k3")["task_id"]
    with pytest.raises(HepError) as e:       # уже занят
        take(conn, executor_id="tg2", task_id=third, cfg=cfg)
    assert code(e) == "executor_busy"
    assert _task.load(conn, third)["state"] == "offered"


def test_take_by_excluded_executor_unavailable(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    with store.tx(conn):
        t = _task.load(conn, tid)
        t["excluded"] = ["tg1"]
        _task.save(conn, t)
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    assert code(e) == "task_unavailable"


# ---------- submit ----------

def test_submit_invalid_result_keeps_state(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    with pytest.raises(HepError) as e:
        submit(conn, executor_id="tg1", task_id=tid, result={"decision": "merged"}, cfg=cfg)
    assert code(e) == "bad_result" and e.value.details["slot"] == "merge_url"
    row = _task.load(conn, tid)
    assert row["state"] == "accepted" and row["result"] is None and row["ever_submitted"] == 0
    assert row["submitted_at"] is None
    assert deliveries(conn, "task.submitted") == []
    s = submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)    # исправил — прошло
    assert s["state"] == "submitted"


def test_submit_state_and_owner_checks(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=2, username="bob", name="Боб")
    tid = mk(conn, cfg)["task_id"]
    with pytest.raises(HepError) as e:       # ещё не взята
        submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    assert code(e) == "task_unavailable"
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    with pytest.raises(HepError) as e:       # чужая задача
        submit(conn, executor_id="tg2", task_id=tid, result=RESULT, cfg=cfg)
    assert code(e) == "forbidden"
    submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    with pytest.raises(HepError) as e:       # повторная сдача
        submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    assert code(e) == "task_unavailable"
    with pytest.raises(HepError) as e:
        submit(conn, executor_id="tg1", task_id="tsk_net", result=RESULT, cfg=cfg)
    assert code(e) == "task_unavailable"


def test_submit_notifies_principal_when_registered(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=7, username="boss", name="Принципал")
    put_mandate(conn, principal={"id": "demo", "name": "Демо", "kind": "individual", "telegram": "@boss"})
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    assert deliveries(conn, "task.submitted") == ["tg7"]


# ---------- cancel ----------

def test_cancel_before_submit_refunds(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    r = cancel_task(conn, agent_id=AGENT, task_id=tid, reason="не нужно", mandate_id=MND)
    assert r["state"] == "cancelled" and r["terminal"] is True
    assert bal(conn, "principal:demo") == 10000
    assert ledger(conn) == {"reserved": 0, "spent": 0}
    assert haatpay.audit(conn)["ok"]
    assert deliveries(conn, "task.cancelled") == []                # исполнителя не было
    again = cancel_task(conn, agent_id=AGENT, task_id=tid, reason="повтор", mandate_id=MND)
    assert again["state"] == "cancelled" and bal(conn, "principal:demo") == 10000
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    assert code(e) == "task_unavailable"


def test_cancel_accepted_notifies_executor(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    r = cancel_task(conn, agent_id=AGENT, task_id=tid, reason="передумал", mandate_id=MND)
    assert r["state"] == "cancelled" and bal(conn, "principal:demo") == 10000
    assert deliveries(conn, "task.cancelled") == ["tg1"]
    with pytest.raises(HepError) as e:       # исполнитель уже не может сдать
        submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    assert code(e) == "task_unavailable"


def test_cancel_after_submit_too_late(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    with pytest.raises(HepError) as e:
        cancel_task(conn, agent_id=AGENT, task_id=tid, reason="уже поздно", mandate_id=MND)
    assert code(e) == "too_late"
    assert _task.load(conn, tid)["state"] == "submitted"
    assert bal(conn, "principal:demo") == 9980 and ledger(conn)["reserved"] == 20


def test_cancel_during_redo_too_late_and_settled_too_late(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    with store.tx(conn):                      # доработка: accepted при ever_submitted=1
        t = _task.load(conn, tid)
        t["ever_submitted"] = 1
        _task.save(conn, t)
    with pytest.raises(HepError) as e:
        cancel_task(conn, agent_id=AGENT, task_id=tid, reason="x", mandate_id=MND)
    assert code(e) == "too_late"
    assert _task.load(conn, tid)["state"] == "accepted"


def test_cancel_foreign_or_unknown_task(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    put_mandate(conn, id="mnd_other")
    for kw in ({"task_id": "tsk_net", "mandate_id": MND}, {"task_id": tid, "mandate_id": "mnd_other"}):
        with pytest.raises(HepError) as e:
            cancel_task(conn, agent_id=AGENT, reason="x", **kw)
        assert code(e) == "task_not_found"
    assert _task.load(conn, tid)["state"] == "offered"


# ---------- review_task ----------

def submitted_task(conn, cfg):
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    return tid


def test_review_not_submitted_is_nothing_to_review(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    for state_setup in (None, "accepted"):
        if state_setup:
            take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
        with pytest.raises(HepError) as e:
            review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
        assert code(e) == "nothing_to_review"
    assert bal(conn, "executor:tg1") == 0 and ledger(conn) == {"reserved": 20, "spent": 0}


def test_review_double_accept_pays_once(env, cfg):
    conn = env
    tid = submitted_task(conn, cfg)
    review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    with pytest.raises(HepError) as e:
        review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    assert code(e) == "nothing_to_review"
    assert e.value.details["state"] == "settled"
    assert bal(conn, "executor:tg1") == 18 and ledger(conn) == {"reserved": 0, "spent": 20}


def test_review_redo_dispute_not_implemented_and_money_stays(env, cfg):
    conn = env
    tid = submitted_task(conn, cfg)
    for decision in ("redo", "dispute"):
        with pytest.raises(HepError) as e:
            review_task(conn, task_id=tid, decision=decision, comment="почему", actor_id=AGENT,
                        mandate_id=MND, cfg=cfg)
        assert code(e) == "not_implemented"
    with pytest.raises(HepError) as e:
        review_task(conn, task_id=tid, decision="bogus", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    assert code(e) == "bad_input"
    with pytest.raises(HepError) as e:       # принципал — T24
        review_task(conn, task_id=tid, decision="accept", actor="principal", actor_id="tg7",
                    mandate_id=MND, cfg=cfg)
    assert code(e) == "not_implemented"
    assert _task.load(conn, tid)["state"] == "submitted" and bal(conn, "executor:tg1") == 0


def test_review_checks_mandate_and_ownership(env, cfg):
    conn = env
    tid = submitted_task(conn, cfg)
    put_mandate(conn, id="mnd_other")
    with pytest.raises(HepError) as e:
        review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id="mnd_other", cfg=cfg)
    assert code(e) == "task_not_found"
    with pytest.raises(HepError) as e:
        review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id="mnd_nope", cfg=cfg)
    assert code(e) == "no_mandate"
    put_mandate(conn, agent="agent-2")
    with pytest.raises(HepError) as e:
        review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    assert code(e) == "agent_mismatch"
    assert _task.load(conn, tid)["state"] == "submitted"


def test_review_comment_saved(env, cfg):
    conn = env
    tid = submitted_task(conn, cfg)
    review_task(conn, task_id=tid, decision="accept", comment="спасибо", actor_id=AGENT,
                mandate_id=MND, cfg=cfg)
    assert _task.load(conn, tid)["extra"]["last_comment"] == "спасибо"


# ---------- views ----------

def test_agent_view_hides_executor_identity(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    with store.tx(conn):                     # у фото внутреннее поле path; агент его не видит
        t = _task.load(conn, tid)
        t["extra"] = {"note": "служебное"}
        _task.save(conn, t)
    submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    with store.tx(conn):
        t = _task.load(conn, tid)
        t["result"] = {**RESULT, "photos": [{"sha256": "ab", "bytes": 3, "path": "/srv/media/x.jpg"}]}
        _task.save(conn, t)
    view = get_task(conn, agent_id=AGENT, task_id=tid, mandate_id=MND)
    text = json.dumps([view, list_tasks(conn, agent_id=AGENT, mandate_id=MND)], ensure_ascii=False)
    for secret in ("tg1", "path", "/srv/media", "Диспетчер", "chat_id", "executor_id"):
        assert secret not in text, secret
    assert not re.search(r"\bdisp\b", text)        # ник исполнителя (слово «dispute» в подсказке — не он)
    ex = executors.get_executor(conn, "tg1")
    assert view["executor"] == ex["alias"]
    assert view["evidence"]["executor"] == {"alias": ex["alias"], "legal_status": "self_employed_demo"}
    assert view["result"]["photos"] == [{"sha256": "ab", "bytes": 3}]
    assert view["state"] == "submitted" and view["redo"] == "0/0"
    assert view["evidence"]["level"] == "L0" and view["evidence"]["lenient"] is False
    assert view["evidence"]["accepted_at"] and view["evidence"]["submitted_at"]
    assert all(set(h) == {"state", "at", "actor", "note"} for h in view["history"])
    assert "review_task" in view["next"]


def test_agent_view_shape_and_result_visibility(env, cfg):
    conn = env
    tid = mk(conn, cfg, route_to=None)["task_id"]
    v = get_task(conn, agent_id=AGENT, task_id=tid, mandate_id=MND)
    assert v["task_id"] == tid and v["state"] == "offered" and v["reward"] == 20
    assert v["template"] == {"ref": REF, "status": "verified"}
    assert v["executor"] is None and v["aborts"] == [] and v["decided_by"] is None and v["payout"] is None
    assert "result" not in v and "evidence" not in v
    assert v["brief"].startswith("Ревью и мерж")
    assert v["created_at"] == "2026-11-13T09:00:00+00:00" and v["deadline_at"] == "2026-11-15T09:00:00+00:00"
    assert v["work_by"] == "2026-11-14T21:00:00+00:00" and v["accept_by"] == "2026-11-13T21:00:00+00:00"
    assert v["complete_by"] is None and v["review_by"] is None and v["parent_task"] is None
    assert v["history"][0]["state"] == "offered"


def test_get_task_scoped_to_mandate(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    put_mandate(conn, id="mnd_other")
    for kw in ({"task_id": "tsk_net", "mandate_id": MND}, {"task_id": tid, "mandate_id": "mnd_other"}):
        with pytest.raises(HepError) as e:
            get_task(conn, agent_id=AGENT, **kw)
        assert code(e) == "task_not_found"
    with pytest.raises(HepError) as e:
        get_task(conn, agent_id=AGENT, task_id=tid, mandate_id="mnd_nope")
    assert code(e) == "no_mandate"
    assert get_task(conn, agent_id=AGENT, task_id=tid)["task_id"] == tid       # HEP_MANDATE из окружения


def test_list_tasks_newest_first_and_filters(env, cfg):
    conn = env
    a = mk(conn, cfg, idempotency_key="a")["task_id"]
    clock.advance(timedelta(minutes=5))
    b = mk(conn, cfg, idempotency_key="b")["task_id"]
    clock.advance(timedelta(minutes=5))
    c = mk(conn, cfg, idempotency_key="c")["task_id"]
    cancel_task(conn, agent_id=AGENT, task_id=a, reason="x", mandate_id=MND)
    put_mandate(conn, id="mnd_other")
    mk(conn, cfg, mandate_id="mnd_other", idempotency_key="z")
    ids = [t["task_id"] for t in list_tasks(conn, agent_id=AGENT, mandate_id=MND)]
    assert ids == [c, b, a]
    assert [t["task_id"] for t in list_tasks(conn, agent_id=AGENT, mandate_id=MND, state="offered")] == [c, b]
    assert [t["task_id"] for t in list_tasks(conn, agent_id=AGENT, mandate_id=MND, state="cancelled")] == [a]
    assert [t["task_id"] for t in list_tasks(conn, agent_id=AGENT, mandate_id=MND, template="hep.dev/review_merge")] == [c, b, a]
    assert list_tasks(conn, agent_id=AGENT, mandate_id=MND, template="hep.demo/walk") == []
    assert len(list_tasks(conn, agent_id=AGENT, mandate_id=MND, limit=2)) == 2
    with pytest.raises(HepError) as e:
        list_tasks(conn, agent_id=AGENT, mandate_id=MND, state="bogus")
    assert code(e) == "bad_input"
    with pytest.raises(HepError) as e:
        list_tasks(conn, agent_id=AGENT, mandate_id="mnd_nope")
    assert code(e) == "no_mandate"


def test_executor_view_and_task_lists(env, cfg):
    conn = env
    executors.register_executor(conn, chat_id=3, username="eve", name="Ева")
    tid = mk(conn, cfg, route_to=None)["task_id"]
    v = executor_view(conn, tid)
    assert v["task_id"] == tid and v["state"] == "offered"
    assert v["title"] == "Финальное код-ревью и мерж MR"
    assert v["brief"].startswith("Ревью и мерж: «Повтор заказа из истории»")
    assert [s["name"] for s in v["slots"]] == ["decision", "merge_url", "comments", "reason"]
    assert v["rendered"]["brief"] == v["brief"]
    assert v["reward"] == 20 and v["net"] == 18 and v["principal_name"] == "Демо-принципал HaaT"
    assert v["prohibited"] == [] and v["accept_by"] and v["deadline_at"] and v["work_by"]
    assert "agent_id" not in v and AGENT not in json.dumps(v, ensure_ascii=False)
    with pytest.raises(HepError) as e:
        executor_view(conn, "tsk_net")
    assert code(e) == "task_not_found"

    assert [x["task_id"] for x in available_tasks(conn, "tg1", cfg)] == [tid]
    assert available_tasks(conn, "tg3", cfg) == []                  # нет навыка
    assert my_tasks(conn, "tg1") == []
    take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    assert available_tasks(conn, "tg1", cfg) == []                  # занят / задача уже не offered
    assert [(x["task_id"], x["state"]) for x in my_tasks(conn, "tg1")] == [(tid, "accepted")]
    submit(conn, executor_id="tg1", task_id=tid, result=RESULT, cfg=cfg)
    assert [(x["task_id"], x["state"]) for x in my_tasks(conn, "tg1")] == [(tid, "submitted")]
    review_task(conn, task_id=tid, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    assert my_tasks(conn, "tg1") == []


def test_available_tasks_skips_hidden(env, cfg):
    conn = env
    tid = mk(conn, cfg)["task_id"]
    with store.tx(conn):
        t = _task.load(conn, tid)
        t["excluded"] = ["tg1"]
        _task.save(conn, t)
    assert available_tasks(conn, "tg1", cfg) == []


def test_task_photos(env, cfg):
    from hep.core import task_photos
    conn = env
    tid = mk(conn, cfg)["task_id"]
    assert task_photos(conn, tid) == []
    with store.tx(conn):
        t = _task.load(conn, tid)
        t["result"] = {"photos": [{"sha256": str(i), "path": f"/m/{i}.jpg"} for i in range(15)]}
        _task.save(conn, t)
    paths = task_photos(conn, tid)
    assert len(paths) == 12 and str(paths[0]) == "/m/0.jpg"
