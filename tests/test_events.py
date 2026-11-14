"""Получатели событий (T25): таблица contracts.md §8 «События». Предусловия — tests/helpers (init_db, make_task)."""
from dataclasses import replace

import pytest

from hep import store
from hep.core import events, executors
from tests.helpers import init_db, make_task

QA = "hep.dev/ui_test@0.0.1"          # навык dev.qa
REVIEW = "hep.dev/review_merge@0.0.1"  # навык dev.review


@pytest.fixture
def env(tmp_path):
    """(cfg, conn): диспетчер tg1 (@disp) уже зарегистрирован init_db."""
    return init_db(tmp_path)


def reg(conn, chat_id, username=None, skills=()):
    executors.register_executor(conn, chat_id=chat_id, username=username, name=f"Имя {chat_id}")
    if skills:
        executors.set_skills(conn, f"tg{chat_id}", list(skills))
    return f"tg{chat_id}"


def emit(conn, kind, task, data=None, **kw):
    with store.tx(conn):
        return events.emit(conn, kind, task, data, **kw)


def deliveries(conn, kind, task_id=None):
    sql = ("SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id WHERE e.kind = ?")
    args = [kind]
    if task_id is not None:
        sql += " AND e.task_id = ?"
        args.append(task_id)
    return [r["recipient"] for r in conn.execute(sql + " ORDER BY d.event_id, d.recipient", args)]


def test_offered_skills_filter(env):
    cfg, conn = env
    reg(conn, 2, "plain")
    reg(conn, 3, "tester", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="offered")
    emit(conn, "task.offered", task, cfg=cfg)
    # tg1 — диспетчер (все навыки), tg2 без dev.qa не получает
    assert deliveries(conn, "task.offered") == ["tg1", "tg3"]


def test_offered_route_to_only_addressee(env):
    cfg, conn = env
    reg(conn, 2, "Alice", ["dev.qa"])
    reg(conn, 3, "bob", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="offered", route_to="@alice")
    emit(conn, "task.offered", task, cfg=cfg)
    assert deliveries(conn, "task.offered") == ["tg2"]
    other = make_task(conn, template_ref=QA, state="offered", route_to="tg3")
    emit(conn, "task.offered", other, cfg=cfg)
    assert deliveries(conn, "task.offered", other["id"]) == ["tg3"]


def test_offered_skips_busy_and_excluded(env):
    cfg, conn = env
    reg(conn, 2, "busy", ["dev.qa"])
    reg(conn, 3, "skipped", ["dev.qa"])
    reg(conn, 4, "free", ["dev.qa"])
    make_task(conn, template_ref=QA, state="accepted", executor_id="tg2")
    task = make_task(conn, template_ref=QA, state="offered", excluded=["tg3"])
    emit(conn, "task.offered", task, cfg=cfg)
    assert deliveries(conn, "task.offered") == ["tg1", "tg4"]
    assert events.eligible_executors(conn, task, cfg) == ["tg1", "tg4"]


def test_submitted_to_principal_only_if_configured(tmp_path):
    cfg, conn = init_db(tmp_path / "a")                      # principal_tg не задан
    reg(conn, 5, "boss")
    task = make_task(conn, template_ref=REVIEW, state="submitted", executor_id="tg1")
    emit(conn, "task.submitted", task, cfg=cfg)
    assert deliveries(conn, "task.submitted") == []          # критерий №11

    cfg, conn = init_db(tmp_path / "b", principal_tg="@boss")
    reg(conn, 5, "boss")
    task = make_task(conn, template_ref=REVIEW, state="submitted", executor_id="tg1")
    emit(conn, "task.submitted", task, cfg=cfg)
    assert deliveries(conn, "task.submitted") == ["tg5"]

    cfg, conn = init_db(tmp_path / "c", principal_tg="@ghost")   # принципал не писал боту
    task = make_task(conn, template_ref=REVIEW, state="submitted", executor_id="tg1")
    emit(conn, "task.submitted", task, cfg=cfg)
    assert deliveries(conn, "task.submitted") == []


def test_pending_to_dispatchers(env):
    cfg, conn = env
    reg(conn, 2, "plain", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="pending")
    emit(conn, "task.pending", task, cfg=cfg)
    assert deliveries(conn, "task.pending") == ["tg1"]


def test_disputed_to_executor_and_dispatchers(env):
    cfg, conn = env
    reg(conn, 2, "worker", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="disputed", executor_id="tg2")
    emit(conn, "task.disputed", task, {"reason": "r", "by": "agent"}, cfg=cfg)
    assert sorted(deliveries(conn, "task.disputed")) == ["tg1", "tg2"]


