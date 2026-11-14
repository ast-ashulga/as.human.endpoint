"""T46: сообщения исполнителю и диспетчеру по всем событиям (FakeAdapter + настоящая база + Bot.step).

Предусловия — `tests/helpers.make_task` + прямой `events.emit` (без `review`/`timers`). Тесты, где получатели
вычисляются после возврата/спора, выставляют `hep_env` (R44). Диспетчеры — `tg1` (@disp), `tg4` (@disp2), исполнитель — `tg2`.
Тексты — литералами; `hep.bot.notify` на уровне модуля не импортируется (харнесс подставляет свои реестры).
"""
import json

import pytest

from hep import clock, core, store
from hep.core import events, executors
from tests.helpers import BotHarness, hep_env, init_db, make_task

DISP = 1
EX = 2
DISP2 = 4
WALK = "hep.demo/walk@0.0.1"
WALK_TITLE = "Прогулка: Порт Батуми, Грузия"      # название задачи (R69), не шаблона
NO_REWARD = "Награды не будет — хаатики вернулись заказчику"     # R77


class World:
    def __init__(self, cfg, conn, harness):
        self.cfg, self.conn, self.h = cfg, conn, harness

    def task(self, state="accepted", executor_id=f"tg{EX}", **kw):
        return make_task(self.conn, template_ref=WALK, state=state, executor_id=executor_id, cfg=self.cfg, **kw)

    def emit(self, kind, task, data=None, recipients=None):
        with store.tx(self.conn):
            events.emit(self.conn, kind, task, data or {}, recipients=recipients, cfg=self.cfg)
        self.h.step()

    def dialog(self, chat=EX):
        return store.doc_get(self.conn, "dialog", f"tg{chat}") or {}


@pytest.fixture
def w(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, dispatchers=("disp", "disp2"))
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=EX, username="qa", name="Тестер")
    executors.register_executor(conn, chat_id=DISP2, username="disp2", name="Второй диспетчер")
    harness = BotHarness(cfg, conn)
    yield World(cfg, conn, harness)
    harness.close()
    conn.close()


def _local(w, task, field):
    return clock.fmt_local(clock.parse_iso(task[field]), w.cfg.tz)


# --------------------------------------------------------------------------------------- тексты по видам

OUTCOMES = {
    "returned": "Задание вернулось заказчику с вашим прежним результатом",
    "closed": "Задание закрыто",
    "requeued": "Задание вернулось в очередь",
}


@pytest.mark.parametrize("kind, data, expected", [
    ("task.settled", {"net": 90}, f"✅ „{WALK_TITLE}“ принято! +90 ħ на кошелёк."),
    ("task.cancelled", {"reason": "не нужно"}, f"⛔ „{WALK_TITLE}“ — отменено агентом: не нужно"),
    ("task.cancelled", {}, f"⛔ „{WALK_TITLE}“ — отменено агентом: причина не указана"),
    ("task.timeout", {"outcome": "returned"}, f"⛔ „{WALK_TITLE}“ — срок вышел\n{OUTCOMES['returned']}"),
    ("task.timeout", {"outcome": "closed"}, f"⛔ „{WALK_TITLE}“ — срок вышел\n{OUTCOMES['closed']}"),
    ("task.timeout", {"outcome": "requeued"}, f"⛔ „{WALK_TITLE}“ — срок вышел\n{OUTCOMES['requeued']}"),
    ("task.expired", {}, f"⛔ „{WALK_TITLE}“ — закрыто: срок задания вышел"),
    ("task.disputed", {"reason": "не то место", "by": "agent"},
     f"⚖️ Заказчик оспорил „{WALK_TITLE}“: не то место. Решит диспетчер"),
    ("task.refunded", {}, f"⚖️ Спор по „{WALK_TITLE}“ решён в пользу заказчика. {NO_REWARD}"),
])
def test_each_event_text(w, kind, data, expected):
    task = w.task()
    w.emit(kind, task, data, recipients=[f"tg{EX}"])
    assert w.h.texts(EX) == [expected]
    assert all(len(t) <= 4096 for t in w.h.texts(EX))
    assert w.conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0


def test_timeout_without_outcome_is_just_the_first_line(w):
    w.emit("task.timeout", w.task(), {}, recipients=[f"tg{EX}"])
    assert w.h.texts(EX) == [f"⛔ „{WALK_TITLE}“ — срок вышел"]


def test_no_parse_mode_and_plain_buttons_none(w):
    w.emit("task.settled", w.task(), {"net": 5}, recipients=[f"tg{EX}"])
    assert w.h.adapter.outbox[-1]["buttons"] in (None, [])


# --------------------------------------------------------------------------------------- доработка

def test_redo_restarts_slots_with_comment(w):
    task = w.task(ever_submitted=1, redo_count=1, extra={"last_comment": "Добавьте фото витрины"},
                  result={"text": "прежний"})
    w.emit("task.redo", task, {"comment": "Добавьте фото витрины", "by": "agent"}, recipients=[f"tg{EX}"])
    texts = w.h.texts(EX)
    # R80: отдельного уведомления нет — комментарий только в шапке диалога доработки (её текст — T52)
    assert texts[0].startswith("✏️ Заказчик просит доработать") and "Добавьте фото витрины" in texts[0]
    assert sum("Добавьте фото витрины" in t for t in texts) == 1
    assert len(texts) >= 2                                                           # и первый вопрос слота
    dlg = w.dialog()
    assert dlg["task_id"] == task["id"] and dlg["index"] == 0 and dlg["answers"] == {}


