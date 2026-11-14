"""T21: полный `core.human()` — ссылка и описание на месте, порядок проверок, черновики, pending,
стоп-лист, мандат, оплата. Предусловия — `tests/helpers` (`init_db`, `make_draft`, `make_task`)."""
import copy
import dataclasses

import pytest
import yaml

from hep import haatpay, store, templates
from hep.config import REPO_ROOT
from hep.core import _task, executors, human
from hep.errors import HepError
from tests.helpers import hep_env, init_db, make_draft, make_task

AGENT = "claude-code"
MND = "mnd_demo"
WALK = "hep.demo/walk@0.0.1"
UI_TEST = "hep.dev/ui_test@0.0.1"
EXAMPLE = yaml.safe_load((REPO_ROOT / "spec" / "examples" / "inline-template.yaml").read_text(encoding="utf-8"))
INLINE = EXAMPLE["template"]
CAFE = EXAMPLE["input"]
REF_HINT = "Для следующих задач этого вида передавайте template:"
DISP_NOTICE = "Задача адресована диспетчеру: взяв её, он одобрит черновик."


@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    try:
        yield cfg, conn
    finally:
        conn.close()


def call(env, **over):
    cfg, conn = env
    args = dict(agent_id=AGENT, template=copy.deepcopy(INLINE), input=dict(CAFE), cfg=cfg)
    args.update(over)
    return human(conn, **args)


def walk_input(**over):
    with_place = {"place": {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645, "radius_m": 1500},
                  "focus": "Суда, краны, променад."}
    with_place.update(over)
    return with_place


def ui_input():
    return {"url": "http://localhost:3000/orders", "feature": "Кнопка «Повторить заказ»",
            "steps": ["Открыть /orders", "Нажать «Повторить»"]}


def err(excinfo):
    return excinfo.value.code


def count(conn, sql, *args):
    return conn.execute(sql, args).fetchone()[0]


def deliveries(conn, kind):
    rows = conn.execute("SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id "
                        "WHERE e.kind = ? ORDER BY d.recipient", (kind,)).fetchall()
    return [r["recipient"] for r in rows]


def kinds(conn):
    return [r["kind"] for r in conn.execute("SELECT kind FROM events WHERE kind NOT LIKE 'pay.%' ORDER BY id")]


def snapshot(conn):
    """Всё, что не должно остаться после ошибки внутри транзакции human()."""
    with store.tx(conn):
        return {
            "template": count(conn, "SELECT COUNT(*) FROM template"),
            "template_version": count(conn, "SELECT COUNT(*) FROM template_version"),
            "task": count(conn, "SELECT COUNT(*) FROM task"),
            "events": count(conn, "SELECT COUNT(*) FROM events"),
            "deliveries": count(conn, "SELECT COUNT(*) FROM event_delivery"),
            "deals": count(conn, "SELECT COUNT(*) FROM doc WHERE kind = 'deal'"),
            "ledger": store.doc_get(conn, "mandate", MND)["ledger"],
            "balance": haatpay.balance(conn, "principal:demo"),
        }


def patch_mandate(conn, mandate_id=MND, **over):
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        m = {**copy.deepcopy(m), "id": mandate_id, **over}
        store.doc_put(conn, "mandate", mandate_id, m)
    return m


def load(conn, task_id):
    with store.tx(conn):
        return _task.load(conn, task_id)


def simple_inline(title="Проверка вывески"):
    return {"title": title, "brief": "Сходите к магазину и посмотрите на вывеску.",
            "slots": [{"name": "photo", "type": "photo", "prompt": "Сфотографируйте вывеску.", "min": 1, "max": 1}]}


# ------------------------------------------------------------------------------ описание на месте

