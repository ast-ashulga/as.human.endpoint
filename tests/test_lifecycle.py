"""T23: жизненный цикл на стороне исполнителя — take, hide, abort, переназначение, отмена.

Предусловия строятся через `tests/helpers` (`init_db`, `make_task`, `make_draft`): задачи сразу в нужном
состоянии, с настоящей сделкой и резервом мандата. Получателей событий по невзятым задачам (R35, T25) тесты
не проверяют — только строки `events` (вид и данные); получатели — только там, где это исполнитель задачи.
"""
import threading
from datetime import timedelta

import pytest

from hep import clock, haatpay, store, templates
from hep.core import _task, executors, lifecycle, timers
from hep.core import available_tasks, cancel_task, hide, abort, my_tasks, submit, take
from hep.errors import HepError
from tests.helpers import hep_env, init_db, make_draft, make_task

WALK = "hep.demo/walk@0.0.1"          # без навыков: предлагается всем
REVIEW = "hep.dev/review_merge@0.0.1"  # навык dev.review
MND = "mnd_demo"
AGENT = "test-agent"
PRINCIPAL = "principal:demo"
OLD_RESULT = {"impressions": "прежний результат"}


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


def mk(conn, cfg, state="offered", ref=WALK, **kw):
    return make_task(conn, template_ref=ref, state=state, cfg=cfg, **kw)


def code(excinfo):
    return excinfo.value.code


def load(conn, tid):
    with store.tx(conn):
        return _task.load(conn, tid)


def bal(conn):
    return haatpay.balance(conn, PRINCIPAL)


def ledger(conn):
    return store.doc_get(conn, "mandate", MND)["ledger"]


def events_of(conn, tid, kind=None):
    sql = "SELECT id, kind, data FROM events WHERE task_id = ?" + (" AND kind = ?" if kind else "") + " ORDER BY id"
    rows = conn.execute(sql, (tid, kind) if kind else (tid,)).fetchall()
    return [{"id": r["id"], "kind": r["kind"], "data": store.loads(r["data"])} for r in rows]


def recipients(conn, event_id):
    return sorted(r["recipient"] for r in conn.execute(
        "SELECT recipient FROM event_delivery WHERE event_id = ?", (event_id,)))


def visible(conn, cfg, executor_id):
    return [v["task_id"] for v in available_tasks(conn, executor_id, cfg)]


def assert_refunded(conn, before):
    assert bal(conn) == before
    assert ledger(conn)["reserved"] == 0
    assert haatpay.audit(conn)["ok"]


def add_template_with_redo_limit(conn, limit: int) -> str:
    """Версия шаблона прогулки с другим `redo_limit` (у стартовых — 0 или 1)."""
    with store.tx(conn):
        content = dict(templates.get_version(conn, "hep.demo/walk", "0.0.1")["content"])
        content.update(id="hep.test/walk-redo", redo_limit=limit)
        templates.insert_version(conn, content, status="verified", visibility="public", owner="platform",
                                 created_by=None, assessed=templates.assess_verified(content),
                                 content_hash=templates.content_hash(content))
    return f"hep.test/walk-redo@{content['version']}"


# ---------------------------------------------------------------------------------------------- abort

def test_abort_requires_reason(env):
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    for reason in ("", "   ", None, 5):
        with pytest.raises(HepError) as e:
            abort(conn, executor_id="tg2", task_id=tid, reason=reason, cfg=cfg)
        assert code(e) == "bad_input"
    t = load(conn, tid)
    assert t["state"] == "accepted" and t["executor_id"] == "tg2" and t["aborts"] == []
    assert events_of(conn, tid, "task.aborted") == []


def test_abort_only_by_holder_of_accepted(env):
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    with pytest.raises(HepError) as e:
        abort(conn, executor_id="tg3", task_id=tid, reason="не моё", cfg=cfg)
    assert code(e) == "forbidden"
    offered = mk(conn, cfg)["id"]
    with pytest.raises(HepError) as e:
        abort(conn, executor_id="tg2", task_id=offered, reason="x", cfg=cfg)
    assert code(e) == "task_unavailable"
    with pytest.raises(HepError) as e:
        abort(conn, executor_id="tg2", task_id="tsk_net", reason="x", cfg=cfg)
    assert code(e) == "task_unavailable"
    assert load(conn, tid)["state"] == "accepted"


