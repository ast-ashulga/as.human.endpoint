"""T42: слот checklist — пункты по одному, свои подписи кнопок (FakeAdapter, модуль напрямую).

Шаблон hep.dev/ui_test, слот `steps` (items_from: steps), три шага из example_input. Модульные тесты — напрямую
(ask/handle); сквозной тест (test_e2e_*) проходит настоящий движок диалога через Bot.step (кнопки `ck:` — 5 частей).
"""
from pathlib import Path

import pytest
import yaml

from hep import haatpay, slots, store, templates
from hep.bot import app
from hep.bot.adapter import FakeAdapter, InButton, InLocation, InPhoto, InText
from hep.bot.slot_ui import checklist as ck
from hep.core import executors, human, take

TEMPLATES = Path(__file__).resolve().parent.parent / "spec" / "templates"
CHAT = 1
TID = "t-1"
STALE = "Это уже неактуально"


def _load(name):
    return yaml.safe_load((TEMPLATES / f"{name}.yaml").read_text(encoding="utf-8"))


class Ctx:
    """Минимальный контекст движка: reply() шлёт в FakeAdapter."""

    def __init__(self, adapter, ev=None):
        self.adapter = adapter
        self.ev = ev

    def reply(self, text, buttons=None):
        return self.adapter.send(CHAT, text, buttons)


@pytest.fixture
def adapter():
    return FakeAdapter()


@pytest.fixture
def content():
    return _load("ui_test")


@pytest.fixture
def steps(content):
    return list(content["example_input"]["steps"])


@pytest.fixture
def slot(content):
    return next(s for s in content["slots"] if s["name"] == "steps")


def _task(content):
    rendered = slots.render(content, content["example_input"])
    return {"task_id": TID, "rendered": rendered, "progress": {"k": 1, "n": 3}}


@pytest.fixture
def task(content):
    return _task(content)


def _press(adapter, task, slot, state, item, yes):
    ev = InButton(CHAT, data=f"ck:{TID}:0:{item}:{'y' if yes else 'n'}")
    return ck.handle(Ctx(adapter, ev), task, slot, 0, state, ev)


def _press_raw(adapter, task, slot, state, data):
    ev = InButton(CHAT, data=data)
    return ck.handle(Ctx(adapter, ev), task, slot, 0, state, ev)


def test_exports():
    assert ck.TYPE == "checklist"
    assert ck.BUTTON_PREFIX == "ck"


def test_items_one_by_one_with_custom_labels(adapter, task, slot, steps):
    slot = dict(slot, labels={"yes": "✅ Работает", "no": "❌ Не работает"})
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    text = adapter.last(CHAT)["text"]
    assert slot["prompt"] in text and f"Пункт 1/3: {steps[0]}" in text
    assert adapter.last(CHAT)["buttons"] == [[("✅ Работает", f"ck:{TID}:0:0:y"), ("❌ Не работает", f"ck:{TID}:0:0:n")]]

    assert _press(adapter, task, slot, state, 0, True) == ("stay", None)
    text = adapter.last(CHAT)["text"]
    assert f"Пункт 2/3: {steps[1]}" in text
    assert adapter.last(CHAT)["buttons"][0][0] == ("✅ Работает", f"ck:{TID}:0:1:y")

    assert _press(adapter, task, slot, state, 1, False) == ("stay", None)
    assert f"Пункт 3/3: {steps[2]}" in adapter.last(CHAT)["text"]
    assert adapter.last(CHAT)["buttons"][0][1] == ("❌ Не работает", f"ck:{TID}:0:2:n")


def test_default_labels(adapter, task, slot):
    plain = {k: v for k, v in slot.items() if k != "labels"}
    ck.ask(Ctx(adapter), task, plain, 0, {})
    assert [label for label, _ in adapter.buttons(CHAT)] == ["✅ Да", "❌ Нет"]


def test_result_shape(adapter, task, slot, steps):
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    assert _press(adapter, task, slot, state, 0, True) == ("stay", None)
    assert _press(adapter, task, slot, state, 1, False) == ("stay", None)
    status, value = _press(adapter, task, slot, state, 2, True)
    assert status == "done"
    assert value == [
        {"item": steps[0], "ok": True},
        {"item": steps[1], "ok": False},
        {"item": steps[2], "ok": True},
    ]
    # значение проходит проверку движка без изменений
    assert slots.check_value(slot, value, rendered=task["rendered"]) == value