def test_redo_comment_comes_from_executor_view(w):
    task = w.task(ever_submitted=1, redo_count=1, extra={"last_comment": "из документа задачи"})
    w.emit("task.redo", task, {"comment": "устаревший", "by": "agent"}, recipients=[f"tg{EX}"])
    assert "из документа задачи" in w.h.texts(EX)[0] and "устаревший" not in w.h.texts(EX)[0]


@pytest.mark.parametrize("comment", ["Ещё раз.", "Ещё раз!", "Ещё раз?"])
def test_redo_while_busy_no_double_period(w, comment):
    """R80: комментарий, уже кончающийся знаком препинания, точкой не дополняется."""
    other = w.task()
    redo = w.task(ever_submitted=1, redo_count=1, extra={"last_comment": comment})
    with store.tx(w.conn):
        store.doc_put(w.conn, "dialog", f"tg{EX}", {"task_id": other["id"], "phase": "slots", "index": 0,
                                                    "answers": {}, "scratch": {}, "await": None})
    w.emit("task.redo", redo, {"comment": comment, "by": "agent"}, recipients=[f"tg{EX}"])
    [text] = w.h.texts(EX)
    assert f"„{WALK_TITLE}“: {comment} Сдать до {_local(w, redo, 'complete_by')}" in text


def _set_state(w, task_id, **fields):
    """Задача «изменилась после события»: прямая запись колонок (как если бы ядро успело раньше доставки)."""
    with store.tx(w.conn):
        for key, value in fields.items():
            assert key in ("state", "executor_id")
            w.conn.execute(f"UPDATE task SET {key} = ? WHERE id = ?", (value, task_id))


@pytest.mark.parametrize("change", [
    {"state": "submitted"}, {"state": "cancelled"}, {"state": "expired"}, {"executor_id": f"tg{DISP2}"}])
def test_redo_checks_state_at_delivery(w, change):
    """T48: к моменту доставки задача уже не `accepted` у этого получателя — ни уведомления, ни диалога."""
    task = w.task(ever_submitted=1, redo_count=1, extra={"last_comment": "Добавьте фото"})
    with store.tx(w.conn):
        events.emit(w.conn, "task.redo", task, {"comment": "Добавьте фото", "by": "agent"},
                    recipients=[f"tg{EX}"], cfg=w.cfg)
    _set_state(w, task["id"], **change)
    w.h.step()
    assert w.h.texts(EX) == []
    assert not w.dialog().get("task_id")
    assert w.conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0


def test_redo_while_busy_points_to_my(w):
    other = w.task()
    redo = w.task(ever_submitted=1, redo_count=1, extra={"last_comment": "Ещё раз"})
    with store.tx(w.conn):
        store.doc_put(w.conn, "dialog", f"tg{EX}", {"task_id": other["id"], "phase": "slots", "index": 1,
                                                    "answers": {"x": 1}, "scratch": {}, "await": None})
    w.emit("task.redo", redo, {"comment": "Ещё раз", "by": "agent"}, recipients=[f"tg{EX}"])
    assert w.h.texts(EX) == [
        f"✏️ Заказчик просит доработать „{WALK_TITLE}“: Ещё раз. Сдать до {_local(w, redo, 'complete_by')}\n"
        "Вернитесь к доработке через /my"]
    dlg = w.dialog()
    assert dlg["task_id"] == other["id"] and dlg["index"] == 1 and dlg["answers"] == {"x": 1}


def test_redo_with_leftover_dialog_of_closed_task_starts(w):
    redo = w.task(ever_submitted=1, redo_count=1, extra={"last_comment": "Ещё раз"})
    with store.tx(w.conn):
        store.doc_put(w.conn, "dialog", f"tg{EX}", {"task_id": "tsk_gone", "phase": "slots", "index": 3,
                                                    "answers": {}, "scratch": {}, "await": None})
    w.emit("task.redo", redo, {"comment": "Ещё раз", "by": "agent"}, recipients=[f"tg{EX}"])
    assert w.dialog()["task_id"] == redo["id"]


# --------------------------------------------------------------------------------------- отмена и срок

@pytest.mark.parametrize("kind, expected", [
    ("task.cancelled", f"⛔ Предложение „{WALK_TITLE}“ отменено"),
    ("task.expired", f"⛔ Предложение „{WALK_TITLE}“ закрыто: срок вышел"),
])
def test_cancelled_untaken_offer_text(w, kind, expected):
    task = w.task(state="offered", executor_id=None)
    w.emit(kind, task, {"reason": "не нужно"}, recipients=[f"tg{EX}"])      # у получателя нет задачи (R35)
    assert w.h.texts(EX) == [expected]


def test_cancel_of_delivered_untaken_offer_reaches_only_those_who_got_it(w):
    conn = w.conn
    executors.register_executor(conn, chat_id=3, username="late", name="Поздний")
    task = w.task(state="offered", executor_id=None)
    w.emit("task.offered", task, recipients=[f"tg{EX}"])
    assert len(w.h.texts(EX)) == 1                                          # само предложение
    core.cancel_task(conn, agent_id="test-agent", task_id=task["id"], reason="не нужно", mandate_id="mnd_demo")
    w.h.step()
    assert w.h.texts(EX)[-1] == f"⛔ Предложение „{WALK_TITLE}“ отменено"
    assert w.h.texts(3) == []
    offer = w.h.adapter.outbox[0]                                           # R76: предложение поправлено
    assert offer["text"].endswith("\n\n⛔ Отменено") and offer["buttons"] is None