def test_abort_requeue_excludes_aborter(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg)["id"]
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    clock.advance(timedelta(hours=1))
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не успеваю", cfg=cfg) == "requeued"
    t = load(conn, tid)
    assert t["state"] == "offered" and t["executor_id"] is None
    assert t["excluded"] == ["tg2"] and t["reassign_count"] == 1
    assert t["complete_by"] is None
    sla = templates.get_version(conn, "hep.demo/walk", "0.0.1")["content"]["sla"]
    assert t["accept_by"] == clock.iso(min(clock.now() + clock.parse_duration(sla["accept_within"]),
                                           clock.parse_iso(t["work_by"])))
    assert t["aborts"] == [{"executor_id": "tg2", "alias": executors.get_executor(conn, "tg2")["alias"],
                            "reason": "не успеваю", "at": clock.iso(clock.now())}]
    assert [e["data"] for e in events_of(conn, tid, "task.aborted")] == [{"reason": "не успеваю"}]
    assert len(events_of(conn, tid, "task.offered")) == 1
    assert tid not in visible(conn, cfg, "tg2")          # отказавшемуся больше не предлагается
    assert tid in visible(conn, cfg, "tg3")              # а другим — да
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert code(e) == "task_unavailable"
    # повторный abort уже переназначенной задачи — деньги не двигаются
    with pytest.raises(HepError) as e:
        abort(conn, executor_id="tg2", task_id=tid, reason="ещё раз", cfg=cfg)
    assert code(e) == "task_unavailable"
    assert bal(conn) == before - t["reward"] and ledger(conn)["reserved"] == t["reward"]


def test_two_reassignments_then_expired(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg)["id"]
    outcomes = []
    for executor_id in ("tg2", "tg3", "tg4"):
        take(conn, executor_id=executor_id, task_id=tid, cfg=cfg)
        outcomes.append(abort(conn, executor_id=executor_id, task_id=tid, reason="не могу", cfg=cfg))
    assert outcomes == ["requeued", "requeued", "closed"]
    t = load(conn, tid)
    assert t["state"] == "expired" and t["executor_id"] is None and t["reassign_count"] == 2
    assert {"tg2", "tg3"} <= set(t["excluded"])
    assert [a["executor_id"] for a in t["aborts"]] == ["tg2", "tg3", "tg4"]
    assert len(events_of(conn, tid, "task.expired")) == 1
    assert len(events_of(conn, tid, "task.offered")) == 2
    assert t["extra"]["refund"]["amount"] == t["reward"]
    assert_refunded(conn, before)


def test_routed_abort_expires(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg, "accepted", executor_id="tg2", route_to="@u2")["id"]
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не моё", cfg=cfg) == "closed"
    t = load(conn, tid)
    assert t["state"] == "expired" and t["executor_id"] is None and t["reassign_count"] == 0
    assert [e["data"] for e in events_of(conn, tid, "task.aborted")] == [{"reason": "не моё"}]
    assert len(events_of(conn, tid, "task.expired")) == 1
    assert events_of(conn, tid, "task.offered") == []
    assert_refunded(conn, before)


def test_abort_during_redo_returns_submitted_no_more_redo(env):
    cfg, conn = env
    ref = add_template_with_redo_limit(conn, 2)
    t0 = mk(conn, cfg, "accepted", ref=ref, executor_id="tg2", ever_submitted=1, redo_count=1,
            result=OLD_RESULT, route_to="@u2")   # адресная: правило 1 раньше правила 2
    tid, reserved = t0["id"], ledger(conn)["reserved"]
    before = bal(conn)
    clock.advance(timedelta(hours=3))
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не успеваю доделать", cfg=cfg) == "returned"
    t = load(conn, tid)
    assert t["state"] == "submitted" and t["result"] == OLD_RESULT
    assert t["redo_count"] == 2                        # = redo_limit: доработок больше нет
    assert t["executor_id"] == "tg2"                   # выплата при приёмке — ему
    sla = templates.get_version(conn, "hep.test/walk-redo", "0.0.1")["content"]["sla"]
    expected = min(clock.now() + clock.parse_duration(sla["review_within"]), clock.parse_iso(t["deadline_at"]))
    assert t["review_by"] == clock.iso(expected) and t["review_by"] != t0["review_by"]
    assert t["aborts"][0]["reason"] == "не успеваю доделать"
    # деньги в сделке, резерв не тронут
    assert bal(conn) == before and ledger(conn)["reserved"] == reserved
    assert haatpay.get_deal(conn, t["deal_id"])["status"] == "opened"
    assert events_of(conn, tid, "task.expired") == [] and events_of(conn, tid, "task.offered") == []


