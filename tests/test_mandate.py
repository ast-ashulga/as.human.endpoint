"""T20: мандат — порядок проверок, ledger, load_owned, get_mandate (docs/protocol.md#мандат)."""
from datetime import timedelta

import pytest

from hep import clock, haatpay, store
from hep.core import executors, mandate
from hep.errors import HepError
from tests.helpers import init_db

MND = "mnd_t20"


@pytest.fixture
def db(tmp_path, monkeypatch, frozen_clock):
    """База с демо-данными (кошелёк principal:demo = 10 000), часы заморожены, окружение — из cfg."""
    cfg, conn = init_db(tmp_path)
    monkeypatch.setenv("HEP_DATA", str(tmp_path))
    monkeypatch.setenv("HEP_MANDATE", "mnd_demo")
    yield cfg, conn
    conn.close()


def put(conn, **over) -> dict:
    m = {
        "id": MND,
        "principal": {"id": "demo", "name": "Демо", "kind": "individual", "telegram": None},
        "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
        "status": "active", "ledger": {"reserved": 0, "spent": 0},
    }
    m.update(over)
    for key in [k for k, v in m.items() if v is ...]:     # `поле=...` — убрать поле целиком
        del m[key]
    store.doc_put(conn, "mandate", m["id"], m)
    return m


def code(exc_info) -> str:
    return exc_info.value.code


def ledger(conn) -> dict:
    return store.doc_get(conn, "mandate", MND)["ledger"]


# ---------------------------------------------------------------------------------- порядок проверок

def test_no_mandate(db):
    _, conn = db
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, "mnd_нет", "agent")
    assert code(e) == "no_mandate"
    for bad in (None, 5, ""):                      # нестрока → такого мандата нет
        with pytest.raises(HepError) as e:
            mandate.load_checked(conn, bad if bad is not None else "mnd_нет", "agent")
        assert code(e) == "no_mandate"


def test_order_revoked_before_anything(db):
    _, conn = db
    # отозван + истёк + чужой агент → побеждает «отозван»
    put(conn, status="revoked", agent="other", valid_until="2020-01-01T00:00:00+00:00")
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "agent")
    assert code(e) == "mandate_revoked"
    # статус не 'active' вообще (мусор) — тоже не активен
    put(conn, status="paused")
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "agent")
    assert code(e) == "mandate_revoked"


def test_expired(db):
    _, conn = db
    now = clock.now()
    # истёк + чужой агент → «истёк» раньше «агент не совпал»
    put(conn, valid_until=clock.iso(now - timedelta(seconds=1)), agent="other")
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "agent")
    assert code(e) == "mandate_expired"
    # ровно в срок — ещё действует («до» включительно)
    put(conn, valid_until=clock.iso(now))
    assert mandate.load_checked(conn, MND, "agent")["id"] == MND
    # бессрочный
    put(conn, valid_until=None)
    assert mandate.load_checked(conn, MND, "agent")["id"] == MND
    # непонятный срок — как истёкший
    put(conn, valid_until="когда-нибудь")
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "agent")
    assert code(e) == "mandate_expired"


def test_agent_mismatch(db):
    _, conn = db
    put(conn, agent="alice")
    assert mandate.load_checked(conn, MND, "alice")["agent"] == "alice"
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "bob")
    assert code(e) == "agent_mismatch"
    put(conn, agent="*")
    assert mandate.load_checked(conn, MND, "bob")["id"] == MND
    # пустой / нестроковый агент — чужой, даже при agent == '*'
    for bad in ("", None, 7):
        with pytest.raises(HepError) as e:
            mandate.load_checked(conn, MND, bad)
        assert code(e) == "agent_mismatch"
    # мандат без поля agent — не «любой»
    put(conn, agent=...)
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "bob")
    assert code(e) == "agent_mismatch"


def test_load_checked_default_mandate_from_cfg(db):
    cfg, conn = db
    assert mandate.load_checked(conn, None, "agent", cfg=cfg)["id"] == "mnd_demo"
    assert mandate.load_checked(conn, None, "agent")["id"] == "mnd_demo"      # из окружения


def test_template_mask_denied(db):
    _, conn = db
    m = put(conn, templates=["hep.demo/*"])
    mandate.check_template(m, "hep.demo/walk", False)
    with pytest.raises(HepError) as e:
        mandate.check_template(m, "hep.dev/ui_test", False)
    assert code(e) == "template_denied"
    # регистр важен; нет масок — ничего не разрешено; `*` — всё
    with pytest.raises(HepError) as e:
        mandate.check_template(m, "HEP.demo/walk", False)
    assert code(e) == "template_denied"
    for masks in ([], None):
        with pytest.raises(HepError) as e:
            mandate.check_template(put(conn, templates=masks), "hep.demo/walk", False)
        assert code(e) == "template_denied"
    mandate.check_template(put(conn, templates=["x", "*"]), "hep.dev/ui_test", False)
    # любая из нескольких масок
    mandate.check_template(put(conn, templates=["p.demo/*", "hep.dev/*"]), "hep.dev/ui_test", False)


