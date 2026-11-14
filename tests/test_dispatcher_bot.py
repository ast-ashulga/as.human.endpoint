"""T45: бот диспетчера: одобрение черновиков, шаблоны, навыки, споры (FakeAdapter + настоящая база + Bot.step).

Предусловия строятся `tests/helpers.make_draft` / `make_task` (R33: `ref` берётся из возвращённой записи).
Тесты, идущие через возврат или спор, выставляют окружение `hep_env` (R44). Диспетчер — `tg1` (@disp),
обычный исполнитель — `tg2` (@qa). Тексты ответов в тестах литералами: импорт `hep.bot.dispatcher` на уровне модуля
занял бы настоящие реестры бота (харнесс подставляет свои).
"""
import inspect
import sys
from datetime import timedelta

import pytest

from hep import clock, core, store, templates
from hep.bot import app
from hep.bot.adapter import Incoming
from hep.core import _task, dispatch, events, executors
from tests.helpers import BotHarness, hep_env, init_db, make_draft, make_task

DISP = 1
QA = 2
UI_TEST = "hep.dev/ui_test@0.0.1"
LONG = "Описание шаблона для диспетчера: что делать, что считать результатом и как проверять."

SLOTS = [
    {"type": "choice", "name": "rating", "prompt": "Оцените капучино",
     "options": [{"value": "good", "label": "Хорошо"}, {"value": "bad", "label": "Плохо"}]},
    {"type": "text", "name": "why", "prompt": "Что не так?", "when": {"rating": "bad"}},
    {"type": "photo", "name": "photo", "prompt": "Фото чашки", "min": 1, "max": 1},
]


class World:
    def __init__(self, cfg, conn, harness):
        self.cfg, self.conn, self.h = cfg, conn, harness

    # --- предусловия ---
    def draft(self, title="Оценка капучино", slots=None, **kw):
        extra = {"description": LONG} if kw.pop("described", True) else {}
        inline = {"title": title, "brief": "Зайдите в кофейню и опишите капучино.",
                  "slots": slots or [{"type": "text", "name": "answer", "prompt": "Опишите вкус капучино."}], **extra}
        return make_draft(self.conn, inline=inline, **kw)

    def pending(self, record, **kw):
        task = make_task(self.conn, template_ref=record["ref"], state="pending", cfg=self.cfg, **kw)
        self.emit("task.pending", task)
        return task

    def disputed(self, ref="hep.demo/walk@0.0.1"):
        task = make_task(self.conn, template_ref=ref, state="disputed", executor_id="tg3", ever_submitted=1,
                         result={"text": "готово"}, cfg=self.cfg,
                         extra={"dispute": {"reason": "не то место", "by": "agent"}})
        return task

    def emit(self, kind, task, data=None, recipients=None):
        with store.tx(self.conn):
            events.emit(self.conn, kind, task, data or {}, recipients=recipients, cfg=self.cfg)
        self.h.step()

    # --- чтение ---
    def task(self, task):
        with store.tx(self.conn):
            return _task.load(self.conn, task["id"])

    def version(self, record):
        return templates.get_version(self.conn, record["id"], record["version"])

    def skills(self, chat):
        return executors.get_executor(self.conn, f"tg{chat}")["skills"]

    def awaiting(self, chat):
        doc = store.doc_get(self.conn, "dialog", f"tg{chat}") or {}
        return doc.get("await")

    def button(self, chat, label):
        for text, data in self.h.buttons(chat):
            if label in text:
                return data
        raise AssertionError(f"нет кнопки {label!r}: {self.h.buttons(chat)}")


@pytest.fixture
def w(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=QA, username="qa", name="Тестер")
    executors.register_executor(conn, chat_id=3, username="doer", name="Исполнитель")
    harness = BotHarness(cfg, conn)
    yield World(cfg, conn, harness)
    harness.close()
    conn.close()


def _dispatch_functions():
    return [n for n, f in vars(dispatch).items()
            if inspect.isfunction(f) and not n.startswith("_") and f.__module__ == dispatch.__name__]


@pytest.fixture
def spy(monkeypatch):
    """Имена вызванных функций `hep.core.dispatch` (вызов проходит дальше к настоящей)."""
    calls = []
    names = _dispatch_functions()
    assert {"approve_pending", "reject_pending", "resolve_dispute", "grant_skills", "list_executors"} <= set(names)
    for name in names:
        original = getattr(dispatch, name)

        def wrapper(*a, _o=original, _n=name, **k):
            calls.append(_n)
            return _o(*a, **k)
        monkeypatch.setattr(dispatch, name, wrapper)
    return calls


# ------------------------------------------------------------------------------------- task.pending