def test_inline_creates_draft_pending(env):
    cfg, conn = env
    r = call(env, reward=15, idempotency_key="k1")
    assert r["state"] == "pending"
    ref = r["template"]["ref"]
    assert r["template"] == {"ref": ref, "status": "draft", "screened": False, "created": True}
    assert ref.startswith("p.demo/") and ref.endswith("@0.0.1")
    assert r["terms"]["reward"] == 15 and r["terms"]["risk"] == "R1" and r["terms"]["evidence"] == "L0"
    assert r["terms"]["offered_to"] is None and r["terms"]["accept_by"] is None
    assert r["terms"]["net_to_executor"] == 15 - haatpay.fee_for(15, cfg.fee_pct)
    assert f'{REF_HINT} "{ref}".' in r["notices"]
    assert DISP_NOTICE not in r["notices"]
    assert deliveries(conn, "task.pending") == ["tg1"]
    assert deliveries(conn, "template.created") == ["tg1"]
    assert deliveries(conn, "task.offered") == []
    row = conn.execute("SELECT task_id, data FROM events WHERE kind = 'template.created'").fetchone()
    assert row["task_id"] is None and store.loads(row["data"]) == {"ref": ref, "agent_id": AGENT}
    task = load(conn, r["task_id"])
    assert task["state"] == "pending" and task["offered_at"] is None and task["accept_by"] is None
    assert task["history"][0]["state"] == "pending"
    # деньги в сделке и в резерве мандата — и для pending
    assert haatpay.balance(conn, f"deal:{task['deal_id']}") == 15
    with store.tx(conn):
        assert store.doc_get(conn, "mandate", MND)["ledger"]["reserved"] == 15


def test_inline_to_dispatcher_offered(env):
    cfg, conn = env
    r = call(env, reward=15, route_to="@disp", idempotency_key="k1")
    assert r["state"] == "offered"
    assert r["template"]["created"] is True and r["template"]["screened"] is False
    assert r["terms"]["offered_to"] == "@disp" and r["terms"]["accept_by"] is not None
    ref = r["template"]["ref"]
    assert r["notices"][:2] == [DISP_NOTICE, f'{REF_HINT} "{ref}".']
    assert deliveries(conn, "task.offered") == ["tg1"]
    assert deliveries(conn, "task.pending") == []
    assert load(conn, r["task_id"])["offered_at"] is not None


def test_inline_to_executor_pending(env):
    cfg, conn = env
    executors.register_executor(conn, chat_id=7, username="vasya", name="Вася")
    r = call(env, route_to="@vasya", idempotency_key="k1")
    assert r["state"] == "pending"
    assert DISP_NOTICE not in r["notices"]
    assert deliveries(conn, "task.pending") == ["tg1"]


def test_same_inline_reuses_draft(env):
    cfg, conn = env
    r1 = call(env, idempotency_key="k1")
    versions = count(conn, "SELECT COUNT(*) FROM template_version")
    r2 = call(env, idempotency_key="k2")
    assert r2["task_id"] != r1["task_id"]
    assert r2["template"]["ref"] == r1["template"]["ref"]
    assert r2["template"]["created"] is False
    assert not any(n.startswith(REF_HINT) for n in r2["notices"])
    assert count(conn, "SELECT COUNT(*) FROM template_version") == versions
    assert deliveries(conn, "template.created") == ["tg1"]          # одно событие на один черновик
    assert r2["state"] == "pending"                                  # черновик всё ещё не screened


def test_inline_default_sandbox_reward(env):
    r = call(env, idempotency_key="k1")
    assert r["terms"]["reward"] == 10


def test_replay_same_key_same_inline(env):
    cfg, conn = env
    r1 = call(env, idempotency_key="k1")
    before = snapshot(conn)
    r2 = call(env, idempotency_key="k1")
    assert r2["task_id"] == r1["task_id"] and r2["template"]["created"] is False
    assert snapshot(conn) == before
    with pytest.raises(HepError) as e:
        call(env, idempotency_key="k1", reward=11)
    assert err(e) == "idempotency_conflict"


def test_inline_without_input_schema_rejects_input(env):
    cfg, conn = env
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=simple_inline(), input={"x": 1}, idempotency_key="k1")
    assert err(e) == "bad_input" and "input_schema" in e.value.message
    assert snapshot(conn) == before
    assert call(env, template=simple_inline(), input=None, idempotency_key="k2")["state"] == "pending"


