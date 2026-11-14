"""T48 (R57): ожидания текста в боте — единый механизм.

Демо-владелец — чат 1 (@disp): диспетчер, принципал демо-мандата (`principal_tg='@disp'`) и исполнитель сразу.
Ожидания разных ролей (комментарий принципала, причина отказа «Другое», причина отклонения диспетчера) живут в
одном `doc('dialog').await` и не должны перехватывать текст друг друга. Сценарии I1 и I2 — из финального ревью
волны 2 (`docs/plan/journal/_run/w2_wait_probe.py`).
"""
import dataclasses
from datetime import timedelta

import pytest

from hep import core, store
from hep.core import _task, dispatch, executors
from tests.helpers import BotHarness, hep_env, init_db

OWNER, ALICE = 1, 2
AGENT = "agent"
RES = {"note": "вывеска в порядке, буквы целы"}


def inline(title="Опишите вывеску"):
    return {"title": title, "brief": "Посмотрите на вывеску и опишите её состояние.",
            "slots": [{"name": "note", "type": "text", "prompt": "Что видно на вывеске?", "min_len": 5}]}


@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, principal_tg="@disp")
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=ALICE, username="alice", name="alice")
    yield cfg, conn
    conn.close()


@pytest.fixture
def h(env):
    cfg, _ = env
    with BotHarness(cfg) as harness:
        yield harness


def offered(cfg, conn, title="Опишите вывеску"):
    """Задача по черновику, одобренному диспетчером (первая) — следующие сразу `offered`."""
    tid = core.human(conn, agent_id=AGENT, template=inline(title), cfg=cfg)["task_id"]
    with store.tx(conn):
        state = _task.load(conn, tid)["state"]
    if state == "pending":
        dispatch.approve_pending(conn, task_id=tid, dispatcher_id=f"tg{OWNER}", cfg=cfg)
    return tid


def submitted_by(cfg, conn, chat):
    tid = offered(cfg, conn)
    core.take(conn, executor_id=f"tg{chat}", task_id=tid, cfg=cfg)
    core.submit(conn, executor_id=f"tg{chat}", task_id=tid, result=RES, cfg=cfg)
    return tid


def pending(cfg, conn, title="Новый черновик для отклонения"):
    tid = core.human(conn, agent_id=AGENT, template=inline(title), cfg=cfg)["task_id"]
    assert state(conn, tid) == "pending"
    return tid


def state(conn, tid):
    with store.tx(conn):
        return _task.load(conn, tid)["state"]


def doc(h):
    return store.doc_get(h.conn, "dialog", f"tg{OWNER}") or {}


def wait(h):
    return doc(h).get("await")


def owner_in_dialog(h, cfg, conn):
    """Владелец взял задачу и стоит в её диалоге на текстовом слоте."""
    tid = offered(cfg, conn, "Задача владельца")
    core.take(conn, executor_id=f"tg{OWNER}", task_id=tid, cfg=cfg)
    h.press(OWNER, f"my:{tid}")
    assert doc(h)["task_id"] == tid and doc(h)["phase"] == "slots"
    return tid


def targets(cfg, conn, mine) -> dict:
    """Задача для ожидания каждого вида: сданная alice (принципал), своя взятая (отказ), ждущая одобрения."""
    return {"principal_comment": submitted_by(cfg, conn, ALICE), "abort_other": mine,
            "reject_reason": pending(cfg, conn)}


ASK = {"principal_comment": "pr:{}:disp", "abort_other": "abr:{}:3", "reject_reason": "dp:{}:no"}
CANCEL = {"principal_comment": "pr:{}:cancel", "abort_other": "abr:{}:x", "reject_reason": "dp:{}:cx"}


def open_wait(h, kind, tid) -> None:
    """Открыть ожидание вида `kind` кнопкой бота."""
    h.press(OWNER, ASK[kind].format(tid))
    assert wait(h)["kind"] == kind


