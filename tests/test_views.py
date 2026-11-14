"""T26: представления — задача для агента, список, задание для исполнителя, фото."""
import json
from datetime import timedelta

import pytest

from hep import clock, store
from hep.core import _task, executors, mandate, views
from hep.errors import HepError
from tests.helpers import hep_env, init_db, make_draft, make_task

WALK = "hep.demo/walk@0.0.1"          # redo_limit 1
REVIEW = "hep.dev/review_merge@0.0.1"  # redo_limit 0
AGENT = "agent-1"
MND = "mnd_demo"


@pytest.fixture
def db(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg, HEP_MANDATE=MND)
    yield cfg, conn
    conn.close()


def mk(conn, cfg, ref=WALK, state="offered", **kw):
    return make_task(conn, template_ref=ref, state=state, cfg=cfg, **kw)


def view(conn, task_id):
    return views.get_task(conn, agent_id=AGENT, task_id=task_id, mandate_id=MND)


def code(exc_info) -> str:
    return exc_info.value.code


# ---------------------------------------------------------------------------------------------- agent_view

def test_view_before_submit_has_no_result(db):
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    for state, kw in (("pending", {}), ("offered", {}), ("accepted", {"executor_id": "tg2"})):
        v = view(conn, mk(conn, cfg, state=state, **kw)["id"])
        assert "result" not in v and "evidence" not in v, state
        assert v["state"] == state and v["terminal"] is False and v["redo"] == "0/1"
        assert v["aborts"] == [] and v["decided_by"] is None and v["payout"] is None
        assert "rejection" not in v
    done = mk(conn, cfg, state="submitted", executor_id="tg2", result={"impressions": "ok"})["id"]
    v = view(conn, done)
    assert v["result"] == {"impressions": "ok"}
    ex = executors.get_executor(conn, "tg2")
    assert v["evidence"]["executor"] == {"alias": ex["alias"], "legal_status": ex["legal_status"]}
    assert v["evidence"]["channel"] == "telegram" and v["evidence"]["lenient"] is False
    assert v["evidence"]["submitted_at"] and set(v["evidence"]) == {
        "level", "channel", "lenient", "executor", "accepted_at", "submitted_at"}


def test_view_hides_paths_and_identity(db):
    cfg, conn = db
    ex = executors.register_executor(conn, chat_id=2, username="eve_secret", name="Ева Секретная")
    result = {"photos": [{"sha256": "ab", "bytes": 3, "path": "/srv/media/x.jpg"}], "note": "ok"}
    t = mk(conn, cfg, state="submitted", executor_id="tg2", result=result, route_to="@eve_secret",
           history=[{"state": "offered", "at": "2026-11-13T09:00:00+00:00", "actor": "agent-1", "note": ""},
                    {"state": "accepted", "at": "2026-11-13T09:05:00+00:00", "actor": "tg2", "note": ""}])
    v = view(conn, t["id"])
    compact = views.list_tasks(conn, agent_id=AGENT, mandate_id=MND)
    text = json.dumps([v, compact], ensure_ascii=False)
    for secret in ("path", "/srv/media", "tg2", "eve_secret", "Ева", "chat_id", "executor_id", "username"):
        assert secret not in text, secret
    assert v["result"]["photos"] == [{"sha256": "ab", "bytes": 3}]
    assert v["executor"] == ex["alias"]
    assert [h["actor"] for h in v["history"]] == ["agent-1", ex["alias"]]
    # условия задачи (ответ human): offered_to — то, что агент передал сам
    assert views.terms_view(t)["offered_to"] == "@eve_secret"