def test_inline_deprecated_duplicate_template_deprecated(env):
    """R49: дубль описания в статусе deprecated → template_deprecated с преемником, как по ссылке."""
    cfg, conn = env
    inline = simple_inline()
    rec = make_draft(conn, inline=inline)
    with store.tx(conn):
        templates.set_status(conn, rec["id"], rec["version"], status="deprecated", successor=WALK)
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=copy.deepcopy(inline), input=None, idempotency_key="k1")
    assert err(e) == "template_deprecated" and e.value.details["successor"] == WALK
    with pytest.raises(HepError) as e:
        call(env, template=rec["ref"], input=None, idempotency_key="k2")
    assert err(e) == "template_deprecated" and e.value.details["successor"] == WALK
    assert snapshot(conn) == before


# ------------------------------------------------------------------------------ черновик по ссылке

def test_ref_after_screened_goes_offered(env):
    cfg, conn = env
    rec = make_draft(conn, inline=simple_inline(), screened=True)
    r = call(env, template=rec["ref"], input=None, idempotency_key="k1")
    assert r["state"] == "offered"
    assert r["template"] == {"ref": rec["ref"], "status": "draft", "screened": True, "created": False}
    assert not any(n.startswith(REF_HINT) for n in r["notices"])
    assert deliveries(conn, "task.offered") == ["tg1"]
    assert deliveries(conn, "task.pending") == []


def test_ref_screened_draft_to_dispatcher_no_approve_notice(env):
    cfg, conn = env
    rec = make_draft(conn, inline=simple_inline(), screened=True)
    r = call(env, template=rec["ref"], input=None, route_to="@disp", idempotency_key="k1")
    assert r["state"] == "offered" and DISP_NOTICE not in r["notices"]


def test_ref_unscreened_draft_pending(env):
    cfg, conn = env
    rec = make_draft(conn, inline=simple_inline())
    r = call(env, template=rec["ref"], input=None, idempotency_key="k1")
    assert r["state"] == "pending" and r["template"]["created"] is False
    assert deliveries(conn, "template.created") == []


def test_blocked_draft_by_ref_and_by_inline(env):
    cfg, conn = env
    inline = simple_inline()
    rec = make_draft(conn, inline=inline, status="blocked", blocked_reason="непроверяемо")
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=rec["ref"], input=None, idempotency_key="k1")
    assert err(e) == "template_blocked" and e.value.details["reason"] == "непроверяемо"
    with pytest.raises(HepError) as e:
        call(env, template=copy.deepcopy(inline), input=None, idempotency_key="k2")
    assert err(e) == "template_blocked" and e.value.details["reason"] == "непроверяемо"
    assert snapshot(conn) == before


def test_draft_risk_above_r1_not_allowed(env):
    cfg, conn = env
    rec = make_draft(conn, inline=simple_inline())
    with store.tx(conn):
        assessed = {**rec["assessed"], "risk": "R2"}
        conn.execute("UPDATE template_version SET assessed = ? WHERE id = ? AND version = ?",
                     (store.dumps(assessed), rec["id"], rec["version"]))
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=rec["ref"], input=None, idempotency_key="k1")
    assert err(e) == "risk_not_allowed"
    assert snapshot(conn) == before


# ------------------------------------------------------------------------------ награда

def test_sandbox_reward_150_bad_reward(env):
    cfg, conn = env
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, reward=150, idempotency_key="k1")
    assert err(e) == "bad_reward"
    assert e.value.details["min"] == cfg.draft_reward_min and e.value.details["max"] == cfg.draft_reward_max
    assert snapshot(conn) == before                                  # черновик тоже откатился


def test_sandbox_corridor_from_config(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, draft_reward_min=2, draft_reward_max=20, draft_reward_default=5)
    hep_env(monkeypatch, cfg)
    try:
        rec = make_draft(conn, inline=simple_inline())               # в содержимом коридор 1–100:10
        with pytest.raises(HepError) as e:
            human(conn, agent_id=AGENT, template=rec["ref"], reward=50, idempotency_key="k1", cfg=cfg)
        assert err(e) == "bad_reward"
        with pytest.raises(HepError) as e:
            human(conn, agent_id=AGENT, template=rec["ref"], reward=1, idempotency_key="k2", cfg=cfg)
        assert err(e) == "bad_reward"
        r = human(conn, agent_id=AGENT, template=rec["ref"], idempotency_key="k3", cfg=cfg)
        assert r["terms"]["reward"] == 5
    finally:
        conn.close()


