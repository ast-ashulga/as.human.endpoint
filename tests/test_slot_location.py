"""T41: слот location в боте (строгий радиус, lenient из снимка задачи, живая трансляция).

Модуль вызывается напрямую: настоящая задача (make_task + executor_view) и FakeAdapter. Префикс номера шага не
проверяем (R39), lenient берём из `task['lenient']` (R25), а не из `cfg.geo_lenient`.
"""
import dataclasses

import pytest

from hep import clock, core, haatpay, slots, store, templates
from hep.bot import app, slot_ui
from hep.bot.adapter import FakeAdapter, InLocation, InPhoto, InText
from hep.bot.slot_ui import location as location_ui
from hep.core import executors
from tests.helpers import bot_harness, make_task  # noqa: F401  (фикстура)

MND = "mnd_demo"
REF = "hep.demo/walk@0.0.1"
CHAT = 7
# Порт Батуми из example_input шаблона: радиус 1500 м.
LAT, LON = 41.6500, 41.6450
FAR = (41.6788, LON)           # ≈ 3,2 км к северу
NEAR = (41.650576, LON)        # ≈ 64 м к северу
DATE = 1_794_560_400           # 2026-11-13T09:00:00Z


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
    executors.register_executor(conn, chat_id=CHAT, username="walker", name="Ходок")
    return conn


def _view(conn, cfg):
    task = make_task(conn, template_ref=REF, state="accepted", executor_id=f"tg{CHAT}", cfg=cfg)
    view = core.executor_view(conn, task["id"])
    view["progress"] = {"k": 1, "n": 3}
    # шаблон walk задаёт радиус 1000 м; по карточке нужен 1,5 км — правим слот и render в самом виде
    view["slots"] = [dict(view["slots"][0], near={"from": "place", "radius_m": 1500, "strict": True}),
                     *view["slots"][1:]]
    view["rendered"]["near"]["checkin"]["radius_m"] = 1500
    return view


@pytest.fixture
def view(env, cfg):
    return _view(env, cfg)


@pytest.fixture
def lenient_view(env, cfg):
    """Задача, созданная при включённом флаге: снимок terms.lenient = True (R25); сам cfg для бота — по умолчанию."""
    return _view(env, dataclasses.replace(cfg, geo_lenient=True))


@pytest.fixture
def slot(view):
    return view["slots"][0]


@pytest.fixture
def adapter():
    return FakeAdapter()


def run(adapter, cfg, view, slot, ev, state=None):
    ctx = app.Ctx(conn=None, adapter=adapter, cfg=cfg, executor={"id": f"tg{CHAT}"}, is_dispatcher=False, ev=ev)
    state = {} if state is None else state
    return location_ui.handle(ctx, view, slot, 0, state, ev)


def loc(point, live=False, date=DATE):
    return InLocation(CHAT, lat=point[0], lon=point[1], live=live, date=date)


def test_module_contract():
    assert location_ui.TYPE == "location"
    assert not hasattr(location_ui, "BUTTON_PREFIX")
    assert all(callable(getattr(location_ui, n)) for n in ("ask", "handle", "summary"))


def test_view_and_slot_fixture(view, slot):
    assert slot["type"] == "location" and view["lenient"] is False
    assert view["rendered"]["near"]["checkin"]["radius_m"] == 1500


def test_ask_requests_location_with_prompt(adapter, cfg, view, slot):
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    location_ui.ask(ctx, view, slot, 0, {})
    msg = adapter.last(CHAT)
    assert msg["kind"] == "request_location"
    assert msg["text"].startswith(slot_ui.header(view, 0))
    assert slot["prompt"] in msg["text"]
    assert "трансляц" not in msg["text"]
    assert len(adapter.outbox) == 1


def test_ask_live_adds_broadcast_hint(adapter, cfg, view, slot):
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    location_ui.ask(ctx, view, dict(slot, live=True), 0, {})
    msg = adapter.last(CHAT)
    assert msg["kind"] == "request_location"
    assert "Нужна живая трансляция: 📎 → Геопозиция → „Транслировать геопозицию“" in msg["text"]


def test_ask_optional_offers_skip_button(adapter, cfg, view, slot):
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    location_ui.ask(ctx, view, dict(slot, optional=True), 0, {})
    assert adapter.buttons(CHAT) == slot_ui.skip_row(view, 0)


