"""T80: add_template и fork_template (core + MCP)."""
import pytest

from hep import core, store, templates
from hep.errors import HepError
import json

from hep.mcp_server import run_tool
from hep.mcp_tools import TOOLS, ToolCtx
from tests.helpers import hep_env, init_db, make_draft

AGENT = "claude-code"
WALK = "hep.demo/walk@0.0.1"


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg, HEP_AGENT_ID=AGENT)
    yield cfg, conn
    conn.close()


def inline(title="Проверка вывески", brief="Сходите по адресу и посмотрите на вывеску.", **extra):
    return {"title": title, "brief": brief, "slots": [
        {"type": "photo", "name": "photo", "prompt": "Сфотографируйте вывеску.", "min": 1, "max": 1}], **extra}


def add(world, template, **kw):
    cfg, conn = world
    return core.add_template(conn, agent_id=AGENT, template=template, cfg=cfg, **kw)


def fork(world, ref, changes, **kw):
    cfg, conn = world
    return core.fork_template(conn, agent_id=AGENT, ref=ref, changes=changes, cfg=cfg, **kw)


def rejected(code, fn, *a, **kw):
    with pytest.raises(HepError) as e:
        fn(*a, **kw)
    assert e.value.code == code
    return e.value


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def events_of(conn, kind):
    return conn.execute("SELECT COUNT(*) FROM events WHERE kind = ?", (kind,)).fetchone()[0]


# --- add_template -------------------------------------------------------------------------------

def test_add_template_creates_draft_without_task(world):
    _, conn = world
    out = add(world, inline())
    t = out["template"]
    assert (t["status"], t["screened"], t["created"]) == ("draft", False, True)
    assert t["ref"] == "p.demo/proverka-vyveski@0.0.1" and out["similar"] == []
    assert count(conn, "task") == 0
    rec = templates.get_version(conn, "p.demo/proverka-vyveski", "0.0.1")
    assert (rec["visibility"], rec["owner"], rec["created_by"]) == ("private", "demo", AGENT)
    assert events_of(conn, "template.created") == 1


def test_add_template_exact_duplicate_returns_existing(world):
    _, conn = world
    first = add(world, inline())["template"]["ref"]
    again = add(world, inline())
    assert again["template"]["ref"] == first and again["template"]["created"] is False
    assert count(conn, "template") == 4 and events_of(conn, "template.created") == 1


def test_add_template_returns_similar_without_force(world):
    _, conn = world
    add(world, inline())
    out = add(world, inline("Проверка вывески кафе", tags=["cafe"]))
    assert out["template"] is None and out["similar"][0]["ref"] == "p.demo/proverka-vyveski@0.0.1"
    assert set(out["similar"][0]) == {"ref", "score", "why"}
    assert count(conn, "template") == 4 and events_of(conn, "template.created") == 1
    forced = add(world, inline("Проверка вывески кафе", tags=["cafe"]), force=True)
    assert forced["template"]["created"] is True and count(conn, "template") == 5


def test_add_template_policy_errors_leave_nothing(world):
    cfg, conn = world
    rejected("template_rejected", add, world, inline(brief="Организуйте взлом замка."))
    rejected("bad_template", add, world, {"title": "x"})
    rejected("bad_input", add, world, "hep.demo/walk")
    rejected("risk_not_allowed", add, world, inline(brief="Зайдите в квартиру и осмотрите комнаты."))
    assert count(conn, "template") == 3 and events_of(conn, "template.created") == 0


def test_add_and_fork_need_drafts_and_mask(world):
    cfg, conn = world
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", "mnd_demo")
        store.doc_put(conn, "mandate", "mnd_demo", {**m, "allow_drafts": False})
    rejected("drafts_denied", add, world, inline())
    rejected("drafts_denied", fork, world, WALK, {"title": "Другая прогулка"})
    with store.tx(conn):
        store.doc_put(conn, "mandate", "mnd_demo", {**m, "templates": ["hep.*"]})
    rejected("template_denied", add, world, inline())
    assert count(conn, "template") == 3


# --- fork_template ------------------------------------------------------------------------------

def test_fork_own_next_version(world):
    _, conn = world
    own = add(world, inline())["template"]["ref"]
    out = fork(world, own, {"brief": "Сходите и проверьте вывеску ещё раз."})
    t = out["template"]
    assert t["ref"] == "p.demo/proverka-vyveski@0.0.2" and (t["status"], t["created"]) == ("draft", True)
    assert "parent" not in t
    assert templates.get_version(conn, "p.demo/proverka-vyveski", "0.0.2")["content"]["brief"].endswith("ещё раз.")
    again = fork(world, "p.demo/proverka-vyveski@0.0.1", {"title": "Проверка вывесок"})
    assert again["template"]["ref"] == "p.demo/proverka-vyveski@0.0.3"        # patch + 1 от максимальной версии
    assert [v["version"] for v in core.get_template(conn, agent_id=AGENT, ref="p.demo/proverka-vyveski")["versions"]] \
        == ["0.0.1", "0.0.2", "0.0.3"]


