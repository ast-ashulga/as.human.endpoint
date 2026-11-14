"""T33: действия диспетчера в ядре (`hep.core.dispatch`).

Предусловия строятся `tests/helpers.make_draft` / `make_task` (задача в `pending`/`disputed` сразу нужного вида).
`ref` черновика всегда берётся из возвращённой записи (R33); тесты, идущие через возврат или спор, выставляют
окружение `hep_env` (R44). Диспетчер — исполнитель `tg1` (@disp), обычный исполнитель — `tg2`.
"""
from datetime import timedelta

import pytest

import hep.core
from hep import clock, haatpay, store, templates
from hep.core import _task, dispatch, executors
from hep.errors import HepError
from tests.helpers import hep_env, init_db, make_draft, make_task

DISP = "tg1"
USER = "tg2"
WALK = "hep.demo/walk@0.0.1"
LONG = "Описание шаблона для диспетчера: что делать, что считать результатом и как проверять."
assert len(LONG) >= 40


@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=2, username="qa", name="Тестер")
    executors.register_executor(conn, chat_id=3, username="doer", name="Исполнитель")
    yield cfg, conn
    conn.close()


def inline(title="Оценка капучино", **extra):
    return {"title": title, "brief": "Зайдите в кофейню и опишите капучино.",
            "slots": [{"type": "text", "name": "answer", "prompt": "Опишите вкус капучино."}], **extra}


def draft(conn, title="Оценка капучино", principal_id="demo", **kw):
    extra = kw.pop("extra", {})
    return make_draft(conn, inline=inline(title, **extra), principal_id=principal_id, **kw)


def pending(conn, cfg, record):
    return make_task(conn, template_ref=record["ref"], state="pending", cfg=cfg)


def disputed(conn, cfg, ref=WALK):
    return make_task(conn, template_ref=ref, state="disputed", executor_id="tg3", ever_submitted=1,
                     result={"text": "готово"}, cfg=cfg, extra={"dispute": {"reason": "не то", "by": "agent"}})


def version(conn, record):
    return templates.get_version(conn, record["id"], record["version"])


def load(conn, task):
    with store.tx(conn):
        return _task.load(conn, task["id"])


def ledger(conn):
    return store.doc_get(conn, "mandate", "mnd_demo")["ledger"]


def deliveries(conn, kind, task_id):
    return sorted(d["recipient"] for d in store.pending_deliveries(conn, limit=1000)
                  if d["kind"] == kind and d["task_id"] == task_id)


def count_events(conn):
    return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]


# ------------------------------------------------------------------------------------- approve_pending

def test_approve_pending_offers_and_screens(env):
    cfg, conn = env
    rec = draft(conn)
    assert rec["screened"] is False
    task = pending(conn, cfg, rec)
    out = dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id=DISP, cfg=cfg)
    assert out["state"] == "offered"
    now = clock.now()
    got = load(conn, task)
    assert got["state"] == "offered"
    assert got["offered_at"] == clock.iso(now)
    assert got["accept_by"] == clock.iso(now + timedelta(hours=12))        # sla accept_within PT12H
    assert got["history"][-1]["state"] == "offered" and got["history"][-1]["actor"] == DISP
    assert version(conn, rec)["screened"] is True
    # task.offered — подходящим исполнителям: у черновика навыков нет, свободны все (и диспетчер)
    assert deliveries(conn, "task.offered", task["id"]) == ["tg1", "tg2", "tg3"]