@pytest.mark.parametrize("kind, line", [("task.cancelled", "⛔ Отменено"), ("task.expired", "⏰ Срок вышел")])
def test_untaken_offer_card_edited_and_forgotten(w, kind, line):
    from hep.bot import app
    task = w.task(state="offered", executor_id=None)
    w.emit("task.offered", task, recipients=[f"tg{EX}"])
    offer = w.h.adapter.outbox[-1]
    original = offer["text"]
    assert [c["kind"] for c in app.cards_of(w.conn, task["id"])] == ["offer"]
    w.emit(kind, task, {}, recipients=[f"tg{EX}"])
    assert offer["text"] == f"{original}\n\n{line}" and offer["buttons"] is None
    assert app.cards_of(w.conn, task["id"]) == []


def test_taken_offer_card_is_forgotten_without_edit(w):
    from hep.bot import app
    task = w.task(state="offered", executor_id=None)
    w.emit("task.offered", task, recipients=[f"tg{EX}"])
    offer = w.h.adapter.outbox[-1]
    original = offer["text"]
    core.take(w.conn, executor_id=f"tg{EX}", task_id=task["id"], cfg=w.cfg)
    w.emit("task.cancelled", task, {"reason": "не нужно"}, recipients=[f"tg{EX}"])
    assert offer["text"] == original                                        # взятое предложение не трогаем
    assert w.h.texts(EX)[-1] == f"⛔ „{WALK_TITLE}“ — отменено агентом: не нужно"
    assert app.cards_of(w.conn, task["id"]) == []


def test_taken_task_cancelled_has_executor_variant_even_when_offer_was_broadcast(w):
    task = w.task()
    w.emit("task.cancelled", task, {"reason": "не нужно"}, recipients=[f"tg{EX}"])
    assert w.h.texts(EX) == [f"⛔ „{WALK_TITLE}“ — отменено агентом: не нужно"]


def test_old_offer_buttons_are_not_touched(w):
    task = w.task(state="offered", executor_id=None)
    w.emit("task.cancelled", task, {}, recipients=[f"tg{EX}"])
    assert w.h.adapter.cleared == []


@pytest.mark.parametrize("kind, data", [("task.cancelled", {"reason": "x"}), ("task.timeout", {"outcome": "closed"}),
                                        ("task.expired", {})])
def test_cancel_clears_dialog_next_input_says_no_task(w, kind, data):
    task = w.task()
    with store.tx(w.conn):
        store.doc_put(w.conn, "dialog", f"tg{EX}", {"task_id": task["id"], "phase": "slots", "index": 1,
                                                    "answers": {"a": 1}, "scratch": {}, "await": None})
    w.emit(kind, task, data, recipients=[f"tg{EX}"])
    assert not w.dialog().get("task_id")
    # задача в базе ещё `accepted` (событие эмитили вручную): закрываем её, как после настоящей отмены
    with store.tx(w.conn):
        w.conn.execute("UPDATE task SET state = 'cancelled' WHERE id = ?", (task["id"],))
    w.h.send_text(EX, "привет")
    assert w.h.last_text(EX) == "Сейчас у вас нет задания. /tasks"


def test_clear_dialog_keeps_other_tasks_dialog_and_foreign_await(w):
    cancelled = w.task()
    with store.tx(w.conn):
        store.doc_put(w.conn, "dialog", f"tg{EX}", {
            "task_id": "tsk_other", "phase": "slots", "index": 2, "answers": {"a": 1}, "scratch": {},
            "await": {"kind": "principal_comment", "payload": {"task_id": "tsk_x"}}})
    w.emit("task.cancelled", cancelled, {"reason": "x"}, recipients=[f"tg{EX}"])
    dlg = w.dialog()
    assert dlg["task_id"] == "tsk_other" and dlg["index"] == 2
    assert dlg["await"]["kind"] == "principal_comment"


def test_clear_dialog_drops_abort_wait_of_that_task_only(w):
    task = w.task()
    with store.tx(w.conn):
        store.doc_put(w.conn, "dialog", f"tg{EX}", {
            "task_id": task["id"], "phase": "slots", "index": 0, "answers": {}, "scratch": {},
            "await": {"kind": "abort_other", "payload": {"task_id": task["id"], "until": "2099-01-01T00:00:00Z"}}})
    w.emit("task.cancelled", task, {"reason": "x"}, recipients=[f"tg{EX}"])
    assert not w.dialog().get("task_id") and not w.dialog().get("await")


# --------------------------------------------------------------------------------------- споры

def _disputed(w, executor_id, **kw):
    return w.task(state="disputed", executor_id=executor_id, ever_submitted=1, result={"text": "готово"},
                  extra={"dispute": {"reason": "не то место", "by": "agent"}}, **kw)


def test_dispute_to_executor_and_dispatcher(w):
    task = _disputed(w, f"tg{EX}")
    w.emit("task.disputed", task, {"reason": "не то место", "by": "agent"})
    assert w.h.texts(EX) == [f"⚖️ Заказчик оспорил „{WALK_TITLE}“: не то место. Решит диспетчер"]
    [text] = w.h.texts(DISP)
    assert text.startswith(f"⚖️ Спор по «{WALK_TITLE}» ({task['id']})") and "Причина: не то место" in text
    assert w.h.buttons(DISP) == [("В пользу исполнителя", f"dr:{task['id']}:executor"),
                                 ("В пользу заказчика", f"dr:{task['id']}:caller")]
    assert w.h.buttons(EX) == []