def test_fixed_reward_mismatch(env):
    cfg, conn = env
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=WALK, input=walk_input(), reward=50, idempotency_key="k1")
    assert err(e) == "bad_reward" and e.value.details["price"] == 100
    assert snapshot(conn) == before
    assert call(env, template=WALK, input=walk_input(), reward=100, idempotency_key="k2")["terms"]["reward"] == 100


# ------------------------------------------------------------------------------ input и стоп-лист

def test_stoplist_in_input_rejected(env):
    cfg, conn = env
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=WALK, input=walk_input(focus="Найдите закладки у причала."), idempotency_key="k1")
    assert err(e) == "input_rejected"
    assert e.value.details["matches"][0]["category"] == "illegal"
    assert snapshot(conn) == before                                  # ни сделки, ни задачи


def test_stoplist_in_inline_input_rejected(env):
    cfg, conn = env
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, input={"cafe": "кофейня, где продают наркотики"}, idempotency_key="k1")
    assert err(e) == "input_rejected"
    assert snapshot(conn) == before                                  # черновик откатился вместе со всем


def test_bad_input_has_path_and_schema(env):
    with pytest.raises(HepError) as e:
        call(env, input={}, idempotency_key="k1")
    assert err(e) == "bad_input"
    assert e.value.details["path"] == "/cafe" and e.value.details["schema"]["type"] == "string"


# ------------------------------------------------------------------------------ мандат

def test_drafts_denied_mandate(env):
    cfg, conn = env
    rec = make_draft(conn, inline=simple_inline("Другая вывеска"), screened=True)
    patch_mandate(conn, allow_drafts=False)
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, idempotency_key="k1")
    assert err(e) == "drafts_denied"
    with pytest.raises(HepError) as e:
        call(env, template=rec["ref"], input=None, idempotency_key="k2")
    assert err(e) == "drafts_denied"
    assert snapshot(conn) == before                                  # черновик из описания не остался
    assert call(env, template=WALK, input=walk_input(), idempotency_key="k3")["state"] == "offered"


def test_drafts_denied_when_flag_missing(env):
    """Флаг по умолчанию выключен: мандат без allow_drafts черновики не разрешает."""
    cfg, conn = env
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        m.pop("allow_drafts")
        store.doc_put(conn, "mandate", MND, m)
    with pytest.raises(HepError) as e:
        call(env, idempotency_key="k1")
    assert err(e) == "drafts_denied"


def test_template_denied_by_mask(env):
    cfg, conn = env
    patch_mandate(conn, templates=["hep.*"])
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, idempotency_key="k1")
    assert err(e) == "template_denied"
    assert snapshot(conn) == before


def test_revoked_mandate_masks_foreign_private_ref(env):
    cfg, conn = env
    rec = make_draft(conn, inline=simple_inline(), principal_id="other")
    with pytest.raises(HepError) as e:
        call(env, template=rec["ref"], input=None, idempotency_key="k1")
    assert err(e) == "template_not_found"                            # активный мандат: чужого нет
    patch_mandate(conn, status="revoked")
    with pytest.raises(HepError) as e:
        call(env, template=rec["ref"], input=None, idempotency_key="k2")
    assert err(e) == "mandate_revoked"
    with pytest.raises(HepError) as e:
        call(env, template={"title": 1}, input=None, idempotency_key="k3")   # и плохое описание — тоже
    assert err(e) == "mandate_revoked"


def test_revoked_mandate_masks_not_eligible(env):
    cfg, conn = env
    executors.register_executor(conn, chat_id=7, username="vasya", name="Вася")
    patch_mandate(conn, status="revoked")
    with pytest.raises(HepError) as e:
        call(env, template=UI_TEST, input=ui_input(), route_to="@vasya", idempotency_key="k1")
    assert err(e) == "mandate_revoked"


def test_not_eligible_without_skill(env):
    cfg, conn = env
    executors.register_executor(conn, chat_id=7, username="vasya", name="Вася")
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=UI_TEST, input=ui_input(), route_to="@vasya", idempotency_key="k1")
    assert err(e) == "not_eligible" and e.value.details["skills"] == ["dev.qa"]
    assert snapshot(conn) == before
    executors.set_skills(conn, "tg7", ["dev.qa"])
    r = call(env, template=UI_TEST, input=ui_input(), route_to="@vasya", idempotency_key="k2")
    assert r["state"] == "offered" and r["terms"]["offered_to"] == "@vasya"


