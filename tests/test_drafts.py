"""T30: описание на месте → приватный черновик (drafts.resolve_inline, slug, expand)."""
import copy

import pytest
import yaml

from hep import drafts, store, templates
from hep.errors import HepError
from hep.config import REPO_ROOT, Config

EXAMPLE = REPO_ROOT / "spec" / "examples" / "inline-template.yaml"


@pytest.fixture
def inline():
    return yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))["template"]


@pytest.fixture
def cfg(tmp_path):
    return Config(data_dir=tmp_path, dispatchers=("disp",), principal_tg=None)


@pytest.fixture
def conn(cfg):
    c = store.connect(cfg.db_path)
    try:
        yield c
    finally:
        c.close()


def resolve(conn, cfg, inline, principal="demo", agent="claude-code"):
    return drafts.resolve_inline(conn, principal_id=principal, agent_id=agent, inline=inline, cfg=cfg)


def simple(title="Проверка вывески", brief="Сходите по адресу и посмотрите на вывеску.", **extra):
    return {"title": title, "brief": brief,
            "slots": [{"name": "photo", "type": "photo", "prompt": "Сфотографируйте вывеску.", "min": 1, "max": 1}],
            **extra}


def strict_location():
    return {"name": "where", "type": "location", "prompt": "Отправьте геопозицию.",
            "near": {"lat": 55.75, "lon": 37.62, "radius_m": 100, "strict": True}}


def code_of(exc_info):
    return exc_info.value.code


# --- создание -----------------------------------------------------------------------------------

def test_inline_example_creates_ocenka_kapuchino(conn, cfg, inline):
    rec, created = resolve(conn, cfg, inline)
    assert created is True
    assert rec["ref"] == "p.demo/ocenka-kapuchino@0.0.1"
    assert rec["status"] == "draft"
    assert rec["visibility"] == "private"
    assert rec["owner"] == "demo"
    assert rec["created_by"] == "claude-code"
    assert rec["screened"] is False
    assert rec["blocked_reason"] is None
    assert rec["assessed"] == {
        "risk": "R1", "evidence": "L0", "skills": [],
        "reward": {"currency": "HAT", "model": "range", "min": 1, "max": 100, "default": 10},
    }
    c = rec["content"]
    assert c["reward"] == {"currency": "HAT", "model": "range", "min": 1, "max": 100, "default": 10}
    assert c["sla"] == {"accept_within": "PT12H", "complete_within": "PT24H", "review_within": "PT12H"}
    assert c["safety"] == {"risk_class": "R1", "executor_may_abort": True, "prohibited": []}
    assert c["evidence"] == {"level": "L0"}
    assert c["redo_limit"] == 1
    assert (c["hep"], c["id"], c["version"]) == ("0.0", "p.demo/ocenka-kapuchino", "0.0.1")
    assert "requires" not in c
    templates.validate_content(c)  # раскрытое описание — полный валидный шаблон
    assert templates.get_version(conn, "p.demo/ocenka-kapuchino", "0.0.1") == rec


def test_reward_corridor_from_config(tmp_path, inline):
    cfg = Config(data_dir=tmp_path, draft_reward_min=5, draft_reward_max=50, draft_reward_default=20)
    conn = store.connect(cfg.db_path)
    rec, _ = resolve(conn, cfg, inline)
    assert rec["content"]["reward"] == {"currency": "HAT", "model": "range", "min": 5, "max": 50, "default": 20}
    assert rec["assessed"]["reward"] == rec["content"]["reward"]


def test_hash_is_of_original_inline_and_inline_not_mutated(conn, cfg):
    d = simple()
    before = copy.deepcopy(d)
    rec, _ = resolve(conn, cfg, d)
    assert d == before                      # sla и прочее не дописаны в исходный объект
    assert "sla" not in d
    assert rec["content_hash"] == templates.content_hash(before)
    assert rec["content"]["sla"]["accept_within"] == "PT12H"