def test_stale_item_button_ignored(adapter, task, slot, steps):
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    assert _press(adapter, task, slot, state, 0, True) == ("stay", None)
    before = list(state["answers"])
    sent = len(adapter.outbox)

    # уже отвеченный пункт 0, будущий пункт 2 и кривой формат — все «неактуально», ответы не меняются
    for data in (f"ck:{TID}:0:0:n", f"ck:{TID}:0:2:y", f"ck:{TID}:0:x:y", f"ck:{TID}:0:1:maybe"):
        assert _press_raw(adapter, task, slot, state, data) == ("stay", None)
        assert adapter.last(CHAT)["text"] == STALE
    assert state["answers"] == before
    assert len(adapter.outbox) == sent + 4


def test_text_instead_of_button_hint(adapter, task, slot, steps):
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    ev = InText(CHAT, text="да")
    assert ck.handle(Ctx(adapter, ev), task, slot, 0, state, ev) == ("stay", None)
    msg = adapter.last(CHAT)
    assert msg["text"] == "Отметьте пункт кнопкой"
    assert msg["buttons"][0][0] == ("✅ Работает", f"ck:{TID}:0:0:y")
    assert state.get("answers", []) == []


def test_summary_counts_and_failed_items(slot):
    """R79: «4/4 ✅» или «3/4 ✅ · ❌ <пункт>» (было «✅ ❌ ✅» — при ❌ не видно, какой пункт)."""
    value = [{"item": "a", "ok": True}, {"item": "b", "ok": False}, {"item": "c", "ok": True}]
    assert ck.summary(slot, value) == "2/3 ✅ · ❌ b"
    assert ck.summary(slot, [{"item": "a", "ok": True}] * 4) == "4/4 ✅"
    two = [{"item": "a", "ok": False}, {"item": "b  \n длинный", "ok": False}, {"item": "c", "ok": True}]
    assert ck.summary(slot, two) == "1/3 ✅ · ❌ a · ❌ b длинный"
    assert ck.summary(slot, [{"item": "x" * 80, "ok": False}]) == "0/1 ✅ · ❌ " + "x" * 40 + "…"


def test_empty_items_complete_with_text(adapter, content, slot):
    task = {"task_id": TID, "rendered": {"items": {"steps": []}}, "progress": {"k": 1, "n": 1}}
    ck.ask(Ctx(adapter), task, slot, 0, {})
    assert "Пунктов нет" in adapter.last(CHAT)["text"]
    assert adapter.last(CHAT)["buttons"] is None
    ev = InText(CHAT, text="готово")
    assert ck.handle(Ctx(adapter, ev), task, slot, 0, {}, ev) == ("done", [])
    assert slots.check_value(slot, [], rendered=task["rendered"]) == []


@pytest.mark.parametrize("ev", [InPhoto(CHAT, file_id="f", unique_id="u"), InLocation(CHAT, lat=1, lon=2)])
def test_empty_items_not_closed_by_non_text(adapter, slot, ev):
    """T48: пустой чек-лист закрывается только текстом; фото и геопозиция — подсказка, слот остаётся."""
    task = {"task_id": TID, "rendered": {"items": {"steps": []}}, "progress": {"k": 1, "n": 1}}
    assert ck.handle(Ctx(adapter, ev), task, slot, 0, {}, ev) == ("stay", None)
    assert adapter.last(CHAT)["text"] == ck.EMPTY_HINT


def test_summary_of_empty_list_is_dash(slot):
    assert ck.summary(slot, []) == "—"


# --- T52: «Шаг k.» только на первом пункте (R79), доработка (R75) ------------------------------------------------

def test_step_header_only_on_first_item(adapter, task, slot, steps):
    """№19: на следующих пунктах нет «Шаг 1» и prompt — только «Пункт n/N: …»."""
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    assert adapter.last(CHAT)["text"].startswith("Шаг 1. ")
    _press(adapter, task, slot, state, 0, True)
    assert adapter.last(CHAT)["text"] == f"Пункт 2/3: {steps[1]}"
    _press(adapter, task, slot, state, 1, True)
    assert adapter.last(CHAT)["text"] == f"Пункт 3/3: {steps[2]}"
    assert not any("Шаг" in t for t in adapter.texts(CHAT)[1:])


def test_answered_item_buttons_cleared(adapter, task, slot):
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    mid = adapter.last(CHAT)["message_id"]
    ev = InButton(CHAT, data=f"ck:{TID}:0:0:y", message_id=mid)
    ck.handle(Ctx(adapter, ev), task, slot, 0, state, ev)
    assert (CHAT, mid) in adapter.cleared


def _redo_task(content, previous):
    t = _task(content)
    t["previous"] = {"value": previous, "text": "Было: " + ck.summary({}, previous),
                     "keep": [("↩️ Оставить как было", f"kp:{TID}:0")]}
    return t