def test_route_to_unregistered_notice(env):
    r = call(env, template=WALK, input=walk_input(), route_to="@nobody", idempotency_key="k1")
    assert r["state"] == "offered"
    assert any("не зарегистрирован" in n and "/start" in n for n in r["notices"])


def test_insufficient_funds_after_mandate_ok(env):
    cfg, conn = env
    patch_mandate(conn, "mnd_poor", account="principal:poor",
                  principal={"id": "poor", "name": "Бедный", "kind": "individual", "telegram": None})
    with store.tx(conn):
        haatpay.mint(conn, "principal:poor", 50, "мало")
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=WALK, input=walk_input(), mandate_id="mnd_poor", idempotency_key="k1")
    assert err(e) == "insufficient_funds"
    assert snapshot(conn) == before
    with store.tx(conn):
        assert store.doc_get(conn, "mandate", "mnd_poor")["ledger"] == {"reserved": 0, "spent": 0}
        assert haatpay.balance(conn, "principal:poor") == 50


def test_atomic_no_leftovers_on_error(env):
    """Ошибка на шаге 7 (бюджет мандата) после создания черновика: не остаётся ничего."""
    cfg, conn = env
    patch_mandate(conn, limits={"per_task": 5, "total": 5000})
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, reward=10, idempotency_key="k1")
    assert err(e) == "over_limit"
    assert snapshot(conn) == before
    assert kinds(conn) == []
    patch_mandate(conn, limits={"per_task": 500, "total": 5})
    with pytest.raises(HepError) as e:
        call(env, reward=10, idempotency_key="k2")
    assert err(e) == "no_budget"
    assert snapshot(conn)["template"] == before["template"]


# ------------------------------------------------------------------------------ доказательность (R25)

def test_lenient_downgrades_evidence(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, geo_lenient=True)
    hep_env(monkeypatch, cfg)
    try:
        r = human(conn, agent_id=AGENT, template=WALK, input=walk_input(), idempotency_key="k1", cfg=cfg)
        assert r["terms"]["evidence"] == "L0"
        terms = load(conn, r["task_id"])["terms"]
        assert terms["lenient"] is True and terms["evidence"] == "L0"
        # L0-шаблон при включённом флаге: lenient не ставится
        r2 = human(conn, agent_id=AGENT, template=UI_TEST, input=ui_input(), route_to="@disp",
                   idempotency_key="k2", cfg=cfg)
        terms2 = load(conn, r2["task_id"])["terms"]
        assert r2["terms"]["evidence"] == "L0" and terms2["lenient"] is False
    finally:
        conn.close()


def test_flag_off_keeps_l1(env):
    cfg, conn = env
    assert cfg.geo_lenient is False
    r = call(env, template=WALK, input=walk_input(), idempotency_key="k1")
    assert r["terms"]["evidence"] == "L1"
    assert load(conn, r["task_id"])["terms"]["lenient"] is False


# ------------------------------------------------------------------------------ parent_task

def test_parent_task_foreign(env):
    cfg, conn = env
    patch_mandate(conn, "mnd_other")
    foreign = make_task(conn, template_ref=WALK, state="offered", mandate_id="mnd_other", cfg=cfg)
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template=WALK, input=walk_input(), parent_task=foreign["id"], idempotency_key="k1")
    assert err(e) == "task_not_found"
    with pytest.raises(HepError) as e:
        call(env, template=WALK, input=walk_input(), parent_task="tsk_nope", idempotency_key="k2")
    assert err(e) == "task_not_found"
    assert snapshot(conn) == before
    own = make_task(conn, template_ref=WALK, state="offered", cfg=cfg)
    r = call(env, template=WALK, input=walk_input(), parent_task=own["id"], idempotency_key="k3")
    assert load(conn, r["task_id"])["parent_task"] == own["id"]


def test_envelope_bad_input_before_mandate(env):
    cfg, conn = env
    patch_mandate(conn, status="revoked")
    for bad in (dict(template=""), dict(template=5), dict(reward="10"), dict(reward=1.5), dict(input=[1])):
        with pytest.raises(HepError) as e:
            call(env, **bad)
        assert err(e) == "bad_input", bad