def test_pending_message_content_and_buttons(w):
    rec = w.draft(slots=SLOTS)
    task = w.pending(rec)
    text = w.h.last_text(DISP)
    assert "🧪 Новый черновик ждёт одобрения" in text
    assert f"Шаблон: {rec['ref']} (создал test-agent для «" in text
    assert "Зайдите в кофейню и опишите капучино." in text
    # R82: слоты — вопросы и варианты, как их увидит исполнитель
    assert "Слоты:\n1. Оцените капучино — Хорошо / Плохо\n2. Что не так? (если «Плохо»)\n3. Фото чашки — 1 фото" in text
    assert f"Награда: {task['reward']} ħ · риск R1 (оценка платформы) · доказательность {task['terms']['evidence']}" in text
    assert "Адресовано: всем исполнителям" in text
    assert w.h.buttons(DISP) == [("✅ Одобрить", f"dp:{task['id']}:ok"), ("⛔ Отклонить", f"dp:{task['id']}:no")]
    assert w.h.texts(QA) == []                  # обычный исполнитель черновик не видит


def test_pending_message_shows_address(w):
    task = w.pending(w.draft(), route_to="@qa")
    assert "Адресовано: @qa" in w.h.last_text(DISP)
    assert task["id"] in [d for _, d in w.h.buttons(DISP)][0]


def test_pending_event_to_non_dispatcher_renders_nothing(w):
    task = w.pending(w.draft())
    n = len(w.h.adapter.outbox)
    w.emit("task.pending", task, recipients=[f"tg{QA}"])
    assert w.h.texts(QA) == []
    assert len(w.h.adapter.outbox) == n


def test_pending_message_skipped_when_task_no_longer_pending(w):
    rec = w.draft()
    task = make_task(w.conn, template_ref=rec["ref"], state="pending", cfg=w.cfg)
    dispatch.approve_pending(w.conn, task_id=task["id"], dispatcher_id="tg1", cfg=w.cfg)
    w.emit("task.pending", task, recipients=["tg1"])
    assert not any("ждёт одобрения" in t for t in w.h.texts(DISP))


# ------------------------------------------------------------------------------------- approve

def test_pending_approve_flow(w):
    rec = w.draft()
    task = w.pending(rec)
    card = _card(w, task)
    original = card["text"]
    w.h.press(DISP, f"dp:{task['id']}:ok", message_id=card["message_id"])
    assert "Одобрено, задание разослано" in w.h.texts(DISP)
    assert w.task(task)["state"] == "offered"
    assert w.version(rec)["screened"] is True
    assert card["text"] == f"{original}\n\n✅ Одобрено" and card["buttons"] is None    # R76: карточка поправлена
    # следующий шаг доставляет предложение подходящим исполнителям (у черновика навыков нет)
    w.h.step()
    assert any("Оценка капучино" in t for t in w.h.texts(QA))
    # повторное нажатие (другой диспетчер или тот же) — ясное сообщение, без падения
    w.h.press(DISP, f"dp:{task['id']}:ok")
    assert w.h.last_text(DISP) == "Задание уже обработано"
    assert w.task(task)["state"] == "offered"


def test_approve_blocked_template_shows_message(w):
    # R66/R66a: /block отклоняет pending-задачи, поэтому «pending у заблокированного» строится напрямую
    rec = w.draft(status="blocked", blocked_reason="опасно")
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:ok")
    assert "заблокирован" in w.h.last_text(DISP)
    assert w.task(task)["state"] == "pending"
    # /block черновика с pending-задачей через бота: ответ приходит, задача отклонена
    rec2 = w.draft("Другой шаблон")
    task2 = w.pending(rec2)
    w.h.send_text(DISP, f"/block {rec2['ref']} опасно")
    assert w.h.last_text(DISP)
    assert w.version(rec2)["status"] == "blocked" and w.task(task2)["state"] == "rejected"


def test_stale_buttons_unknown_task(w):
    w.h.press(DISP, "dp:tsk_nope:ok")
    assert w.h.last_text(DISP) == "Задание уже обработано"
    w.h.press(DISP, "dp:tsk_nope:no")
    assert w.h.last_text(DISP) == "Задание уже обработано"
    assert w.awaiting(DISP) is None
    w.h.press(DISP, "dp:tsk_nope:zz")
    w.h.press(DISP, "dp")
    w.h.press(DISP, "dr:tsk_nope:executor")
    assert w.h.last_text(DISP) == "Спор уже решён или задание недоступно"


# ------------------------------------------------------------------------------------- reject

