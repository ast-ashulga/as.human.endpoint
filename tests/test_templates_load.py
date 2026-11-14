"""Тесты hep/templates.py (T04): проверка содержимого, загрузка стартовых, ссылки, статусы."""
import copy
import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from hep import templates
from hep.errors import HepError

ROOT = Path(__file__).resolve().parent.parent
STARTERS = ROOT / "spec" / "templates"


def load_yaml(name):
    return yaml.safe_load((STARTERS / name).read_text(encoding="utf-8"))


@pytest.fixture
def walk():
    return load_yaml("walk.yaml")


@pytest.fixture
def review():
    return load_yaml("review_merge.yaml")


def bad(content, **kw):
    with pytest.raises(HepError) as ei:
        templates.validate_content(content, **kw)
    assert ei.value.code == "bad_template"
    return ei.value


def make(conn, content, *, status="verified", visibility="public", owner="platform", created_by=None):
    return templates.insert_version(
        conn, content, status=status, visibility=visibility, owner=owner, created_by=created_by,
        assessed=templates.assess_verified(content), content_hash=templates.content_hash(content),
    )


def variant(base, version, **over):
    c = copy.deepcopy(base)
    c["version"] = version
    c.update(over)
    return c


def count(conn, table="template_version"):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# --- validate_content: схема -------------------------------------------------

def test_starters_validate():
    for p in sorted(STARTERS.glob("*.yaml")):
        templates.validate_content(yaml.safe_load(p.read_text(encoding="utf-8")))


def test_bad_slot_type_has_path(walk):
    walk["slots"][0]["type"] = "video"
    e = bad(walk)
    assert e.details["path"] == "/slots/0/type"
    assert "schema" in e.details
    json.dumps(e.details)  # сериализуется


def test_non_dict_content():
    assert bad([1, 2]).details["path"] == "/"


def test_inline_schema_accepts_inline_example():
    inline = yaml.safe_load((ROOT / "spec" / "examples" / "inline-template.yaml").read_text(encoding="utf-8"))["template"]
    templates.validate_content(inline, inline=True)


def test_inline_schema_rejects_risk_fields():
    inline = {
        "title": "Оценка капучино", "brief": "Зайдите в кофейню и оцените капучино.",
        "slots": [{"name": "t", "type": "text", "prompt": "Напишите вкус"}],
        "safety": {"risk_class": "R0", "executor_may_abort": True},
    }
    templates.validate_content({k: v for k, v in inline.items() if k != "safety"}, inline=True)
    e = bad(inline, inline=True)
    assert "safety" in e.message or e.details["path"] in ("/", "/safety")


def test_full_schema_rejects_inline_without_required(walk):
    del walk["safety"]
    bad(walk)


# --- validate_content: семантика ---------------------------------------------

def test_duplicate_slot_names(walk):
    walk["slots"][1]["name"] = "checkin"
    assert bad(walk).details["path"] == "/slots/1/name"


def test_when_must_reference_earlier_choice(review):
    # ссылка на более поздний choice
    r = copy.deepcopy(review)
    r["slots"][0]["when"] = {"late": "x"}
    r["slots"].append({"name": "late", "type": "choice", "prompt": "Поздний выбор?",
                       "options": [{"value": "x", "label": "X"}, {"value": "y", "label": "Y"}]})
    assert bad(r).details["path"] == "/slots/0/when"
    # ссылка на text, а не choice
    r = copy.deepcopy(review)
    r["slots"].insert(0, {"name": "note", "type": "text", "prompt": "Заметка"})
    r["slots"][2]["when"] = {"note": "merged"}
    assert bad(r).details["path"] == "/slots/2/when"
    # несуществующее value
    r = copy.deepcopy(review)
    r["slots"][1]["when"] = {"decision": "nope"}
    assert bad(r).details["path"] == "/slots/1/when"
    # слот ссылается на самого себя
    r = copy.deepcopy(review)
    r["slots"][1]["when"] = {"merge_url": "x"}
    assert bad(r).details["path"] == "/slots/1/when"


def test_when_valid_passes(review):
    templates.validate_content(review)


def test_photo_min_gt_max(walk):
    walk["slots"][1]["min"], walk["slots"][1]["max"] = 5, 3
    assert bad(walk).details["path"] == "/slots/1"