def test_next_hint_per_state(db):
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    wait = "ждите через get_task (wait_seconds до 55)"
    expect = {
        "pending": "ждите одобрения диспетчером через get_task (wait_seconds до 55)",
        "offered": wait, "accepted": wait,
        "submitted": "проверьте result (фото — get_task с include_photos: true) и вызовите review_task: "
                     "accept, redo (только если результат неполный) или dispute",
        "settled": "задача завершена", "refunded": "задача завершена", "rejected": "задача завершена",
        "cancelled": "задача завершена", "expired": "задача завершена",
    }
    for state, hint in expect.items():
        kw = {"executor_id": "tg2"} if state in ("accepted", "submitted") else {}
        v = view(conn, mk(conn, cfg, state=state, **kw)["id"])
        assert v["next"] == hint, state
        assert v["terminal"] is (state in _task.TERMINAL)
    d = mk(conn, cfg, state="disputed", executor_id="tg2")
    assert view(conn, d["id"])["next"] == f"спор решает диспетчер до {d['deadline_at']}"


def test_next_without_redo_when_exhausted(db):
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    hint = "проверьте result (фото — get_task с include_photos: true) и вызовите review_task: accept или dispute"
    spent = mk(conn, cfg, state="submitted", executor_id="tg2", redo_count=1)
    v = view(conn, spent["id"])
    assert v["redo"] == "1/1" and v["next"] == hint and "redo" not in v["next"]
    never = mk(conn, cfg, ref=REVIEW, state="submitted", executor_id="tg2")      # redo_limit 0
    v = view(conn, never["id"])
    assert v["redo"] == "0/0" and v["next"] == hint
    assert "redo" in view(conn, mk(conn, cfg, state="submitted", executor_id="tg2")["id"])["next"]


def test_aborts_and_rejection_and_payout_shapes(db):
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    ex = executors.get_executor(conn, "tg2")
    aborts = [{"executor_id": "tg2", "alias": ex["alias"], "reason": "не успеваю", "at": "2026-11-13T10:00:00+00:00"}]
    v = view(conn, mk(conn, cfg, state="offered", aborts=aborts, excluded=["tg2"])["id"])
    assert v["aborts"] == [{"alias": ex["alias"], "reason": "не успеваю", "at": "2026-11-13T10:00:00+00:00"}]
    assert "tg2" not in json.dumps(v, ensure_ascii=False)

    rej = mk(conn, cfg, state="rejected", extra={"rejection": {"reason": "нельзя"}})
    v = view(conn, rej["id"])
    assert v["rejection"] == {"reason": "нельзя"} and v["payout"] is None

    paid = mk(conn, cfg, state="settled", executor_id="tg2", ever_submitted=1, decided_by="agent",
              extra={"payout": {"id": "pay_1", "gross": 10, "fee": 1, "net": 9}})
    v = view(conn, paid["id"])
    assert v["payout"] == {"id": "pay_1", "status": "succeeded", "net": 9, "fee": 1, "receipt": None}
    assert v["decided_by"] == "agent" and v["state"] == "settled" and "result" in v and "evidence" in v
    assert view(conn, mk(conn, cfg, state="cancelled")["id"])["payout"] is None


# ---------------------------------------------------------------------------------------------- get_task / list_tasks

def test_get_task_reads_with_revoked_or_expired_mandate(db):
    cfg, conn = db
    tid = mk(conn, cfg)["id"]
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        m["status"] = "revoked"
        store.doc_put(conn, "mandate", MND, m)
    assert view(conn, tid)["task_id"] == tid
    assert [r["task_id"] for r in views.list_tasks(conn, agent_id=AGENT, mandate_id=MND)] == [tid]
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        m.update(status="active", valid_until="2026-01-01T00:00:00+00:00")
        store.doc_put(conn, "mandate", MND, m)
    assert view(conn, tid)["task_id"] == tid
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        m["agent"] = "someone-else"
        store.doc_put(conn, "mandate", MND, m)
    with pytest.raises(HepError) as e:
        view(conn, tid)
    assert code(e) == "agent_mismatch"
    with pytest.raises(HepError) as e:
        views.list_tasks(conn, agent_id=AGENT, mandate_id="mnd_nope")
    assert code(e) == "no_mandate"