def test_redo_shows_previous_and_keep_button(adapter, content, slot, steps):
    prev = [{"item": s, "ok": True} for s in steps]
    task = _redo_task(content, prev)
    ck.ask(Ctx(adapter), task, slot, 0, {})
    msg = adapter.last(CHAT)
    assert "Было: 3/3 ✅" in msg["text"] and f"Пункт 1/3: {steps[0]}" in msg["text"]
    assert msg["buttons"][-1] == [("↩️ Оставить как было", f"kp:{TID}:0")]
    assert ck.can_keep({}) and not ck.can_keep({"answers": [{"item": steps[0], "ok": True}]})


# --- сквозной тест: настоящий движок диалога (Bot.step) ----------------------------------------------------------

CHAT_E2E = 1
EX = "tg1"
MND = "mnd_demo"
REF = "hep.dev/ui_test@0.0.1"
MODULES = ("hep.bot.dialog", "hep.bot.executor", "hep.bot.notify")


@pytest.fixture
def handlers(monkeypatch):
    """Как в tests/test_dialog.py: чистые реестры и свежий импорт модулей-обработчиков."""
    import sys

    import hep.bot
    for name in ("COMMANDS", "CALLBACKS", "AWAITING", "RENDERERS"):
        monkeypatch.setattr(app, name, {})
    monkeypatch.setattr(app, "HANDLER_MODULES", [])
    for name in MODULES:
        short = name.rsplit(".", 1)[1]
        monkeypatch.setitem(sys.modules, name, None)
        del sys.modules[name]
        monkeypatch.setattr(hep.bot, short, None, raising=False)
        delattr(hep.bot, short)
    import hep.bot.notify as notify
    monkeypatch.setattr(notify, "deliver_pending", lambda bot: 0)
    import hep.bot.dialog as dialog
    return dialog


@pytest.fixture
def env(conn, cfg, frozen_clock, monkeypatch):
    monkeypatch.setenv("HEP_DISPATCHERS", "disp")
    monkeypatch.setenv("HEP_MANDATE", MND)
    templates.load_starters(conn)
    store.doc_put(conn, "mandate", MND, {
        "id": MND, "principal": {"id": "demo", "name": "Демо-принципал HaaT", "kind": "individual", "telegram": None},
        "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
        "status": "active", "ledger": {"reserved": 0, "spent": 0}})
    with store.tx(conn):
        haatpay.mint(conn, "principal:demo", 10000, "старт")
    executors.register_executor(conn, chat_id=CHAT_E2E, username="disp", name="Диспетчер")
    return conn


@pytest.fixture
def bot(handlers, env, cfg, adapter):
    return app.Bot(adapter, cfg, env)


def _tap(bot, adapter, data):
    adapter.push_button(CHAT_E2E, data, username="disp")
    bot.step(0)


def test_e2e_checklist_items_by_buttons(handlers, bot, adapter, env, cfg):
    created = human(env, agent_id="agent-1", template=REF, input=_load("ui_test")["example_input"],
                    route_to="@disp", idempotency_key="e2e-ck", cfg=cfg)
    tid = created["task_id"]
    take(env, executor_id=EX, task_id=tid, cfg=cfg)
    ctx = app.Ctx(env, adapter, cfg, executors.get_executor(env, EX), True, InText(CHAT_E2E, text=""))
    handlers.start(ctx, tid)

    steps = list(_load("ui_test")["example_input"]["steps"])
    assert f"Пункт 1/3: {steps[0]}" in adapter.last(CHAT_E2E)["text"]
    assert ("✅ Работает", f"ck:{tid}:0:0:y") in adapter.buttons(CHAT_E2E)

    for n, ok in enumerate(("y", "n", "y")):
        _tap(bot, adapter, f"ck:{tid}:0:{n}:{ok}")
    assert not any(STALE in t for t in adapter.texts(CHAT_E2E))

    dlg = store.doc_get(env, "dialog", EX)
    assert dlg["answers"]["steps"] == [
        {"item": steps[0], "ok": True},
        {"item": steps[1], "ok": False},
        {"item": steps[2], "ok": True},
    ]
    assert "Общий вердикт по фиче?" in adapter.last(CHAT_E2E)["text"]