def test_template_denied_before_drafts_denied(db):
    _, conn = db
    m = put(conn, templates=["hep.demo/*"], allow_drafts=False)
    with pytest.raises(HepError) as e:
        mandate.check_template(m, "hep.dev/x", True)
    assert code(e) == "template_denied"


def test_drafts_denied_by_default(db):
    _, conn = db
    m = put(conn, allow_drafts=...)                 # поля нет — флаг выключен
    mandate.check_template(m, "p.demo/x", False)    # непроверенный черновик — только is_draft
    with pytest.raises(HepError) as e:
        mandate.check_template(m, "p.demo/x", True)
    assert code(e) == "drafts_denied"
    for value in (False, None, "true", 1, "yes"):   # только настоящий True включает
        with pytest.raises(HepError) as e:
            mandate.check_template(put(conn, allow_drafts=value), "p.demo/x", True)
        assert code(e) == "drafts_denied"
    mandate.check_template(put(conn, allow_drafts=True), "p.demo/x", True)


def test_over_limit_and_no_budget(db):
    _, conn = db
    m = put(conn, limits={"per_task": 500, "total": 1000}, ledger={"reserved": 300, "spent": 200})
    mandate.check_budget(m, 500)                      # per_task ровно, 500 + 500 = total
    with pytest.raises(HepError) as e:
        mandate.check_budget(m, 501)
    assert code(e) == "over_limit"
    m = put(conn, limits={"per_task": 500, "total": 1000}, ledger={"reserved": 300, "spent": 201})
    with pytest.raises(HepError) as e:
        mandate.check_budget(m, 500)
    assert code(e) == "no_budget"
    mandate.check_budget(m, 499)
    # над обоими лимитами → сначала over_limit
    with pytest.raises(HepError) as e:
        mandate.check_budget(m, 5000)
    assert code(e) == "over_limit"
    # не заданный лимит не ограничивает; ledger может отсутствовать
    mandate.check_budget(put(conn, limits={}, ledger=...), 10**9)
    mandate.check_budget(put(conn, limits={"per_task": 500}), 500)
    with pytest.raises(HepError) as e:
        mandate.check_budget(put(conn, limits={"total": 100}), 101)
    assert code(e) == "no_budget"


def test_budget_does_not_check_wallet(db):
    """Кошелёк — следующий шаг ХаатПэй: check_budget о балансе ничего не знает."""
    _, conn = db
    m = put(conn, account="principal:пустой", limits={"per_task": 500, "total": 5000})
    mandate.check_budget(m, 500)


# ---------------------------------------------------------------------------------- ledger

def test_ledger_reserve_settle_release(db):
    _, conn = db
    put(conn)
    with store.tx(conn):
        mandate.reserve(conn, MND, 300)
        mandate.reserve(conn, MND, 200)
    assert ledger(conn) == {"reserved": 500, "spent": 0}
    with store.tx(conn):
        m = mandate.settle(conn, MND, 300)
    assert m["ledger"] == {"reserved": 200, "spent": 300} and ledger(conn) == {"reserved": 200, "spent": 300}
    with store.tx(conn):
        mandate.release(conn, MND, 200)
    assert ledger(conn) == {"reserved": 0, "spent": 300}


def test_ledger_never_negative_and_validates(db):
    _, conn = db
    put(conn, ledger={"reserved": 100, "spent": 0})
    for fn in (mandate.settle, mandate.release):
        with pytest.raises(HepError) as e, store.tx(conn):
            fn(conn, MND, 101)
        assert code(e) == "bad_state"
    assert ledger(conn) == {"reserved": 100, "spent": 0}
    for bad in (0, -5, 1.5, True, "5", None):
        with pytest.raises(HepError) as e, store.tx(conn):
            mandate.reserve(conn, MND, bad)
        assert code(e) == "bad_amount"
    with pytest.raises(RuntimeError):                 # вне транзакции
        mandate.reserve(conn, MND, 1)
    with pytest.raises(HepError) as e, store.tx(conn):
        mandate.reserve(conn, "mnd_нет", 1)
    assert code(e) == "no_mandate"