def test_sla_over_48h(walk):
    walk["sla"] = {"accept_within": "PT24H", "complete_within": "PT24H", "review_within": "PT1H"}
    assert bad(walk).details["path"] == "/sla"


def test_sla_exactly_48h_ok(walk):
    walk["sla"] = {"accept_within": "PT24H", "complete_within": "PT24H", "review_within": "PT0S"}
    templates.validate_content(walk)


def test_sla_unparseable_duration(walk):
    walk["sla"]["accept_within"] = "P"
    assert bad(walk).details["path"] == "/sla"


def test_inline_sla_over_48h():
    inline = {"title": "Проверка", "brief": "Сделайте что-нибудь полезное.",
              "slots": [{"name": "t", "type": "text", "prompt": "Ответ"}],
              "sla": {"accept_within": "P2D", "complete_within": "PT1H", "review_within": "PT1H"}}
    assert bad(inline, inline=True).details["path"] == "/sla"


def test_reward_range_order(walk):
    walk["reward"] = {"currency": "HAT", "model": "range", "min": 10, "max": 50, "default": 60}
    assert bad(walk).details["path"] == "/reward"
    walk["reward"] = {"currency": "HAT", "model": "range", "min": 10, "max": 5, "default": 7}
    assert bad(walk).details["path"] == "/reward"
    walk["reward"] = {"currency": "HAT", "model": "range", "min": 10, "max": 50, "default": 10}
    templates.validate_content(walk)


def test_literal_near_requires_lat_lon(walk):
    walk["slots"][0]["near"] = {"lat": 41.6, "radius_m": 100}
    assert bad(walk).details["path"] == "/slots/0/near"
    walk["slots"][0]["near"] = {"radius_m": 100}
    assert bad(walk).details["path"] == "/slots/0/near"
    walk["slots"][0]["near"] = {"lat": 95, "lon": 10, "radius_m": 100}
    assert bad(walk).details["path"] == "/slots/0/near"
    walk["slots"][0]["near"] = {"lat": 41.6, "lon": 41.6, "radius_m": 100, "strict": True}
    templates.validate_content(walk)


def test_near_from_and_literal_exclusive(walk):
    walk["slots"][0]["near"] = {"from": "place", "lat": 1, "lon": 2, "radius_m": 100}
    assert bad(walk).details["path"] == "/slots/0/near"


def test_empty_near_rejected(walk):
    walk["slots"][0]["near"] = {}
    assert bad(walk).details["path"] == "/slots/0/near"


def test_strict_near_needs_radius_source(walk):
    walk["slots"][0]["near"] = {"lat": 41.6, "lon": 41.6, "strict": True}
    assert bad(walk).details["path"] == "/slots/0/near"
    # from + input_schema без radius_m в объекте и без radius в слоте
    walk["slots"][0]["near"] = {"from": "place", "strict": True}
    del walk["input_schema"]["properties"]["place"]["properties"]["radius_m"]
    assert bad(walk).details["path"] == "/slots/0/near"
    # radius в слоте решает
    walk["slots"][0]["near"] = {"from": "place", "strict": True, "radius_m": 500}
    templates.validate_content(walk)


def test_strict_near_from_with_radius_in_input_schema_ok(walk):
    walk["slots"][0]["near"] = {"from": "place", "strict": True}
    templates.validate_content(walk)  # radius_m есть в input_schema.place


def test_non_strict_near_without_radius_ok(walk):
    walk["slots"][0]["near"] = {"lat": 41.6, "lon": 41.6}
    templates.validate_content(walk)


def test_invalid_input_schema(walk):
    walk["input_schema"]["properties"]["place"]["type"] = "nonsense"
    assert bad(walk).details["path"] == "/input_schema"


# --- content_hash, assess_verified -------------------------------------------

def test_content_hash_stable_key_order(walk):
    shuffled = dict(reversed(list(walk.items())))
    shuffled["slots"] = [dict(reversed(list(s.items()))) for s in walk["slots"]]
    h = templates.content_hash(walk)
    assert h == templates.content_hash(shuffled)
    assert len(h) == 64 and int(h, 16) >= 0
    walk["title"] += "!"
    assert templates.content_hash(walk) != h


def test_assess_verified(walk, review):
    a = templates.assess_verified(walk)
    assert a == {"risk": "R1", "evidence": "L1", "skills": walk.get("requires", {}).get("skills", []),
                 "reward": walk["reward"]}
    assert templates.assess_verified(review) == {"risk": "R0", "evidence": "L0", "skills": ["dev.review"],
                                                  "reward": review["reward"]}
    nr = copy.deepcopy(walk)
    nr.pop("requires", None)
    assert templates.assess_verified(nr)["skills"] == []