def test_abort_during_redo_emits_submitted_to_principal(tmp_path, frozen_clock, monkeypatch):
    """R87: возврат в `submitted` с прежним результатом эмитит `task.submitted` принципалу (как обычная сдача)
    в той же транзакции; состояние и деньги не меняются."""
    cfg, conn = init_db(tmp_path, principal_tg="@boss")
    hep_env(monkeypatch, cfg)
    for chat, name in ((2, "u2"), (5, "boss")):
        executors.register_executor(conn, chat_id=chat, username=name, name=name)
    t0 = mk(conn, cfg, "accepted", executor_id="tg2", ever_submitted=1, redo_count=0, result=OLD_RESULT)
    before = bal(conn)
    assert abort(conn, executor_id="tg2", task_id=t0["id"], reason="не успеваю", cfg=cfg) == "returned"
    [ev] = events_of(conn, t0["id"], "task.submitted")
    assert recipients(conn, ev["id"]) == ["tg5"]
    task_kinds = [e["kind"] for e in events_of(conn, t0["id"]) if e["kind"].startswith("task.")]
    assert task_kinds == ["task.aborted", "task.submitted"]
    assert load(conn, t0["id"])["state"] == "submitted" and bal(conn) == before


def test_abort_during_redo_without_principal_has_no_recipients(env):
    """R87: получатели как у обычной сдачи — принципала нет (не писал боту), доставок нет, событие есть."""
    cfg, conn = env
    t0 = mk(conn, cfg, "accepted", executor_id="tg2", ever_submitted=1, redo_count=0, result=OLD_RESULT)
    assert abort(conn, executor_id="tg2", task_id=t0["id"], reason="не успеваю", cfg=cfg) == "returned"
    [ev] = events_of(conn, t0["id"], "task.submitted")
    assert recipients(conn, ev["id"]) == []


def test_requeue_and_close_paths_emit_no_submitted(env):
    """R87 только для `returned`: отказ без прежнего результата (requeued / closed) `task.submitted` не эмитит."""
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не могу", cfg=cfg) == "requeued"
    routed = mk(conn, cfg, "accepted", executor_id="tg2", route_to="@u2")["id"]
    assert abort(conn, executor_id="tg2", task_id=routed, reason="не моё", cfg=cfg) == "closed"
    assert events_of(conn, tid, "task.submitted") == [] and events_of(conn, routed, "task.submitted") == []


# ---------------------------------------------------------------------------------------------- timeout

def test_timeout_requeue_notifies_executor(env):
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    with store.tx(conn):
        assert lifecycle.timeout(conn, _task.load(conn, tid)) == "requeued"
    t = load(conn, tid)
    assert t["state"] == "offered" and t["executor_id"] is None and t["excluded"] == ["tg2"]
    assert t["aborts"][0]["executor_id"] == "tg2" and t["aborts"][0]["reason"] == "срок вышел"
    [ev] = events_of(conn, tid, "task.timeout")
    assert ev["data"] == {"outcome": "requeued"} and recipients(conn, ev["id"]) == ["tg2"]
    assert events_of(conn, tid, "task.aborted") == []


def test_timeout_routed_closes_and_notifies_executor(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg, "accepted", executor_id="tg2", route_to="tg2")["id"]
    with store.tx(conn):
        assert lifecycle.timeout(conn, _task.load(conn, tid)) == "closed"
    t = load(conn, tid)
    assert t["state"] == "expired" and t["executor_id"] is None
    [ev] = events_of(conn, tid, "task.timeout")
    assert ev["data"] == {"outcome": "closed"} and recipients(conn, ev["id"]) == ["tg2"]
    assert_refunded(conn, before)


def test_timeout_during_redo_returns(env):
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2", ever_submitted=1, redo_count=0, result=OLD_RESULT)["id"]
    with store.tx(conn):
        assert lifecycle.timeout(conn, _task.load(conn, tid)) == "returned"
    t = load(conn, tid)
    assert t["state"] == "submitted" and t["redo_count"] == 1 and t["executor_id"] == "tg2"
    [ev] = events_of(conn, tid, "task.timeout")
    assert ev["data"] == {"outcome": "returned"} and recipients(conn, ev["id"]) == ["tg2"]