def test_pending_reject_asks_reason_then_blocks(w):
    rec = w.draft()
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:no")
    assert w.h.last_text(DISP) == "Напишите причину одним сообщением"
    assert w.h.buttons(DISP) == [("✖️ Отмена", f"dp:{task['id']}:cx")]
    assert w.awaiting(DISP)["kind"] == "reject_reason"
    assert w.task(task)["state"] == "pending"                       # пока ничего не изменилось
    w.h.send_text(DISP, "Персональные данные в задании")
    assert w.task(task)["state"] == "rejected"
    got = w.version(rec)
    assert got["status"] == "blocked" and got["blocked_reason"] == "Персональные данные в задании"
    assert "отклонено" in w.h.last_text(DISP).lower()
    assert w.awaiting(DISP) is None
    # причина снимается: следующий текст не уходит в отклонение (задача и так закрыта)
    w.h.send_text(DISP, "что-то ещё")
    assert w.task(task)["state"] == "rejected"


def _card(w, task):
    """Карточка task.pending (сообщение с кнопкой «Отклонить» этой задачи) — запись outbox, правки видны в ней."""
    return next(m for m in w.h.adapter.outbox if m["chat_id"] == DISP and m["buttons"]
                and any(d == f"dp:{task['id']}:no" for row in m["buttons"] for _, d in row))


def _card_id(w, task):
    return _card(w, task)["message_id"]


def _message(w, chat, message_id):
    return next(m for m in w.h.adapter.outbox if m["chat_id"] == chat and m["message_id"] == message_id)


def test_reject_by_text_clears_pending_card_buttons(w):
    """T48: после отклонения текстом кнопки карточки task.pending убираются (её message_id лежит в ожидании)."""
    rec = w.draft()
    task = w.pending(rec)
    card = _card_id(w, task)
    w.h.press_label(DISP, "Отклонить")
    assert w.awaiting(DISP)["payload"]["message_id"] == card
    assert (DISP, card) not in w.h.adapter.cleared
    original = _message(w, DISP, card)["text"]
    w.h.send_text(DISP, "Персональные данные")
    assert w.task(task)["state"] == "rejected"
    assert _message(w, DISP, card)["text"] == f"{original}\n\n⛔ Отклонено"            # R76
    assert _message(w, DISP, card)["buttons"] is None


def test_reject_text_after_task_gone_clears_card(w):
    rec = w.draft()
    task = w.pending(rec)
    card = _card_id(w, task)
    w.h.press_label(DISP, "Отклонить")
    dispatch.approve_pending(w.conn, task_id=task["id"], dispatcher_id="tg1", cfg=w.cfg)     # успел другой
    w.h.send_text(DISP, "поздно")
    assert "Задание уже обработано" in w.h.texts(DISP)           # за ним может прийти само предложение
    assert _message(w, DISP, card)["buttons"] is None
    assert _message(w, DISP, card)["text"].endswith("\n\n✅ Одобрено")                # исход — по состоянию задачи


def test_reject_reason_survives_restart(w):
    rec = w.draft()
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:no")
    w.h.close()
    w.h = BotHarness(w.cfg, w.conn)                                 # «перезапуск»: память процесса пуста
    w.h.send_text(DISP, "причина после перезапуска")
    assert w.task(task)["state"] == "rejected"
    assert w.version(rec)["blocked_reason"] == "причина после перезапуска"


def test_reject_cancel_button_clears_wait(w):
    rec = w.draft()
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:no")
    w.h.press(DISP, f"dp:{task['id']}:cx")
    assert w.h.last_text(DISP) == "Отменено"
    assert w.awaiting(DISP) is None
    w.h.send_text(DISP, "обычный текст, не причина")
    assert w.task(task)["state"] == "pending"
    assert w.version(rec)["status"] == "draft"


def test_reject_wait_expires_after_ten_minutes_and_text_passes_on(w, monkeypatch):
    """R54: после `until` ожидание снимается, текст уходит в dialog.on_input (ответ на слот не перехватывается)."""
    rec = w.draft()
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:no")
    passed = []
    monkeypatch.setattr(sys.modules["hep.bot.dialog"], "on_input", lambda ctx: passed.append(ctx.ev.text))
    clock.advance(timedelta(minutes=9, seconds=59))
    assert w.awaiting(DISP) is not None
    clock.advance(timedelta(seconds=2))
    w.h.send_text(DISP, "ответ на слот")
    assert passed == ["ответ на слот"]
    assert w.task(task)["state"] == "pending"
    assert w.version(rec)["status"] == "draft"
    assert w.awaiting(DISP) is None
    w.h.send_text(DISP, "ещё текст")                               # ожидания больше нет: тоже обычный ввод
    assert passed == ["ответ на слот", "ещё текст"]


def test_reject_wait_within_ttl_still_works(w):
    rec = w.draft()
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:no")
    clock.advance(timedelta(minutes=9))
    w.h.send_text(DISP, "успел")
    assert w.task(task)["state"] == "rejected"