def test_dispute_both_roles_same_person(w):
    task = _disputed(w, f"tg{DISP}")
    w.emit("task.disputed", task, {"reason": "не то место", "by": "agent"})
    texts = w.h.texts(DISP)
    assert len(texts) == 2
    assert texts[0] == f"⚖️ Заказчик оспорил „{WALK_TITLE}“: не то место. Решит диспетчер"
    assert texts[1].startswith("⚖️ Спор по «")
    assert w.h.texts(EX) == []


def test_dispute_dispatcher_part_only_while_still_disputed(w):
    """T48: спор решён до доставки — диспетчеру кнопки решения не шлём; исполнителю уведомление остаётся."""
    task = _disputed(w, f"tg{EX}")
    with store.tx(w.conn):
        events.emit(w.conn, "task.disputed", task, {"reason": "не то место", "by": "agent"}, cfg=w.cfg)
    _set_state(w, task["id"], state="settled")
    w.h.step()
    assert w.h.texts(EX) == [f"⚖️ Заказчик оспорил „{WALK_TITLE}“: не то место. Решит диспетчер"]
    assert w.h.texts(DISP) == [] and w.h.texts(DISP2) == []


def test_refunded_to_executor_and_dispatcher(w):
    task = _disputed(w, f"tg{EX}")
    w.emit("task.refunded", task, {})
    assert w.h.texts(EX) == [f"⚖️ Спор по „{WALK_TITLE}“ решён в пользу заказчика: не то место. {NO_REWARD}"]
    assert w.h.texts(DISP) == ["Спор закрыт"]


def test_refunded_reason_without_double_period(w):
    task = w.task(state="disputed", ever_submitted=1, result={"text": "готово"},
                  extra={"dispute": {"reason": "Не то место.", "by": "agent"}})
    w.emit("task.refunded", task, {}, recipients=[f"tg{EX}"])
    assert w.h.texts(EX) == [f"⚖️ Спор по „{WALK_TITLE}“ решён в пользу заказчика: Не то место. {NO_REWARD}"]


def test_refunded_resolver_is_not_told_twice_but_other_dispatchers_are(w):
    from hep.core import dispatch
    task = _disputed(w, f"tg{EX}")
    dispatch.resolve_dispute(w.conn, task_id=task["id"], winner="caller", dispatcher_id=f"tg{DISP}", cfg=w.cfg)
    w.h.step()
    assert w.h.texts(EX) == [f"⚖️ Спор по „{WALK_TITLE}“ решён в пользу заказчика: не то место. {NO_REWARD}"]
    assert w.h.texts(DISP) == []                    # решил сам: подтверждение ему уже пришло бы в ответе
    assert w.h.texts(DISP2) == ["Спор закрыт"]


def test_refunded_both_roles_same_person(w):
    task = _disputed(w, f"tg{DISP}")
    w.emit("task.refunded", task, {})
    assert w.h.texts(DISP) == [f"⚖️ Спор по „{WALK_TITLE}“ решён в пользу заказчика: не то место. {NO_REWARD}",
                               "Спор закрыт"]


# --------------------------------------------------------------------------------------- R77: карточка спора

def _photo_files(w, n):
    folder = w.cfg.media_dir / "pics"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        path = folder / f"d{i}.jpg"
        path.write_bytes(b"d-%d" % i)
        out.append({"sha256": f"{i:064d}", "path": str(path), "bytes": 3})
    return out


def _walk_dispute(w, photos=2):
    result = {"checkin": {"lat": 41.65, "lon": 41.645, "at": "2026-11-13T09:00:00+00:00", "live": False,
                          "distance_m": 64, "within": True},
              "photos": _photo_files(w, photos), "impressions": "Тихо, чайки, пара рыбаков у пирса"}
    history = [{"state": "offered", "at": "2026-11-13T08:00:00+00:00", "actor": "test-agent", "note": "сделка"},
               {"state": "accepted", "at": "2026-11-13T08:10:00+00:00", "actor": "human-1", "note": None},
               {"state": "submitted", "at": "2026-11-13T09:00:00+00:00", "actor": "human-1", "note": None},
               {"state": "accepted", "at": "2026-11-13T09:10:00+00:00", "actor": "claude-code",
                "note": "Добавьте фото витрины"},
               {"state": "submitted", "at": "2026-11-13T10:00:00+00:00", "actor": "human-1", "note": None},
               {"state": "disputed", "at": "2026-11-13T10:10:00+00:00", "actor": "claude-code",
                "note": "Фото не с этого места"}]
    return w.task(state="disputed", ever_submitted=1, redo_count=1, result=result, history=history,
                  extra={"dispute": {"reason": "Фото не с этого места", "by": "agent"},
                         "last_comment": "Добавьте фото витрины"})


def test_dispute_card_has_everything_to_decide(w):
    task = _walk_dispute(w)
    w.emit("task.disputed", task, {"reason": "Фото не с этого места", "by": "agent"})
    [text] = w.h.texts(DISP)
    assert text.startswith(f"⚖️ Спор по «{WALK_TITLE}» ({task['id']})")
    assert task["rendered"]["brief"][:40] in text                                     # бриф
    assert "Доработка: Добавьте фото витрины" in text                                 # комментарии доработок
    assert "Причина: Фото не с этого места" in text
    assert "Вы на месте? — 📍 64 м от места" in text                                   # подпись слота + расстояние
    assert "Сделайте от 3 до 10 фото места. — 📷 2 фото" in text
    assert "«Тихо, чайки, пара рыбаков у пирса»" in text
    assert "checkin" not in text and "impressions" not in text
    disp = [m for m in w.h.adapter.outbox if m["chat_id"] == DISP]
    assert [m["kind"] for m in disp] == ["text", "photos"]                            # фото альбомом следом
    assert disp[1]["photos"] == [b"d-0", b"d-1"]