def test_expire_accepted_keeps_executor_for_notification(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    with store.tx(conn):
        lifecycle.expire(conn, _task.load(conn, tid), "срок задачи вышел")
    t = load(conn, tid)
    assert t["state"] == "expired" and t["history"][-1]["note"] == "срок задачи вышел"
    [ev] = events_of(conn, tid, "task.expired")
    assert recipients(conn, ev["id"]) == ["tg2"]
    assert_refunded(conn, before)


# ---------------------------------------------------------------------------------------------- hide

def test_routed_hide_expires(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg, route_to="@u2")["id"]
    r = hide(conn, executor_id="tg2", task_id=tid)
    assert r["state"] == "expired"
    t = load(conn, tid)
    assert t["state"] == "expired" and t["history"][-1]["note"] == "отказался адресат"
    assert len(events_of(conn, tid, "task.expired")) == 1
    assert_refunded(conn, before)


def test_hide_routed_by_non_addressee_only_excludes(env):
    cfg, conn = env
    tid = mk(conn, cfg, route_to="@u2")["id"]
    r = hide(conn, executor_id="tg3", task_id=tid)
    assert r["state"] == "offered"
    t = load(conn, tid)
    assert t["state"] == "offered" and t["excluded"] == ["tg3"]


def test_hide_unrouted_only_excludes(env):
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg)["id"]
    assert tid in visible(conn, cfg, "tg2")
    r = hide(conn, executor_id="tg2", task_id=tid)
    assert r == {"task_id": tid, "state": "offered"}
    hide(conn, executor_id="tg2", task_id=tid)            # повтор не дублирует
    t = load(conn, tid)
    assert t["state"] == "offered" and t["excluded"] == ["tg2"] and t["reassign_count"] == 0
    assert tid not in visible(conn, cfg, "tg2") and tid in visible(conn, cfg, "tg3")
    assert [e for e in events_of(conn, tid) if e["kind"].startswith("task.")] == []
    assert bal(conn) < before and ledger(conn)["reserved"] == t["reward"]


def test_hide_only_offered(env):
    cfg, conn = env
    before = bal(conn)
    accepted = mk(conn, cfg, "accepted", executor_id="tg2", route_to="@u2")["id"]
    pending = mk(conn, cfg, "pending", route_to="@u2")["id"]
    for tid in (accepted, pending, "tsk_net"):
        with pytest.raises(HepError) as e:
            hide(conn, executor_id="tg2", task_id=tid)
        assert code(e) == "task_unavailable"
    assert load(conn, accepted)["state"] == "accepted" and load(conn, pending)["state"] == "pending"
    assert ledger(conn)["reserved"] == before - bal(conn)


def test_draft_routed_to_dispatcher_hidden_expires_unscreened(env):
    cfg, conn = env
    draft = make_draft(conn, inline={"title": "Проверить вывеску", "brief": "Посмотрите на вывеску.",
                                     "slots": [{"name": "answer", "type": "text", "prompt": "Что на вывеске?"}]})
    tid = mk(conn, cfg, ref=draft["ref"], route_to="@disp")["id"]
    assert hide(conn, executor_id="tg1", task_id=tid)["state"] == "expired"
    assert templates.get_version(conn, draft["id"], draft["version"])["screened"] is False


# ---------------------------------------------------------------------------------------------- cancel

def test_cancel_pending_offered_accepted_ok(env):
    cfg, conn = env
    before = bal(conn)
    tasks = [mk(conn, cfg, "pending")["id"], mk(conn, cfg)["id"], mk(conn, cfg, "accepted", executor_id="tg2")["id"]]
    for tid in tasks:
        r = cancel_task(conn, agent_id=AGENT, task_id=tid, reason="не нужно", mandate_id=MND)
        assert r["state"] == "cancelled"
        [ev] = events_of(conn, tid, "task.cancelled")
        assert ev["data"] == {"reason": "не нужно"}
    assert_refunded(conn, before)


def test_cancel_with_revoked_or_expired_mandate_ok(env):
    cfg, conn = env
    before = bal(conn)
    a, b = mk(conn, cfg)["id"], mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    m = store.doc_get(conn, "mandate", MND)
    with store.tx(conn):
        store.doc_put(conn, "mandate", MND, {**m, "status": "revoked"})
    assert cancel_task(conn, agent_id=AGENT, task_id=a, reason="отозван", mandate_id=MND)["state"] == "cancelled"
    with store.tx(conn):
        store.doc_put(conn, "mandate", MND, {**store.doc_get(conn, "mandate", MND),
                                             "status": "active", "valid_until": "2020-01-01T00:00:00+00:00"})
    assert cancel_task(conn, agent_id=AGENT, task_id=b, reason="истёк", mandate_id=MND)["state"] == "cancelled"
    assert_refunded(conn, before)
    with store.tx(conn):
        store.doc_put(conn, "mandate", MND, {**store.doc_get(conn, "mandate", MND), "agent": "someone-else"})
    c = mk(conn, cfg)["id"]
    with pytest.raises(HepError) as e:
        cancel_task(conn, agent_id=AGENT, task_id=c, reason="x", mandate_id=MND)
    assert code(e) == "agent_mismatch"