def test_refunded_to_executor_and_dispatchers(env):
    cfg, conn = env
    reg(conn, 2, "worker", ["dev.qa"])
    reg(conn, 3, "disp2")
    cfg2 = replace(cfg, dispatchers=("disp", "tg3"))              # два диспетчера: ник и id чата
    task = make_task(conn, template_ref=QA, state="refunded", executor_id="tg2")
    for kind in ("task.disputed", "task.refunded"):
        emit(conn, kind, task, cfg=cfg2)
        assert sorted(deliveries(conn, kind)) == ["tg1", "tg2", "tg3"], kind
    # человек, который и исполнитель, и диспетчер, — одна доставка
    own = make_task(conn, template_ref=REVIEW, state="refunded", executor_id="tg1")
    for kind in ("task.disputed", "task.refunded"):
        emit(conn, kind, own, cfg=cfg)
        assert deliveries(conn, kind, own["id"]) == ["tg1"], kind
    n = conn.execute("SELECT COUNT(*) FROM event_delivery d JOIN events e ON e.id = d.event_id "
                     "WHERE e.kind = 'task.refunded' AND e.task_id = ? AND d.recipient = 'tg1'",
                     (own["id"],)).fetchone()[0]
    assert n == 1


def test_explicit_recipients_override_default(env):
    cfg, conn = env
    reg(conn, 2, "worker", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="accepted", executor_id="tg2")
    emit(conn, "task.timeout", dict(task, executor_id=None), {"outcome": "returned"}, recipients=["tg2"], cfg=cfg)
    assert deliveries(conn, "task.timeout") == ["tg2"]
    emit(conn, "task.disputed", task, {"reason": "r", "by": "agent"}, recipients=[], cfg=cfg)
    assert deliveries(conn, "task.disputed") == []           # пустой явный список главнее вычисленного
    emit(conn, "task.offered", task, recipients=["tg9", "tg9"], cfg=cfg)
    assert deliveries(conn, "task.offered") == ["tg9"]


def test_rejected_and_aborted_no_recipients(env):
    cfg, conn = env
    reg(conn, 2, "worker", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="rejected", executor_id="tg2")
    for kind in ("task.rejected", "task.aborted"):
        emit(conn, kind, task, {"reason": "x"}, cfg=cfg)
        assert deliveries(conn, kind) == []
        assert conn.execute("SELECT COUNT(*) FROM events WHERE kind = ?", (kind,)).fetchone()[0] == 1


def test_template_created_to_dispatchers(env):
    cfg, conn = env
    reg(conn, 2, "plain")
    emit(conn, "template.created", None, {"ref": "p.x/y@0.0.1", "agent_id": "a"}, cfg=cfg)
    assert deliveries(conn, "template.created") == ["tg1"]
    row = conn.execute("SELECT task_id FROM events WHERE kind = 'template.created'").fetchone()
    assert row["task_id"] is None


def _mark_offer_delivered(conn, task_id, recipient):
    rows = conn.execute("SELECT d.event_id FROM event_delivery d JOIN events e ON e.id = d.event_id "
                        "WHERE e.kind = 'task.offered' AND e.task_id = ? AND d.recipient = ?",
                        (task_id, recipient)).fetchall()
    with store.tx(conn):
        for row in rows:
            store.mark_delivered(conn, row["event_id"], recipient)


def _recipients_of(conn, event_id):
    return [r["recipient"] for r in conn.execute(
        "SELECT recipient FROM event_delivery WHERE event_id = ? ORDER BY recipient", (event_id,))]


@pytest.mark.parametrize("kind", ["task.cancelled", "task.expired"])
def test_cancelled_untaken_goes_to_offer_recipients(env, kind):
    """R35 + R40: отмена/истечение задачи без исполнителя — только тем, кому предложение уже доставлено."""
    cfg, conn = env
    reg(conn, 2, "a", ["dev.qa"])
    reg(conn, 3, "b", ["dev.qa"])
    reg(conn, 4, "c", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="offered")
    other = make_task(conn, template_ref=QA, state="offered")
    data = {"reason": "r"} if kind == "task.cancelled" else {}
    emit(conn, "task.offered", task, recipients=["tg2", "tg3"], cfg=cfg)
    emit(conn, "task.offered", task, recipients=["tg3"], cfg=cfg)           # повторное предложение: без дублей
    emit(conn, "task.offered", other, recipients=["tg4"], cfg=cfg)           # чужая задача
    emit(conn, "task.pending", task, cfg=cfg)                                # не task.offered
    # ничего не доставлено: отмена никому
    assert _recipients_of(conn, emit(conn, kind, task, data, cfg=cfg)) == []
    # доставлено tg2 (чужая задача и tg4 не в счёт), tg3 в очереди — отмена только tg2
    _mark_offer_delivered(conn, task["id"], "tg2")
    _mark_offer_delivered(conn, other["id"], "tg4")
    assert _recipients_of(conn, emit(conn, kind, task, data, cfg=cfg)) == ["tg2"]
    # предложение дошло и до tg3 (дважды предлагали) — получают оба, по одной доставке
    _mark_offer_delivered(conn, task["id"], "tg3")
    assert _recipients_of(conn, emit(conn, kind, task, data, cfg=cfg)) == ["tg2", "tg3"]


@pytest.mark.parametrize("kind", ["task.cancelled", "task.expired"])
def test_cancelled_taken_goes_to_executor_only(env, kind):
    cfg, conn = env
    reg(conn, 2, "a", ["dev.qa"])
    reg(conn, 3, "b", ["dev.qa"])
    task = make_task(conn, template_ref=QA, state="accepted", executor_id="tg2")
    emit(conn, "task.offered", task, recipients=["tg2", "tg3"], cfg=cfg)
    emit(conn, kind, task, cfg=cfg)
    assert deliveries(conn, kind) == ["tg2"]