def test_dispute_card_of_other_dispatcher_edited_on_refund(w):
    from hep.core import dispatch
    task = _walk_dispute(w, photos=0)
    w.emit("task.disputed", task, {"reason": "Фото не с этого места", "by": "agent"})
    card = next(m for m in w.h.adapter.outbox if m["chat_id"] == DISP2 and m["buttons"])
    original = card["text"]
    dispatch.resolve_dispute(w.conn, task_id=task["id"], winner="caller", dispatcher_id=f"tg{DISP}", cfg=w.cfg)
    w.h.step()
    assert card["text"] == f"{original}\n\n⚖️ Спор решён в пользу заказчика" and card["buttons"] is None
    assert w.h.texts(DISP2)[-1] == "Спор закрыт"                                     # R56 не меняется


# --------------------------------------------------------------------------------------- доставка

def test_restart_no_double_delivery(w, tmp_path):
    task = w.task()
    w.emit("task.settled", task, {"net": 90})
    assert len(w.h.texts(EX)) == 1
    w.h.step()
    assert len(w.h.texts(EX)) == 1
    again = BotHarness(w.cfg)                    # «перезапуск»: новый бот (своё соединение) на той же базе
    try:
        again.step()
        assert again.texts(EX) == []
    finally:
        again.close()


def test_renderer_error_does_not_block_other_deliveries(w, monkeypatch):
    from hep.bot import app
    good = w.task()
    calls = []

    @app.renderer("test.poison")
    def poison(conn, cfg, event, recipient, ctx):
        calls.append(1)
        raise RuntimeError("баг рендерера")

    with store.tx(w.conn):
        store.event_insert(w.conn, "test.poison", None, {}, [f"tg{EX}"])
        events.emit(w.conn, "task.settled", good, {"net": 7}, recipients=[f"tg{EX}"])
    w.h.step()
    assert "+7 ħ" in w.h.last_text(EX)


# --------------------------------------------------------------------------------------- R76: карточки у разных ролей

def test_pending_card_of_other_dispatcher_edited_when_offer_arrives(w):
    from tests.helpers import make_draft
    rec = make_draft(w.conn, inline={"title": "Оценка капучино", "brief": "Опишите капучино.",
                                     "slots": [{"type": "text", "name": "a", "prompt": "Опишите вкус."}]})
    task = make_task(w.conn, template_ref=rec["ref"], state="pending", cfg=w.cfg)
    w.emit("task.pending", task)
    mine = next(m for m in w.h.adapter.outbox if m["chat_id"] == DISP and m["buttons"])
    theirs = next(m for m in w.h.adapter.outbox if m["chat_id"] == DISP2 and m["buttons"])
    original = theirs["text"]
    w.h.press(DISP, f"dp:{task['id']}:ok", message_id=mine["message_id"])     # одобрил первый — карточка сразу
    assert mine["text"].endswith("\n\n✅ Одобрено") and mine["buttons"] is None
    w.h.step()                                                                 # второму пришло предложение
    assert theirs["text"] == f"{original}\n\n✅ Одобрено" and theirs["buttons"] is None


def test_demo_owner_in_all_roles_gets_each_card_once(tmp_path, monkeypatch, frozen_clock):
    """Принципал, диспетчер и исполнитель — один человек (tg1): каждая карточка одна, правки — по своим ролям."""
    from hep.core import dispatch
    cfg, conn = init_db(tmp_path, principal_tg="tg1")
    hep_env(monkeypatch, cfg)
    with BotHarness(cfg, conn) as h:
        task = make_task(conn, template_ref=WALK, state="submitted", executor_id=f"tg{DISP}", ever_submitted=1,
                         result={"impressions": "Тихо"}, cfg=cfg)
        with store.tx(conn):
            events.emit(conn, "task.submitted", task, {}, cfg=cfg)
        h.step()
        core.review_task(conn, task_id=task["id"], decision="dispute", comment="Не то место", actor="agent",
                         actor_id="claude-code", cfg=cfg)
        h.step()
        texts = h.texts(DISP)
        assert sum(t.startswith("📥 Сдано") for t in texts) == 1
        assert sum(t.startswith("⚖️ Спор по «") for t in texts) == 1
        assert sum(t.startswith("⚖️ Заказчик оспорил") for t in texts) == 1
        submitted_card = next(m for m in h.adapter.outbox if m["text"].startswith("📥 Сдано"))
        dispute_card = next(m for m in h.adapter.outbox if m["text"].startswith("⚖️ Спор по «"))
        assert submitted_card["text"].endswith("\n\n⚖️ Открыт спор") and submitted_card["buttons"] is None
        assert dispute_card["buttons"]
        h.press(DISP, f"dr:{task['id']}:caller", message_id=dispute_card["message_id"])
        h.step()
        assert dispute_card["text"].endswith("\n\n⚖️ Спор решён в пользу заказчика")
        assert dispute_card["buttons"] is None
        assert submitted_card["text"].endswith("⚖️ Открыт спор\n⚖️ Спор решён в пользу заказчика")
        assert h.texts(DISP)[-1].endswith(NO_REWARD)               # как исполнитель: причина и «награды не будет»
        assert not any("ħ на кошелёк" in t for t in h.texts(DISP))
        assert conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0
    conn.close()