def test_lenient_cfg_replace_dataclass(env):
    """Снимок lenient — по cfg вызова, а не по окружению."""
    cfg, conn = env
    lenient_cfg = dataclasses.replace(cfg, geo_lenient=True)
    r = human(conn, agent_id=AGENT, template=WALK, input=walk_input(), idempotency_key="k1", cfg=lenient_cfg)
    assert load(conn, r["task_id"])["terms"]["lenient"] is True


# ------------------------------------------------------------------------------ T27

def test_inline_to_dispatcher_by_id_offered_r58(env):
    """R58: HEP_DISPATCHERS=disp (ник), route_to='tg1' — тот же человек: сразу offered, без pending."""
    cfg, conn = env
    r = call(env, route_to="tg1", idempotency_key="k1")
    assert r["state"] == "offered"
    assert DISP_NOTICE in r["notices"]
    assert deliveries(conn, "task.pending") == []


def test_inline_to_dispatcher_by_username_when_config_has_id_r58(env):
    cfg, conn = env
    by_id = dataclasses.replace(cfg, dispatchers=("tg1",))
    r = call(env, route_to="@disp", idempotency_key="k1", cfg=by_id)
    assert r["state"] == "offered" and DISP_NOTICE in r["notices"]


def test_inline_without_drafts_right_is_drafts_denied_before_resolve(env):
    """Описание на месте без права на черновики → drafts_denied раньше разбора описания (иначе агент
    получил бы bad_template/template_rejected за то, что ему всё равно нельзя)."""
    cfg, conn = env
    patch_mandate(conn, allow_drafts=False)
    before = snapshot(conn)
    for broken in ({"title": "Без слотов", "brief": "Пусто."}, dict(simple_inline(), title=5)):
        with pytest.raises(HepError) as e:
            call(env, template=broken, input=None, idempotency_key=None)
        assert err(e) == "drafts_denied", broken
    assert snapshot(conn) == before


@pytest.mark.parametrize("route_to", ["vasya", "123", "@", "@ва-ся", "tg12a", "TG12", " @u2", "@u2 ", "tg١٢",
                                      "user@host", "tg"])
def test_route_to_bad_format_bad_input_in_envelope(env, route_to):
    """route_to — только `@username` или `tg<цифры>`; иначе bad_input в конверте (раньше мандата)."""
    cfg, conn = env
    patch_mandate(conn, status="revoked")
    with pytest.raises(HepError) as e:
        call(env, route_to=route_to)
    assert err(e) == "bad_input"
    assert "route_to" in e.value.message


def test_route_to_good_formats_pass_envelope(env):
    cfg, conn = env
    executors.register_executor(conn, chat_id=7, username="vasya_99", name="Вася")
    for i, route_to in enumerate(("@vasya_99", "tg7", "@Vasya_99")):
        r = call(env, template=WALK, input=walk_input(), route_to=route_to, idempotency_key=f"k{i}")
        assert r["state"] == "offered" and r["terms"]["offered_to"] == route_to


# ------------------------------------------------------------------------------ R62

def test_dispatcher_shortcut_pins_route_to_executor_id_r62(env):
    """R62: черновик без pending по адресату-диспетчеру закрепляется за этим человеком: route_to и offered_to —
    его `tg<id>`; другой исполнитель с тем же ником (сменили ник) взять задачу не может."""
    from hep.core import take, views
    cfg, conn = env
    r = call(env, route_to="@disp", idempotency_key="k1")
    assert r["state"] == "offered" and DISP_NOTICE in r["notices"]
    assert r["terms"]["offered_to"] == "@disp"                                     # как передал агент (R62a)
    task = load(conn, r["task_id"])
    assert task["route_to"] == "tg1" and task["terms"]["offered_to"] == "@disp"
    assert views.executor_view(conn, r["task_id"])["draft_to_dispatcher"] is True
    executors.register_executor(conn, chat_id=1, username="disp_new", name="Диспетчер")   # диспетчер сменил ник
    executors.register_executor(conn, chat_id=9, username="disp", name="Самозванец")      # ник занял другой
    with pytest.raises(HepError) as e:
        take(conn, executor_id="tg9", task_id=r["task_id"], cfg=cfg)
    assert err(e) == "forbidden"
    assert take(conn, executor_id="tg1", task_id=r["task_id"], cfg=cfg)["state"] == "accepted"