# --- load_starters ------------------------------------------------------------

def test_load_starters_three_verified_public(conn):
    refs = templates.load_starters(conn)
    assert sorted(refs) == sorted(["hep.demo/walk@0.0.1", "hep.dev/ui_test@0.0.1", "hep.dev/review_merge@0.0.1"])
    rows = conn.execute("SELECT status, visibility, screened FROM template_version").fetchall()
    assert len(rows) == 3
    assert {(r["status"], r["visibility"], r["screened"]) for r in rows} == {("verified", "public", 0)}
    owners = {r["owner"] for r in conn.execute("SELECT owner FROM template")}
    assert owners == {"platform"}
    again = templates.load_starters(conn)
    assert sorted(again) == sorted(refs)
    assert count(conn) == 3 and count(conn, "template") == 3


def test_load_starters_record_content(conn, walk):
    templates.load_starters(conn)
    rec = templates.get_version(conn, "hep.demo/walk", "0.0.1")
    assert rec["content"] == walk
    assert rec["content_hash"] == templates.content_hash(walk)
    assert rec["assessed"] == templates.assess_verified(walk)
    assert rec["owner"] == "platform" and rec["ref"] == "hep.demo/walk@0.0.1"
    assert rec["screened"] is False


def test_starter_short_description_rejected(conn, tmp_path):
    c = load_yaml("review_merge.yaml")
    c["description"] = "x" * 20
    (tmp_path / "short.yaml").write_text(yaml.safe_dump(c, allow_unicode=True), encoding="utf-8")
    with pytest.raises(HepError) as ei:
        templates.load_starters(conn, tmp_path)
    assert ei.value.code == "bad_template"
    assert count(conn) == 0


def test_starter_missing_description_rejected(conn, tmp_path):
    c = load_yaml("review_merge.yaml")
    del c["description"]
    (tmp_path / "nodesc.yaml").write_text(yaml.safe_dump(c, allow_unicode=True), encoding="utf-8")
    with pytest.raises(HepError) as ei:
        templates.load_starters(conn, tmp_path)
    assert ei.value.code == "bad_template"


def test_starter_invalid_yaml_rejected(conn, tmp_path):
    (tmp_path / "broken.yaml").write_text("a: [unclosed", encoding="utf-8")
    with pytest.raises(HepError) as ei:
        templates.load_starters(conn, tmp_path)
    assert ei.value.code == "bad_template"


def test_load_starters_all_or_nothing(conn, tmp_path):
    shutil.copy(STARTERS / "walk.yaml", tmp_path / "a_walk.yaml")
    c = load_yaml("review_merge.yaml")
    c["description"] = "коротко"
    (tmp_path / "z_bad.yaml").write_text(yaml.safe_dump(c, allow_unicode=True), encoding="utf-8")
    with pytest.raises(HepError):
        templates.load_starters(conn, tmp_path)
    assert count(conn) == 0


# --- insert_version, get_version, set_status ---------------------------------

def test_insert_version_creates_template_once(conn, walk):
    rec = templates.insert_version(
        conn, walk, status="draft", visibility="private", owner="demo", created_by="agent-1",
        assessed={"risk": "R1", "evidence": "L1", "skills": [], "reward": walk["reward"]},
        content_hash="h1", screened=True)
    assert rec["status"] == "draft" and rec["visibility"] == "private" and rec["screened"] is True
    assert rec["owner"] == "demo" and rec["created_by"] == "agent-1" and rec["parent"] is None
    assert rec["content_hash"] == "h1" and rec["blocked_reason"] is None and rec["successor"] is None
    make(conn, variant(walk, "0.0.2"), owner="demo")
    assert count(conn, "template") == 1 and count(conn) == 2


def test_get_version_missing(conn):
    assert templates.get_version(conn, "hep.demo/walk", "9.9.9") is None