def test_card_outcome_survives_text_limit(w):
    from hep.bot import app, notify
    task = w.task(state="offered", executor_id=None)
    long_text = "x" * app.MAX_TEXT
    mid = w.h.adapter.send(EX, long_text)
    notify.remember_card(w.conn, task["id"], EX, "executor", "offer", mid, long_text)
    w.emit("task.cancelled", task, {}, recipients=[f"tg{EX}"])
    edited = next(m for m in w.h.adapter.outbox if m["message_id"] == mid)["text"]
    assert len(edited) <= app.MAX_TEXT and edited.endswith("…\n\n⛔ Отменено")


# --- T55: сетевой сбой правки карточки; сбой альбома после карточки спора -------------------------------------------

def _offer_card(w):
    from hep.bot import app
    task = w.task(state="offered", executor_id=None)
    w.emit("task.offered", task, recipients=[f"tg{EX}"])
    offer = w.h.adapter.outbox[-1]
    assert [c["kind"] for c in app.cards_of(w.conn, task["id"])] == ["offer"]
    return task, offer


def test_network_error_on_card_edit_keeps_card_for_next_event(w, monkeypatch):
    from hep.bot import app
    from hep.bot.telegram import TelegramNetworkError
    task, offer = _offer_card(w)
    original = offer["text"]
    real_edit = w.h.adapter.edit_text

    def down(*args, **kwargs):
        raise TelegramNetworkError("сеть недоступна")

    monkeypatch.setattr(w.h.adapter, "edit_text", down)
    w.emit("task.cancelled", task, {}, recipients=[f"tg{EX}"])
    assert offer["text"] == original                                        # правка не прошла...
    assert [c["kind"] for c in app.cards_of(w.conn, task["id"])] == ["offer"]   # ...карточку не забыли
    monkeypatch.setattr(w.h.adapter, "edit_text", real_edit)
    w.emit("task.expired", task, {}, recipients=[f"tg{EX}"])               # следующее событие пробует снова
    assert offer["text"] == f"{original}\n\n⏰ Срок вышел" and offer["buttons"] is None
    assert app.cards_of(w.conn, task["id"]) == []


def test_network_error_on_clear_buttons_keeps_card(w, monkeypatch):
    from hep.bot import app, notify
    from hep.bot.telegram import TelegramNetworkError
    task, offer = _offer_card(w)

    def down(*args, **kwargs):
        raise TelegramNetworkError("сеть недоступна")

    monkeypatch.setattr(w.h.adapter, "clear_buttons", down)
    [card] = app.cards_of(w.conn, task["id"])
    notify.close_card(w.conn, w.h.adapter, task["id"], card, None)
    assert [c["kind"] for c in app.cards_of(w.conn, task["id"])] == ["offer"]


def test_other_error_on_card_edit_still_forgets_card(w, monkeypatch):
    from hep.bot import app
    from hep.bot.telegram import TelegramError
    task, offer = _offer_card(w)

    def gone(*args, **kwargs):
        raise TelegramError("Bad Request: message to edit not found", 400)

    monkeypatch.setattr(w.h.adapter, "edit_text", gone)
    w.emit("task.cancelled", task, {}, recipients=[f"tg{EX}"])
    assert app.cards_of(w.conn, task["id"]) == []


def test_send_photos_failure_after_dispute_card_does_not_resend_card(w, monkeypatch):
    from hep.bot import app
    from hep.bot.telegram import TelegramNetworkError
    task = _walk_dispute(w)

    def down(chat_id, photos):
        raise TelegramNetworkError("сеть недоступна")

    monkeypatch.setattr(w.h.adapter, "send_photos", down)
    w.emit("task.disputed", task, {"reason": "Фото не с этого места", "by": "agent"})
    w.h.step()
    cards = [m for m in w.h.adapter.outbox if m["chat_id"] == DISP and m["kind"] == "text"]
    assert len(cards) == 1                                                  # карточка ушла один раз
    assert any(c["chat_id"] == DISP and c["kind"] == "dispute" for c in app.cards_of(w.conn, task["id"]))
    assert w.conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0


# --------------------------------------------------------------------------------------- T56: альбом раз за шаг (R90, M6)

def _photo_result(cfg, n=2):
    folder = cfg.media_dir / "pics"
    folder.mkdir(parents=True, exist_ok=True)
    photos = []
    for i in range(n):
        path = folder / f"p{i}.jpg"
        path.write_bytes(b"jpg-%d" % i)
        photos.append({"sha256": f"{i:064d}", "path": str(path), "bytes": 5})
    return {"checkin": {"lat": 41.65, "lon": 41.645, "at": "2026-11-13T09:00:00+00:00", "live": False,
                        "distance_m": 64, "within": True},
            "photos": photos, "impressions": "Ветер с моря, кричат чайки, на причале грузят контейнеры. " * 2}


@pytest.fixture
def pw(tmp_path, monkeypatch, frozen_clock):
    """Принципал tg2 (@boss, `principal.telegram` демо-мандата), исполнитель tg3."""
    cfg, conn = init_db(tmp_path, principal_tg="tg2")
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=2, username="boss", name="Босс")
    executors.register_executor(conn, chat_id=3, username="worker", name="Рабочий")
    harness = BotHarness(cfg, conn)
    yield World(cfg, conn, harness)
    harness.close()
    conn.close()