def test_optional_fields_carried_and_custom_sla(conn, cfg):
    sla = {"accept_within": "PT1H", "complete_within": "PT2H", "review_within": "PT3H"}
    d = simple(sla=sla, tags=["вывеска"], description="Проверка вывески.",
               input_schema={"type": "object", "properties": {"a": {"type": "string"}}},
               example_input={"a": "x"})
    rec, _ = resolve(conn, cfg, d)
    c = rec["content"]
    assert c["sla"] == sla
    assert c["tags"] == ["вывеска"] and c["description"] == "Проверка вывески."
    assert c["input_schema"] == d["input_schema"] and c["example_input"] == {"a": "x"}
    rec2, _ = resolve(conn, cfg, simple())
    assert not {"tags", "description", "input_schema", "example_input"} & set(rec2["content"])


def test_location_strict_gives_l1(conn, cfg):
    d = simple()
    d["slots"].append(strict_location())
    rec, _ = resolve(conn, cfg, d)
    assert rec["assessed"]["evidence"] == "L1"
    assert rec["content"]["evidence"] == {"level": "L1"}


# --- повтор и дубли -----------------------------------------------------------------------------

def test_same_inline_returns_existing(conn, cfg, inline):
    first, created1 = resolve(conn, cfg, inline)
    again, created2 = resolve(conn, cfg, copy.deepcopy(inline))
    assert (created1, created2) == (True, False)
    assert again == first
    assert conn.execute("SELECT COUNT(*) FROM template").fetchone()[0] == 1


def test_same_inline_other_key_order_is_duplicate(conn, cfg, inline):
    first, _ = resolve(conn, cfg, inline)
    reordered = dict(reversed(list(inline.items())))
    again, created = resolve(conn, cfg, reordered)
    assert created is False and again["ref"] == first["ref"]


def test_name_collision_suffix(conn, cfg):
    a, _ = resolve(conn, cfg, simple(brief="Первое задание про вывеску."))
    b, cb = resolve(conn, cfg, simple(brief="Второе задание про вывеску."))
    c, cc = resolve(conn, cfg, simple(brief="Третье задание про вывеску."))
    assert (cb, cc) == (True, True)
    assert a["ref"] == "p.demo/proverka-vyveski@0.0.1"
    assert b["ref"] == "p.demo/proverka-vyveski-2@0.0.1"
    assert c["ref"] == "p.demo/proverka-vyveski-3@0.0.1"


def test_name_taken_by_blocked_template_still_suffixes(conn, cfg):
    a, _ = resolve(conn, cfg, simple(brief="Первое задание про вывеску."))
    templates.set_status(conn, a["id"], a["version"], status="blocked", blocked_reason="нет")
    b, created = resolve(conn, cfg, simple(brief="Второе задание про вывеску."))
    assert created is True and b["id"] == a["id"] + "-2"


def test_other_principal_no_dedupe(conn, cfg, inline):
    mine, _ = resolve(conn, cfg, inline, principal="demo")
    other, created = resolve(conn, cfg, inline, principal="other")
    assert created is True
    assert other["ref"] == "p.other/ocenka-kapuchino@0.0.1"
    assert other["owner"] == "other"
    assert other["content_hash"] == mine["content_hash"]
    assert other["id"] != mine["id"]


def test_blocked_duplicate(conn, cfg, inline):
    rec, _ = resolve(conn, cfg, inline)
    templates.set_status(conn, rec["id"], rec["version"], status="blocked", blocked_reason="нарушает правила")
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, inline)
    assert code_of(e) == "template_blocked"
    assert e.value.details == {"reason": "нарушает правила"}


def test_blocked_draft_of_other_principal_does_not_block_me(conn, cfg, inline):
    rec, _ = resolve(conn, cfg, inline, principal="other")
    templates.set_status(conn, rec["id"], rec["version"], status="blocked", blocked_reason="секрет")
    mine, created = resolve(conn, cfg, inline, principal="demo")
    assert created is True and mine["status"] == "draft" and mine["owner"] == "demo"