def test_reject_unexpected_error_restores_wait(w, monkeypatch):
    rec = w.draft()
    task = w.pending(rec)
    w.h.press(DISP, f"dp:{task['id']}:no")

    def boom(*a, **k):
        raise RuntimeError("сбой")
    original = dispatch.reject_pending
    monkeypatch.setattr(dispatch, "reject_pending", boom)
    w.h.send_text(DISP, "причина")
    assert w.awaiting(DISP)["kind"] == "reject_reason"              # ожидание восстановлено
    assert w.h.last_text(DISP) == "Что-то пошло не так, попробуйте ещё раз"
    monkeypatch.setattr(dispatch, "reject_pending", original)
    w.h.send_text(DISP, "причина")
    assert w.task(task)["state"] == "rejected"


def test_reject_stale_after_other_dispatcher_approved(w):
    task = w.pending(w.draft())
    w.h.press(DISP, f"dp:{task['id']}:no")
    dispatch.approve_pending(w.conn, task_id=task["id"], dispatcher_id="tg1", cfg=w.cfg)
    w.h.send_text(DISP, "причина")
    assert "Задание уже обработано" in w.h.texts(DISP)
    assert w.task(task)["state"] == "offered"


# ------------------------------------------------------------------------------------- template.created, tv

def test_template_created_notification_with_view_button(w):
    rec = w.draft()
    w.emit("template.created", None, {"ref": rec["ref"], "agent_id": "claude-code"})
    text = w.h.last_text(DISP)
    assert f"🧪 Новый черновик {rec['ref']} от claude-code" in text
    assert w.h.buttons(DISP) == [("Посмотреть", f"tv:{rec['ref']}")]
    assert w.h.texts(QA) == []
    w.h.press(DISP, f"tv:{rec['ref']}")
    assert rec["ref"] in w.h.last_text(DISP)
    assert "Оценка капучино" in w.h.last_text(DISP)


def test_template_created_long_ref_has_no_button_but_hint(w):
    rec = w.draft(title="Очень длинное название шаблона " + "x" * 20, principal_id="a" * 50)
    assert len(f"tv:{rec['ref']}".encode()) > 64
    w.emit("template.created", None, {"ref": rec["ref"], "agent_id": "claude-code"})
    message = w.h.adapter.last(DISP)
    assert not message["buttons"]
    assert f"/template {rec['ref']}" in message["text"]


def test_template_created_skipped_when_pending_card_of_same_version_delivered(w):
    """R82: черновик и его первая задача в одном цикле — одно сообщение (карточка task.pending)."""
    rec = w.draft(slots=SLOTS)
    task = make_task(w.conn, template_ref=rec["ref"], state="pending", cfg=w.cfg)
    with store.tx(w.conn):
        events.emit(w.conn, "template.created", None, {"ref": rec["ref"], "agent_id": "claude-code"}, cfg=w.cfg)
        events.emit(w.conn, "task.pending", task, {}, cfg=w.cfg)          # порядок в базе не важен
    w.h.step()
    [text] = w.h.texts(DISP)
    assert "ждёт одобрения" in text and "Оцените капучино" in text
    assert w.conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0


def test_template_created_sent_when_pending_is_of_other_version_or_not_delivered(w):
    rec, other = w.draft(), w.draft("Другой шаблон")
    task = make_task(w.conn, template_ref=other["ref"], state="pending", cfg=w.cfg)
    gone = make_task(w.conn, template_ref=rec["ref"], state="pending", cfg=w.cfg)
    dispatch.approve_pending(w.conn, task_id=gone["id"], dispatcher_id="tg1", cfg=w.cfg)     # уже не pending
    with store.tx(w.conn):
        events.emit(w.conn, "task.pending", task, {}, cfg=w.cfg)
        events.emit(w.conn, "task.pending", gone, {}, cfg=w.cfg)
        events.emit(w.conn, "template.created", None, {"ref": rec["ref"], "agent_id": "claude-code"}, cfg=w.cfg)
    w.h.step()
    assert any(t.startswith(f"🧪 Новый черновик {rec['ref']}") for t in w.h.texts(DISP))


def test_template_card_says_approved_by_dispatcher(w):
    rec = w.draft()
    w.h.send_text(DISP, f"/template {rec['ref']}")
    assert "одобрен диспетчером: нет" in w.h.last_text(DISP)
    assert "проверен платформой" not in w.h.last_text(DISP)
    w.h.send_text(DISP, "/drafts")
    assert "одобрен диспетчером: нет" in w.h.last_text(DISP)
    assert "проверен платформой" not in w.h.last_text(DISP)


def test_tv_button_unknown_template(w):
    w.h.press(DISP, "tv:p.demo/net-takogo@0.0.1")
    assert "не найден" in w.h.last_text(DISP)


# ------------------------------------------------------------------------------------- disputes