def test_ledger_after_revoke_and_expiry_still_closes(db):
    """reserve/settle/release статус и срок мандата не проверяют: открытые сделки закрываются всегда."""
    _, conn = db
    put(conn, status="revoked", valid_until="2020-01-01T00:00:00+00:00", ledger={"reserved": 400, "spent": 0})
    with store.tx(conn):
        mandate.settle(conn, MND, 150)
        mandate.release(conn, MND, 250)
    assert ledger(conn) == {"reserved": 0, "spent": 150}


def test_ledger_default_mandate_from_cfg(db):
    cfg, conn = db
    with store.tx(conn):
        mandate.reserve(conn, None, 40, cfg=cfg)
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"]["reserved"] == 40


# ---------------------------------------------------------------------------------- load_owned (R23)

def test_revoked_or_expired_lookup_for_read_and_cancel(db):
    _, conn = db
    put(conn, status="revoked")
    assert mandate.load_owned(conn, MND, "agent")["id"] == MND
    put(conn, valid_until="2020-01-01T00:00:00+00:00")
    assert mandate.load_owned(conn, MND, "agent")["id"] == MND
    put(conn, status="revoked", valid_until="2020-01-01T00:00:00+00:00")
    assert mandate.load_owned(conn, MND, "agent")["id"] == MND
    # load_checked отвергает по-прежнему
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "agent")
    assert code(e) == "mandate_revoked"
    put(conn, valid_until="2020-01-01T00:00:00+00:00")
    with pytest.raises(HepError) as e:
        mandate.load_checked(conn, MND, "agent")
    assert code(e) == "mandate_expired"


def test_load_owned_no_mandate_and_agent_mismatch(db):
    _, conn = db
    with pytest.raises(HepError) as e:
        mandate.load_owned(conn, "mnd_нет", "agent")
    assert code(e) == "no_mandate"
    for bad_id in (5, ["x"]):
        with pytest.raises(HepError) as e:
            mandate.load_owned(conn, bad_id, "agent")
        assert code(e) == "no_mandate"
    put(conn, agent="alice", status="revoked")        # отозван + чужой агент → agent_mismatch (статус не смотрим)
    with pytest.raises(HepError) as e:
        mandate.load_owned(conn, MND, "bob")
    assert code(e) == "agent_mismatch"
    assert mandate.load_owned(conn, MND, "alice")["agent"] == "alice"
    put(conn, agent="*")
    for bad in ("", None, 7):
        with pytest.raises(HepError) as e:
            mandate.load_owned(conn, MND, bad)
        assert code(e) == "agent_mismatch"
    put(conn, agent=...)
    with pytest.raises(HepError) as e:
        mandate.load_owned(conn, MND, "bob")
    assert code(e) == "agent_mismatch"


def test_load_owned_default_mandate_and_writes_nothing(db):
    cfg, conn = db
    assert mandate.load_owned(conn, None, "agent", cfg=cfg)["id"] == "mnd_demo"
    assert mandate.load_owned(conn, None, "agent")["id"] == "mnd_demo"
    put(conn)
    before = (conn.total_changes, store.doc_get(conn, "mandate", MND))
    assert not conn.in_transaction
    mandate.load_owned(conn, MND, "agent")
    mandate.load_checked(conn, MND, "agent")
    assert (conn.total_changes, store.doc_get(conn, "mandate", MND)) == before
    assert not conn.in_transaction


# ---------------------------------------------------------------------------------- get_mandate

def fund_account(conn, account, amount):
    with store.tx(conn):
        haatpay.mint(conn, account, amount, "тест")


