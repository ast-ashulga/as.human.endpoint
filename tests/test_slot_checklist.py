"""T42: слот checklist — пункты по одному, свои подписи кнопок (FakeAdapter, модуль напрямую).

Шаблон hep.dev/ui_test, слот `steps` (items_from: steps), три шага из example_input. Движок диалога здесь не
участвует: кнопки `ck:` он пока отсекает (см. журнал T42, dialog._parts), поэтому проверяем сам модуль.
"""
from pathlib import Path

import pytest
import yaml

from hep import slots
from hep.bot.adapter import FakeAdapter, InButton, InText
from hep.bot.slot_ui import checklist as ck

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


def test_summary_icons(slot):
    value = [{"item": "a", "ok": True}, {"item": "b", "ok": False}, {"item": "c", "ok": True}]
    assert ck.summary(slot, value) == "✅ ❌ ✅"