# --- I1: доставка уведомления другой роли не уничтожает ожидание ---------------------------------------------

def test_i1_redo_delivery_keeps_principal_wait(env, h):
    cfg, conn = env
    a = submitted_by(cfg, conn, ALICE)                       # A сдала alice: владелец — принципал
    b = offered(cfg, conn)
    core.take(conn, executor_id=f"tg{OWNER}", task_id=b, cfg=cfg)
    core.submit(conn, executor_id=f"tg{OWNER}", task_id=b, result=RES, cfg=cfg)
    h.step()
    h.press(OWNER, f"pr:{a}:disp")
    assert h.last_text(OWNER) == "Напишите комментарий одним сообщением"
    core.review_task(conn, task_id=b, decision="redo", comment="добавьте деталей", actor_id=AGENT, cfg=cfg)
    h.step()                                                 # доставка task.redo → dialog.start_redo по B
    assert doc(h)["task_id"] == b
    assert wait(h)["kind"] == "principal_comment"            # ожидание принципала пережило старт диалога
    reason = "Исполнитель прислал не ту вывеску, это другой магазин"
    h.send_text(OWNER, reason)
    assert state(conn, a) == "disputed"
    with store.tx(conn):
        assert _task.load(conn, a)["extra"]["dispute"]["reason"] == reason
    assert doc(h)["answers"] == {} and state(conn, b) == "accepted"     # в слот B текст не попал
    assert not wait(h)


# --- I2: просроченное ожидание принципала передаёт текст в диалог -------------------------------------------------

def test_i2_expired_principal_wait_passes_text_to_dialog(env, h, frozen_clock):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    a = submitted_by(cfg, conn, ALICE)
    h.press(OWNER, f"pr:{a}:disp")
    frozen_clock.advance(timedelta(minutes=11))
    h.send_text(OWNER, "ответ на слот после истечения ожидания")
    assert state(conn, a) == "submitted"
    assert not wait(h)
    assert doc(h)["task_id"] == mine and doc(h)["answers"] == {"note": "ответ на слот после истечения ожидания"}


# --- «✖️ Отмена» одной роли не оставляет живым ожидание другой --------------------------------------------------------

def test_principal_cancel_after_abort_other_drops_live_wait(env, h):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    a = submitted_by(cfg, conn, ALICE)
    h.press(OWNER, f"pr:{a}:disp")
    h.press(OWNER, f"abr:{mine}:3")                          # «Другое» перекрыло ожидание принципала
    assert wait(h)["kind"] == "abort_other"
    h.press(OWNER, f"pr:{a}:cancel")                          # «Отмена» под запросом комментария
    assert h.last_text(OWNER) == "Отменено"
    assert not wait(h)
    h.send_text(OWNER, "ответ на слот, а не причина отказа")
    assert state(conn, mine) == "accepted"                   # отказа не случилось
    assert doc(h)["answers"] == {"note": "ответ на слот, а не причина отказа"}
    assert state(conn, a) == "submitted"


@pytest.mark.parametrize("first,cancel", [
    ("abort_other", "principal_comment"), ("reject_reason", "abort_other"), ("principal_comment", "reject_reason")])
def test_cancel_of_any_role_drops_current_wait(env, h, first, cancel):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    tids = targets(cfg, conn, mine)
    open_wait(h, cancel, tids[cancel])                       # ожидание той роли, чью «Отмену» нажмём потом
    open_wait(h, first, tids[first])                         # его перекрыло ожидание другой роли
    h.press(OWNER, CANCEL[cancel].format(tids[cancel]))
    assert h.last_text(OWNER) == "Отменено"
    assert not wait(h)


