"""T03: чистые функции слотов — проверка значений, when, подстановка, гео."""
import copy
import math
from pathlib import Path

import pytest
import yaml

from hep import slots
from hep.errors import HepError
from hep.slots import SlotError

TEMPLATES = Path(__file__).resolve().parent.parent / "spec" / "templates"


def load(name):
    return yaml.safe_load((TEMPLATES / f"{name}.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def walk():
    return load("walk")


@pytest.fixture
def ui_test():
    return load("ui_test")


@pytest.fixture
def review_merge():
    return load("review_merge")


def slot_of(tpl, name):
    return next(s for s in tpl["slots"] if s["name"] == name)


def photo(i=0):
    return {"sha256": f"{i:064x}", "received_at": "2026-11-13T09:00:00+00:00", "source": "camera", "bytes": 1000 + i}


# --- render ---------------------------------------------------------------

def test_render_walk_brief(walk):
    out = slots.render(walk, walk["example_input"])
    assert "Порт Батуми, Грузия" in out["brief"]
    assert "{" not in out["brief"] and "}" not in out["brief"]
    assert "Суда, краны" in out["brief"]


def test_render_missing_optional_field(ui_test):
    inp = copy.deepcopy(ui_test["example_input"])
    inp.pop("notes")
    out = slots.render(ui_test, inp)
    assert "{notes}" not in out["brief"]
    assert "  " not in out["brief"]
    assert out["brief"] == out["brief"].strip()
    assert out["brief"].endswith("пройдите шаги по списку.")


def test_render_strips_control_chars(ui_test):
    inp = copy.deepcopy(ui_test["example_input"])
    inp["feature"] = "Кнопка\x1b[31m красная‮!"
    out = slots.render(ui_test, inp)
    assert "\x1b" not in out["brief"]
    assert "‮" not in out["brief"]
    assert "Кнопка[31m красная!" in out["brief"]


def test_render_keeps_newline_drops_tab_and_truncates(ui_test):
    inp = copy.deepcopy(ui_test["example_input"])
    inp["notes"] = "a\nb\tc" + "x" * 2000
    out = slots.render(ui_test, inp)
    assert "a\nbc" in out["brief"]
    assert "\t" not in out["brief"]
    # значение обрезано до 1000 символов: "a\nbc" (4) + 996 x
    assert "x" * 996 in out["brief"]
    assert "x" * 997 not in out["brief"]


def test_render_is_single_pass(ui_test):
    inp = copy.deepcopy(ui_test["example_input"])
    inp["feature"] = "{url}"
    out = slots.render(ui_test, inp)
    assert "«{url}»" in out["brief"]


def test_render_collapses_spaces(ui_test):
    inp = copy.deepcopy(ui_test["example_input"])
    inp["feature"] = "много     пробелов"
    out = slots.render(ui_test, inp)
    assert "много пробелов" in out["brief"]


def test_items_from(ui_test):
    out = slots.render(ui_test, ui_test["example_input"])
    assert out["items"]["steps"] == ui_test["example_input"]["steps"]


def test_items_static():
    tpl = {"brief": "x", "slots": [{"name": "c", "type": "checklist", "prompt": "abc", "items": ["a", "b"]}]}
    assert slots.render(tpl, {})["items"] == {"c": ["a", "b"]}


def test_items_from_missing_path_is_bad_input(ui_test):
    with pytest.raises(HepError) as e:
        slots.render(ui_test, {"url": "http://x"})
    assert e.value.code == "bad_input"


def test_near_from_input(walk):
    out = slots.render(walk, walk["example_input"])
    p = walk["example_input"]["place"]
    # R71: у слота радиуса нет — действует радиус из input агента (1500 в example_input)
    assert out["near"]["checkin"] == {"lat": p["lat"], "lon": p["lon"], "radius_m": p["radius_m"], "strict": True}


def test_near_radius_from_input_and_strict_default():
    tpl = {"brief": "x", "slots": [
        {"name": "l", "type": "location", "prompt": "abc", "near": {"from": "place"}}]}
    out = slots.render(tpl, {"place": {"lat": 1.0, "lon": 2.0, "radius_m": 700}})
    assert out["near"]["l"] == {"lat": 1.0, "lon": 2.0, "radius_m": 700, "strict": False}


def test_near_literal_coordinates():
    tpl = {"brief": "x", "slots": [
        {"name": "l", "type": "location", "prompt": "abc", "near": {"lat": 1.5, "lon": 2.5, "radius_m": 300}}]}
    assert slots.render(tpl, {})["near"]["l"] == {"lat": 1.5, "lon": 2.5, "radius_m": 300, "strict": False}


def test_near_from_missing_is_bad_input(walk):
    with pytest.raises(HepError) as e:
        slots.render(walk, {})
    assert e.value.code == "bad_input"


def test_render_task_title_from_template_r69(walk, ui_test, review_merge):
    """R69: `task_title` рендерится той же подстановкой, что `brief`, в `rendered.title`."""
    assert slots.render(walk, walk["example_input"])["title"] == "Прогулка: " + walk["example_input"]["place"]["name"]
    ui_in = ui_test["example_input"]
    assert slots.render(ui_test, ui_in)["title"] == "Проверка: " + ui_in["feature"]
    rm_in = review_merge["example_input"]
    assert slots.render(review_merge, rm_in)["title"] == rm_in["title"]


def test_render_task_title_cleans_substitutions_r69():
    tpl = {"title": "Шаблон", "task_title": "Место:  {place.name}  {missing}", "brief": "x", "slots": []}
    out = slots.render(tpl, {"place": {"name": "Порт\u200b\x07 Батуми\nцентр"}})
    assert out["title"] == "Место: Порт Батуми центр"           # R69a: \n и прочие пробелы — один пробел


def test_render_task_title_newline_collapsed_r69a():
    tpl = {"title": "Шаблон", "task_title": "Прогулка: {place.name}", "brief": "x", "slots": []}
    out = slots.render(tpl, {"place": {"name": "Порт\n\n  Батуми\t\r\nГрузия"}})
    assert out["title"] == "Прогулка: Порт Батуми Грузия"


def test_render_task_title_capped_120_r69a():
    tpl = {"title": "Шаблон", "task_title": "Задача: {v}", "brief": "x", "slots": []}
    long = slots.render(tpl, {"v": "я" * 5000})["title"]
    assert len(long) == slots.TITLE_MAX_LEN == 120
    assert long.endswith("…") and long.startswith("Задача: яяя")
    exact = "Задача: " + "я" * (120 - len("Задача: "))
    assert slots.render(tpl, {"v": "я" * (120 - len("Задача: "))})["title"] == exact     # ровно 120 — без обрезки


def test_render_title_falls_back_to_template_title_r69(review_merge):
    tpl = {k: v for k, v in review_merge.items() if k != "task_title"}
    assert slots.render(tpl, tpl["example_input"])["title"] == review_merge["title"]
    assert slots.render({"brief": "x", "slots": []}, {})["title"] == ""
    # R69a: запасной title шаблона берётся как есть, без подстановки
    raw = {"title": "Про {place.name}", "brief": "x", "slots": []}
    assert slots.render(raw, {"place": {"name": "порт"}})["title"] == "Про {place.name}"


def test_render_without_near_or_items_gives_empty_maps(review_merge):
    out = slots.render(review_merge, review_merge["example_input"])
    assert out["items"] == {} and out["near"] == {}


def test_get_path():
    obj = {"place": {"name": "x"}, "a": 1}
    assert slots.get_path(obj, "place.name") == "x"
    assert slots.get_path(obj, "a") == 1
    with pytest.raises(KeyError):
        slots.get_path(obj, "place.nope")
    with pytest.raises(KeyError):
        slots.get_path(obj, "a.b")


def test_clean():
    assert slots.clean("a\x00b‏c\nd") == "abc\nd"
    assert len(slots.clean("y" * 5000)) == 1000


# --- when / active_slots -------------------------------------------------

def test_active_slots_when(review_merge):
    names = lambda ans: [s["name"] for s in slots.active_slots(review_merge["slots"], ans)]
    assert names({}) == ["decision"]
    assert names({"decision": "changes"}) == ["decision", "comments"]
    assert names({"decision": "merged"}) == ["decision", "merge_url"]
    assert names({"decision": "rejected"}) == ["decision", "reason"]


# --- haversine -----------------------------------------------------------

def test_haversine():
    assert slots.haversine_m(10, 20, 10, 20) == 0
    d = slots.haversine_m(0, 0, 0, 1)
    assert isinstance(d, int)
    assert d == round(6371000 * math.radians(1))
    assert 3200 <= slots.haversine_m(41.65, 41.645, 41.65 + 0.0288, 41.645) <= 3204


# --- location --------------------------------------------------------------

def far_point(walk, dlat):
    p = walk["example_input"]["place"]
    return {"lat": p["lat"] + dlat, "lon": p["lon"], "at": "2026-11-13T09:00:00+00:00", "live": False}


def test_location_strict_reject_and_lenient(walk):
    inp = copy.deepcopy(walk["example_input"])
    inp["place"]["radius_m"] = 1500
    tpl = copy.deepcopy(walk)
    slot_of(tpl, "checkin")["near"].pop("radius_m", None)  # радиус берётся из input: 1,5 км (R71: в walk его и нет)
    rendered = slots.render(tpl, inp)
    slot = slot_of(tpl, "checkin")
    with pytest.raises(SlotError) as e:
        slots.check_value(slot, far_point(walk, 0.0288), rendered=rendered)
    assert "3,2 км" in e.value.message
    assert "1,5 км" in e.value.message
    out = slots.check_value(slot, far_point(walk, 0.0288), rendered=rendered, lenient=True)
    assert out["within"] is False
    assert out["distance_m"] > 3000


def test_location_within(walk):
    rendered = slots.render(walk, walk["example_input"])
    slot = slot_of(walk, "checkin")
    out = slots.check_value(slot, far_point(walk, 0.0058), rendered=rendered)
    assert out["within"] is True
    assert out["live"] is False
    assert 600 <= out["distance_m"] <= 700
    assert set(out) == {"lat", "lon", "at", "live", "distance_m", "within"}


def test_location_meters_in_message():
    tpl = {"brief": "x", "slots": [{"name": "l", "type": "location", "prompt": "abc",
                                     "near": {"lat": 0.0, "lon": 0.0, "radius_m": 500, "strict": True}}]}
    rendered = slots.render(tpl, {})
    with pytest.raises(SlotError) as e:
        slots.check_value(tpl["slots"][0], {"lat": 0.0058, "lon": 0.0, "at": "t", "live": False}, rendered=rendered)
    assert "Вы в 645 м от места, нужно не дальше 500 м" in e.value.message


def test_location_nonstrict_accepts_with_flag():
    tpl = {"brief": "x", "slots": [{"name": "l", "type": "location", "prompt": "abc",
                                     "near": {"lat": 0.0, "lon": 0.0, "radius_m": 500}}]}
    rendered = slots.render(tpl, {})
    out = slots.check_value(tpl["slots"][0], {"lat": 0.05, "lon": 0.0, "at": "t", "live": False}, rendered=rendered)
    assert out["within"] is False


def test_location_without_near():
    slot = {"name": "l", "type": "location", "prompt": "abc"}
    out = slots.check_value(slot, {"lat": 1, "lon": 2, "at": "t", "live": True}, rendered={"items": {}, "near": {}})
    assert out["distance_m"] is None and out["within"] is None and out["live"] is True


def test_location_live_required():
    slot = {"name": "l", "type": "location", "prompt": "abc", "live": True}
    rendered = {"items": {}, "near": {}}
    with pytest.raises(SlotError) as e:
        slots.check_value(slot, {"lat": 1, "lon": 2, "at": "t", "live": False}, rendered=rendered)
    assert e.value.message == "Нужна живая трансляция геопозиции, а не точка"
    assert slots.check_value(slot, {"lat": 1, "lon": 2, "at": "t", "live": True}, rendered=rendered)["live"] is True


@pytest.mark.parametrize("bad", [None, "x", {"lat": 1}, {"lat": "a", "lon": 2}, {"lat": 91, "lon": 0}, {"lat": 0, "lon": 181}])
def test_location_malformed(bad):
    slot = {"name": "l", "type": "location", "prompt": "abc"}
    with pytest.raises(SlotError):
        slots.check_value(slot, bad, rendered={"items": {}, "near": {}})


# --- photo / text / url / choice / checklist -------------------------------

def test_photo_min_max(walk):
    slot = slot_of(walk, "photos")  # min 3, max 10
    r = {"items": {}, "near": {}}
    with pytest.raises(SlotError) as e:
        slots.check_value(slot, [photo(1)], rendered=r)
    assert "не меньше 3" in e.value.message
    with pytest.raises(SlotError) as e:
        slots.check_value(slot, [photo(i) for i in range(11)], rendered=r)
    assert "не больше 10" in e.value.message
    assert len(slots.check_value(slot, [photo(i) for i in range(3)], rendered=r)) == 3
    assert len(slots.check_value(slot, [photo(i) for i in range(10)], rendered=r)) == 10


def test_photo_defaults_and_shape():
    slot = {"name": "p", "type": "photo", "prompt": "abc"}
    r = {"items": {}, "near": {}}
    with pytest.raises(SlotError):
        slots.check_value(slot, [], rendered=r)
    assert slots.check_value(slot, [photo(1)], rendered=r) == [photo(1)]
    with pytest.raises(SlotError):
        slots.check_value(slot, [photo(i) for i in range(11)], rendered=r)
    with pytest.raises(SlotError):
        slots.check_value(slot, "photo", rendered=r)
    with pytest.raises(SlotError):
        slots.check_value(slot, [{"no": "sha"}], rendered=r)
    ok0 = {"name": "p", "type": "photo", "prompt": "abc", "min": 0, "max": 10, "optional": True}
    assert slots.check_value(ok0, [], rendered=r) == []


def test_text_min_len(walk):
    slot = slot_of(walk, "impressions")  # min_len 100
    r = {"items": {}, "near": {}}
    with pytest.raises(SlotError) as e:
        slots.check_value(slot, "x" * 42, rendered=r)
    assert e.value.message == "Нужно не меньше 100 символов, сейчас 42"
    with pytest.raises(SlotError):
        slots.check_value(slot, "x" * 99 + " " * 50, rendered=r)  # пробелы по краям не считаются
    assert slots.check_value(slot, "x" * 100, rendered=r) == "x" * 100
    with pytest.raises(SlotError):
        slots.check_value(slot, 123, rendered=r)


def test_text_empty_only_optional():
    r = {"items": {}, "near": {}}
    req = {"name": "t", "type": "text", "prompt": "abc"}
    with pytest.raises(SlotError):
        slots.check_value(req, "   ", rendered=r)
    assert slots.check_value(req, "a", rendered=r) == "a"
    opt = {"name": "t", "type": "text", "prompt": "abc", "optional": True, "min_len": 20}
    assert slots.check_value(opt, "", rendered=r) == ""


def test_url(review_merge):
    slot = slot_of(review_merge, "merge_url")
    r = {"items": {}, "near": {}}
    assert slots.check_value(slot, "https://github.com/x/y/commit/1", rendered=r) == "https://github.com/x/y/commit/1"
    assert slots.check_value(slot, "http://a.b", rendered=r) == "http://a.b"
    for bad in ["ftp://x.y", "github.com/x", "https://", "https://a b", "http:// x", "", 5, "см. https://a.b"]:
        with pytest.raises(SlotError) as e:
            slots.check_value(slot, bad, rendered=r)
        assert e.value.message == "Нужна ссылка, начинающаяся с http:// или https://"


def test_choice_unknown_value(review_merge):
    slot = slot_of(review_merge, "decision")
    r = {"items": {}, "near": {}}
    assert slots.check_value(slot, "merged", rendered=r) == "merged"
    with pytest.raises(SlotError) as e:
        slots.check_value(slot, "maybe", rendered=r)
    assert "merged" in e.value.message
    with pytest.raises(SlotError):
        slots.check_value(slot, None, rendered=r)


def test_checklist_items_must_match(ui_test):
    rendered = slots.render(ui_test, ui_test["example_input"])
    slot = slot_of(ui_test, "steps")
    steps = ui_test["example_input"]["steps"]
    good = [{"item": s, "ok": i != 1} for i, s in enumerate(steps)]
    assert slots.check_value(slot, good, rendered=rendered) == good
    with pytest.raises(SlotError):
        slots.check_value(slot, good[:-1], rendered=rendered)  # не все пункты
    with pytest.raises(SlotError):
        slots.check_value(slot, list(reversed(good)), rendered=rendered)  # другой порядок
    with pytest.raises(SlotError):
        slots.check_value(slot, [dict(g, item="чужой") if i == 0 else g for i, g in enumerate(good)], rendered=rendered)
    with pytest.raises(SlotError):
        slots.check_value(slot, [dict(g, ok="yes") for g in good], rendered=rendered)  # ok не bool
    with pytest.raises(SlotError):
        slots.check_value(slot, "all", rendered=rendered)
    extra = [dict(g, junk=1) for g in good]
    assert slots.check_value(slot, extra, rendered=rendered) == good  # нормализация: только item, ok


# --- check_result ----------------------------------------------------------

def bad_result(tpl, rendered, result, **kw):
    with pytest.raises(HepError) as e:
        slots.check_result(tpl, rendered, result, **kw)
    assert e.value.code == "bad_result"
    return e.value


def test_check_result_ok_walk(walk):
    rendered = slots.render(walk, walk["example_input"])
    p = walk["example_input"]["place"]
    result = {
        "checkin": {"lat": p["lat"], "lon": p["lon"], "at": "t", "live": False},
        "photos": [photo(i) for i in range(3)],
        "impressions": "y" * 120,
    }
    out = slots.check_result(walk, rendered, result)
    assert list(out) == ["checkin", "photos", "impressions"]
    assert out["checkin"]["within"] is True and out["checkin"]["distance_m"] == 0


def test_check_result_ui_test_branches(ui_test):
    rendered = slots.render(ui_test, ui_test["example_input"])
    steps = [{"item": s, "ok": True} for s in ui_test["example_input"]["steps"]]
    ok_pass = {"steps": steps, "verdict": "pass"}
    out = slots.check_result(ui_test, rendered, ok_pass)
    assert out == ok_pass  # screenshots, comment необязательны
    ok_fail = {"steps": steps, "verdict": "fail", "notes": "n" * 25, "screenshots": [photo(1)]}
    assert slots.check_result(ui_test, rendered, ok_fail) == ok_fail


def test_check_result_rejects_inactive_slot(ui_test):
    rendered = slots.render(ui_test, ui_test["example_input"])
    steps = [{"item": s, "ok": True} for s in ui_test["example_input"]["steps"]]
    e = bad_result(ui_test, rendered, {"steps": steps, "verdict": "pass", "notes": "n" * 25})
    assert e.details == {"slot": "notes"}


def test_check_result_rejects_unknown_key(review_merge):
    rendered = slots.render(review_merge, review_merge["example_input"])
    e = bad_result(review_merge, rendered, {"decision": "merged", "merge_url": "https://a.b/c", "zzz": 1})
    assert e.details == {"slot": "zzz"}


def test_check_result_missing_required(review_merge):
    rendered = slots.render(review_merge, review_merge["example_input"])
    e = bad_result(review_merge, rendered, {})
    assert e.details == {"slot": "decision"}
    e = bad_result(review_merge, rendered, {"decision": "changes"})
    assert e.details == {"slot": "comments"}


def test_check_result_invalid_value_names_slot(review_merge):
    rendered = slots.render(review_merge, review_merge["example_input"])
    e = bad_result(review_merge, rendered, {"decision": "changes", "comments": "коротко"})
    assert e.details == {"slot": "comments"}
    assert "20" in e.message


def test_check_result_not_a_dict(review_merge):
    rendered = slots.render(review_merge, review_merge["example_input"])
    bad_result(review_merge, rendered, ["decision"])


def test_check_result_strict_location_and_lenient(walk):
    rendered = slots.render(walk, walk["example_input"])
    result = {
        "checkin": far_point(walk, 0.0288),
        "photos": [photo(i) for i in range(3)],
        "impressions": "y" * 120,
    }
    e = bad_result(walk, rendered, result)
    assert e.details == {"slot": "checkin"} and "км" in e.message
    out = slots.check_result(walk, rendered, result, lenient=True)
    assert out["checkin"]["within"] is False


# --- derive_evidence -------------------------------------------------------

def test_derive_evidence(walk, ui_test):
    assert slots.derive_evidence(walk["slots"]) == "L1"
    assert slots.derive_evidence(ui_test["slots"]) == "L0"
    assert slots.derive_evidence([{"name": "l", "type": "location", "prompt": "abc"}]) == "L0"
    assert slots.derive_evidence([{"name": "l", "type": "location", "prompt": "abc", "near": {"from": "p"}}]) == "L0"
    assert slots.derive_evidence([{"name": "l", "type": "location", "prompt": "abc",
                                    "near": {"from": "p", "strict": False}}]) == "L0"
    assert slots.derive_evidence([{"name": "l", "type": "location", "prompt": "abc",
                                    "near": {"from": "p", "strict": True}}]) == "L1"
    assert slots.derive_evidence([{"name": "t", "type": "text", "prompt": "abc",
                                    "near": {"strict": True}}]) == "L0"  # только location


def test_module_does_not_import_forbidden_modules():
    import ast
    src = Path(slots.__file__).read_text(encoding="utf-8")
    mods = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
            mods.update(f"{node.module}.{a.name}" for a in node.names)
    for bad in ("hep.store", "hep.core", "hep.bot", "hep.clock", "sqlite3", "urllib", "socket"):
        assert not any(m == bad or m.startswith(bad + ".") for m in mods), bad


# --- review round 1: валидация near ----------------------------------------

def _near_tpl(**near):
    return {"brief": "x", "slots": [{"name": "l", "type": "location", "prompt": "abc", "near": near}]}


def test_strict_near_without_radius_is_bad_input():
    with pytest.raises(HepError) as e:
        slots.render(_near_tpl(**{"from": "place", "strict": True}), {"place": {"lat": 0, "lon": 0}})
    assert e.value.code == "bad_input" and e.value.details == {"path": "place"}
    with pytest.raises(HepError) as e:
        slots.render(_near_tpl(lat=0.0, lon=0.0, strict=True), {})
    assert e.value.code == "bad_input"


def test_strict_near_radius_from_input_ok():
    out = slots.render(_near_tpl(**{"from": "place", "strict": True}), {"place": {"lat": 0, "lon": 0, "radius_m": 300}})
    assert out["near"]["l"]["radius_m"] == 300


def test_nonstrict_near_without_radius_allowed():
    tpl = _near_tpl(**{"from": "place"})
    rendered = slots.render(tpl, {"place": {"lat": 0, "lon": 0}})
    out = slots.check_value(tpl["slots"][0], {"lat": 1, "lon": 1, "at": "t", "live": False}, rendered=rendered)
    assert out["distance_m"] > 0


@pytest.mark.parametrize("place", [
    {"lat": "0", "lon": 0, "radius_m": 100},
    {"lat": 0, "lon": None, "radius_m": 100},
    {"lat": True, "lon": 0, "radius_m": 100},
    {"lat": 91, "lon": 0, "radius_m": 100},
    {"lat": 0, "lon": -181, "radius_m": 100},
    {"lat": float("nan"), "lon": 0, "radius_m": 100},
    {"lat": 0, "lon": 0, "radius_m": "500"},
    {"lat": 0, "lon": 0, "radius_m": True},
    {"lat": 0, "lon": 0, "radius_m": 0},
    {"lat": 0, "lon": 0, "radius_m": -5},
])
def test_near_input_types_validated(place):
    with pytest.raises(HepError) as e:
        slots.render(_near_tpl(**{"from": "place", "strict": True}), {"place": place})
    assert e.value.code == "bad_input" and e.value.details == {"path": "place"}


def test_near_template_radius_validated():
    with pytest.raises(HepError) as e:
        slots.render(_near_tpl(**{"from": "place", "radius_m": "5"}), {"place": {"lat": 0, "lon": 0}})
    assert e.value.code == "bad_input"