def test_dispatcher_shortcut_ambiguous_username_goes_pending_r62(env):
    """R62: ник совпал у двух зарегистрированных (один — диспетчер по id) → без короткого пути, pending."""
    cfg, conn = env
    by_id = dataclasses.replace(cfg, dispatchers=("tg1",))
    executors.register_executor(conn, chat_id=9, username="Disp", name="Двойник")
    r = call(env, route_to="@disp", idempotency_key="k1", cfg=by_id)
    assert r["state"] == "pending" and DISP_NOTICE not in r["notices"]
    assert load(conn, r["task_id"])["route_to"] == "@disp"
    assert deliveries(conn, "task.pending") == ["tg1"]


def test_dispatcher_shortcut_unregistered_keeps_username_r62(env):
    """Незарегистрированный диспетчер по нику из настроек: закреплять не за кем — route_to остаётся ником."""
    cfg, conn = env
    cfg2 = dataclasses.replace(cfg, dispatchers=("disp", "boss"))
    r = call(env, route_to="@boss", idempotency_key="k1", cfg=cfg2)
    assert r["state"] == "offered" and load(conn, r["task_id"])["route_to"] == "@boss"
    assert r["terms"]["offered_to"] == "@boss"


def test_dispatcher_by_id_route_unchanged_r62(env):
    cfg, conn = env
    r = call(env, route_to="tg1", idempotency_key="k1")
    assert r["state"] == "offered" and load(conn, r["task_id"])["route_to"] == "tg1"


def test_verified_template_to_dispatcher_keeps_route_as_given_r62(env):
    """Короткий путь (черновик без pending) не применялся — route_to как передан."""
    cfg, conn = env
    r = call(env, template=WALK, input=walk_input(), route_to="@disp", idempotency_key="k1")
    assert r["state"] == "offered" and load(conn, r["task_id"])["route_to"] == "@disp"


def test_pinned_shortcut_leaks_no_tg_id_to_agent_r62a(env):
    """R62a: закреплён только внутренний route_to; в ответах агенту (human, повтор, get_task, list_tasks)
    нет ни одного `tg<цифры>`, `offered_to` — ровно аргумент агента."""
    import json
    import re
    from hep.core import get_task, list_tasks
    cfg, conn = env
    r = call(env, route_to="@disp", idempotency_key="k1")
    assert r["state"] == "offered" and load(conn, r["task_id"])["route_to"] == "tg1"
    replay = call(env, route_to="@disp", idempotency_key="k1")
    assert replay["task_id"] == r["task_id"]
    got = get_task(conn, agent_id=AGENT, task_id=r["task_id"], mandate_id=MND)
    listed = list_tasks(conn, agent_id=AGENT, mandate_id=MND)
    assert r["terms"]["offered_to"] == replay["terms"]["offered_to"] == "@disp"
    text = json.dumps([r, replay, got, listed], ensure_ascii=False)
    assert re.search(r"tg[0-9]+", text) is None, re.findall(r"tg[0-9]+", text)


# ------------------------------------------------------------------------------ T36: название, радиус

def _verified(conn, content):
    return templates.insert_version(conn, content, status="verified", visibility="public", owner="platform",
                                    created_by=None, assessed=templates.assess_verified(content),
                                    content_hash=templates.content_hash(content))


def test_task_title_rendered_in_task_and_view_r69(env):
    cfg, conn = env
    r = call(env, template=WALK, input=walk_input(), idempotency_key="k1")
    assert r["title"] == "Прогулка: Порт Батуми, Грузия"
    assert load(conn, r["task_id"])["rendered"]["title"] == "Прогулка: Порт Батуми, Грузия"
    r = call(env, template=UI_TEST, input=ui_input(), idempotency_key="k2")
    assert r["title"] == "Проверка: Кнопка «Повторить заказ»"


def test_inline_without_task_title_uses_title_r69(env):
    r = call(env, idempotency_key="k1")
    assert r["title"] == INLINE["title"]


def test_inline_task_title_r69(env):
    r = call(env, template={**copy.deepcopy(INLINE), "task_title": "Капучино на пробу"}, idempotency_key="k1")
    assert r["title"] == "Капучино на пробу"