def test_get_task_foreign_task_not_found_and_untouched(db, monkeypatch):
    cfg, conn = db
    with store.tx(conn):
        other = dict(store.doc_get(conn, "mandate", MND), id="mnd_other")
        store.doc_put(conn, "mandate", "mnd_other", other)
    own = mk(conn, cfg)["id"]
    foreign = mk(conn, cfg, mandate_id="mnd_other")
    calls = []
    monkeypatch.setattr(views.timers, "apply_due", lambda c, task_id: calls.append(task_id) or 0)
    for task_id in (foreign["id"], "tsk_net"):
        with pytest.raises(HepError) as e:
            view(conn, task_id)
        assert code(e) == "task_not_found"
    assert calls == []                                   # ленивые таймеры чужой задачи не запускались
    with store.tx(conn):
        after = _task.load(conn, foreign["id"])
    assert after["state"] == foreign["state"] and after["updated_at"] == foreign["updated_at"]
    assert view(conn, own)["task_id"] == own and calls == [own]


def test_list_tasks_filters_and_order(db):
    cfg, conn = db
    a = mk(conn, cfg, state="cancelled")["id"]
    clock.advance(timedelta(minutes=5))
    b = mk(conn, cfg, ref=REVIEW)["id"]
    clock.advance(timedelta(minutes=5))
    c = mk(conn, cfg)["id"]
    d = mk(conn, cfg, state="pending")["id"]
    lst = lambda **kw: [r["task_id"] for r in views.list_tasks(conn, agent_id=AGENT, mandate_id=MND, **kw)]
    assert lst() == [d, c, b, a]
    assert lst(state="offered") == [c, b]
    assert lst(state=["cancelled", "pending"]) == [d, a]
    assert lst(template="hep.demo/walk") == [d, c, a]
    assert lst(template=REVIEW) == [b]
    assert lst(state="offered", template="hep.demo/walk") == [c]
    assert lst(limit=2) == [d, c]
    assert lst(limit=1, state=["offered"]) == [c]
    row = views.list_tasks(conn, agent_id=AGENT, mandate_id=MND, limit=1)[0]
    assert set(row) == {"task_id", "template", "state", "reward", "parent_task", "created_at", "updated_at",
                        "deadline_at", "executor"}
    assert row["template"] == {"ref": WALK} and row["executor"] is None
    # чужой мандат не виден
    with store.tx(conn):
        other = dict(store.doc_get(conn, "mandate", MND), id="mnd_other")
        store.doc_put(conn, "mandate", "mnd_other", other)
    mk(conn, cfg, mandate_id="mnd_other")
    assert len(lst()) == 4
    for bad in ({"state": "bogus"}, {"state": ["offered", "bogus"]}, {"state": []}, {"state": 5},
                {"limit": 0}, {"limit": True}, {"limit": "5"}, {"template": 7}):
        with pytest.raises(HepError) as e:
            lst(**bad)
        assert code(e) == "bad_input", bad
    assert len(lst(limit=100)) == 4


def test_list_tasks_shows_executor_alias(db):
    cfg, conn = db
    ex = executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    tid = mk(conn, cfg, state="accepted", executor_id="tg2")["id"]
    row = views.list_tasks(conn, agent_id=AGENT, mandate_id=MND)[0]
    assert row["task_id"] == tid and row["executor"] == ex["alias"]


# ---------------------------------------------------------------------------------------------- executor_view / photos

def test_executor_view_keeps_fields_and_adds_new_ones(db):
    cfg, conn = db
    ex = executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    t = mk(conn, cfg, state="accepted", executor_id="tg2")
    v = views.executor_view(conn, t["id"])
    for key in ("task_id", "state", "template_ref", "title", "brief", "slots", "rendered", "reward", "net",
                "principal_name", "prohibited", "lenient", "parent_task", "created_at", "deadline_at", "work_by",
                "accept_by", "complete_by", "review_by"):
        assert key in v, key
    assert v["is_draft"] is False and v["draft_to_dispatcher"] is False and v["redo_comment"] is None
    assert v["executor_alias"] == ex["alias"]
    assert views.executor_view(conn, mk(conn, cfg)["id"])["executor_alias"] is None
    with pytest.raises(HepError) as e:
        views.executor_view(conn, "tsk_net")
    assert code(e) == "task_not_found"