def test_approve_pending_only_pending(env):
    cfg, conn = env
    rec = draft(conn)
    offered = make_task(conn, template_ref=rec["ref"], state="offered", cfg=cfg)
    with pytest.raises(HepError) as e:
        dispatch.approve_pending(conn, task_id=offered["id"], dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "task_unavailable"
    with pytest.raises(HepError) as e:
        dispatch.approve_pending(conn, task_id="tsk_nope", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "task_not_found"
    assert version(conn, rec)["screened"] is False


def test_approve_twice_second_is_unavailable(env):
    cfg, conn = env
    task = pending(conn, cfg, draft(conn))
    dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id=DISP, cfg=cfg)
    n = count_events(conn)
    with pytest.raises(HepError) as e:
        dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "task_unavailable"
    assert count_events(conn) == n


def test_approve_blocked_template_refused(env):
    cfg, conn = env
    # R66: блокировка отклоняет pending-задачи, поэтому «pending у заблокированного» строится напрямую
    rec = draft(conn, status="blocked", blocked_reason="опасно")
    task = pending(conn, cfg, rec)
    with pytest.raises(HepError) as e:
        dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "template_blocked"
    assert load(conn, task)["state"] == "pending"


# -------------------------------------------------------------------------------------- reject_pending

def test_reject_pending_refunds_and_blocks(env):
    cfg, conn = env
    rec = draft(conn)
    before = haatpay.balance(conn, "principal:demo")
    task = pending(conn, cfg, rec)
    reserved = ledger(conn)["reserved"]
    assert reserved == task["reward"]
    out = dispatch.reject_pending(conn, task_id=task["id"], dispatcher_id=DISP, reason="персональные данные",
                                  cfg=cfg)
    assert out["state"] == "rejected"
    got = load(conn, task)
    assert got["state"] == "rejected"
    assert got["extra"]["rejection"] == {"reason": "персональные данные"}
    assert got["extra"]["refund"]["amount"] == task["reward"]
    assert haatpay.balance(conn, "principal:demo") == before                 # деньги вернулись
    assert ledger(conn)["reserved"] == 0
    v = version(conn, rec)
    assert v["status"] == "blocked" and v["blocked_reason"] == "персональные данные"
    with store.tx(conn):
        with pytest.raises(HepError) as e:
            templates.resolve(conn, rec["ref"], "demo")
    assert e.value.code == "template_blocked" and e.value.details["reason"] == "персональные данные"
    assert deliveries(conn, "task.rejected", task["id"]) == []              # никому


@pytest.mark.parametrize("reason", [None, "", "   ", 5])
def test_reject_pending_reason_required(env, reason):
    cfg, conn = env
    rec = draft(conn)
    task = pending(conn, cfg, rec)
    with pytest.raises(HepError) as e:
        dispatch.reject_pending(conn, task_id=task["id"], dispatcher_id=DISP, reason=reason, cfg=cfg)
    assert e.value.code == "bad_input"
    assert load(conn, task)["state"] == "pending" and version(conn, rec)["status"] == "draft"


def test_reject_pending_only_pending(env):
    cfg, conn = env
    rec = draft(conn)
    offered = make_task(conn, template_ref=rec["ref"], state="offered", cfg=cfg)
    with pytest.raises(HepError) as e:
        dispatch.reject_pending(conn, task_id=offered["id"], dispatcher_id=DISP, reason="нет", cfg=cfg)
    assert e.value.code == "task_unavailable"
    assert version(conn, rec)["status"] == "draft"
    assert ledger(conn)["reserved"] == offered["reward"]


# ---------------------------------------------------------------------------------------- verify

def test_verify_requires_description_40(env):
    cfg, conn = env
    short = draft(conn, "Короткое", extra={"description": "x" * 39})
    none = draft(conn, "Совсем без описания")
    ok = draft(conn, "Нормальное", extra={"description": "x" * 40})
    for rec in (short, none):
        with pytest.raises(HepError) as e:
            dispatch.verify_template(conn, ref=rec["ref"], dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_template" and "40" in e.value.message
        assert version(conn, rec)["status"] == "draft"
    out = dispatch.verify_template(conn, ref=ok["ref"], dispatcher_id=DISP, cfg=cfg)
    assert out["status"] == "verified" and out["ref"] == ok["ref"]
    assert version(conn, ok)["status"] == "verified"


def test_verify_only_draft(env):
    cfg, conn = env
    for rec in (version(conn, {"id": "hep.demo/walk", "version": "0.0.1"}),
                draft(conn, "Закрытый", status="blocked", blocked_reason="нет", extra={"description": LONG})):
        with pytest.raises(HepError) as e:
            dispatch.verify_template(conn, ref=rec["ref"], dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_template" and "только черновик" in e.value.message
    with pytest.raises(HepError) as e:
        dispatch.verify_template(conn, ref="p.demo/net-takogo@0.0.1", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "template_not_found"


def test_verify_keeps_private_by_default_and_public_option(env):
    cfg, conn = env
    a = draft(conn, "Первый", extra={"description": LONG})
    b = draft(conn, "Второй", extra={"description": LONG})
    c = draft(conn, "Третий", extra={"description": LONG})
    assert dispatch.verify_template(conn, ref=a["ref"], dispatcher_id=DISP, cfg=cfg)["visibility"] == "private"
    assert version(conn, a)["visibility"] == "private"
    assert dispatch.verify_template(conn, ref=b["ref"], visibility="public", dispatcher_id=DISP, cfg=cfg)["visibility"] == "public"
    assert version(conn, b)["visibility"] == "public"
    with store.tx(conn):                                    # публичный verified виден другому принципалу
        assert templates.resolve(conn, b["ref"], "other")["status"] == "verified"
    with pytest.raises(HepError) as e:
        dispatch.verify_template(conn, ref=c["ref"], visibility="secret", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "bad_input" and version(conn, c)["status"] == "draft"
    # без версии в ссылке — последняя версия шаблона
    d = draft(conn, "Четвёртый", extra={"description": LONG})
    assert dispatch.verify_template(conn, ref=d["id"], dispatcher_id=DISP, cfg=cfg)["ref"] == d["ref"]


# -------------------------------------------------------------------------------------- deprecate

def test_deprecate_new_tasks_get_successor(env):
    cfg, conn = env
    rec = draft(conn, "Старый", extra={"description": LONG})
    dispatch.verify_template(conn, ref=rec["ref"], dispatcher_id=DISP, cfg=cfg)
    out = dispatch.deprecate_template(conn, ref=rec["ref"], successor=WALK, dispatcher_id=DISP, cfg=cfg)
    assert out["status"] == "deprecated" and out["successor"] == WALK
    with pytest.raises(HepError) as e:
        hep.core.human(conn, agent_id="claude-code", template=rec["ref"], input={"answer": "x"}, cfg=cfg)
    assert e.value.code == "template_deprecated" and e.value.details["successor"] == WALK


def test_deprecate_rules(env):
    cfg, conn = env
    ok = draft(conn, "Проверенный", extra={"description": LONG})
    dispatch.verify_template(conn, ref=ok["ref"], dispatcher_id=DISP, cfg=cfg)
    plain = dispatch.deprecate_template(conn, ref=ok["ref"], dispatcher_id=DISP, cfg=cfg)
    assert plain["status"] == "deprecated" and plain["successor"] is None
    # только из verified
    d = draft(conn, "Чернновик", extra={"description": LONG})
    for ref in (d["ref"], ok["ref"]):
        with pytest.raises(HepError) as e:
            dispatch.deprecate_template(conn, ref=ref, dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_template"
    # преемник обязан существовать
    v = draft(conn, "Ещё один", extra={"description": LONG})
    dispatch.verify_template(conn, ref=v["ref"], dispatcher_id=DISP, cfg=cfg)
    for bad in ("p.demo/net-takogo@0.0.1", "мусор!!", "p.demo/net-takogo"):
        with pytest.raises(HepError) as e:
            dispatch.deprecate_template(conn, ref=v["ref"], successor=bad, dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_input"
        assert version(conn, v)["status"] == "verified"


# ----------------------------------------------------------------------------------------- block

def test_block_template(env):
    cfg, conn = env
    rec = draft(conn)
    out = dispatch.block_template(conn, ref=rec["ref"], reason="сомнительно", dispatcher_id=DISP, cfg=cfg)
    assert out["status"] == "blocked" and out["blocked_reason"] == "сомнительно"
    with store.tx(conn):
        with pytest.raises(HepError) as e:
            templates.resolve(conn, rec["ref"], "demo")
    assert e.value.code == "template_blocked"
    with pytest.raises(HepError) as e:                       # не draft
        dispatch.block_template(conn, ref=rec["ref"], reason="ещё раз", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "bad_template"
    with pytest.raises(HepError) as e:
        dispatch.block_template(conn, ref=WALK, reason="нельзя", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "bad_template"
    fresh = draft(conn, "Другой")
    for reason in (None, "", "  "):
        with pytest.raises(HepError) as e:
            dispatch.block_template(conn, ref=fresh["ref"], reason=reason, dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_input"
    assert version(conn, fresh)["status"] == "draft"


def test_block_rejects_pending_tasks_and_refunds(env):
    """R66: блокировка черновика отклоняет его `pending`-задачи с возвратом денег."""
    cfg, conn = env
    rec = draft(conn)
    before = haatpay.balance(conn, "principal:demo")
    t1, t2 = pending(conn, cfg, rec), pending(conn, cfg, rec)
    assert ledger(conn)["reserved"] == t1["reward"] + t2["reward"]
    out = dispatch.block_template(conn, ref=rec["ref"], reason="персональные данные", dispatcher_id=DISP, cfg=cfg)
    assert out["status"] == "blocked" and out["blocked_reason"] == "персональные данные"
    assert sorted(out["rejected_tasks"]) == sorted([t1["id"], t2["id"]])
    for t in (t1, t2):
        got = load(conn, t)
        assert got["state"] == "rejected"
        assert got["extra"]["rejection"] == {"reason": "черновик заблокирован: персональные данные"}
        assert got["extra"]["refund"]["amount"] == t["reward"]
        assert deliveries(conn, "task.rejected", t["id"]) == []
    assert haatpay.balance(conn, "principal:demo") == before
    assert ledger(conn)["reserved"] == 0
    assert haatpay.audit(conn)["ok"]


def test_block_leaves_non_pending_tasks(env):
    cfg, conn = env
    rec = draft(conn)
    offered = make_task(conn, template_ref=rec["ref"], state="offered", cfg=cfg)
    out = dispatch.block_template(conn, ref=rec["ref"], reason="сомнительно", dispatcher_id=DISP, cfg=cfg)
    assert out["rejected_tasks"] == []
    got = load(conn, offered)
    assert got["state"] == "offered" and "rejection" not in (got.get("extra") or {})
    assert ledger(conn)["reserved"] == offered["reward"]


def test_block_rollback_on_error(env, monkeypatch):
    """Одна транзакция: сбой возврата на второй задаче откатывает и первую, и блокировку."""
    cfg, conn = env
    rec = draft(conn)
    t1, t2 = pending(conn, cfg, rec), pending(conn, cfg, rec)
    real, calls = _task.finish_refund, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("сбой")
        return real(*a, **k)
    monkeypatch.setattr(_task, "finish_refund", flaky)
    with pytest.raises(RuntimeError):
        dispatch.block_template(conn, ref=rec["ref"], reason="нет", dispatcher_id=DISP, cfg=cfg)
    assert len(calls) == 2
    assert load(conn, t1)["state"] == "pending" and load(conn, t2)["state"] == "pending"
    assert ledger(conn)["reserved"] == t1["reward"] + t2["reward"]
    assert version(conn, rec)["status"] == "draft"


# ------------------------------------------------------------------------------------ grant_skills

def test_grant_skills_unknown_user(env):
    cfg, conn = env
    for who in ("@nobody", "tg999", "мусор тут", None):
        with pytest.raises(HepError) as e:
            dispatch.grant_skills(conn, who=who, skills=["dev.qa"], dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_input" and "/start" in e.value.message and "исполнитель не найден" in e.value.message


def test_grant_skills_adds_by_handle_or_id(env):
    cfg, conn = env
    out = dispatch.grant_skills(conn, who="@QA", skills=["dev.qa"], dispatcher_id=DISP, cfg=cfg)
    assert out["id"] == USER and out["skills"] == ["dev.qa"]
    out = dispatch.grant_skills(conn, who="tg2", skills=["dev.qa", "dev.review"], dispatcher_id=DISP, cfg=cfg)
    assert out["skills"] == ["dev.qa", "dev.review"]
    assert executors.get_executor(conn, USER)["skills"] == ["dev.qa", "dev.review"]
    for bad in ([], "dev.qa", ["dev.qa", ""], [1]):
        with pytest.raises(HepError) as e:
            dispatch.grant_skills(conn, who="@qa", skills=bad, dispatcher_id=DISP, cfg=cfg)
        assert e.value.code == "bad_input"


# ------------------------------------------------------------------------------- resolve_dispute

def test_resolve_dispute_executor_wins(env):
    cfg, conn = env
    task = disputed(conn, cfg)
    out = dispatch.resolve_dispute(conn, task_id=task["id"], winner="executor", note="работа сделана",
                                   dispatcher_id=DISP, cfg=cfg)
    assert out["state"] == "settled" and out["decided_by"] == "dispatcher"
    got = load(conn, task)
    assert got["state"] == "settled" and got["decided_by"] == "dispatcher"
    assert haatpay.balance(conn, "executor:tg3") == got["extra"]["payout"]["net"] > 0
    assert ledger(conn)["spent"] == task["reward"] and ledger(conn)["reserved"] == 0


def test_resolve_dispute_caller_wins(env):
    cfg, conn = env
    before = haatpay.balance(conn, "principal:demo")
    task = disputed(conn, cfg)
    out = dispatch.resolve_dispute(conn, task_id=task["id"], winner="caller", dispatcher_id=DISP, cfg=cfg)
    assert out["state"] == "refunded"
    got = load(conn, task)
    assert got["state"] == "refunded"
    assert haatpay.balance(conn, "principal:demo") == before and haatpay.balance(conn, "executor:tg3") == 0
    assert ledger(conn)["reserved"] == 0 and ledger(conn)["spent"] == 0
    assert deliveries(conn, "task.refunded", task["id"]) == ["tg1", "tg3"]   # исполнитель и диспетчеры


def test_resolve_dispute_rules(env):
    cfg, conn = env
    sub = make_task(conn, template_ref=WALK, state="submitted", executor_id="tg3", ever_submitted=1,
                    result={"text": "x"}, cfg=cfg)
    with pytest.raises(HepError) as e:
        dispatch.resolve_dispute(conn, task_id=sub["id"], winner="executor", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "task_unavailable" and load(conn, sub)["state"] == "submitted"
    with pytest.raises(HepError) as e:
        dispatch.resolve_dispute(conn, task_id="tsk_nope", winner="executor", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "task_not_found"
    task = disputed(conn, cfg)
    with pytest.raises(HepError) as e:
        dispatch.resolve_dispute(conn, task_id=task["id"], winner="nobody", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "bad_input" and load(conn, task)["state"] == "disputed"
    dispatch.resolve_dispute(conn, task_id=task["id"], winner="caller", dispatcher_id=DISP, cfg=cfg)
    with pytest.raises(HepError) as e:                       # повтор после решения
        dispatch.resolve_dispute(conn, task_id=task["id"], winner="executor", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "task_unavailable"


# ------------------------------------------------------------------------------------------ lists

def test_list_pending_and_open_tasks(env):
    cfg, conn = env
    rec = draft(conn)
    p = pending(conn, cfg, rec)
    off = make_task(conn, template_ref=WALK, state="offered", cfg=cfg)
    acc = make_task(conn, template_ref=WALK, state="accepted", executor_id="tg3", cfg=cfg)
    done = make_task(conn, template_ref=WALK, state="settled", executor_id="tg3", cfg=cfg)
    got = dispatch.list_pending(conn, dispatcher_id=DISP, cfg=cfg)
    assert [t["id"] for t in got] == [p["id"]]
    item = got[0]
    assert item["template_ref"] == rec["ref"] and item["agent_id"] == "test-agent"
    assert item["reward"] == p["reward"] and item["state"] == "pending"
    open_ids = [t["id"] for t in dispatch.list_open_tasks(conn, dispatcher_id=DISP, cfg=cfg)]
    assert open_ids == [p["id"], off["id"], acc["id"]] and done["id"] not in open_ids
    assert {t["state"] for t in dispatch.list_open_tasks(conn, dispatcher_id=DISP, cfg=cfg)} == {"pending", "offered", "accepted"}


def test_list_drafts_stats_and_flags(env):
    cfg, conn = env
    a = draft(conn, "Принятый", extra={"description": LONG}, screened=True)
    b = draft(conn, "Закрытый", status="blocked", blocked_reason="нельзя")
    verified = draft(conn, "Проверенный", extra={"description": LONG})
    dispatch.verify_template(conn, ref=verified["ref"], dispatcher_id=DISP, cfg=cfg)
    make_task(conn, template_ref=a["ref"], state="settled", executor_id="tg3", decided_by="agent", cfg=cfg)
    make_task(conn, template_ref=a["ref"], state="settled", executor_id="tg3", decided_by="auto", cfg=cfg)
    make_task(conn, template_ref=a["ref"], state="offered", cfg=cfg)
    make_task(conn, template_ref=a["ref"], state="offered", cfg=cfg)
    rows = {r["ref"]: r for r in dispatch.list_drafts(conn, dispatcher_id=DISP, cfg=cfg)}
    assert set(rows) == {a["ref"], b["ref"]}                 # verified и стартовые сюда не попадают
    assert rows[a["ref"]]["screened"] is True and rows[a["ref"]]["status"] == "draft"
    assert rows[a["ref"]]["tasks"] == 4
    assert rows[a["ref"]]["accepted_explicit_pct"] == 25 and rows[a["ref"]]["accepted_auto_pct"] == 25
    assert rows[b["ref"]]["status"] == "blocked" and rows[b["ref"]]["screened"] is False
    assert rows[b["ref"]]["blocked_reason"] == "нельзя" and rows[b["ref"]]["tasks"] == 0
    assert {"title", "owner", "created_by", "visibility"} <= set(rows[a["ref"]])


def test_list_executors(env):
    cfg, conn = env
    executors.set_skills(conn, USER, ["dev.qa"])
    rows = {r["id"]: r for r in dispatch.list_executors(conn, dispatcher_id=DISP, cfg=cfg)}
    assert set(rows) == {"tg1", "tg2", "tg3"}
    assert rows["tg2"]["skills"] == ["dev.qa"] and rows["tg2"]["username"] == "qa"
    assert rows["tg1"]["dispatcher"] is True and rows["tg2"]["dispatcher"] is False


# -------------------------------------------------------------------------------- describe_template

def test_describe_template_sees_foreign_private_draft(env):
    cfg, conn = env
    rec = draft(conn, "Чужой", principal_id="somebody")
    make_task(conn, template_ref=rec["ref"], state="offered", cfg=cfg)
    out = dispatch.describe_template(conn, rec["ref"], dispatcher_id=DISP, cfg=cfg)
    assert out["ref"] == rec["ref"] and out["status"] == "draft" and out["visibility"] == "private"
    assert out["own"] is True                                 # принципал — владелец записи
    assert out["content"]["title"] == "Чужой"
    assert out["stats"]["tasks"] == 1 and out["versions"] == [{"version": "0.0.1", "status": "draft"}]
    # обычный describe чужого принципала прячет его
    with store.tx(conn):
        with pytest.raises(HepError) as e:
            templates.describe(conn, rec["ref"], "demo")
    assert e.value.code == "template_not_found"
    # публичный стартовый и без версии в ссылке
    assert dispatch.describe_template(conn, "hep.demo/walk", dispatcher_id=DISP, cfg=cfg)["ref"] == WALK
    assert dispatch.describe_template(conn, rec["id"], dispatcher_id=DISP, cfg=cfg)["ref"] == rec["ref"]
    with pytest.raises(HepError) as e:
        dispatch.describe_template(conn, "p.nobody/net@0.0.1", dispatcher_id=DISP, cfg=cfg)
    assert e.value.code == "template_not_found"


# ------------------------------------------------------------------------------------ роль

def test_every_action_forbidden_for_non_dispatcher(env):
    """Не диспетчер (tg2, tg999, None, нечто странное): `forbidden` раньше любых сведений; база не меняется."""
    cfg, conn = env
    rec = draft(conn, extra={"description": LONG})
    pend = pending(conn, cfg, rec)
    dis = disputed(conn, cfg)
    verified = draft(conn, "Для устаревания", extra={"description": LONG})
    dispatch.verify_template(conn, ref=verified["ref"], dispatcher_id=DISP, cfg=cfg)
    snapshot = (count_events(conn), conn.execute("SELECT COUNT(*) FROM task").fetchone()[0],
                conn.execute("SELECT group_concat(status || screened || visibility) FROM template_version").fetchone()[0],
                ledger(conn))
    calls = {
        "approve_pending": lambda who: dispatch.approve_pending(conn, task_id=pend["id"], dispatcher_id=who, cfg=cfg),
        "reject_pending": lambda who: dispatch.reject_pending(conn, task_id=pend["id"], dispatcher_id=who,
                                                              reason="нет", cfg=cfg),
        "resolve_dispute": lambda who: dispatch.resolve_dispute(conn, task_id=dis["id"], winner="caller",
                                                                dispatcher_id=who, cfg=cfg),
        "verify_template": lambda who: dispatch.verify_template(conn, ref=rec["ref"], dispatcher_id=who, cfg=cfg),
        "deprecate_template": lambda who: dispatch.deprecate_template(conn, ref=verified["ref"],
                                                                      dispatcher_id=who, cfg=cfg),
        "block_template": lambda who: dispatch.block_template(conn, ref=rec["ref"], reason="нет",
                                                              dispatcher_id=who, cfg=cfg),
        "grant_skills": lambda who: dispatch.grant_skills(conn, who="@qa", skills=["dev.qa"],
                                                          dispatcher_id=who, cfg=cfg),
        "list_pending": lambda who: dispatch.list_pending(conn, dispatcher_id=who, cfg=cfg),
        "list_drafts": lambda who: dispatch.list_drafts(conn, dispatcher_id=who, cfg=cfg),
        "list_executors": lambda who: dispatch.list_executors(conn, dispatcher_id=who, cfg=cfg),
        "list_open_tasks": lambda who: dispatch.list_open_tasks(conn, dispatcher_id=who, cfg=cfg),
        "describe_template": lambda who: dispatch.describe_template(conn, rec["ref"], dispatcher_id=who, cfg=cfg),
    }
    for name, call in calls.items():
        for who in (USER, "tg999", "", 5, "@disp", None):
            with pytest.raises(HepError) as e:
                call(who)
            assert e.value.code == "forbidden", (name, who)
    assert snapshot == (count_events(conn), conn.execute("SELECT COUNT(*) FROM task").fetchone()[0],
                        conn.execute("SELECT group_concat(status || screened || visibility) "
                                     "FROM template_version").fetchone()[0], ledger(conn))
    assert executors.get_executor(conn, USER)["skills"] == []


def test_dispatcher_id_is_required_keyword_everywhere():
    import inspect
    names = ("list_pending", "approve_pending", "reject_pending", "verify_template", "deprecate_template",
             "block_template", "grant_skills", "list_drafts", "list_executors", "list_open_tasks",
             "describe_template", "resolve_dispute")
    for name in names:
        param = inspect.signature(getattr(dispatch, name)).parameters["dispatcher_id"]
        assert param.kind is param.KEYWORD_ONLY and param.default is param.empty, name


def test_dispatcher_id_required_for_task_actions(env):
    cfg, conn = env
    task = pending(conn, cfg, draft(conn))
    with pytest.raises(HepError) as e:
        dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id=None, cfg=cfg)
    assert e.value.code == "forbidden"
    with pytest.raises(HepError) as e:
        dispatch.reject_pending(conn, task_id=task["id"], dispatcher_id=None, reason="нет", cfg=cfg)
    assert e.value.code == "forbidden"
    with pytest.raises(HepError) as e:
        dispatch.resolve_dispute(conn, task_id=task["id"], winner="caller", dispatcher_id=None, cfg=cfg)
    assert e.value.code == "forbidden"
    assert load(conn, task)["state"] == "pending"


def test_dispatcher_by_id_entry_and_registered_dispatcher_only(tmp_path, monkeypatch, frozen_clock):
    """Диспетчер по записи `tg<id>` в настройках работает; зарегистрированность обязательна."""
    cfg, conn = init_db(tmp_path, dispatchers=("disp", "tg9"))
    hep_env(monkeypatch, cfg)
    try:
        task = pending(conn, cfg, draft(conn))
        with pytest.raises(HepError) as e:                       # tg9 в списке, но не зарегистрирован
            dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id="tg9", cfg=cfg)
        assert e.value.code == "forbidden"
        executors.register_executor(conn, chat_id=9, username="nine", name="Девять")
        assert dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id="tg9", cfg=cfg)["state"] == "offered"
    finally:
        conn.close()


def test_username_looking_like_chat_id_is_not_dispatcher(tmp_path, monkeypatch, frozen_clock):
    """R10: ник `tg1` не делает человека диспетчером чата 1."""
    cfg, conn = init_db(tmp_path, dispatchers=("tg1",))
    hep_env(monkeypatch, cfg)
    try:
        executors.register_executor(conn, chat_id=77, username="tg1", name="Самозванец")
        task = pending(conn, cfg, draft(conn))
        with pytest.raises(HepError) as e:
            dispatch.approve_pending(conn, task_id=task["id"], dispatcher_id="tg77", cfg=cfg)
        assert e.value.code == "forbidden"
    finally:
        conn.close()


# --------------------------------------------------------------------------- граница и атомарность

def test_not_reexported_by_facade():
    assert "approve_pending" not in dir(hep.core)
    for name in ("reject_pending", "verify_template", "deprecate_template", "block_template", "grant_skills",
                 "resolve_dispute", "list_pending", "list_drafts", "describe_template"):
        assert name not in dir(hep.core)


def test_reject_failure_rolls_back_template_block(env, monkeypatch):
    """Падение внутри транзакции откатывает всё: задача, деньги и версия остаются как были."""
    cfg, conn = env
    rec = draft(conn)
    task = pending(conn, cfg, rec)

    def boom(*a, **k):
        raise RuntimeError("сбой")
    monkeypatch.setattr(templates, "set_status", boom)
    with pytest.raises(RuntimeError):
        dispatch.reject_pending(conn, task_id=task["id"], dispatcher_id=DISP, reason="нет", cfg=cfg)
    assert load(conn, task)["state"] == "pending" and ledger(conn)["reserved"] == task["reward"]
    assert version(conn, rec)["status"] == "draft"


def test_list_pending_title_is_task_title_r69(env):
    cfg, conn = env
    rec = draft(conn, "Оценка капучино")
    p = pending(conn, cfg, rec)
    item = dispatch.list_pending(conn, dispatcher_id=DISP, cfg=cfg)[0]
    assert item["id"] == p["id"]
    assert item["title"] == p["rendered"]["title"] == "Оценка капучино"
    assert item["template_title"] == "Оценка капучино"