def test_cancel_after_first_submit_too_late(env):
    cfg, conn = env
    submitted = mk(conn, cfg, "submitted", executor_id="tg2", ever_submitted=1, result=OLD_RESULT)["id"]
    redo = mk(conn, cfg, "accepted", executor_id="tg3", ever_submitted=1, redo_count=1, result=OLD_RESULT)["id"]
    before, reserved = bal(conn), ledger(conn)["reserved"]
    for tid, state in ((submitted, "submitted"), (redo, "accepted")):
        with pytest.raises(HepError) as e:
            cancel_task(conn, agent_id=AGENT, task_id=tid, reason="поздно", mandate_id=MND)
        assert code(e) == "too_late"
        assert load(conn, tid)["state"] == state
        assert events_of(conn, tid, "task.cancelled") == []
    assert bal(conn) == before and ledger(conn)["reserved"] == reserved


def test_cancel_accepted_notifies_executor(env):
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    cancel_task(conn, agent_id=AGENT, task_id=tid, reason="передумал", mandate_id=MND)
    [ev] = events_of(conn, tid, "task.cancelled")
    assert ev["data"] == {"reason": "передумал"} and recipients(conn, ev["id"]) == ["tg2"]
    with pytest.raises(HepError) as e:
        submit(conn, executor_id="tg2", task_id=tid, result=OLD_RESULT, cfg=cfg)
    assert code(e) == "task_unavailable"


# ---------------------------------------------------------------------------------------------- take

def test_take_draft_by_dispatcher_screens(env):
    cfg, conn = env
    inline = {"title": "Проверить вывеску", "brief": "Посмотрите на вывеску.",
              "slots": [{"name": "answer", "type": "text", "prompt": "Что на вывеске?"}]}
    draft = make_draft(conn, inline=inline)
    assert draft["screened"] is False
    tid = mk(conn, cfg, ref=draft["ref"], route_to="@disp")["id"]
    view = take(conn, executor_id="tg1", task_id=tid, cfg=cfg)
    assert view["state"] == "accepted"
    assert templates.get_version(conn, draft["id"], draft["version"])["screened"] is True
    # не диспетчер, взявший черновик, проверенным его не делает
    other = make_draft(conn, inline={**inline, "brief": "Посмотрите на другую вывеску."})
    tid2 = mk(conn, cfg, ref=other["ref"])["id"]
    take(conn, executor_id="tg2", task_id=tid2, cfg=cfg)
    assert templates.get_version(conn, other["id"], other["version"])["screened"] is False


def test_take_sets_executor_and_complete_by(env):
    cfg, conn = env
    tid = mk(conn, cfg)["id"]
    clock.advance(timedelta(hours=2))
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    t = load(conn, tid)
    sla = templates.get_version(conn, "hep.demo/walk", "0.0.1")["content"]["sla"]
    assert t["state"] == "accepted" and t["executor_id"] == "tg2"
    assert t["complete_by"] == clock.iso(min(clock.now() + clock.parse_duration(sla["complete_within"]),
                                             clock.parse_iso(t["work_by"])))
    assert [v["task_id"] for v in my_tasks(conn, "tg2")] == [tid]


def test_take_checks_skills_then_route(env):
    cfg, conn = env
    review = mk(conn, cfg, ref=REVIEW)["id"]
    with pytest.raises(HepError) as e:                    # нет навыка dev.review
        take(conn, executor_id="tg2", task_id=review, cfg=cfg)
    assert code(e) == "forbidden"
    routed = mk(conn, cfg, route_to="@u3")["id"]
    with pytest.raises(HepError) as e:                    # R26: чужая адресная → forbidden
        take(conn, executor_id="tg2", task_id=routed, cfg=cfg)
    assert code(e) == "forbidden"
    assert routed not in visible(conn, cfg, "tg2") and routed in visible(conn, cfg, "tg3")
    assert review not in visible(conn, cfg, "tg2") and review in visible(conn, cfg, "tg1")
    assert load(conn, routed)["state"] == "offered" and load(conn, review)["state"] == "offered"


def test_one_task_at_a_time(env):
    cfg, conn = env
    a, b = mk(conn, cfg)["id"], mk(conn, cfg)["id"]
    take(conn, executor_id="tg2", task_id=a, cfg=cfg)
    assert visible(conn, cfg, "tg2") == []
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg2", task_id=b, cfg=cfg)
    assert code(e) == "executor_busy"
    assert load(conn, b)["state"] == "offered"
    abort(conn, executor_id="tg2", task_id=a, reason="передумал", cfg=cfg)
    take(conn, executor_id="tg2", task_id=b, cfg=cfg)
    assert load(conn, b)["executor_id"] == "tg2"