def test_verified_duplicate_returned_as_is(conn, cfg, inline):
    rec, _ = resolve(conn, cfg, inline)
    templates.set_status(conn, rec["id"], rec["version"], status="verified", visibility="public")
    again, created = resolve(conn, cfg, inline)
    assert created is False and again["status"] == "verified"


# --- отказы -------------------------------------------------------------------------------------

def test_r2_marker_risk_not_allowed(conn, cfg):
    for field, d in (
        ("title", simple(title="Фото в чужой квартире")),
        ("brief", simple(brief="Зайдите в спальню и опишите обстановку.")),
        ("prompt", {**simple(), "slots": [{"name": "t", "type": "text", "prompt": "Опишите квартиру."}]}),
    ):
        with pytest.raises(HepError) as e:
            resolve(conn, cfg, d)
        assert code_of(e) == "risk_not_allowed", field
    assert conn.execute("SELECT COUNT(*) FROM template").fetchone()[0] == 0


def test_bad_inline_schema_bad_template(conn, cfg, inline):
    bad = copy.deepcopy(inline)
    del bad["slots"]
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, bad)
    assert code_of(e) == "bad_template"
    assert conn.execute("SELECT COUNT(*) FROM template").fetchone()[0] == 0


@pytest.mark.parametrize("key,value", [
    ("safety", {"risk_class": "R0", "executor_may_abort": True}),
    ("evidence", {"level": "L3"}),
    ("reward", {"currency": "HAT", "model": "fixed", "value": 5}),
    ("requires", {"skills": ["x"]}),
])
def test_agent_cannot_set_platform_fields(conn, cfg, key, value):
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, simple(**{key: value}))
    assert code_of(e) == "bad_template"


def test_stoplist_description_template_rejected(conn, cfg):
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, simple(brief="Помогите с взломом замка."))
    assert code_of(e) == "template_rejected"
    assert conn.execute("SELECT COUNT(*) FROM template").fetchone()[0] == 0


def test_stoplist_in_slot_prompt_rejected(conn, cfg):
    d = simple()
    d["slots"][0]["prompt"] = "Покажите оружие."
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, d)
    assert code_of(e) == "template_rejected"


def test_invalid_principal_id_rejected(conn, cfg, inline):
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, inline, principal="Bad Principal!")
    assert code_of(e) == "bad_template"
    assert conn.execute("SELECT COUNT(*) FROM template").fetchone()[0] == 0


# --- slug ---------------------------------------------------------------------------------------

def test_slug_examples():
    assert drafts.slug("Оценка капучино") == "ocenka-kapuchino"
    assert drafts.slug("Проверь: щи & ёлки!!!") == "prover-schi-elki"
    assert drafts.slug("") == "task"
    assert drafts.slug("!!!") == "task"


def test_slug_hard_soft_sign_dropped_and_full_table():
    assert drafts.slug("объект") == "obekt"
    assert drafts.slug("ЪЬ") == "task"
    assert drafts.slug("ЖЁСТКИЙ Ёж") == "zhestkiy-ezh"
    assert drafts.slug("абвгдеёжзийклмнопрстуфхцчшщъыьэюя") == "abvgdeezhziyklmnoprstufhcchshschyeyuya"
    assert drafts.slug("Check  THE   shop 24/7") == "check-the-shop-24-7"


def test_slug_truncated_to_40_without_trailing_dash():
    s = drafts.slug("а" * 39 + " бб")
    assert len(s) <= 40 and not s.endswith("-") and not s.startswith("-")
    assert s == "a" * 39
    assert len(drafts.slug("слово " * 20)) <= 40


def test_expand_carries_task_title_r69a(conn, cfg):
    rec, created = resolve(conn, cfg, simple(task_title="Вывеска: {shop}"))
    assert created and rec["content"]["task_title"] == "Вывеска: {shop}"
    assert "task_title" not in drafts.expand(simple(), "demo", "p.demo/x", cfg)


def test_inline_task_title_stoplist_r69a(conn, cfg):
    with pytest.raises(HepError) as e:
        resolve(conn, cfg, simple(task_title="Найти закладки у магазина"))
    assert e.value.code == "template_rejected"