def test_fork_foreign_public_new_draft_with_parent(world):
    _, conn = world
    out = fork(world, WALK, {"title": "Прогулка по набережной"})
    t = out["template"]
    assert t["ref"] == "p.demo/progulka-po-naberezhnoy@0.0.1" and t["parent"] == WALK
    rec = templates.get_version(conn, "p.demo/progulka-po-naberezhnoy", "0.0.1")
    assert (rec["owner"], rec["parent"], rec["visibility"]) == ("demo", WALK, "private")
    assert core.get_template(conn, agent_id=AGENT, ref=t["ref"])["parent"] == WALK
    assert events_of(conn, "template.created") == 1


def test_fork_does_not_inherit_verified_rights(world):
    _, conn = world
    parent = templates.get_version(conn, "hep.dev/review_merge", "0.0.1")
    out = fork(world, "hep.dev/review_merge@0.0.1", {"title": "Ревью без мержа"})
    rec = templates.get_version(conn, *out["template"]["ref"].split("@"))
    assert (rec["status"], rec["screened"], rec["visibility"]) == ("draft", False, "private")
    assert rec["assessed"]["risk"] == "R1" and rec["assessed"]["skills"] == []
    assert "requires" not in rec["content"] and rec["content"]["reward"]["max"] == 100
    assert parent["assessed"]["skills"] and parent["status"] == "verified"


def test_fork_keeps_parent_prohibitions(world):
    _, conn = world
    parent = templates.get_version(conn, "hep.demo/walk", "0.0.1")["content"]["safety"]["prohibited"]
    assert parent
    out = fork(world, WALK, {"title": "Прогулка по набережной"})
    rec = templates.get_version(conn, *out["template"]["ref"].split("@"))
    assert rec["content"]["safety"]["prohibited"] == parent
    own = fork(world, out["template"]["ref"], {"title": "Прогулка по набережной вечером"})
    assert templates.get_version(conn, *own["template"]["ref"].split("@"))["content"]["safety"]["prohibited"] == parent


def test_fork_private_foreign_not_found(world):
    _, conn = world
    other = make_draft(conn, inline=inline("Чужой черновик"), principal_id="other")
    rejected("template_not_found", fork, world, other["ref"], {"title": "Мой черновик"})
    rejected("template_not_found", fork, world, "p.demo/net-takogo@0.0.1", {"title": "Мой черновик"})


def test_fork_blocked_and_bad_changes(world):
    _, conn = world
    bad = make_draft(conn, inline=inline("Заблокированный"), status="blocked", blocked_reason="нельзя")
    rejected("template_blocked", fork, world, bad["ref"], {"title": "Другой"})
    own = add(world, inline())["template"]["ref"]
    rejected("bad_input", fork, world, own, {})
    rejected("bad_input", fork, world, own, {"title": "Проверка вывески"})          # ничего не изменилось
    rejected("bad_template", fork, world, own, {"bogus": 1})
    rejected("bad_template", fork, world, own, {"slots": []})
    rejected("bad_template", fork, world, own, {"brief": None})                     # обязательное поле
    rejected("template_rejected", fork, world, own, {"brief": "Организуйте взлом замка."})
    assert count(conn, "template_version") == 5


def test_fork_null_removes_optional_field(world):
    _, conn = world
    own = add(world, inline(tags=["cafe"]))["template"]["ref"]
    t = fork(world, own, {"tags": None})["template"]["ref"]
    assert "tags" not in templates.get_version(conn, *t.split("@"))["content"]


# --- MCP ----------------------------------------------------------------------------------------

def call(world, name, **args):
    cfg, _ = world
    r = run_tool({t.name: t for t in TOOLS}, name, args, ToolCtx(agent_id=AGENT, cfg=cfg))
    return json.loads(r.content[0].text), [], bool(r.is_error)


def test_mcp_add_and_fork(world):
    cfg, _ = world
    data, _, is_error = call(world, "add_template", template=inline())
    assert not is_error and data["template"]["created"] is True
    data, _, is_error = call(world, "fork_template", ref=data["template"]["ref"], changes={"title": "Проверка вывесок"})
    assert not is_error and data["template"]["ref"].endswith("@0.0.2")
    data, _, is_error = call(world, "add_template", template=inline("Проверка вывески кофейни"))
    assert not is_error and data["template"] is None and data["similar"]
    data, _, is_error = call(world, "add_template", template=inline("Проверка вывески кофейни"), force=True)
    assert not is_error and data["template"]["created"] is True
    for args in ({"template": inline(), "bogus": 1}, {"template": inline(), "force": "yes"}, {}):
        data, _, is_error = call(world, "add_template", **args)
        assert is_error and data["error"] == "bad_input"
    data, _, is_error = call(world, "fork_template", ref=WALK)
    assert is_error and data["error"] == "bad_input"