def _dispute_ctx(w):
    return app.Ctx(w.conn, w.h.adapter, w.cfg, executors.get_executor(w.conn, "tg1"), True, Incoming(DISP))


def test_dispute_message_text_and_buttons(w):
    task = w.disputed()
    mod = sys.modules["hep.bot.dispatcher"]
    text, buttons = mod.dispute_message(_dispute_ctx(w), task)
    assert "не то место" in text
    assert "готово" in text
    assert "решить до " + clock.fmt_local(clock.parse_iso(task["deadline_at"]), w.cfg.tz) in text
    assert buttons == [[("В пользу исполнителя", f"dr:{task['id']}:executor"),
                        ("В пользу заказчика", f"dr:{task['id']}:caller")]]
    assert len(text) <= app.MAX_TEXT


def test_dispute_message_refuses_non_dispatcher(w):
    task = w.disputed()
    mod = sys.modules["hep.bot.dispatcher"]
    ctx = app.Ctx(w.conn, w.h.adapter, w.cfg, executors.get_executor(w.conn, "tg2"), False, Incoming(QA))
    text, buttons = mod.dispute_message(ctx, task)
    assert "не то место" not in text and not buttons


@pytest.mark.parametrize("winner,state", [("executor", "settled"), ("caller", "refunded")])
def test_dispute_buttons_resolve(w, winner, state):
    task = w.disputed()
    mod = sys.modules["hep.bot.dispatcher"]
    text, buttons = mod.dispute_message(_dispute_ctx(w), task)
    mid = w.h.adapter.send(DISP, text, buttons)
    w.h.press(DISP, f"dr:{task['id']}:{winner}", message_id=mid)
    assert w.task(task)["state"] == state
    assert "Спор решён в пользу " + ("исполнителя" if winner == "executor" else "заказчика") == w.h.last_text(DISP)
    assert (DISP, mid) in w.h.adapter.cleared
    w.h.press(DISP, f"dr:{task['id']}:{winner}")                  # повтор: ясное сообщение
    assert w.h.last_text(DISP) == "Спор уже решён или задание недоступно"
    w.h.press(DISP, f"dr:{task['id']}:nobody")
    assert w.h.last_text(DISP) == "Кнопка устарела"


# ------------------------------------------------------------------------------------- команды

def test_pending_command_lists_and_empty(w):
    w.h.send_text(DISP, "/pending")
    assert w.h.last_text(DISP) == "Нет задач, ждущих одобрения"
    task = w.pending(w.draft())
    n = len(w.h.adapter.outbox)
    w.h.send_text(DISP, "/pending")
    assert len(w.h.adapter.outbox) == n + 1
    assert "Новый черновик ждёт одобрения" in w.h.last_text(DISP)
    assert w.h.buttons(DISP)[0] == ("✅ Одобрить", f"dp:{task['id']}:ok")


def test_drafts_command(w):
    w.h.send_text(DISP, "/drafts")
    assert "Черновиков нет" in w.h.last_text(DISP)
    a = w.draft("Оценка капучино")
    b = w.draft("Другой шаблон", status="blocked", blocked_reason="спам")
    w.h.send_text(DISP, "/drafts")
    text = w.h.last_text(DISP)
    assert a["ref"] in text and b["ref"] in text and "спам" in text
    assert "blocked" in text and "draft" in text


def test_template_command(w):
    rec = w.draft(slots=SLOTS)
    w.h.send_text(DISP, f"/template {rec['ref']}")
    text = w.h.last_text(DISP)
    for part in (rec["ref"], "Оценка капучино", LONG, "rating (choice)", "draft", "Задач: 0"):
        assert part in text
    w.h.send_text(DISP, "/template")
    assert w.h.last_text(DISP).startswith("Использование: /template")
    w.h.send_text(DISP, "/template p.demo/net@0.0.1")
    assert "не найден" in w.h.last_text(DISP)


def test_verify_and_deprecate_commands(w):
    rec = w.draft()
    w.h.send_text(DISP, f"/verify {rec['ref']}")
    assert w.version(rec)["status"] == "verified"
    assert w.version(rec)["visibility"] == "private"                # по умолчанию видимость не меняется
    assert rec["ref"] in w.h.last_text(DISP)
    w.h.send_text(DISP, f"/verify {rec['ref']}")                    # уже verified: текст ошибки, без падения
    assert "только черновик" in w.h.last_text(DISP)

    other = w.draft("Публичный шаблон")
    w.h.send_text(DISP, f"/verify {other['ref']} public")
    assert w.version(other)["status"] == "verified" and w.version(other)["visibility"] == "public"

    w.h.send_text(DISP, f"/deprecate {rec['ref']} {other['ref']}")
    got = w.version(rec)
    assert got["status"] == "deprecated" and got["successor"] == other["ref"]
    w.h.send_text(DISP, f"/deprecate {other['ref']}")
    assert w.version(other)["status"] == "deprecated"
    w.h.send_text(DISP, f"/deprecate {other['ref']}")
    assert "только проверенный" in w.h.last_text(DISP)