def test_get_mandate_shape(db):
    _, conn = db
    put(conn, principal={"id": "demo", "name": "Демо", "kind": "legal_entity", "telegram": "@andrey"},
        templates=["hep.demo/*", "p.demo/*"], ledger={"reserved": 120, "spent": 80})
    r = mandate.get_mandate(conn, agent_id="agent", mandate_id=MND)
    assert r == {
        "id": MND, "status": "active", "valid_until": "2027-12-31T23:59:59+00:00",
        "principal": {"name": "Демо", "kind": "legal_entity"}, "account": "principal:demo",
        "balance": 10000, "templates": ["hep.demo/*", "p.demo/*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "reserved": 120, "spent": 80,
        "telegram_connected": False, "available_now": 500,
    }


def test_get_mandate_default_mandate_and_read_only(db):
    _, conn = db
    r = mandate.get_mandate(conn, agent_id="agent")          # HEP_MANDATE=mnd_demo
    assert r["id"] == "mnd_demo" and r["balance"] == 10000 and r["available_now"] == 500
    assert not conn.in_transaction
    changes = conn.total_changes
    mandate.get_mandate(conn, agent_id="agent", mandate_id="mnd_demo")
    assert conn.total_changes == changes
    with pytest.raises(TypeError):                           # только ключевые аргументы (R30)
        mandate.get_mandate(conn, "agent")


def test_get_mandate_same_four_steps(db):
    _, conn = db
    with pytest.raises(HepError) as e:
        mandate.get_mandate(conn, agent_id="agent", mandate_id="mnd_нет")
    assert code(e) == "no_mandate"
    put(conn, status="revoked", agent="other")
    with pytest.raises(HepError) as e:
        mandate.get_mandate(conn, agent_id="agent", mandate_id=MND)
    assert code(e) == "mandate_revoked"
    put(conn, valid_until="2020-01-01T00:00:00+00:00", agent="other")
    with pytest.raises(HepError) as e:
        mandate.get_mandate(conn, agent_id="agent", mandate_id=MND)
    assert code(e) == "mandate_expired"
    put(conn, agent="other")
    with pytest.raises(HepError) as e:
        mandate.get_mandate(conn, agent_id="agent", mandate_id=MND)
    assert code(e) == "agent_mismatch"
    with pytest.raises(HepError) as e:
        mandate.get_mandate(conn, agent_id="", mandate_id="mnd_demo")
    assert code(e) == "agent_mismatch"


def test_get_mandate_available_now(db):
    _, conn = db
    # 10 000 на кошельке, per_task 500 → 500
    put(conn, limits={"per_task": 500, "total": 5000})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["available_now"] == 500
    # траты до total − 100 → 100
    put(conn, limits={"per_task": 500, "total": 5000}, ledger={"reserved": 1000, "spent": 3900})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["available_now"] == 100
    # кошелёк 30 → 30
    fund_account(conn, "principal:poor", 30)
    put(conn, account="principal:poor", limits={"per_task": 500, "total": 5000})
    r = mandate.get_mandate(conn, agent_id="a", mandate_id=MND)
    assert (r["balance"], r["available_now"]) == (30, 30)
    # бюджет исчерпан и перерасход — не уходит в минус
    put(conn, limits={"per_task": 500, "total": 5000}, ledger={"reserved": 3000, "spent": 3000})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["available_now"] == 0
    # пустой кошелёк (счёта нет) → 0
    put(conn, account="principal:никого")
    r = mandate.get_mandate(conn, agent_id="a", mandate_id=MND)
    assert (r["balance"], r["available_now"]) == (0, 0)


def test_get_mandate_available_now_unset_limits(db):
    _, conn = db
    put(conn, limits={})                              # лимитов нет — ограничивает только кошелёк
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["available_now"] == 10000
    put(conn, limits={"total": 100}, ledger={"reserved": 10, "spent": 20})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["available_now"] == 70
    put(conn, limits={"per_task": 50})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["available_now"] == 50
    r = mandate.get_mandate(conn, agent_id="a", mandate_id=put(conn, limits=..., ledger=...)["id"])
    assert r["limits"] == {} and r["reserved"] == 0 and r["spent"] == 0 and r["available_now"] == 10000


def test_get_mandate_allow_drafts_default_false(db):
    _, conn = db
    put(conn, allow_drafts=...)
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["allow_drafts"] is False
    put(conn, allow_drafts="true")
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["allow_drafts"] is False


def test_get_mandate_telegram_connected(db):
    """Подключён — ник принципала указан и совпал с зарегистрированным в боте исполнителем."""
    _, conn = db
    put(conn, principal={"id": "p", "name": "П", "kind": "individual", "telegram": "@boss"})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["telegram_connected"] is False
    executors.register_executor(conn, chat_id=777, username="boss", name="Босс")
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["telegram_connected"] is True
    put(conn, principal={"id": "p", "name": "П", "kind": "individual", "telegram": None})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["telegram_connected"] is False
    put(conn, principal={"id": "p", "name": "П", "kind": "individual"})
    assert mandate.get_mandate(conn, agent_id="a", mandate_id=MND)["telegram_connected"] is False


def test_get_mandate_returns_copies(db):
    """Ответ не делит изменяемые объекты с документом в базе (правка ответа базу не меняет)."""
    _, conn = db
    put(conn)
    r = mandate.get_mandate(conn, agent_id="a", mandate_id=MND)
    r["templates"].append("x")
    r["limits"]["total"] = 1
    stored = store.doc_get(conn, "mandate", MND)
    assert stored["templates"] == ["*"] and stored["limits"]["total"] == 5000