def test_executor_view_redo_comment(db):
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    t = mk(conn, cfg, state="accepted", executor_id="tg2", redo_count=1, extra={"last_comment": "добавьте фото"})
    assert views.executor_view(conn, t["id"])["redo_comment"] == "добавьте фото"
    first = mk(conn, cfg, state="accepted", executor_id="tg2", extra={"last_comment": "спасибо"})
    assert views.executor_view(conn, first["id"])["redo_comment"] is None


def test_executor_view_draft_flags(db):
    cfg, conn = db
    draft = make_draft(conn, inline={
        "title": "Проверить вывеску", "brief": "Сфотографируйте вывеску кафе",
        "slots": [{"name": "photo", "type": "photo", "prompt": "Фото вывески", "min": 1, "max": 1}]})
    to_disp = views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="@disp")["id"])
    assert to_disp["is_draft"] is True and to_disp["draft_to_dispatcher"] is True
    open_offer = views.executor_view(conn, mk(conn, cfg, ref=draft["ref"])["id"])
    assert open_offer["is_draft"] is True and open_offer["draft_to_dispatcher"] is False
    to_other = views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="@eve")["id"])
    assert to_other["is_draft"] is True and to_other["draft_to_dispatcher"] is False
    verified = views.executor_view(conn, mk(conn, cfg, route_to="@disp")["id"])
    assert verified["is_draft"] is False and verified["draft_to_dispatcher"] is False


def test_task_photos_max_12(db):
    cfg, conn = db
    t = mk(conn, cfg, state="submitted", executor_id="tg1", result={
        "photos": [{"sha256": str(i), "path": f"/m/{i}.jpg"} for i in range(8)],
        "more": [{"sha256": "x", "path": "/m/more.jpg"}, {"sha256": "nopath"}],
        "photos2": [{"sha256": str(i), "path": f"/m/b{i}.jpg"} for i in range(8)],
        "text": "не фото"})
    paths = views.task_photos(conn, t["id"])
    assert len(paths) == 12 and all(str(p).startswith("/m/") for p in paths)
    assert "/m/more.jpg" in map(str, paths) and "/m/nopath" not in map(str, paths)
    assert views.task_photos(conn, mk(conn, cfg)["id"]) == []
    assert views.task_photos(conn, "tsk_net") == []


# ---------------------------------------------------------------------------------------------- T27

def _draft(conn):
    return make_draft(conn, inline={
        "title": "Проверить вывеску", "brief": "Сфотографируйте вывеску кафе",
        "slots": [{"name": "photo", "type": "photo", "prompt": "Фото вывески", "min": 1, "max": 1}]})


def test_draft_to_dispatcher_by_id_when_config_has_username_r58(db):
    """R58: HEP_DISPATCHERS=disp (ник), route_to='tg1' (идентификатор того же человека) — диспетчер."""
    cfg, conn = db
    draft = _draft(conn)
    v = views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="tg1")["id"])
    assert v["draft_to_dispatcher"] is True


def test_draft_to_dispatcher_by_username_when_config_has_id_r58(db, monkeypatch):
    cfg, conn = db
    monkeypatch.setenv("HEP_DISPATCHERS", "tg1")
    draft = _draft(conn)
    v = views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="@disp")["id"])
    assert v["draft_to_dispatcher"] is True
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    other = views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="@eve")["id"])
    assert other["draft_to_dispatcher"] is False