def test_verify_usage_and_errors(w):
    rec = w.draft(described=False)
    w.h.send_text(DISP, "/verify")
    assert w.h.last_text(DISP).startswith("Использование: /verify")
    w.h.send_text(DISP, f"/verify {rec['ref']} secret")
    assert w.h.last_text(DISP).startswith("Использование: /verify")
    assert w.version(rec)["status"] == "draft"
    w.h.send_text(DISP, f"/verify {rec['ref']}")                    # description слишком короткое
    assert "не короче 40" in w.h.last_text(DISP)
    assert w.version(rec)["status"] == "draft"
    w.h.send_text(DISP, "/deprecate")
    assert w.h.last_text(DISP).startswith("Использование: /deprecate")


def test_block_command(w):
    rec = w.draft()
    w.h.send_text(DISP, f"/block {rec['ref']}")
    assert w.h.last_text(DISP).startswith("Использование: /block")
    assert w.version(rec)["status"] == "draft"
    w.h.send_text(DISP, f"/block {rec['ref']} слишком   опасное   задание")
    got = w.version(rec)
    assert got["status"] == "blocked" and got["blocked_reason"] == "слишком опасное задание"
    w.h.send_text(DISP, f"/block {rec['ref']} ещё раз")
    assert "только черновик" in w.h.last_text(DISP)


def test_grant_then_offer_arrives(w):
    task = make_task(w.conn, template_ref=UI_TEST, state="offered", cfg=w.cfg)
    assert [v["task_id"] for v in core.available_tasks(w.conn, f"tg{QA}", w.cfg)] == []
    w.h.send_text(DISP, "/grant @qa dev.qa")
    assert "dev.qa" in w.h.last_text(DISP) and "@qa" in w.h.last_text(DISP)
    assert w.skills(QA) == ["dev.qa"]
    # теперь ui_test предлагается этому человеку: и в /start, и в новой рассылке
    w.h.send_text(QA, "/start")
    assert any("Проверка: " in t for t in w.h.texts(QA)[1:])     # название задачи ui_test (R69)
    assert w.h.buttons(QA)[0][1] == f"take:{task['id']}"
    w.emit("task.offered", task)
    assert w.h.buttons(QA)[0][1] == f"take:{task['id']}"


def test_grant_variants(w):
    w.h.send_text(DISP, "/grant @qa dev.qa, dev.review  extra.skill")
    assert w.skills(QA) == ["dev.qa", "dev.review", "extra.skill"]
    w.h.send_text(DISP, "/grant tg3 dev.qa")                       # по идентификатору чата
    assert w.skills(3) == ["dev.qa"]
    w.h.send_text(DISP, "/grant @nobody dev.qa")
    assert "не найден" in w.h.last_text(DISP)
    w.h.send_text(DISP, "/grant @qa")
    assert w.h.last_text(DISP).startswith("Использование: /grant")
    w.h.send_text(DISP, "/grant")
    assert w.h.last_text(DISP).startswith("Использование: /grant")


def test_executors_command_renders_only_listed_fields(w):
    executors.set_skills(w.conn, "tg2", ["dev.qa"])
    w.h.send_text(DISP, "/executors")
    text = w.h.last_text(DISP)
    assert "@qa" in text and "dev.qa" in text and "@doer" in text
    assert "диспетчер" in text.lower()
    doc = executors.get_executor(w.conn, "tg2")
    for secret in (doc["alias"], doc["registered_at"], doc["legal_status"]):
        assert secret not in text


def test_all_command(w):
    w.h.send_text(DISP, "/all")
    assert w.h.last_text(DISP) == "Открытых задач нет"
    t1 = make_task(w.conn, template_ref="hep.demo/walk@0.0.1", state="offered", cfg=w.cfg)
    t2 = w.pending(w.draft())
    w.h.send_text(DISP, "/all")
    text = w.h.last_text(DISP)
    assert t1["id"] in text and t2["id"] in text and "offered" in text and "pending" in text


@pytest.mark.parametrize("winner, line", [("executor", "⚖️ Спор решён в пользу исполнителя"),
                                          ("caller", "⚖️ Спор решён в пользу заказчика")])
def test_dispute_button_edits_own_card_at_once(w, winner, line):
    """R76: кнопка решения правит свою карточку сразу (строка исхода, без кнопок); повторной правки нет."""
    task = w.disputed()
    w.emit("task.disputed", task, {"reason": "не то место", "by": "agent"})
    card = next(m for m in w.h.adapter.outbox if m["chat_id"] == DISP and m["buttons"])
    original = card["text"]
    w.h.press(DISP, f"dr:{task['id']}:{winner}", message_id=card["message_id"])
    assert card["text"] == f"{original}\n\n{line}" and card["buttons"] is None
    assert w.h.adapter.history(DISP, card["message_id"]) == [original, card["text"]]