def test_far_rejected_with_distance_text(adapter, cfg, view, slot):
    status, value = run(adapter, cfg, view, slot, loc(FAR))
    assert (status, value) == ("stay", None)
    assert adapter.last(CHAT)["text"] == "Вы в 3,2 км от места, нужно не дальше 1,5 км"
    assert adapter.last(CHAT)["kind"] == "text"


def test_near_accepted_distance_and_within(adapter, cfg, view, slot):
    status, value = run(adapter, cfg, view, slot, loc(NEAR))
    assert status == "done"
    assert value["within"] is True and 55 <= value["distance_m"] <= 75
    assert (value["lat"], value["lon"], value["live"]) == (NEAR[0], NEAR[1], False)
    assert value["at"] == clock.iso(clock.parse_iso("2026-11-13T09:00:00+00:00"))
    msg = adapter.last(CHAT)
    assert msg["kind"] == "remove_keyboard"
    assert msg["text"] == f"📍 Принято: {value['distance_m']} м от места"
    # значение проходит повторную проверку движка без изменений
    assert slots.check_value(slot, value, rendered=view["rendered"], lenient=view["lenient"]) == value


def test_accepted_without_near_has_plain_text(adapter, cfg, view, slot):
    bare = {k: v for k, v in slot.items() if k != "near"}
    status, value = run(adapter, cfg, view, bare, loc(FAR))
    assert status == "done" and value["distance_m"] is None and value["within"] is None
    assert adapter.last(CHAT) == dict(adapter.last(CHAT), kind="remove_keyboard", text="📍 Принято")


def test_lenient_accepts_far_with_flag(adapter, cfg, lenient_view, slot):
    assert cfg.geo_lenient is False and lenient_view["lenient"] is True    # R25: берётся снимок задачи
    status, value = run(adapter, cfg, lenient_view, slot, loc(FAR))
    assert status == "done"
    assert value["within"] is False and 3000 < value["distance_m"] < 3400
    msg = adapter.last(CHAT)
    assert msg["kind"] == "remove_keyboard" and msg["text"] == "📍 Принято с пометкой: вне радиуса"
    assert slots.check_value(slot, value, rendered=lenient_view["rendered"], lenient=True) == value


def test_cfg_flag_does_not_make_strict_task_lenient(adapter, cfg, view, slot):
    on = dataclasses.replace(cfg, geo_lenient=True)          # флаг в конфиге бота ничего не меняет (R25)
    status, value = run(adapter, on, view, slot, loc(FAR))
    assert (status, value) == ("stay", None)


def test_live_required_rejects_static_point(adapter, cfg, view, slot):
    live_slot = dict(slot, live=True)
    status, value = run(adapter, cfg, view, live_slot, loc(NEAR))
    assert (status, value) == ("stay", None)
    assert adapter.last(CHAT)["text"] == "Нужна живая трансляция геопозиции, а не точка"
    status, value = run(adapter, cfg, view, live_slot, loc(NEAR, live=True))
    assert status == "done" and value["live"] is True and value["within"] is True


def test_live_updates_do_not_spam_while_far(adapter, cfg, view, slot):
    state = {}
    for _ in range(3):
        assert run(adapter, cfg, view, slot, loc(FAR, live=True), state) == ("stay", None)
    assert len(adapter.outbox) == 1                          # один раз сказали, дальше молчим
    assert run(adapter, cfg, view, slot, loc(FAR), state) == ("stay", None)
    assert len(adapter.outbox) == 2                          # обычная точка — отвечаем всегда
    assert run(adapter, cfg, view, slot, loc(NEAR, live=True), state)[0] == "done"


def test_text_instead_of_location_hint(adapter, cfg, view, slot):
    for ev in (InText(CHAT, text="я тут"), InPhoto(CHAT, file_id="f")):
        assert run(adapter, cfg, view, slot, ev) == ("stay", None)
        assert adapter.last(CHAT)["text"] == "Сейчас нужна геопозиция: нажмите кнопку „📍 Отправить геопозицию“"