def test_history_shows_dispatcher_actions_as_dispatcher_r61(db):
    """R61: одобрение и отклонение диспетчером (сырой tg<id> в истории) агент видит как «диспетчер»;
    действия исполнителя, записанные идентификатором, — по-прежнему псевдонимом."""
    cfg, conn = db
    ex = executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    at = "2026-11-13T09:00:00+00:00"
    approved = mk(conn, cfg, state="accepted", executor_id="tg2", history=[
        {"state": "pending", "at": at, "actor": AGENT, "note": ""},
        {"state": "offered", "at": at, "actor": "tg1", "note": "одобрено диспетчером"},
        {"state": "accepted", "at": at, "actor": "tg2", "note": ""}])
    assert [h["actor"] for h in view(conn, approved["id"])["history"]] == [AGENT, "dispatcher", ex["alias"]]
    rejected = mk(conn, cfg, state="rejected", history=[
        {"state": "pending", "at": at, "actor": AGENT, "note": ""},
        {"state": "rejected", "at": at, "actor": "tg1", "note": "не годится"}])
    assert [h["actor"] for h in view(conn, rejected["id"])["history"]] == [AGENT, "dispatcher"]


def test_draft_to_dispatcher_ambiguous_username_false_r62(db):
    """R62: ник совпал у двух зарегистрированных — признак «адресовано диспетчеру» не ставится (как в create)."""
    cfg, conn = db
    executors.register_executor(conn, chat_id=9, username="disp", name="Двойник")
    draft = _draft(conn)
    assert views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="@disp")["id"])[
        "draft_to_dispatcher"] is False
    assert views.executor_view(conn, mk(conn, cfg, ref=draft["ref"], route_to="tg1")["id"])[
        "draft_to_dispatcher"] is True


# ---------------------------------------------------------------------------------------------- T36

WALK_TITLE = "Прогулка: Порт Батуми, Грузия"


def test_dispatcher_actor_latin_r77():
    assert views.DISPATCHER_ACTOR == "dispatcher"


def test_title_in_agent_and_executor_view_r69(db):
    cfg, conn = db
    t = mk(conn, cfg)
    assert view(conn, t["id"])["title"] == WALK_TITLE
    assert views.executor_view(conn, t["id"])["title"] == WALK_TITLE
    # старая задача без rendered.title — название шаблона
    old = mk(conn, cfg, rendered={"brief": "x", "items": {}, "near": {}})
    assert view(conn, old["id"])["title"] == "Прогулка с фото и впечатлениями"
    assert views.executor_view(conn, old["id"])["title"] == "Прогулка с фото и впечатлениями"


def test_terms_near_skips_slots_without_radius_r69a():
    task = {"reward": 1, "rendered": {"near": {
        "a": {"lat": 1, "lon": 2, "radius_m": 300, "strict": True},
        "b": {"lat": 1, "lon": 2, "radius_m": None, "strict": False}}}}
    assert views.terms_view(task)["near"] == {"a": 300}
    only_none = {"reward": 1, "rendered": {"near": {"b": {"lat": 1, "lon": 2, "radius_m": None, "strict": False}}}}
    assert "near" not in views.terms_view(only_none)


def test_terms_near_from_rendered_r71(db):
    cfg, conn = db
    assert views.terms_view(mk(conn, cfg))["near"] == {"checkin": 1500}      # example_input: radius_m 1500
    assert "near" not in views.terms_view(mk(conn, cfg, ref=REVIEW))


NEUTRAL = "исполнитель не завершил задачу (причина в aborts): ждите другого исполнителя или отмените cancel_task"