def test_resolve_command_edits_dispute_card(w):
    task = w.disputed()
    w.emit("task.disputed", task, {"reason": "не то место", "by": "agent"})
    card = next(m for m in w.h.adapter.outbox if m["chat_id"] == DISP and m["buttons"])
    w.h.send_text(DISP, f"/resolve {task['id']} caller")
    assert card["text"].endswith("\n\n⚖️ Спор решён в пользу заказчика") and card["buttons"] is None


def test_resolve_command_and_buttons(w):
    t1 = w.disputed()
    w.h.send_text(DISP, f"/resolve {t1['id']} executor Исполнитель прав")
    assert w.task(t1)["state"] == "settled"
    assert w.h.last_text(DISP) == "Спор решён в пользу исполнителя"
    t2 = w.disputed()
    w.h.send_text(DISP, f"/resolve {t2['id']} caller")
    assert w.task(t2)["state"] == "refunded"
    assert w.h.last_text(DISP) == "Спор решён в пользу заказчика"
    w.h.send_text(DISP, f"/resolve {t2['id']} caller")
    assert "недоступно" in w.h.last_text(DISP)
    for bad in ("/resolve", f"/resolve {t2['id']}", f"/resolve {t2['id']} nobody"):
        w.h.send_text(DISP, bad)
        assert w.h.last_text(DISP).startswith("Использование: /resolve")
    w.h.send_text(DISP, "/resolve tsk_nope executor")
    assert "не найдена" in w.h.last_text(DISP)


# ------------------------------------------------------------------------------------- граница доверия

COMMANDS_FOR_NON_DISPATCHER = [
    "/pending", "/drafts", "/template p.demo/x@0.0.1", "/verify p.demo/x@0.0.1", "/deprecate p.demo/x@0.0.1",
    "/block p.demo/x@0.0.1 причина", "/grant @qa dev.qa", "/executors", "/all", "/resolve tsk_x executor",
]


def test_non_dispatcher_cannot_use_commands(w, spy):
    rec = w.draft()
    for text in COMMANDS_FOR_NON_DISPATCHER + [f"/verify {rec['ref']}", f"/block {rec['ref']} причина",
                                               "/grant @qa dev.qa", "/GRANT@somebot @qa dev.qa"]:
        w.h.send_text(QA, text)
        assert w.h.last_text(QA) == "Команда недоступна", text
    assert spy == []
    assert w.version(rec)["status"] == "draft"
    assert w.skills(QA) == []


def test_non_dispatcher_cannot_press_dispatcher_buttons(w, spy):
    rec = w.draft()
    pend = w.pending(rec)
    disp = w.disputed()
    spy.clear()                                                     # настройка сцены вызывала dispatch как диспетчер
    for data in (f"dp:{pend['id']}:ok", f"dp:{pend['id']}:no", f"dp:{pend['id']}:cx",
                 f"dr:{disp['id']}:executor", f"dr:{disp['id']}:caller", f"tv:{rec['ref']}"):
        w.h.press(QA, data)
        assert w.h.last_text(QA) == "Действие недоступно", data
    assert w.awaiting(QA) is None                                   # «Отклонить» не открыл ожидание
    # текст в ожидании reject_reason (запись подложена напрямую): отказ, ничего не изменилось
    with store.tx(w.conn):
        doc = store.doc_get(w.conn, "dialog", "tg2") or {}
        doc["await"] = {"kind": "reject_reason",
                        "payload": {"task_id": pend["id"], "until": clock.iso(clock.now() + timedelta(minutes=5))}}
        store.doc_put(w.conn, "dialog", "tg2", doc)
    w.h.send_text(QA, "хочу отклонить")
    assert w.h.last_text(QA) == "Сейчас у вас нет задания. /tasks"      # R57: не диспетчер — обычный ввод
    assert w.awaiting(QA) is None
    assert w.task(pend)["state"] == "pending"
    assert w.task(disp)["state"] == "disputed"
    assert w.version(rec)["status"] == "draft" and w.version(rec)["screened"] is False
    assert spy == []