def test_set_status(conn, walk):
    make(conn, walk, status="draft", visibility="private", owner="demo")
    templates.set_status(conn, "hep.demo/walk", "0.0.1", status="blocked", blocked_reason="спам", screened=True)
    rec = templates.get_version(conn, "hep.demo/walk", "0.0.1")
    assert (rec["status"], rec["blocked_reason"], rec["screened"]) == ("blocked", "спам", True)
    templates.set_status(conn, "hep.demo/walk", "0.0.1", status="deprecated", successor="hep.demo/walk@0.0.2",
                         visibility="public")
    rec = templates.get_version(conn, "hep.demo/walk", "0.0.1")
    assert rec["status"] == "deprecated" and rec["successor"] == "hep.demo/walk@0.0.2"
    assert rec["visibility"] == "public"


def test_set_status_updates_updated_at(conn, walk, frozen_clock):
    make(conn, walk, status="draft", visibility="private", owner="demo")
    frozen_clock.advance(timedelta(hours=1))
    templates.set_status(conn, "hep.demo/walk", "0.0.1", status="verified")
    row = conn.execute("SELECT created_at, updated_at FROM template_version").fetchone()
    assert row["updated_at"] == "2026-11-13T10:00:00+00:00"
    assert row["created_at"] == "2026-11-13T09:00:00+00:00"


def test_set_status_rejects_unknown_and_missing(conn, walk):
    make(conn, walk)
    with pytest.raises(ValueError):
        templates.set_status(conn, "hep.demo/walk", "0.0.1", content="x")
    with pytest.raises(HepError) as ei:
        templates.set_status(conn, "hep.demo/walk", "0.0.7", status="blocked")
    assert ei.value.code == "template_not_found"


# --- parse_ref, visible_to ---------------------------------------------------

def test_parse_ref():
    assert templates.parse_ref("hep.demo/walk@0.0.1") == ("hep.demo/walk", "0.0.1")
    assert templates.parse_ref("hep.demo/walk") == ("hep.demo/walk", None)
    assert templates.parse_ref("p.demo/ocenka-kapuchino@1.12.3") == ("p.demo/ocenka-kapuchino", "1.12.3")
    for badref in ["", "walk", "hep.demo/walk@1.0", "hep.demo/walk@", "HEP/walk", "a/b/c", None, 5]:
        with pytest.raises(HepError) as ei:
            templates.parse_ref(badref)
        assert ei.value.code == "template_not_found"


def test_visible_to():
    r = dict(owner="demo", visibility="public", status="verified")
    assert templates.visible_to(r, "other")
    assert templates.visible_to({**r, "status": "deprecated"}, "other")
    assert not templates.visible_to({**r, "status": "draft"}, "other")
    assert not templates.visible_to({**r, "status": "blocked"}, "other")
    assert not templates.visible_to({**r, "visibility": "private"}, "other")
    assert templates.visible_to({**r, "visibility": "private", "status": "draft"}, "demo")
    assert templates.visible_to({**r, "status": "blocked"}, "demo")


# --- resolve ------------------------------------------------------------------

def test_resolve_exact_and_latest(conn, walk):
    make(conn, walk, owner="demo", visibility="private")
    make(conn, variant(walk, "0.0.2"), status="draft", visibility="private", owner="demo")
    # без версии: verified 0.0.1 выше draft 0.0.2
    assert templates.resolve(conn, "hep.demo/walk", "demo")["version"] == "0.0.1"
    # точная версия
    rec = templates.resolve(conn, "hep.demo/walk@0.0.2", "demo")
    assert rec["version"] == "0.0.2" and rec["ref"] == "hep.demo/walk@0.0.2"
    assert rec["content"]["version"] == "0.0.2"


def test_resolve_semver_not_lexicographic(conn, walk):
    make(conn, variant(walk, "0.0.9"))
    make(conn, variant(walk, "0.0.10"))
    assert templates.resolve(conn, "hep.demo/walk", "anyone")["version"] == "0.0.10"


def test_resolve_draft_over_deprecated_only_among_visible(conn, walk):
    make(conn, variant(walk, "0.0.1"), status="deprecated", owner="demo")
    make(conn, variant(walk, "0.0.2"), status="draft", visibility="private", owner="demo")
    assert templates.resolve(conn, "hep.demo/walk", "demo")["version"] == "0.0.2"
    # чужому чужой draft невидим: остаётся deprecated → ошибка преемника
    with pytest.raises(HepError) as ei:
        templates.resolve(conn, "hep.demo/walk", "other")
    assert ei.value.code == "template_deprecated"