def test_missing_date_falls_back_to_now(adapter, cfg, view, slot, frozen_clock):
    status, value = run(adapter, cfg, view, slot, loc(NEAR, date=0))
    assert status == "done" and value["at"] == clock.iso(clock.now())


def test_summary(slot):
    assert location_ui.summary(slot, {"distance_m": 64, "within": True}) == "📍 64 м от места"
    assert location_ui.summary(slot, {"distance_m": 3200, "within": False}) == "📍 вне радиуса (lenient)"
    assert location_ui.summary(slot, {"distance_m": None, "within": None}) == "📍 отмечено"
    assert location_ui.summary(slot, {"distance_m": 1234, "within": True}) == "📍 1,2 км от места"


def test_through_dialog_engine(env, cfg, bot_harness):
    """Вживую: движок диалога + модуль: вопрос, отказ за радиусом, приём и переход к следующему слоту."""
    make_task(env, template_ref=REF, state="accepted", executor_id=f"tg{CHAT}", cfg=cfg)
    bot = bot_harness(cfg, env)
    bot.send_text(CHAT, "дальше")                                    # диалог стартует с первого слота
    assert [m["kind"] for m in bot.adapter.outbox if m["kind"] == "request_location"] == ["request_location"]
    bot.send_location(CHAT, *FAR, date=DATE)
    assert bot.last_text(CHAT).startswith("Вы в 3,2 км от места")
    n = len(bot.adapter.outbox)
    bot.send_location(CHAT, *NEAR, date=DATE)
    assert bot.adapter.outbox[n]["kind"] == "remove_keyboard" and "м от места" in bot.adapter.outbox[n]["text"]
    doc = store.doc_get(env, "dialog", f"tg{CHAT}")                   # слот закрыт, диалог пошёл дальше
    assert doc["index"] == 1 and doc["answers"]["checkin"]["within"] is True


# --- T52 / R75: доработка — прежняя геопозиция и «↩️ Оставить как было» --------------------------------------------

PREV = {"lat": NEAR[0], "lon": NEAR[1], "at": "2026-11-13T09:00:00+00:00", "live": False,
        "distance_m": 64, "within": True}
KEEP = ("↩️ Оставить как было", "kp:{tid}:0")


def _with_previous(view):
    v = dict(view)
    v["previous"] = {"value": PREV, "text": "Было: " + location_ui.summary({}, PREV),
                     "keep": [(KEEP[0], KEEP[1].format(tid=view["task_id"]))]}
    return v


def test_redo_ask_offers_keep_in_separate_message(adapter, cfg, view, slot):
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    location_ui.ask(ctx, _with_previous(view), slot, 0, {})
    assert [m["kind"] for m in adapter.outbox] == ["request_location", "text"]
    keep = adapter.last(CHAT)
    assert keep["text"] == "Было: 📍 64 м от места"
    assert keep["buttons"] == [[(KEEP[0], f"kp:{view['task_id']}:0")]]


def test_redo_ask_optional_keep_and_skip_in_one_message(adapter, cfg, view, slot):
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    location_ui.ask(ctx, _with_previous(view), dict(slot, optional=True), 0, {})
    assert len(adapter.outbox) == 2
    assert adapter.last(CHAT)["buttons"] == [[(KEEP[0], f"kp:{view['task_id']}:0")], slot_ui.skip_row(view, 0)]


def test_on_keep_removes_location_keyboard(adapter, cfg, slot):
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    location_ui.on_keep(ctx, slot, PREV)
    msg = adapter.last(CHAT)
    assert msg["kind"] == "remove_keyboard" and "Оставлено" in msg["text"]


def test_on_keep_survives_remove_keyboard_failure(adapter, cfg, slot, monkeypatch, caplog):
    """T55: сбой remove_keyboard не должен ронять «Оставить как было» — ответ сохраняется, в логе предупреждение."""
    def down(chat_id, text):
        raise RuntimeError("сеть недоступна")

    monkeypatch.setattr(adapter, "remove_keyboard", down)
    ctx = app.Ctx(None, adapter, cfg, {"id": f"tg{CHAT}"}, False, InText(CHAT, text="x"))
    with caplog.at_level("WARNING", logger="hep.bot"):
        location_ui.on_keep(ctx, slot, PREV)                    # не бросает
    assert any("геопозиц" in r.getMessage() for r in caplog.records)