@pytest.mark.parametrize("kind", ["principal_comment", "abort_other", "reject_reason"])
def test_cancel_without_wait_is_stale(env, h, kind):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    tid = targets(cfg, conn, mine)[kind]
    open_wait(h, kind, tid)
    h.press(OWNER, CANCEL[kind].format(tid))
    assert h.last_text(OWNER) == "Отменено"
    h.press(OWNER, CANCEL[kind].format(tid))                              # повторное нажатие: ожидания уже нет
    assert h.last_text(OWNER) == "Кнопка устарела"
    assert not wait(h)


# --- /start и любая команда сбрасывают ожидание ---------------------------------------------------------------------

@pytest.mark.parametrize("command", ["/start", "/help", "/wallet", "/my", "/review", "/pending", "/нет_такой"])
@pytest.mark.parametrize("kind", ["principal_comment", "abort_other", "reject_reason"])
def test_command_drops_wait(env, h, kind, command):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    tid = targets(cfg, conn, mine)[kind]
    open_wait(h, kind, tid)
    h.send_text(OWNER, command)
    assert not wait(h)
    h.send_text(OWNER, "просто ответ на слот")
    assert doc(h)["answers"] == {"note": "просто ответ на слот"}
    assert state(conn, mine) == "accepted"
    assert state(conn, tid) in ("submitted", "pending", "accepted")


def test_forbidden_command_also_drops_wait(env, h):
    cfg, conn = env
    payload = {"task_id": "tsk_x", "until": "2099-01-01T00:00:00+00:00"}
    with store.tx(conn):
        store.doc_put(conn, "dialog", f"tg{ALICE}", {"await": {"kind": "abort_other", "payload": payload}})
    h.send_text(ALICE, "/pending")
    assert h.last_text(ALICE) == "Команда недоступна"
    assert not (store.doc_get(h.conn, "dialog", f"tg{ALICE}") or {}).get("await")


# --- просроченное ожидание любого вида передаёт текст в диалог ---------------------------------------------------

@pytest.mark.parametrize("kind", ["principal_comment", "abort_other", "reject_reason"])
def test_expired_wait_of_any_kind_passes_text_to_dialog(env, h, frozen_clock, kind):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    tid = targets(cfg, conn, mine)[kind]
    open_wait(h, kind, tid)
    assert wait(h)["payload"]["until"]                        # единый срок у всех трёх видов
    frozen_clock.advance(timedelta(minutes=10, seconds=1))
    h.send_text(OWNER, "ответ на слот спустя время")
    assert not wait(h)
    assert doc(h)["answers"] == {"note": "ответ на слот спустя время"}
    assert state(conn, mine) == "accepted"
    assert state(conn, tid) in ("submitted", "pending", "accepted")


@pytest.mark.parametrize("kind", ["principal_comment", "abort_other", "reject_reason"])
def test_wait_within_ttl_takes_text(env, h, frozen_clock, kind):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    tid = targets(cfg, conn, mine)[kind]
    open_wait(h, kind, tid)
    frozen_clock.advance(timedelta(minutes=9))
    h.send_text(OWNER, "это ответ на ожидание")
    assert doc(h).get("answers", {}) == {}
    expected = {"principal_comment": "disputed", "abort_other": "offered", "reject_reason": "rejected"}[kind]
    assert state(conn, tid) == expected


# --- снятый посреди ожидания диспетчер ---------------------------------------------------------------------------

def test_demoted_dispatcher_text_goes_to_dialog(env, h):
    cfg, conn = env
    mine = owner_in_dialog(h, cfg, conn)
    tid = pending(cfg, conn)
    h.press(OWNER, f"dp:{tid}:no")
    assert wait(h)["kind"] == "reject_reason"
    with BotHarness(dataclasses.replace(cfg, dispatchers=())) as demoted:
        demoted.send_text(OWNER, "ответ на слот после снятия роли")
        assert demoted.last_text(OWNER) != "Действие недоступно"
    assert state(conn, tid) == "pending"
    assert doc(h)["task_id"] == mine and doc(h)["answers"] == {"note": "ответ на слот после снятия роли"}
    assert not wait(h)