def test_next_after_abort_offered_r73(db):
    """R73/R75a: таймауты тоже пишут в aborts (`lifecycle.timeout` → «срок вышел»), а причина отказа — свободный
    текст, поэтому подсказка нейтральная для любой последней записи aborts."""
    cfg, conn = db
    ex = executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    aborts = [{"executor_id": "tg2", "alias": ex["alias"], "reason": "не успеваю", "at": "2026-11-13T10:00:00+00:00"}]
    after = mk(conn, cfg, state="offered", aborts=aborts, excluded=["tg2"])
    assert view(conn, after["id"])["next"] == NEUTRAL
    assert view(conn, mk(conn, cfg, state="offered")["id"])["next"] == "ждите через get_task (wait_seconds до 55)"
    taken_again = mk(conn, cfg, state="accepted", executor_id="tg2", aborts=aborts)
    assert view(conn, taken_again["id"])["next"] == "ждите через get_task (wait_seconds до 55)"


def test_next_after_real_abort_r73(db):
    """Настоящий путь: взял → отказался → requeue в offered."""
    from hep.core import lifecycle
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    t = mk(conn, cfg)
    lifecycle.take(conn, executor_id="tg2", task_id=t["id"], cfg=cfg)
    assert lifecycle.abort(conn, executor_id="tg2", task_id=t["id"], reason="заболел", cfg=cfg) == "requeued"
    v = view(conn, t["id"])
    assert v["state"] == "offered" and v["next"] == NEUTRAL


def test_next_after_real_timeout_r75a(db):
    """Таймаут по complete_by пишет в aborts «срок вышел» и возвращает задачу в offered — подсказка нейтральная."""
    from hep.core import lifecycle
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    t = mk(conn, cfg)
    lifecycle.take(conn, executor_id="tg2", task_id=t["id"], cfg=cfg)
    with store.tx(conn):
        task = _task.load(conn, t["id"])
        assert lifecycle.timeout(conn, task) == "requeued"
    v = view(conn, t["id"])
    assert v["state"] == "offered" and v["aborts"][-1]["reason"] == "срок вышел" and v["next"] == NEUTRAL


def test_executor_view_previous_result_r75(db):
    cfg, conn = db
    ex = executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    result = {"impressions": "было тихо", "photos": [{"sha256": "ab", "path": "/m/a.jpg"}]}
    at = "2026-11-13T09:00:00+00:00"
    own = [{"state": "offered", "at": at, "actor": AGENT, "note": ""},
           {"state": "accepted", "at": at, "actor": ex["alias"], "note": ""},
           {"state": "submitted", "at": at, "actor": ex["alias"], "note": ""},
           {"state": "accepted", "at": at, "actor": AGENT, "note": "доработка"}]
    redo = mk(conn, cfg, state="accepted", executor_id="tg2", redo_count=1, ever_submitted=1, result=result,
              history=own)
    assert views.executor_view(conn, redo["id"])["previous_result"] == result
    first = mk(conn, cfg, state="accepted", executor_id="tg2")
    assert "previous_result" not in views.executor_view(conn, first["id"])
    sub = mk(conn, cfg, state="submitted", executor_id="tg2", redo_count=1, result=result, history=own[:3])
    assert "previous_result" not in views.executor_view(conn, sub["id"])
    # R75a: сдавал другой — поля нет
    other = [{**h, "actor": "Другой"} if h["state"] == "submitted" else h for h in own]
    foreign = mk(conn, cfg, state="accepted", executor_id="tg2", redo_count=1, ever_submitted=1, result=result,
                 history=other)
    assert "previous_result" not in views.executor_view(conn, foreign["id"])