def test_concurrent_take_threads(env):
    cfg, conn = env
    tid = mk(conn, cfg)["id"]
    barrier = threading.Barrier(2)
    results = []

    def worker(executor_id):
        c = store.connect(cfg.db_path)
        try:
            barrier.wait()
            take(c, executor_id=executor_id, task_id=tid, cfg=cfg)
            results.append(("ok", executor_id))
        except HepError as exc:
            results.append((exc.code, executor_id))
        finally:
            c.close()

    threads = [threading.Thread(target=worker, args=(e,)) for e in ("tg2", "tg3")]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)
    codes = sorted(r[0] for r in results)
    assert codes == ["ok", "task_unavailable"]
    winner = next(r[1] for r in results if r[0] == "ok")
    t = load(conn, tid)
    assert t["state"] == "accepted" and t["executor_id"] == winner
    assert [h["state"] for h in t["history"]].count("accepted") == 1


# ---------------------------------------------------------------------------------------------- R46, R48

def offer_sent(conn, tid, delivered, queued=()):
    """Строка `task.offered` с доставками: `delivered` — доставлено (delivered_at задан), `queued` — в очереди."""
    with store.tx(conn):
        event_id = store.event_insert(conn, "task.offered", tid, {}, [*delivered, *queued])
        for r in delivered:
            store.mark_delivered(conn, event_id, r)
    return event_id


def test_abort_requeue_limit_expired_has_no_deliveries(env):
    cfg, conn = env
    tid = mk(conn, cfg)["id"]
    offer_sent(conn, tid, ["tg2", "tg3", "tg4"])
    for executor_id in ("tg2", "tg3", "tg4"):
        take(conn, executor_id=executor_id, task_id=tid, cfg=cfg)
        outcome = abort(conn, executor_id=executor_id, task_id=tid, reason="не могу", cfg=cfg)
        if executor_id != "tg4":                    # переназначение: доставляем новое предложение
            for ev in events_of(conn, tid, "task.offered")[1:]:
                with store.tx(conn):
                    for r in recipients(conn, ev["id"]):
                        store.mark_delivered(conn, ev["id"], r)
    assert outcome == "closed" and load(conn, tid)["state"] == "expired"
    [ev] = events_of(conn, tid, "task.expired")
    assert recipients(conn, ev["id"]) == []


def test_routed_abort_expired_has_no_deliveries(env):
    cfg, conn = env
    tid = mk(conn, cfg, route_to="@u2")["id"]
    offer_sent(conn, tid, ["tg2"])
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не моё", cfg=cfg) == "closed"
    [ev] = events_of(conn, tid, "task.expired")
    assert recipients(conn, ev["id"]) == []


def test_timeout_routed_close_single_timeout_no_expired_deliveries(env):
    cfg, conn = env
    tid = mk(conn, cfg, route_to="@u2")["id"]
    offer_sent(conn, tid, ["tg2"])
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    with store.tx(conn):
        assert lifecycle.timeout(conn, _task.load(conn, tid)) == "closed"
    [timeout_ev] = events_of(conn, tid, "task.timeout")
    assert recipients(conn, timeout_ev["id"]) == ["tg2"]
    [expired_ev] = events_of(conn, tid, "task.expired")
    assert recipients(conn, expired_ev["id"]) == []
    all_to_tg2 = conn.execute(
        "SELECT e.kind FROM event_delivery d JOIN events e ON e.id = d.event_id "
        "WHERE e.task_id = ? AND d.recipient = 'tg2' AND e.kind != 'task.offered'", (tid,)).fetchall()
    assert [r["kind"] for r in all_to_tg2] == ["task.timeout"]


def test_never_taken_expired_goes_to_delivered_offer_recipients(env):
    cfg, conn = env
    tid = mk(conn, cfg)["id"]
    offer_sent(conn, tid, delivered=["tg2", "tg3"], queued=["tg4"])
    with store.tx(conn):
        lifecycle.expire(conn, _task.load(conn, tid), "никто не взял")
    [ev] = events_of(conn, tid, "task.expired")
    assert recipients(conn, ev["id"]) == ["tg2", "tg3"]     # по таблице (T25, R40), не пусто


def test_finish_refund_without_recipients_uses_table(env):
    cfg, conn = env
    taken = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    untaken = mk(conn, cfg)["id"]
    offer_sent(conn, untaken, delivered=["tg3"])
    for tid in (taken, untaken):
        cancel_task(conn, agent_id=AGENT, task_id=tid, reason="не нужно", mandate_id=MND)
    [a] = events_of(conn, taken, "task.cancelled")
    [b] = events_of(conn, untaken, "task.cancelled")
    assert recipients(conn, a["id"]) == ["tg2"] and recipients(conn, b["id"]) == ["tg3"]
    # явный пустой список — никому
    c = mk(conn, cfg, "accepted", executor_id="tg4")["id"]
    with store.tx(conn):
        _task.finish_refund(conn, _task.load(conn, c), to="expired", actor="тест", recipients=[])
    [d] = events_of(conn, c, "task.expired")
    assert recipients(conn, d["id"]) == []