def test_task_title_goes_through_stoplist_r69(env):
    cfg, conn = env
    with store.tx(conn):
        content = yaml.safe_load((REPO_ROOT / "spec" / "templates" / "walk.yaml").read_text(encoding="utf-8"))
        content.update(id="hep.test/walk_title", task_title="Прогулка: {focus}",
                       brief="Прогуляйтесь: {place.name}. Отметьте геопозицию и сделайте фото.")
        _verified(conn, content)
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template="hep.test/walk_title@0.0.1", input=walk_input(focus="Найдите закладки у причала."),
             idempotency_key="k1")
    assert err(e) == "input_rejected"
    assert snapshot(conn) == before
    ok = call(env, template="hep.test/walk_title@0.0.1", input=walk_input(focus="Суда"), idempotency_key="k2")
    assert ok["title"] == "Прогулка: Суда"


def test_walk_radius_default_1000_r71(env):
    cfg, conn = env
    place = {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645}
    r = call(env, template=WALK, input={"place": dict(place)}, idempotency_key="k1")
    task = load(conn, r["task_id"])
    assert task["rendered"]["near"]["checkin"]["radius_m"] == 1000
    assert task["input"] == {"place": {**place, "radius_m": 1000}}          # focus без default не появляется
    assert r["terms"]["near"] == {"checkin": 1000}
    # повтор того же запроса (без radius_m) — та же задача: хэш считается по входу агента
    again = call(env, template=WALK, input={"place": dict(place)}, idempotency_key="k1")
    assert again["task_id"] == r["task_id"]


def test_walk_agent_radius_wins_r71(env):
    cfg, conn = env
    inp = walk_input(place={"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645, "radius_m": 200})
    r = call(env, template=WALK, input=inp, idempotency_key="k1")
    assert load(conn, r["task_id"])["rendered"]["near"]["checkin"]["radius_m"] == 200
    assert load(conn, r["task_id"])["input"] == inp
    assert r["terms"]["near"] == {"checkin": 200}
    assert inp["place"]["radius_m"] == 200 and "radius_m" in inp["place"]       # вход агента не тронут


def test_defaults_do_not_mutate_agent_input_r71(env):
    place = {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645}
    inp = {"place": place}
    call(env, template=WALK, input=inp, idempotency_key="k1")
    assert inp == {"place": {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645}}


def test_defaults_fill_nested_before_validation_r71():
    from hep.core.create import _fill_defaults
    schema = {"type": "object", "properties": {
        "a": {"type": "integer", "default": 1},
        "o": {"type": "object", "properties": {"r": {"type": "number", "default": 5},
                                               "deep": {"type": "object", "properties": {"x": {"default": "z"}}}}},
        "absent": {"type": "object", "properties": {"r": {"default": 7}}},
        "given": {"type": "string", "default": "d"}}}
    src = {"o": {"deep": {}}, "given": "свой", "a": None}
    out = _fill_defaults(schema, src)
    assert out == {"a": None, "o": {"deep": {"x": "z"}, "r": 5}, "given": "свой"}
    assert src == {"o": {"deep": {}}, "given": "свой", "a": None}
    assert _fill_defaults(None, {"k": 1}) == {"k": 1}
    assert _fill_defaults(schema, {"o": "не объект"}) == {"a": 1, "o": "не объект", "given": "d"}


def test_terms_near_absent_without_near_slots_r71(env):
    r = call(env, template=UI_TEST, input=ui_input(), idempotency_key="k1")
    assert "near" not in r["terms"]


def test_inline_task_title_stoplist_rejected_r69a(env):
    cfg, conn = env
    before = snapshot(conn)
    with pytest.raises(HepError) as e:
        call(env, template={**copy.deepcopy(INLINE), "task_title": "Найти закладки"}, idempotency_key="k1")
    assert err(e) == "template_rejected"
    assert snapshot(conn) == before


def test_title_newline_from_input_collapsed_r69a(env):
    r = call(env, template=WALK, input=walk_input(place={"name": "Порт\nБатуми", "lat": 41.65, "lon": 41.645}),
             idempotency_key="k1")
    assert r["title"] == "Прогулка: Порт Батуми"