def test_username_looking_like_chat_id_is_not_dispatcher(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, dispatchers=("disp", "tg9"))
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=5, username="tg9", name="Самозванец")     # ник = чужой chat id (R10)
    executors.register_executor(conn, chat_id=9, username="nine", name="Настоящий")
    h = BotHarness(cfg, conn)
    try:
        rec = make_draft(conn, inline={"title": "Тест R10", "brief": "Зайдите и опишите увиденное.", "slots": [
            {"type": "text", "name": "a", "prompt": "Ответ"}]})
        task = make_task(conn, template_ref=rec["ref"], state="pending", cfg=cfg)
        for text in ("/pending", "/executors", "/all", f"/block {rec['ref']} x"):
            h.send_text(5, text)
            assert h.last_text(5) == "Команда недоступна"
        for data in (f"dp:{task['id']}:ok", f"dp:{task['id']}:no", f"tv:{rec['ref']}"):
            h.press(5, data)
            assert h.last_text(5) == "Действие недоступно"
        with store.tx(conn):
            assert _task.load(conn, task["id"])["state"] == "pending"
        h.press(9, f"dp:{task['id']}:ok")                             # настоящий диспетчер по chat id
        with store.tx(conn):
            assert _task.load(conn, task["id"])["state"] == "offered"
    finally:
        h.close()
        conn.close()


# ------------------------------------------------------------------------------------- T56: /block и pending-карточки (R88)

LINE_BLOCKED = "⛔ Отклонено: черновик заблокирован"


def _pending_card(w, task, chat=DISP):
    return next(c for c in app.cards_of(w.conn, task["id"]) if c["chat_id"] == chat and c["kind"] == "pending")


def _message(w, chat, message_id):
    return next(m for m in w.h.adapter.outbox if m["chat_id"] == chat and m["message_id"] == message_id)


def test_block_closes_pending_card_of_rejected_task(w):
    """I1: /block отклоняет pending-задачи черновика — их карточка закрывается строкой исхода, без кнопок."""
    rec = w.draft("Другой шаблон")
    task = w.pending(rec)
    card = _pending_card(w, task)
    w.h.send_text(DISP, f"/block {rec['ref']} опасно")
    assert w.task(task)["state"] == "rejected"
    msg = _message(w, DISP, card["message_id"])
    assert msg["buttons"] is None
    assert msg["text"].endswith("\n\n" + LINE_BLOCKED)
    assert app.cards_of(w.conn, task["id"]) == []
    assert w.h.last_text(DISP) == f"Шаблон {rec['ref']} заблокирован: опасно"


def test_block_closes_pending_cards_in_every_chat(w):
    """Карточка `task.pending` у другого диспетчера (другой чат) тоже закрывается: реестр знает все чаты."""
    rec = w.draft("Другой шаблон")
    task = w.pending(rec)
    other = w.h.adapter.send(QA, "карточка у второго диспетчера", [[("✅ Одобрить", f"dp:{task['id']}:ok")]])
    app.remember_card(w.conn, task["id"], QA, "dispatcher", "pending", other)
    w.h.send_text(DISP, f"/block {rec['ref']} опасно")
    assert _message(w, QA, other)["buttons"] is None
    assert app.cards_of(w.conn, task["id"]) == []


def test_block_without_pending_tasks_edits_nothing(w):
    rec = w.draft("Другой шаблон")
    w.h.send_text(DISP, f"/block {rec['ref']} опасно")
    assert w.h.adapter.edits == [] and w.h.adapter.cleared == []


@pytest.mark.parametrize("kind", ["task.cancelled", "task.expired"])
def test_pending_task_closed_dispatcher_gets_only_card_edit(w, kind):
    """R88: отмена агентом / истечение задачи, не дошедшей до `offered`, — диспетчеру только правка карточки."""
    from hep.core import lifecycle
    task = w.pending(w.draft())
    card = _pending_card(w, task)
    before = len(w.h.texts(DISP))
    if kind == "task.cancelled":
        core.cancel_task(w.conn, agent_id="test-agent", task_id=task["id"], reason="не нужно")
    else:
        with store.tx(w.conn):
            lifecycle.expire(w.conn, _task.load(w.conn, task["id"]), "срок вышел")
    w.h.step()
    assert len(w.h.texts(DISP)) == before                          # нового сообщения нет
    line = "⛔ Отменено" if kind == "task.cancelled" else "⏰ Срок вышел"
    msg = _message(w, DISP, card["message_id"])
    assert msg["text"].endswith("\n\n" + line) and msg["buttons"] is None
    assert app.cards_of(w.conn, task["id"]) == []
    assert store.pending_deliveries(w.conn) == []


def test_pending_task_cancelled_dispatcher_without_card_gets_nothing(w):
    """Карточки нет (например, её рендер был пуст), а доставка `task.pending` отмечена — всё равно ни строки."""
    task = w.pending(w.draft())
    app.forget_cards(w.conn, task["id"], app.cards_of(w.conn, task["id"]))
    before = len(w.h.adapter.outbox)
    core.cancel_task(w.conn, agent_id="test-agent", task_id=task["id"], reason="не нужно")
    w.h.step()
    assert len(w.h.adapter.outbox) == before