# ---------------------------------------------------------------------------------------------- T27

def test_routed_hide_by_addressee_notifies_nobody_r59(env):
    """R59: адресат уже получил «Скрыто» — `task.expired` («срок вышел») не доставляется никому."""
    cfg, conn = env
    from hep.core import events
    tid = mk(conn, cfg, route_to="@u2")["id"]
    with store.tx(conn):                                   # предложение доставлено адресату (R40)
        events.emit(conn, "task.offered", _task.load(conn, tid), {}, cfg=cfg)
    [offer] = events_of(conn, tid, "task.offered")
    assert recipients(conn, offer["id"]) == ["tg2"]
    with store.tx(conn):
        conn.execute("UPDATE event_delivery SET delivered_at = ? WHERE event_id = ?",
                     (clock.iso(clock.now()), offer["id"]))
    assert hide(conn, executor_id="tg2", task_id=tid)["state"] == "expired"
    [ev] = events_of(conn, tid, "task.expired")
    assert recipients(conn, ev["id"]) == []


def test_timeout_at_work_by_closes_without_requeue_r60(env):
    """R60: `complete_by` вышел вместе с `work_by`, результата не было → сразу `expired`, исход 'closed',
    без переназначения и без мёртвого `task.offered`; `task.timeout` — только исполнителю."""
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    t = load(conn, tid)
    clock.advance(clock.parse_iso(t["work_by"]) - clock.now())          # ровно work_by
    with store.tx(conn):
        assert lifecycle.timeout(conn, _task.load(conn, tid)) == "closed"
    t = load(conn, tid)
    assert t["state"] == "expired" and t["executor_id"] is None and t["reassign_count"] == 0
    assert "offered" not in [h["state"] for h in t["history"][1:]]
    assert events_of(conn, tid, "task.offered") == []
    [ev] = events_of(conn, tid, "task.timeout")
    assert ev["data"] == {"outcome": "closed"} and recipients(conn, ev["id"]) == ["tg2"]
    [exp] = events_of(conn, tid, "task.expired")
    assert recipients(conn, exp["id"]) == []
    assert t["aborts"][0]["executor_id"] == "tg2" and t["aborts"][0]["reason"] == "срок вышел"
    assert_refunded(conn, before)


def test_timeout_before_work_by_still_requeues_r60(env):
    """R60 касается только `work_by`: `complete_by` раньше `work_by` — по-прежнему переназначение."""
    cfg, conn = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    t = load(conn, tid)
    clock.advance(clock.parse_iso(t["work_by"]) - clock.now() - timedelta(seconds=1))
    with store.tx(conn):
        assert lifecycle.timeout(conn, _task.load(conn, tid)) == "requeued"
    assert load(conn, tid)["state"] == "offered"


def test_cancel_foreign_task_not_found_before_timers_r45(env, monkeypatch):
    """R45: чужая (другого мандата) или неизвестная задача → task_not_found раньше ленивых таймеров."""
    from hep.core import timers
    cfg, conn = env
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        store.doc_put(conn, "mandate", "mnd_other", {**m, "id": "mnd_other"})
    tid = mk(conn, cfg)["id"]                                         # задача мандата MND
    clock.advance(timedelta(hours=25))                                # accept_by прошёл: таймер «должен»
    calls = []
    real = timers.apply_due
    monkeypatch.setattr(timers, "apply_due", lambda conn, task_id: calls.append(task_id) or real(conn, task_id))
    for task_id in (tid, "tsk_nope"):
        with pytest.raises(HepError) as e:
            cancel_task(conn, agent_id=AGENT, task_id=task_id, reason="чужая", mandate_id="mnd_other")
        assert code(e) == "task_not_found"
    assert calls == []
    assert load(conn, tid)["state"] == "offered"
    with pytest.raises(HepError) as e:                    # своя: таймер применён (expired), отменять поздно
        cancel_task(conn, agent_id=AGENT, task_id=tid, reason="своя", mandate_id=MND)
    assert code(e) == "too_late" and e.value.details == {"state": "expired"}
    assert calls == [tid]


# ---------------------------------------------------------------------------------------------- T37: R72, R73

