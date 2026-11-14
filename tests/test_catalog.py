"""Тесты каталога шаблонов (T32): find_templates / get_template / статистика / describe."""
import pytest

from datetime import timedelta

from hep import clock, core, store, templates
from hep.errors import HepError
from tests.helpers import hep_env, init_db, make_draft, make_task

WALK = "hep.demo/walk@0.0.1"
REVIEW = "hep.dev/review_merge@0.0.1"
UI = "hep.dev/ui_test@0.0.1"

CATALOG_KEYS = {"ref", "title", "description", "tags", "status", "own", "reward", "risk", "evidence", "skills",
                "slots", "stats", "example"}
STATS_KEYS = {"tasks", "accepted_explicit_pct", "accepted_auto_pct", "disputed_pct"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    yield conn
    conn.close()


def inline(title, slot_types=("text",), **extra):
    slots = [{"type": t, "name": f"s{i}", "prompt": "Сделайте и сообщите результат."}
             for i, t in enumerate(slot_types)]
    return {"title": title, "brief": "Сделайте дело и опишите результат.", "slots": slots, **extra}


def cat(conn, principal="demo", **kw):
    with store.tx(conn):
        return templates.catalog(conn, principal, **kw)


def refs(items):
    return [i["ref"] for i in items]


def test_find_templates_default_three_starters(env):
    items = core.find_templates(env, agent_id="claude-code")
    assert sorted(refs(items)) == sorted([WALK, REVIEW, UI])
    for it in items:
        assert set(it) == CATALOG_KEYS            # компактный вид: без input_schema, content и т. п.
        assert it["status"] == "verified" and it["own"] is False
        assert it["example"]["template"] == it["ref"]
        assert it["example"]["input"]
        assert set(it["stats"]) == STATS_KEYS
    walk = next(i for i in items if i["ref"] == WALK)
    assert walk["slots"] == ["location", "photo", "text"]
    assert walk["reward"] == {"model": "fixed", "amount": 100}
    assert walk["risk"] == "R1" and walk["evidence"] == "L1" and walk["skills"] == []
    assert walk["tags"][0] == "прогулка"
    review = next(i for i in items if i["ref"] == REVIEW)
    assert review["skills"] == ["dev.review"] and review["evidence"] == "L0"
    assert review["stats"] == {"tasks": 0, "accepted_explicit_pct": 0, "accepted_auto_pct": 0, "disputed_pct": 0}


def test_example_without_example_input(env):
    d = make_draft(env, inline=inline("Без примера"))
    item = next(i for i in cat(env) if i["ref"] == d["ref"])
    assert item["example"] == {"template": d["ref"]}
    assert item["own"] is True and item["status"] == "draft"


def test_find_templates_checks_mandate_first(env):
    with pytest.raises(HepError) as ei:
        core.find_templates(env, agent_id="claude-code", mandate_id="mnd_nope")
    assert ei.value.code == "no_mandate"
    with pytest.raises(HepError) as ei:
        core.get_template(env, agent_id="claude-code", ref=WALK, mandate_id="mnd_nope")
    assert ei.value.code == "no_mandate"


def test_foreign_private_draft_hidden_and_not_found(env):
    d = make_draft(env, inline=inline("Чужой черновик"), principal_id="other")
    assert d["ref"] not in refs(cat(env, "demo", status=["verified", "draft", "deprecated"]))
    assert d["ref"] in refs(cat(env, "other"))
    for ref in (d["ref"], d["id"]):
        with pytest.raises(HepError) as ei:
            core.get_template(env, agent_id="claude-code", ref=ref)
        assert ei.value.code == "template_not_found"
    with pytest.raises(HepError) as ei:
        with store.tx(env):
            templates.describe(env, d["ref"], "demo")
    assert ei.value.code == "template_not_found"
    # владелец видит свой
    with store.tx(env):
        assert templates.describe(env, d["ref"], "other")["own"] is True


def test_blocked_never_listed(env):
    d = make_draft(env, inline=inline("Заблокированный"), status="blocked", blocked_reason="нельзя")
    assert d["ref"] not in refs(cat(env, "demo", status=["verified", "draft", "deprecated", "blocked"]))
    mine = make_draft(env, inline=inline("Мой заблокированный"), principal_id="demo", status="blocked",
                      blocked_reason="нельзя")
    assert mine["ref"] not in refs(cat(env, "demo", own_only=True, status=["blocked", "draft"]))


def test_filters_tags_slot_types_own_only(env):
    mine = make_draft(env, inline=inline("Фото-задача", ("photo", "text"), tags=["еда", "фото"]))
    other_tags = make_draft(env, inline=inline("Только еда", ("text",), tags=["еда"]))
    foreign = make_draft(env, inline=inline("Чужая", ("photo",), tags=["еда", "фото"]), principal_id="other")
    # tags — все указанные
    assert set(refs(cat(env, tags=["еда"]))) == {mine["ref"], other_tags["ref"]}
    assert refs(cat(env, tags=["еда", "фото"])) == [mine["ref"]]
    assert cat(env, tags=["нет-такого"]) == []
    # slot_types — все указанные типы среди слотов
    assert set(refs(cat(env, slot_types=["photo"]))) == {WALK, UI, mine["ref"]}
    assert set(refs(cat(env, slot_types=["photo", "location"]))) == {WALK}
    assert foreign["ref"] not in refs(cat(env, slot_types=["photo"]))
    # own_only
    assert set(refs(cat(env, own_only=True))) == {mine["ref"], other_tags["ref"]}
    assert refs(cat(env, "other", own_only=True)) == [foreign["ref"]]
    # status по умолчанию verified+draft; deprecated нужно просить
    with store.tx(env):
        templates.set_status(env, REVIEW.split("@")[0], "0.0.1", status="deprecated")
    assert REVIEW not in refs(cat(env))
    assert REVIEW in refs(cat(env, status=["deprecated"]))
    assert refs(cat(env, status=["deprecated"])) == [REVIEW]


def test_limit_default_and_cap(env):
    for i in range(3):
        make_draft(env, inline=inline(f"Задача {i}"))
    assert len(cat(env)) == 6
    assert len(cat(env, limit=2)) == 2
    assert len(cat(env, limit=1000)) == 6
    for i in range(3, 110):
        make_draft(env, inline=inline(f"Задача {i}"))
    assert len(cat(env, limit=1000)) == 100
    assert len(cat(env)) == 50


def test_order_verified_before_draft_then_by_tasks(env):
    a = make_draft(env, inline=inline("Альфа"))
    b = make_draft(env, inline=inline("Бета"))
    c = make_draft(env, inline=inline("Гамма"))
    for ref, n in ((UI, 2), (WALK, 1), (b["ref"], 3)):
        for _ in range(n):
            make_task(env, template_ref=ref, state="pending")
    got = refs(cat(env))
    # verified: ui (2), walk (1), review (0); draft: бета (3), затем по id: альфа, гамма
    assert got == [UI, WALK, REVIEW, b["ref"], a["ref"], c["ref"]]


def test_one_row_per_template_latest_visible_version(env):
    d = make_draft(env, inline=inline("Версии"))
    # вторая версия того же шаблона: draft 0.0.2
    content = dict(d["content"], version="0.0.2")
    with store.tx(env):
        templates.insert_version(env, content, status="draft", visibility="private", owner="demo",
                                 created_by="test-agent", assessed=d["assessed"], content_hash="h2")
    items = [i for i in cat(env) if i["ref"].startswith(d["id"])]
    assert [i["ref"] for i in items] == [f"{d['id']}@0.0.2"]
    # verified-версия выше draft: 0.0.1 становится verified → выбирается она
    with store.tx(env):
        templates.set_status(env, d["id"], "0.0.1", status="verified", visibility="public")
    items = [i for i in cat(env) if i["ref"].startswith(d["id"])]
    assert [i["ref"] for i in items] == [f"{d['id']}@0.0.1"]


def _settled(conn, decided_by, extra_history=()):
    history = [{"state": "settled", "at": "2026-11-13T09:00:00+00:00", "actor": "x", "note": ""}]
    history[0:0] = list(extra_history)
    return make_task(conn, template_ref=WALK, state="settled", decided_by=decided_by, history=history)


def test_stats_explicit_vs_auto(env):
    _settled(env, "agent")
    _settled(env, "principal")
    _settled(env, "auto")
    with store.tx(env):
        s = templates.stats(env, "hep.demo/walk", "0.0.1")
        item = next(i for i in templates.catalog(env, "demo") if i["ref"] == WALK)
    assert s["tasks"] == 3
    assert s["accepted_explicit_pct"] == 67
    assert s["accepted_auto_pct"] == 33
    assert s["disputed_pct"] == 0
    assert item["stats"] == {k: s[k] for k in STATS_KEYS}


def test_stats_dispatcher_counts_explicit_and_other_states_not_accepted(env):
    _settled(env, "dispatcher")
    make_task(env, template_ref=WALK, state="pending")
    make_task(env, template_ref=WALK, state="refunded", decided_by="dispatcher")   # не settled
    with store.tx(env):
        s = templates.stats(env, "hep.demo/walk", "0.0.1")
    assert s["tasks"] == 3
    assert s["accepted_explicit_pct"] == 33 and s["accepted_auto_pct"] == 0


def test_stats_disputed_median_and_reward(env):
    t0 = clock.now()
    iso = clock.iso

    def hist(*pairs):
        return [{"state": st, "at": iso(t0 + timedelta(minutes=m)), "actor": "x", "note": ""} for st, m in pairs]

    for take_min, reward, disputed in ((10, 100, True), (20, 100, False), (60, 130, False)):
        pairs = [("offered", 0), ("accepted", take_min), ("submitted", take_min + 5)]
        if disputed:
            pairs.append(("disputed", take_min + 6))
        pairs.append(("settled", take_min + 7))
        make_task(env, template_ref=WALK, state="settled", decided_by="agent", reward=reward,
                  offered_at=iso(t0), history=hist(*pairs))
    make_task(env, template_ref=WALK, state="pending")    # не брали: в медиану не входит
    with store.tx(env):
        s = templates.stats(env, "hep.demo/walk", "0.0.1")
    assert s["tasks"] == 4
    assert s["disputed_pct"] == 25
    assert s["median_take_minutes"] == 20
    assert s["avg_reward"] == 107.5       # (100 + 100 + 130 + 100) / 4: награда задачи по умолчанию — цена шаблона
    assert s["accepted_explicit_pct"] == 75
    # нет задач — нули, медианы нет
    with store.tx(env):
        z = templates.stats(env, "hep.dev/ui_test", "0.0.1")
    assert z == {"tasks": 0, "accepted_explicit_pct": 0, "accepted_auto_pct": 0, "disputed_pct": 0,
                 "median_take_minutes": None, "avg_reward": 0}


def test_stats_is_per_version(env):
    d = make_draft(env, inline=inline("Версии статистики"))
    make_task(env, template_ref=d["ref"], state="pending")
    with store.tx(env):
        assert templates.stats(env, d["id"], "0.0.1")["tasks"] == 1
        assert templates.stats(env, d["id"], "0.0.2")["tasks"] == 0


def test_describe_versions(env):
    d = make_draft(env, inline=inline("Описание"), screened=True)
    content2 = dict(d["content"], version="0.0.2")
    with store.tx(env):
        templates.insert_version(env, content2, status="draft", visibility="private", owner="demo",
                                 created_by="test-agent", assessed=d["assessed"], content_hash="h2")
        templates.set_status(env, d["id"], "0.0.1", status="deprecated", successor=f"{d['id']}@0.0.2")
        info = templates.describe(env, d["id"], "demo")                    # без версии: последняя доступная
        exact = templates.describe(env, f"{d['id']}@0.0.1", "demo")
        walk = templates.describe(env, "hep.demo/walk", "demo")
    assert info["ref"] == f"{d['id']}@0.0.2" and info["status"] == "draft"
    assert info["versions"] == [{"version": "0.0.1", "status": "deprecated"},
                                {"version": "0.0.2", "status": "draft"}]
    assert exact["status"] == "deprecated" and exact["successor"] == f"{d['id']}@0.0.2"
    assert exact["content"] == d["content"]
    for k in ("status", "screened", "blocked_reason", "visibility", "own", "parent", "successor", "assessed",
              "stats", "versions", "content"):
        assert k in info
    assert exact["screened"] is True and exact["own"] is True and exact["visibility"] == "private"
    assert exact["stats"]["tasks"] == 0 and "median_take_minutes" in exact["stats"]
    assert walk["own"] is False and walk["status"] == "verified" and walk["assessed"]["risk"] == "R1"
    assert walk["versions"] == [{"version": "0.0.1", "status": "verified"}]
    # чужой принципал: версия приватная — невидима
    with pytest.raises(HepError) as ei:
        with store.tx(env):
            templates.describe(env, d["id"], "other")
    assert ei.value.code == "template_not_found"


def test_describe_hides_foreign_versions_of_shared_id(env):
    """Список версий содержит только видимые принципалу."""
    d = make_draft(env, inline=inline("Общий id"))
    with store.tx(env):
        templates.set_status(env, d["id"], "0.0.1", status="verified", visibility="public")
        templates.insert_version(env, dict(d["content"], version="0.0.2"), status="draft", visibility="private",
                                 owner="demo", created_by="test-agent", assessed=d["assessed"], content_hash="h2")
        other = templates.describe(env, d["id"], "other")
        mine = templates.describe(env, d["id"], "demo")
    assert other["versions"] == [{"version": "0.0.1", "status": "verified"}] and other["own"] is False
    assert [v["version"] for v in mine["versions"]] == ["0.0.1", "0.0.2"]


def test_get_template_facade(env):
    out = core.get_template(env, agent_id="claude-code", ref="hep.demo/walk")
    assert out["ref"] == WALK and out["content"]["id"] == "hep.demo/walk"
    assert out["versions"] == [{"version": "0.0.1", "status": "verified"}]
    with pytest.raises(HepError) as ei:
        core.get_template(env, agent_id="claude-code", ref="hep.demo/nope")
    assert ei.value.code == "template_not_found"