def test_resolve_private_foreign_not_found(conn, walk):
    make(conn, walk, status="draft", visibility="private", owner="demo")
    for ref in ("hep.demo/walk@0.0.1", "hep.demo/walk"):
        with pytest.raises(HepError) as ei:
            templates.resolve(conn, ref, "other")
        assert ei.value.code == "template_not_found"
    assert templates.resolve(conn, "hep.demo/walk@0.0.1", "demo")["owner"] == "demo"


def test_resolve_public_draft_foreign_not_found(conn, walk):
    make(conn, walk, status="draft", visibility="public", owner="demo")
    with pytest.raises(HepError) as ei:
        templates.resolve(conn, "hep.demo/walk@0.0.1", "other")
    assert ei.value.code == "template_not_found"


def test_resolve_unknown(conn):
    for ref in ("hep.demo/nope", "hep.demo/nope@0.0.1"):
        with pytest.raises(HepError) as ei:
            templates.resolve(conn, ref, "demo")
        assert ei.value.code == "template_not_found"


def test_resolve_deprecated_and_blocked_codes(conn, walk):
    make(conn, walk, status="deprecated")
    templates.set_status(conn, "hep.demo/walk", "0.0.1", successor="hep.demo/walk@0.0.2")
    with pytest.raises(HepError) as ei:
        templates.resolve(conn, "hep.demo/walk@0.0.1", "demo")
    assert ei.value.code == "template_deprecated"
    assert ei.value.details == {"successor": "hep.demo/walk@0.0.2"}
    assert templates.resolve(conn, "hep.demo/walk@0.0.1", "demo", for_new_task=False)["status"] == "deprecated"

    # blocked — приватный черновик принципала demo (владелец — на уровне шаблона)
    make(conn, variant(walk, "0.0.1", id="p.demo/blk"), status="blocked", visibility="private", owner="demo")
    templates.set_status(conn, "p.demo/blk", "0.0.1", blocked_reason="нельзя")
    with pytest.raises(HepError) as ei:
        templates.resolve(conn, "p.demo/blk@0.0.1", "demo")
    assert ei.value.code == "template_blocked"
    assert ei.value.details == {"reason": "нельзя"}
    # чужому blocked-черновик не существует
    with pytest.raises(HepError) as ei:
        templates.resolve(conn, "p.demo/blk@0.0.1", "other")
    assert ei.value.code == "template_not_found"
    assert templates.resolve(conn, "p.demo/blk@0.0.1", "demo", for_new_task=False)["status"] == "blocked"


def test_resolve_latest_all_blocked_for_owner(conn, walk):
    make(conn, walk, status="blocked", visibility="private", owner="demo")
    with pytest.raises(HepError) as ei:
        templates.resolve(conn, "hep.demo/walk", "demo")
    assert ei.value.code == "template_blocked"



# --- T36: task_title (R69, R70), радиус walk (R71) ---------------------------

def test_starters_task_title_r70():
    titles = {name: load_yaml(f"{name}.yaml").get("task_title") for name in ("walk", "ui_test", "review_merge")}
    assert titles == {"walk": "Прогулка: {place.name}", "ui_test": "Проверка: {feature}", "review_merge": "{title}"}
    for name in ("walk", "ui_test", "review_merge"):
        assert load_yaml(f"{name}.yaml")["version"] == "0.0.1"      # R70: правка на месте


def test_task_title_schema_full_and_inline(walk):
    templates.validate_content(walk)
    no_title = {k: v for k, v in walk.items() if k != "task_title"}
    templates.validate_content(no_title)                             # поле необязательное
    for good in ("abc", "я" * 120):
        templates.validate_content({**walk, "task_title": good})
    for broken in ("ab", "я" * 121, 5):
        assert bad({**walk, "task_title": broken}).details["path"] == "/task_title"
    inline = {"title": "Оценка капучино", "brief": "Зайдите в кофейню и оцените капучино.",
              "slots": [{"name": "t", "type": "text", "prompt": "Напишите вкус"}]}
    templates.validate_content({**inline, "task_title": "Капучино: {cafe}"}, inline=True)
    bad({**inline, "task_title": "ab"}, inline=True)


def test_walk_checkin_radius_from_input_r71(walk):
    near = next(s for s in walk["slots"] if s["name"] == "checkin")["near"]
    assert near == {"from": "place", "strict": True}
    assert walk["input_schema"]["properties"]["place"]["properties"]["radius_m"]["default"] == 1000