def test_e2e_redo_keep_all_items(handlers, bot, adapter, env, cfg):
    """R75: «Оставить как было» на чек-листе сохраняет все пункты разом; после ответа на пункт кнопка неактуальна."""
    from hep import core
    example = _load("ui_test")["example_input"]
    created = human(env, agent_id="agent-1", template=REF, input=example, route_to="@disp",
                    idempotency_key="e2e-redo", cfg=cfg)
    tid = created["task_id"]
    take(env, executor_id=EX, task_id=tid, cfg=cfg)
    ctx = app.Ctx(env, adapter, cfg, executors.get_executor(env, EX), True, InText(CHAT_E2E, text=""))
    handlers.start(ctx, tid)
    for n, ok in enumerate(("y", "n", "y")):
        _tap(bot, adapter, f"ck:{tid}:0:{n}:{ok}")
    _tap(bot, adapter, f"ch:{tid}:1:0")
    _tap(bot, adapter, f"ph:{tid}:2:skip")
    _tap(bot, adapter, f"sk:{tid}:3")
    _tap(bot, adapter, f"sub:{tid}")
    prev = core.executor_view(env, tid)
    core.review_task(env, task_id=tid, decision="redo", comment="Перепроверьте", actor_id="agent-1", cfg=cfg)

    handlers.start_redo(ctx, tid, "Перепроверьте")
    assert "Было: 2/3 ✅ · ❌" in adapter.last(CHAT_E2E)["text"]
    _tap(bot, adapter, f"ck:{tid}:0:0:n")                              # ответил на пункт — набор уже новый
    _tap(bot, adapter, f"kp:{tid}:0:{store.doc_get(env, 'dialog', EX)['pass']}")
    assert adapter.last(CHAT_E2E)["text"] == STALE
    assert store.doc_get(env, "dialog", EX)["scratch"]["steps"]["answers"] == [{"item": example["steps"][0],
                                                                               "ok": False}]

    handlers.start_redo(ctx, tid, "Перепроверьте")                      # заново: кнопка снова работает
    _tap(bot, adapter, f"kp:{tid}:0:{store.doc_get(env, 'dialog', EX)['pass']}")
    dlg = store.doc_get(env, "dialog", EX)
    assert dlg["index"] == 1 and [a["ok"] for a in dlg["answers"]["steps"]] == [True, False, True]
    assert "Общий вердикт по фиче?" in adapter.last(CHAT_E2E)["text"]
    assert prev["state"] == "submitted"


# --- T56: «/my → Продолжить» посреди чек-листа (R90, M3) -------------------------------------------------------------

def _tap_on(bot, adapter, data, message_id):
    adapter.push_button(CHAT_E2E, data, message_id=message_id, username="disp")
    bot.step(0)


def test_e2e_resume_mid_checklist_clears_previous_item_buttons(handlers, bot, adapter, env, cfg):
    """После «▶️ Продолжить» у прежнего сообщения пункта кнопок нет; кнопки нового сообщения работают."""
    created = human(env, agent_id="agent-1", template=REF, input=_load("ui_test")["example_input"],
                    route_to="@disp", idempotency_key="e2e-resume", cfg=cfg)
    tid = created["task_id"]
    take(env, executor_id=EX, task_id=tid, cfg=cfg)
    ctx = app.Ctx(env, adapter, cfg, executors.get_executor(env, EX), True, InText(CHAT_E2E, text=""))
    handlers.start(ctx, tid)
    question = adapter.last(CHAT_E2E)
    _tap_on(bot, adapter, f"ck:{tid}:0:0:y", question["message_id"])
    item2 = adapter.last(CHAT_E2E)
    assert item2["text"].startswith("Пункт 2/3") and item2["buttons"]

    _tap_on(bot, adapter, f"my:{tid}", 0)                                # «▶️ Продолжить» из /my
    again = adapter.last(CHAT_E2E)
    assert "Пункт 2/3" in again["text"] and again["buttons"]
    assert next(m for m in adapter.outbox if m["message_id"] == item2["message_id"])["buttons"] is None
    assert (CHAT_E2E, item2["message_id"]) in adapter.cleared

    _tap_on(bot, adapter, f"ck:{tid}:0:1:n", again["message_id"])
    assert adapter.last(CHAT_E2E)["text"].startswith("Пункт 3/3")
    assert not any(STALE in t for t in adapter.texts(CHAT_E2E))


def test_hint_buttons_cleared_when_item_answered(adapter, task, slot):
    """Текст вместо кнопки — подсказка с кнопками того же пункта; после ответа у неё кнопок тоже нет."""
    state = {}
    ck.ask(Ctx(adapter), task, slot, 0, state)
    question = adapter.last(CHAT)["message_id"]
    ck.handle(Ctx(adapter, InText(CHAT, text="да")), task, slot, 0, state, InText(CHAT, text="да"))
    hint = adapter.last(CHAT)["message_id"]
    ev = InButton(CHAT, data=f"ck:{TID}:0:0:y", message_id=question)
    ck.handle(Ctx(adapter, ev), task, slot, 0, state, ev)
    assert (CHAT, question) in adapter.cleared and (CHAT, hint) in adapter.cleared