def test_two_submitted_in_one_step_give_one_card_and_one_album(pw):
    """Сдача, доработка агентом и отказ исполнителя (возврат с прежним результатом, R87) — между шагами бота: две
    `task.submitted` одной задачи в одном шаге. Принципалу — одна карточка «📥 Сдано» и один альбом (R90, M6)."""
    task = make_task(pw.conn, template_ref=WALK, state="submitted", executor_id="tg3", ever_submitted=1,
                     result=_photo_result(pw.cfg), cfg=pw.cfg)
    with store.tx(pw.conn):
        events.emit(pw.conn, "task.submitted", task, {}, cfg=pw.cfg)
    core.review_task(pw.conn, task_id=task["id"], decision="redo", comment="Переснимите", actor="agent",
                     actor_id="claude-code", cfg=pw.cfg)
    assert core.abort(pw.conn, executor_id="tg3", task_id=task["id"], reason="не успеваю", cfg=pw.cfg) == "returned"
    pw.h.step()
    mine = [m for m in pw.h.adapter.outbox if m["chat_id"] == 2]
    assert len([m for m in mine if m["kind"] == "photos"]) == 1
    cards = [m for m in mine if m["kind"] == "text" and m["text"].startswith("📥 Сдано")]
    assert len(cards) == 1 and cards[0]["buttons"]
    from hep.bot import app
    assert [c["message_id"] for c in app.cards_of(pw.conn, task["id"])] == [cards[0]["message_id"]]
    assert pw.conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0


def test_album_per_task_not_per_step(pw):
    """Альбомы разных задач в одном шаге — каждый свой."""
    tasks = [make_task(pw.conn, template_ref=WALK, state="submitted", executor_id="tg3", ever_submitted=1,
                       result=_photo_result(pw.cfg), cfg=pw.cfg) for _ in range(2)]
    with store.tx(pw.conn):
        for task in tasks:
            events.emit(pw.conn, "task.submitted", task, {}, cfg=pw.cfg)
    pw.h.step()
    assert len([m for m in pw.h.adapter.outbox if m["chat_id"] == 2 and m["kind"] == "photos"]) == 2


# --------------------------------------------------------------------------------------- T56: демо-владелец в трёх ролях

def test_demo_owner_in_three_roles_end_to_end(tmp_path, monkeypatch, frozen_clock):
    """Один аккаунт — принципал, диспетчер и исполнитель: прогулка → доработка → отказ во время доработки →
    новая карточка «📥 Сдано» → агент принимает → карточка правится; /block черновика с pending-задачей →
    карточка закрыта (R87, R88)."""
    from hep.bot import app
    from tests.helpers import make_draft
    cfg, conn = init_db(tmp_path, principal_tg="tg1")          # tg1 (@disp) — диспетчер, принципал и исполнитель
    hep_env(monkeypatch, cfg)
    OWNER = DISP
    with BotHarness(cfg, conn) as h:
        # прогулка сдана владельцем-исполнителем, карточка принципала — ему же
        task = make_task(conn, template_ref=WALK, state="submitted", executor_id=f"tg{OWNER}", ever_submitted=1,
                         result=_photo_result(cfg), cfg=cfg)
        with store.tx(conn):
            events.emit(conn, "task.submitted", task, {}, cfg=cfg)
        h.step()

        def submitted_cards():
            return [m for m in h.adapter.outbox if m["chat_id"] == OWNER and m["kind"] == "text"
                    and m["text"].startswith("📥 Сдано") and task["id"] in m["text"]]
        assert len(submitted_cards()) == 1
        # агент просит доработать: диалог доработки владельцу, карточка — строкой доработки
        core.review_task(conn, task_id=task["id"], decision="redo", comment="Переснимите", actor="agent",
                         actor_id="claude-code", cfg=cfg)
        h.step()
        assert any(t.startswith("✏️ Заказчик просит доработать") for t in h.texts(OWNER))
        old = submitted_cards()[0]
        assert old["text"].endswith("\n\n✏️ Возвращено на доработку") and old["buttons"] is None
        # владелец отказывается во время доработки: задача вернулась к нему как к принципалу
        h.send_text(OWNER, "/abort")
        h.press_label(OWNER, "Не успеваю")
        with store.tx(conn):
            assert core.executor_view(conn, task["id"])["state"] == "submitted"
        old_card, new_card = submitted_cards()
        assert new_card["buttons"] and "pr:" in new_card["buttons"][0][0][1]
        assert old_card["text"] == old["text"]
        # агент принимает: новая карточка правится, деньги владельцу как исполнителю — одним сообщением
        core.review_task(conn, task_id=task["id"], decision="accept", actor="agent", actor_id="claude-code", cfg=cfg)
        h.step()
        old_card, new_card = submitted_cards()
        assert new_card["text"].endswith("\n\n✅ Принято агентом") and new_card["buttons"] is None
        assert len([t for t in h.texts(OWNER) if "ħ на кошелёк" in t]) == 1

        # второй черновик с pending-задачей → /block: карточка «на одобрение» закрыта
        draft = make_draft(conn, inline={"title": "Опасное задание", "brief": "Сделайте что-то.",
                                         "slots": [{"type": "text", "name": "answer", "prompt": "Что вышло?"}]})
        pending = make_task(conn, template_ref=draft["ref"], state="pending", cfg=cfg)
        with store.tx(conn):
            events.emit(conn, "task.pending", pending, {}, cfg=cfg)
        h.step()
        card = next(c for c in app.cards_of(conn, pending["id"]) if c["kind"] == "pending")
        before = len(h.texts(OWNER))
        h.send_text(OWNER, f"/block {draft['ref']} опасно")
        msg = next(m for m in h.adapter.outbox if m["chat_id"] == OWNER and m["message_id"] == card["message_id"])
        assert msg["text"].endswith("\n\n⛔ Отклонено: черновик заблокирован") and msg["buttons"] is None
        assert h.texts(OWNER)[before:] == [f"Шаблон {draft['ref']} заблокирован: опасно"]
        assert app.cards_of(conn, pending["id"]) == []
        h.step()
        assert conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0
    conn.close()