def test_routed_abort_closes_like_accept_by_expiry_in_one_transaction(env):
    """R73: отказ адресата закрывает задачу сразу тем же путём, что истечение `accept_by`: `expired`, деньги
    принципалу, резерв мандата снят, `task.expired` записан; исход для бота — `closed`, а не `requeued`."""
    cfg, conn = env
    before = bal(conn)
    tid = mk(conn, cfg, route_to="@u2")["id"]
    offer_sent(conn, tid, ["tg2"])
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert ledger(conn)["reserved"] > 0
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не моё", cfg=cfg) == "closed"
    t = load(conn, tid)
    assert t["state"] == "expired" and t["executor_id"] is None
    assert t["aborts"][0]["reason"] == "не моё"                       # причина видна агенту в aborts
    assert t["extra"]["refund"]["amount"] == t["reward"]
    assert_refunded(conn, before)                                      # кошелёк, резерв, haatpay.audit().ok
    assert len(events_of(conn, tid, "task.expired")) == 1
    assert events_of(conn, tid, "task.offered")[1:] == []              # без переназначения
    # тот же итог по `accept_by`: сравниваем структуру возврата
    other = mk(conn, cfg, route_to="@u2")["id"]
    clock.advance(timedelta(hours=25))
    with store.tx(conn):
        timers.apply_due(conn, other)                                  # ленивые таймеры: accept_by вышел
    o = load(conn, other)
    assert o["state"] == "expired" and set(o["extra"]["refund"]) == set(t["extra"]["refund"])


def test_unrouted_abort_stays_offered_and_aborter_gets_no_cancel(env):
    """Неадресная задача после отказа остаётся `offered` (как раньше); при отмене агентом `task.cancelled`
    получают доставившие предложение, но не отказавшийся (R72)."""
    cfg, conn = env
    tid = mk(conn, cfg)["id"]
    offer_sent(conn, tid, ["tg2", "tg3"])
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert abort(conn, executor_id="tg2", task_id=tid, reason="не могу", cfg=cfg) == "requeued"
    assert load(conn, tid)["state"] == "offered"
    cancel_task(conn, agent_id=AGENT, task_id=tid, reason="не нужно", mandate_id=MND)
    [ev] = events_of(conn, tid, "task.cancelled")
    assert recipients(conn, ev["id"]) == ["tg3"]


def test_hider_gets_no_cancel_either(env):
    """R72 для «Скрыть»: попавший в `excluded` через `hide` отмены невзятой задачи тоже не получает."""
    cfg, conn = env
    tid = mk(conn, cfg)["id"]
    offer_sent(conn, tid, ["tg2", "tg3"])
    hide(conn, executor_id="tg2", task_id=tid)
    cancel_task(conn, agent_id=AGENT, task_id=tid, reason="не нужно", mandate_id=MND)
    [ev] = events_of(conn, tid, "task.cancelled")
    assert recipients(conn, ev["id"]) == ["tg3"]


def test_routed_abort_close_failure_rolls_back_whole_abort(env, monkeypatch):
    """R73: закрытие — часть транзакции `abort`. Сбой возврата денег откатывает всё: задача по-прежнему
    `accepted` у исполнителя, ни записи в `aborts`, ни события `task.aborted`, резерв мандата на месте."""
    cfg, conn = env
    tid = mk(conn, cfg, route_to="@u2")["id"]
    take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    reserved = ledger(conn)["reserved"]

    def boom(*args, **kwargs):
        raise RuntimeError("haatpay недоступен")

    with monkeypatch.context() as m:
        m.setattr(haatpay, "create_refund", boom)
        with pytest.raises(RuntimeError):
            abort(conn, executor_id="tg2", task_id=tid, reason="не моё", cfg=cfg)
    t = load(conn, tid)
    assert t["state"] == "accepted" and t["executor_id"] == "tg2" and t["aborts"] == []
    assert events_of(conn, tid, "task.aborted") == [] and events_of(conn, tid, "task.expired") == []
    assert ledger(conn)["reserved"] == reserved and haatpay.audit(conn)["ok"]


# ---------------------------------------------------------------------------------------------- my_tasks: спор (T38)

def test_my_tasks_includes_disputed_only_for_its_executor(env):
    """R78: задача в споре видна исполнителю в `my_tasks`, чужому исполнителю — нет."""
    cfg, conn = env
    tid = mk(conn, cfg, state="disputed", executor_id="tg2")["id"]
    assert [(v["task_id"], v["state"]) for v in my_tasks(conn, "tg2")] == [(tid, "disputed")]
    assert my_tasks(conn, "tg3") == []


def test_my_tasks_excludes_settled_and_refunded(env):
    cfg, conn = env
    mk(conn, cfg, state="settled", executor_id="tg2")
    mk(conn, cfg, state="refunded", executor_id="tg2")
    assert my_tasks(conn, "tg2") == []