def test_previous_result_not_leaked_to_next_executor_r75a(db):
    """take → submit → redo → abort → take другим: прежний результат первого второму не показывается."""
    from hep.core import lifecycle, review
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    executors.register_executor(conn, chat_id=3, username="bob", name="Боб")
    t = mk(conn, cfg, ref=WALK)
    content = views.template_of(conn, t)["content"]
    lifecycle.take(conn, executor_id="tg2", task_id=t["id"], cfg=cfg)
    place = t["input"]["place"]
    result = {"checkin": {"lat": place["lat"], "lon": place["lon"], "at": "2026-11-13T09:00:00+00:00", "live": False},
              "photos": [{"sha256": f"{i:064x}", "bytes": 10} for i in range(3)],
              "impressions": "я" * 120}
    lifecycle.submit(conn, executor_id="tg2", task_id=t["id"], result=result, cfg=cfg)
    review.review_task(conn, task_id=t["id"], decision="redo", comment="ещё фото", actor="agent", actor_id=AGENT,
                       mandate_id=MND, cfg=cfg)
    mine = views.executor_view(conn, t["id"])
    assert mine["state"] == "accepted" and mine["previous_result"]["impressions"] == "я" * 120
    # отказ во время доработки возвращает прежний результат заказчику (protocol: правило 1) — задача не уходит
    # в очередь, взять её другому нельзя
    assert lifecycle.abort(conn, executor_id="tg2", task_id=t["id"], reason="не успеваю", cfg=cfg) == "returned"
    assert content["redo_limit"] == 1
    with pytest.raises(HepError) as e:
        lifecycle.take(conn, executor_id="tg3", task_id=t["id"], cfg=cfg)
    assert code(e) == "task_unavailable"
    assert "previous_result" not in views.executor_view(conn, t["id"])
    # если задача с чужим результатом всё же окажется у другого (accepted, redo_count > 0) — поля нет
    with store.tx(conn):
        task = _task.load(conn, t["id"])
        conn.execute("UPDATE task SET state = 'accepted', executor_id = 'tg3' WHERE id = ?", (t["id"],))
    v = views.executor_view(conn, t["id"])
    assert v["state"] == "accepted" and task["redo_count"] >= 1 and "previous_result" not in v
def test_executor_view_is_routed_r78(db):
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    assert views.executor_view(conn, mk(conn, cfg, route_to="@eve")["id"])["is_routed"] is True
    assert views.executor_view(conn, mk(conn, cfg)["id"])["is_routed"] is False


def test_wallet_view_r78(db):
    import hep.core
    from hep import haatpay
    cfg, conn = db
    executors.register_executor(conn, chat_id=2, username="eve", name="Ева")
    executors.register_executor(conn, chat_id=3, username="bob", name="Боб")
    assert hep.core.wallet_view(conn, "tg2") == {"balance": 0, "pending": 0, "disputed": 0, "movements": []}
    paid = mk(conn, cfg, state="settled", executor_id="tg2")
    with store.tx(conn):
        haatpay.mint(conn, "executor:tg2", 7, "Подарок")
        payout = haatpay.create_payout(conn, deal_id=paid["deal_id"], payee="executor:tg2", fee_pct=cfg.fee_pct,
                                       idem_key="po:test")
    net = payout["amount"]["value"] if isinstance(payout["amount"], dict) else payout["amount"]
    acc = mk(conn, cfg, state="accepted", executor_id="tg2")
    sub = mk(conn, cfg, state="submitted", executor_id="tg2", ever_submitted=1)
    dis = mk(conn, cfg, state="disputed", executor_id="tg2", ever_submitted=1)
    mk(conn, cfg, state="accepted", executor_id="tg3")                      # чужая
    mk(conn, cfg, state="offered")                                          # не взята
    w = hep.core.wallet_view(conn, "tg2")
    assert w["balance"] == 7 + int(net)
    assert w["pending"] == sum(t["terms"]["net_to_executor"] for t in (acc, sub))      # R89: спор не в «придёт»
    assert w["disputed"] == dis["terms"]["net_to_executor"] > 0                        # R89: отдельное поле
    assert set(w) == {"balance", "pending", "disputed", "movements"}
    first, second = w["movements"]                                          # новые сверху
    assert first == {"amount": int(net), "title": WALK_TITLE, "memo": first["memo"], "at": first["at"]}
    assert first["memo"] and first["at"]
    assert second["amount"] == 7 and second["title"] is None and second["memo"] == "Подарок"
    assert set(second) == {"amount", "title", "memo", "at"}