# --------------------------------------------------------------------------------------- T56 fix: R90a

def _redo_limit(conn, ref, limit):
    """Тесту нужна вторая доработка: redo_limit версии шаблона в базе (стартовые шаблоны — 1)."""
    tid, _, version = ref.partition("@")
    with store.tx(conn):
        row = conn.execute("SELECT content FROM template_version WHERE id = ? AND version = ?", (tid, version)).fetchone()
        content = json.loads(row["content"])
        content["redo_limit"] = limit
        conn.execute("UPDATE template_version SET content = ? WHERE id = ? AND version = ?",
                     (json.dumps(content, ensure_ascii=False), tid, version))


def _principal_cards_open(pw, task, chat=2):
    from hep.bot import app
    return [c for c in app.cards_of(pw.conn, task["id"]) if c["chat_id"] == chat and c["kind"] == "submitted"]


def test_lagging_bot_second_redo_and_abort_leave_live_card(pw):
    """R90a (1): бот отстал — доработка №1, повторная сдача, доработка №2 и отказ доставляются одним шагом. Карточка
    №2 закрыта строкой доработки, поэтому карточка №3 не пропускается: у принципала есть живая карточка."""
    _redo_limit(pw.conn, WALK, 2)
    task = make_task(pw.conn, template_ref=WALK, state="submitted", executor_id="tg3", ever_submitted=1,
                     result=_photo_result(pw.cfg, 3), cfg=pw.cfg)
    with store.tx(pw.conn):
        events.emit(pw.conn, "task.submitted", task, {}, cfg=pw.cfg)
    pw.h.step()
    assert len(_principal_cards_open(pw, task)) == 1
    core.review_task(pw.conn, task_id=task["id"], decision="redo", comment="Ещё фото", actor="agent",
                     actor_id="claude-code", cfg=pw.cfg)
    core.submit(pw.conn, executor_id="tg3", task_id=task["id"], result=_photo_result(pw.cfg, 3), cfg=pw.cfg)
    core.review_task(pw.conn, task_id=task["id"], decision="redo", comment="И ещё", actor="agent",
                     actor_id="claude-code", cfg=pw.cfg)
    assert core.abort(pw.conn, executor_id="tg3", task_id=task["id"], reason="не успеваю", cfg=pw.cfg) == "returned"
    pw.h.step()
    open_cards = _principal_cards_open(pw, task)
    assert len(open_cards) == 1
    live = next(m for m in pw.h.adapter.outbox if m["chat_id"] == 2 and m["message_id"] == open_cards[0]["message_id"])
    assert live["buttons"] and live["text"].startswith("📥 Сдано")
    assert pw.conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0


def test_dispute_card_skips_album_already_sent_with_submitted_card(tmp_path, monkeypatch, frozen_clock):
    """R90a (4): демо-владелец (принципал и диспетчер в одном чате) уже получил альбом этой сдачи с «📥 Сдано» —
    карточка спора приходит без второго альбома. Диспетчер в другом чате альбом получает."""
    cfg, conn = init_db(tmp_path, principal_tg="tg1", dispatchers=("disp", "disp2"))
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=DISP2, username="disp2", name="Второй диспетчер")
    executors.register_executor(conn, chat_id=3, username="worker", name="Рабочий")
    with BotHarness(cfg, conn) as h:
        task = make_task(conn, template_ref=WALK, state="submitted", executor_id="tg3", ever_submitted=1,
                         result=_photo_result(cfg), cfg=cfg)
        with store.tx(conn):
            events.emit(conn, "task.submitted", task, {}, cfg=cfg)
        h.step()

        def albums(chat):
            return [m for m in h.adapter.outbox if m["chat_id"] == chat and m["kind"] == "photos"]
        assert len(albums(DISP)) == 1 and albums(DISP2) == []
        h.press_label(DISP, "Оспорить")
        h.send_text(DISP, "Не то место")
        with store.tx(conn):
            assert core.executor_view(conn, task["id"])["state"] == "disputed"
        h.step()
        assert len(albums(DISP)) == 1                                   # второго альбома владельцу нет
        assert len(albums(DISP2)) == 1                                  # другой диспетчер — с альбомом
        dispute_cards = [m for m in h.adapter.outbox if m["chat_id"] == DISP and m["kind"] == "text"
                         and any(d.startswith("dr:") for row in (m["buttons"] or []) for _, d in row)]
        assert len(dispute_cards) == 1
    conn.close()


def test_dispute_album_sent_after_new_submission(tmp_path, monkeypatch, frozen_clock):
    """Альбом «📥 Сдано» был у другой сдачи (метка `submitted_at` не совпадает) — карточка спора шлёт альбом."""
    from hep.bot import app, notify
    cfg, conn = init_db(tmp_path, principal_tg="tg1")
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=3, username="worker", name="Рабочий")
    with BotHarness(cfg, conn) as h:
        task = make_task(conn, template_ref=WALK, state="submitted", executor_id="tg3", ever_submitted=1,
                         result=_photo_result(cfg), cfg=cfg)
        with store.tx(conn):
            events.emit(conn, "task.submitted", task, {}, cfg=cfg)
        h.step()
        card = next(c for c in app.cards_of(conn, task["id"]) if c["kind"] == "submitted")
        notify._patch_card(conn, task["id"], card["chat_id"], card["message_id"], album="2000-01-01T00:00:00+00:00")
        h.press_label(DISP, "Оспорить")
        h.send_text(DISP, "Не то место")
        h.step()
        assert len([m for m in h.adapter.outbox if m["chat_id"] == DISP and m["kind"] == "photos"]) == 2
    conn.close()
