"""Тесты hep/haatpay.py (T05): ХаатПэй — сделки, двойная запись, выплата, возврат, аудит.

Критерий приёмки №14 (docs/implementation-plan.md): книга сходится, суммы целые,
операции идемпотентны. Предусловия строятся прямыми записями в базу и вызовами haatpay
(других задач здесь нет).
"""
import random

import pytest

from hep import haatpay, store
from hep.errors import HepError

PRINCIPAL = "principal:demo"
EXECUTOR = "executor:tg1"
FEE = haatpay.FEE_ACCOUNT


# ---------- помощники ----------

def _mint(conn, account, amount, memo="старт"):
    with store.tx(conn):
        return haatpay.mint(conn, account, amount, memo)


def _pay(conn, amount=100, *, payer=PRINCIPAL, key="pay:t1", task="t1"):
    with store.tx(conn):
        return haatpay.create_payment(
            conn, payer=payer, amount=amount, description=f"Задача ({task})",
            metadata={"task_id": task, "template": "hep.demo/walk@0.0.1"}, idem_key=key,
        )


def _payout(conn, deal_id, *, payee=EXECUTOR, pct=10, key="payout:t1"):
    with store.tx(conn):
        return haatpay.create_payout(conn, deal_id=deal_id, payee=payee, fee_pct=pct, idem_key=key)


def _refund(conn, deal_id, *, key="refund:t1", reason="отмена"):
    with store.tx(conn):
        return haatpay.create_refund(conn, deal_id=deal_id, reason=reason, idem_key=key)


def _n_entries(conn):
    return conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]


def _n_events(conn):
    return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]


def _raw_entry(conn, txn, account, amount):
    """Прямая запись в книгу в обход haatpay (порча данных)."""
    conn.execute(
        "INSERT INTO entries (txn, account, amount, memo, created_at) VALUES (?, ?, ?, 'x', '2026-11-13T09:00:00+00:00')",
        (txn, account, amount),
    )


def _bad_amount(call):
    with pytest.raises(HepError) as e:
        call()
    assert e.value.code == "bad_amount"


@pytest.fixture(autouse=True)
def _clock(frozen_clock):
    return frozen_clock


@pytest.fixture
def funded(conn):
    _mint(conn, PRINCIPAL, 10_000)
    return conn


@pytest.fixture
def scenario(funded):
    """Сделка выплачена, другая возвращена, третья открыта; книга чистая."""
    conn = funded
    d1 = _pay(conn, 100, key="pay:a", task="a")
    _payout(conn, d1["id"], key="payout:a")
    d2 = _pay(conn, 50, key="pay:b", task="b")
    _refund(conn, d2["id"], key="refund:b")
    _pay(conn, 30, key="pay:c", task="c")
    assert haatpay.audit(conn)["ok"] is True
    return conn


# ---------- mint и баланс ----------

def test_mint_and_balance(conn):
    assert haatpay.balance(conn, PRINCIPAL) == 0
    txn = _mint(conn, PRINCIPAL, 10_000, "стартовый бюджет")
    assert txn.startswith("mint_")
    assert haatpay.balance(conn, PRINCIPAL) == 10_000
    assert haatpay.balance(conn, haatpay.EMISSION) == -10_000
    legs = conn.execute("SELECT account, amount, memo FROM entries WHERE txn = ? ORDER BY id", (txn,)).fetchall()
    assert [(r["account"], r["amount"]) for r in legs] == [(haatpay.EMISSION, -10_000), (PRINCIPAL, 10_000)]
    assert {r["memo"] for r in legs} == {"стартовый бюджет"}
    _mint(conn, PRINCIPAL, 5)
    assert haatpay.balance(conn, PRINCIPAL) == 10_005
    assert type(haatpay.balance(conn, PRINCIPAL)) is int
    assert haatpay.balance(conn, "executor:nobody") == 0


def test_history_newest_first(conn):
    _mint(conn, PRINCIPAL, 100, "первый")
    _mint(conn, PRINCIPAL, 200, "второй")
    _mint(conn, PRINCIPAL, 300, "третий")
    h = haatpay.history(conn, PRINCIPAL, limit=2)
    assert [x["amount"] for x in h] == [300, 200]
    assert set(h[0]) == {"txn", "amount", "memo", "created_at"}
    assert h[0]["memo"] == "третий"
    assert h[0]["created_at"] == "2026-11-13T09:00:00+00:00"
    assert len(haatpay.history(conn, PRINCIPAL)) == 3
    assert haatpay.history(conn, "executor:nobody") == []


@pytest.mark.parametrize("bad", [0, -1, 1.5, 100.0, "10", None, True, False, haatpay.MAX_AMOUNT + 1])
def test_mint_rejects_bad_amount(conn, bad):
    with store.tx(conn):
        with pytest.raises(HepError) as e:
            haatpay.mint(conn, PRINCIPAL, bad, "x")
    assert e.value.code == "bad_amount"
    assert _n_entries(conn) == 0


@pytest.mark.parametrize("acct", ["", "emission", "fee:haat", "deal:x", "nobody", "principal:", "executor:"])
def test_mint_only_to_wallets(conn, acct):
    with store.tx(conn):
        with pytest.raises(HepError) as e:
            haatpay.mint(conn, acct, 10, "x")
    assert e.value.code == "bad_state"
    assert _n_entries(conn) == 0


# ---------- оплата ----------

def test_payment_opens_deal(funded):
    conn = funded
    deal = _pay(conn, 100)
    assert deal["id"].startswith("deal_")
    assert deal["status"] == "opened"
    assert deal["test"] is True
    assert deal["balance"] == {"value": 100, "currency": "HAT"}
    assert deal["payment"]["id"].startswith("pay_")
    assert deal["payment"]["status"] == "succeeded"
    assert deal["payment"]["amount"] == {"value": 100, "currency": "HAT"}
    assert deal["payment"]["payment_method"] == {"type": "haat_wallet", "account": PRINCIPAL}
    assert deal["metadata"] == {"task_id": "t1", "template": "hep.demo/walk@0.0.1"}
    assert deal["description"] == "Задача (t1)"
    assert deal["created_at"] == "2026-11-13T09:00:00+00:00"
    assert haatpay.balance(conn, PRINCIPAL) == 9_900
    assert haatpay.balance(conn, f"deal:{deal['id']}") == 100
    # документы лежат в doc: deal и payment
    assert store.doc_get(conn, "deal", deal["id"])["status"] == "opened"
    pay = store.doc_get(conn, "payment", deal["payment"]["id"])
    assert pay["status"] == "succeeded" and pay["test"] is True
    assert pay["amount"] == {"value": 100, "currency": "HAT"}
    assert pay["payment_method"] == {"type": "haat_wallet", "account": PRINCIPAL}
    # одна проводка pay_…, две ноги, сумма ноль
    legs = conn.execute("SELECT txn, account, amount FROM entries WHERE txn = ?", (deal["payment"]["id"],)).fetchall()
    assert sorted((r["account"], r["amount"]) for r in legs) == sorted(
        [(PRINCIPAL, -100), (f"deal:{deal['id']}", 100)]
    )
    assert haatpay.get_deal(conn, deal["id"]) == deal
    assert haatpay.audit(conn)["ok"] is True


def test_payment_insufficient_funds(conn):
    _mint(conn, PRINCIPAL, 99)
    before = (_n_entries(conn), _n_events(conn))
    with pytest.raises(HepError) as e:
        _pay(conn, 100)
    assert e.value.code == "insufficient_funds"
    assert (_n_entries(conn), _n_events(conn)) == before
    assert store.doc_list(conn, "deal") == [] and store.doc_list(conn, "payment") == []
    assert haatpay.balance(conn, PRINCIPAL) == 99
    # ровно весь баланс — можно, кошелёк уходит в ноль, не в минус
    deal = _pay(conn, 99, key="pay:exact")
    assert haatpay.balance(conn, PRINCIPAL) == 0
    assert deal["balance"]["value"] == 99
    # а на пустом кошельке нельзя
    with pytest.raises(HepError) as e:
        _pay(conn, 1, key="pay:more")
    assert e.value.code == "insufficient_funds"
    assert haatpay.balance(conn, PRINCIPAL) == 0


@pytest.mark.parametrize("bad", [0, -5, 1.5, 100.0, "100", None, True, haatpay.MAX_AMOUNT + 1])
def test_bad_amount_zero_and_float(funded, bad):
    before = (_n_entries(funded), _n_events(funded))
    _bad_amount(lambda: _pay(funded, bad))
    assert (_n_entries(funded), _n_events(funded)) == before
    assert store.doc_list(funded, "deal") == []


def test_payer_must_be_wallet(funded):
    for payer in ("emission", "fee:haat", "deal:x", "", "nobody"):
        with pytest.raises(HepError) as e:
            _pay(funded, 10, payer=payer, key=f"k:{payer}")
        assert e.value.code == "bad_state"
    assert haatpay.balance(funded, haatpay.EMISSION) == -10_000


def test_payment_needs_idem_key(funded):
    for bad in ("", None, 5):
        with pytest.raises(HepError) as e:
            _pay(funded, 10, key=bad)
        assert e.value.code == "bad_input"


# ---------- выплата ----------

def test_payout_100_fee_10(funded):
    conn = funded
    deal = _pay(conn, 100)
    po = _payout(conn, deal["id"])
    assert po["id"].startswith("po_")
    assert po["status"] == "succeeded" and po["test"] is True
    assert po["gross"] == {"value": 100, "currency": "HAT"}
    assert po["fee"] == {"value": 10, "currency": "HAT"}
    assert po["amount"] == {"value": 90, "currency": "HAT"}
    assert po["payout_destination"] == {"type": "haat_wallet", "account": EXECUTOR}
    assert po["deal"] == {"id": deal["id"]}
    assert po["receipt"] is None
    assert haatpay.balance(conn, EXECUTOR) == 90
    assert haatpay.balance(conn, FEE) == 10
    assert haatpay.balance(conn, f"deal:{deal['id']}") == 0
    assert haatpay.balance(conn, PRINCIPAL) == 9_900
    closed = haatpay.get_deal(conn, deal["id"])
    assert closed["status"] == "closed" and closed["balance"]["value"] == 0
    assert store.doc_get(conn, "deal", deal["id"])["status"] == "closed"
    assert store.doc_get(conn, "payout", po["id"]) == po
    legs = conn.execute("SELECT account, amount FROM entries WHERE txn = ?", (po["id"],)).fetchall()
    assert sorted((r["account"], r["amount"]) for r in legs) == sorted(
        [(f"deal:{deal['id']}", -100), (EXECUTOR, 90), (FEE, 10)]
    )
    assert haatpay.audit(conn)["ok"] is True


def test_fee_rounding(funded):
    """Правило округления (docs/haatpay.md, счёт fee:haat): комиссия = gross * pct // 100 —
    вниз до целого хаатика, в пользу исполнителя. С 15 ħ при 10% комиссия 1 ħ, исполнителю 14;
    с 5 ħ комиссии нет, исполнителю 5. Дробных хаатиков не существует."""
    assert haatpay.fee_for(15, 10) == 1
    assert haatpay.fee_for(5, 10) == 0
    assert haatpay.fee_for(100, 10) == 10
    assert haatpay.fee_for(9, 10) == 0
    assert haatpay.fee_for(19, 10) == 1
    assert haatpay.fee_for(1, 0) == 0
    assert haatpay.fee_for(7, 100) == 7
    for gross, fee, net in [(15, 1, 14), (5, 0, 5)]:
        conn = funded
        deal = _pay(conn, gross, key=f"pay:{gross}", task=f"t{gross}")
        e_before, f_before = haatpay.balance(conn, EXECUTOR), haatpay.balance(conn, FEE)
        po = _payout(conn, deal["id"], key=f"payout:{gross}")
        assert (po["gross"]["value"], po["fee"]["value"], po["amount"]["value"]) == (gross, fee, net)
        assert haatpay.balance(conn, EXECUTOR) - e_before == net
        assert haatpay.balance(conn, FEE) - f_before == fee
    assert haatpay.audit(funded)["ok"] is True


def test_fee_for_is_integer_only_and_conserving():
    for gross in range(0, 400):
        for pct in (0, 1, 5, 10, 33, 50, 99, 100):
            fee = haatpay.fee_for(gross, pct)
            assert type(fee) is int
            assert fee == gross * pct // 100
            assert 0 <= fee <= gross
            assert fee + (gross - fee) == gross
    for bad in (10.0, "10", None, True):
        _bad_amount(lambda: haatpay.fee_for(bad, 10))
        _bad_amount(lambda: haatpay.fee_for(100, bad))
    for bad_pct in (-1, 101):
        _bad_amount(lambda: haatpay.fee_for(100, bad_pct))
    _bad_amount(lambda: haatpay.fee_for(-1, 10))


def test_zero_fee_writes_no_zero_leg(funded):
    deal = _pay(funded, 5)
    po = _payout(funded, deal["id"])
    rows = funded.execute("SELECT account, amount FROM entries WHERE txn = ?", (po["id"],)).fetchall()
    assert sorted((r["account"], r["amount"]) for r in rows) == sorted([(f"deal:{deal['id']}", -5), (EXECUTOR, 5)])
    assert funded.execute("SELECT COUNT(*) FROM entries WHERE amount = 0").fetchone()[0] == 0
    assert po["fee"] == {"value": 0, "currency": "HAT"}
    assert haatpay.balance(funded, FEE) == 0


def test_full_fee_writes_no_zero_net_leg(funded):
    """fee_pct=100 — комиссия забирает всё; нулевая нога исполнителю не пишется."""
    deal = _pay(funded, 7)
    po = _payout(funded, deal["id"], pct=100)
    assert po["fee"]["value"] == 7 and po["amount"]["value"] == 0
    assert funded.execute("SELECT COUNT(*) FROM entries WHERE amount = 0").fetchone()[0] == 0
    assert haatpay.balance(funded, FEE) == 7
    assert haatpay.audit(funded)["ok"] is True


def test_payout_validates_arguments(funded):
    deal = _pay(funded, 100)
    for bad_pct in (-1, 101, 10.0, "10", None, True):
        _bad_amount(lambda: _payout(funded, deal["id"], pct=bad_pct, key=f"k{bad_pct}"))
    for payee in ("", "emission", "fee:haat", f"deal:{deal['id']}", "nobody"):
        with pytest.raises(HepError) as e:
            _payout(funded, deal["id"], payee=payee, key=f"k:{payee}")
        assert e.value.code == "bad_state"
    with pytest.raises(HepError) as e:
        _payout(funded, "deal_missing", key="k:missing")
    assert e.value.code == "bad_state"
    # ничего не записано, сделка по-прежнему открыта
    assert haatpay.get_deal(funded, deal["id"])["status"] == "opened"
    assert haatpay.balance(funded, f"deal:{deal['id']}") == 100
    assert haatpay.audit(funded)["ok"] is True


# ---------- возврат ----------

def test_refund_returns_all(funded):
    conn = funded
    deal = _pay(conn, 100)
    rf = _refund(conn, deal["id"], reason="отмена")
    assert rf["id"].startswith("rf_")
    assert rf["status"] == "succeeded" and rf["test"] is True
    assert rf["amount"] == {"value": 100, "currency": "HAT"}
    assert rf["deal"] == {"id": deal["id"]}
    assert rf["reason"] == "отмена"
    assert haatpay.balance(conn, PRINCIPAL) == 10_000
    assert haatpay.balance(conn, f"deal:{deal['id']}") == 0
    assert haatpay.balance(conn, FEE) == 0
    closed = haatpay.get_deal(conn, deal["id"])
    assert closed["status"] == "closed" and closed["balance"]["value"] == 0
    assert store.doc_get(conn, "refund", rf["id"]) == rf
    legs = conn.execute("SELECT account, amount FROM entries WHERE txn = ?", (rf["id"],)).fetchall()
    assert sorted((r["account"], r["amount"]) for r in legs) == sorted(
        [(f"deal:{deal['id']}", -100), (PRINCIPAL, 100)]
    )
    assert haatpay.audit(conn)["ok"] is True


def test_refund_goes_to_original_payer(conn):
    _mint(conn, "principal:a", 100)
    _mint(conn, "principal:b", 100)
    deal = _pay(conn, 40, payer="principal:b", key="pay:x")
    _refund(conn, deal["id"], key="refund:x")
    assert haatpay.balance(conn, "principal:a") == 100
    assert haatpay.balance(conn, "principal:b") == 100


def test_refund_unknown_deal_bad_state(funded):
    with pytest.raises(HepError) as e:
        _refund(funded, "deal_nope")
    assert e.value.code == "bad_state"


# ---------- идемпотентность ----------

def test_idempotent_payment_and_payout(funded):
    conn = funded
    d1 = _pay(conn, 100)
    entries, events, docs = _n_entries(conn), _n_events(conn), len(store.doc_list(conn, "deal"))
    d2 = _pay(conn, 100)
    assert d2["id"] == d1["id"] and d2 == d1
    assert (_n_entries(conn), _n_events(conn), len(store.doc_list(conn, "deal"))) == (entries, events, docs)
    assert haatpay.balance(conn, PRINCIPAL) == 9_900
    assert store.doc_get(conn, "idem", "pay:t1")["object_id"] == d1["id"]
    assert store.doc_get(conn, "idem", "pay:t1")["kind"] == "payment"

    p1 = _payout(conn, d1["id"])
    entries, events = _n_entries(conn), _n_events(conn)
    p2 = _payout(conn, d1["id"])          # повтор по тому же ключу — тот же объект, хотя сделка уже закрыта
    assert p2["id"] == p1["id"] and p2 == p1
    assert (_n_entries(conn), _n_events(conn)) == (entries, events)
    assert haatpay.balance(conn, EXECUTOR) == 90 and haatpay.balance(conn, FEE) == 10
    assert store.doc_get(conn, "idem", "payout:t1") == {
        "kind": "payout", "object_id": p1["id"], "request": {"deal_id": d1["id"], "payee": EXECUTOR},
    }


def test_idempotent_refund(funded):
    conn = funded
    deal = _pay(conn, 100)
    r1 = _refund(conn, deal["id"])
    entries, events = _n_entries(conn), _n_events(conn)
    r2 = _refund(conn, deal["id"])
    assert r2 == r1
    assert (_n_entries(conn), _n_events(conn)) == (entries, events)
    assert haatpay.balance(conn, PRINCIPAL) == 10_000


def test_idem_key_conflicts(funded):
    conn = funded
    deal = _pay(conn, 100)
    entries = _n_entries(conn)
    # тот же ключ, другая сумма или другой плательщик — не молча тот же объект
    for kw in ({"amount": 101}, {"payer": "principal:other"}):
        with pytest.raises(HepError) as e:
            _pay(conn, **{"amount": 100, **kw})
        assert e.value.code == "idempotency_conflict"
    # ключ уже занят оплатой — выплатой его не использовать
    with pytest.raises(HepError) as e:
        _payout(conn, deal["id"], key="pay:t1")
    assert e.value.code == "idempotency_conflict"
    # повтор выплаты другому получателю
    _payout(conn, deal["id"], key="po:k")
    with pytest.raises(HepError) as e:
        _payout(conn, deal["id"], payee="executor:tg2", key="po:k")
    assert e.value.code == "idempotency_conflict"
    # повтор выплаты с ключом возврата
    with pytest.raises(HepError) as e:
        _refund(conn, deal["id"], key="po:k")
    assert e.value.code == "idempotency_conflict"
    assert haatpay.balance(conn, "executor:tg2") == 0
    assert _n_entries(conn) == entries + 3     # только настоящая выплата


def test_payout_after_refund_bad_state(funded):
    conn = funded
    deal = _pay(conn, 100)
    _refund(conn, deal["id"])
    entries, events = _n_entries(conn), _n_events(conn)
    with pytest.raises(HepError) as e:
        _payout(conn, deal["id"], key="payout:new")
    assert e.value.code == "bad_state"
    assert (_n_entries(conn), _n_events(conn)) == (entries, events)
    assert haatpay.balance(conn, EXECUTOR) == 0 and haatpay.balance(conn, FEE) == 0
    assert store.doc_get(conn, "idem", "payout:new") is None   # неудавшаяся операция не занимает ключ


def test_refund_after_payout_and_double_close_bad_state(funded):
    conn = funded
    deal = _pay(conn, 100)
    _payout(conn, deal["id"])
    for call in (
        lambda: _refund(conn, deal["id"], key="refund:new"),
        lambda: _payout(conn, deal["id"], key="payout:new"),
    ):
        with pytest.raises(HepError) as e:
            call()
        assert e.value.code == "bad_state"
    assert haatpay.balance(conn, PRINCIPAL) == 9_900
    assert haatpay.balance(conn, EXECUTOR) == 90 and haatpay.balance(conn, FEE) == 10
    d2 = _pay(conn, 10, key="pay:2", task="t2")
    _refund(conn, d2["id"], key="refund:2")
    with pytest.raises(HepError) as e:
        _refund(conn, d2["id"], key="refund:2b")
    assert e.value.code == "bad_state"
    assert haatpay.audit(conn)["ok"] is True


# ---------- события ----------

def test_pay_events_have_no_recipients(funded):
    conn = funded
    d1 = _pay(conn, 100, key="pay:a", task="ta")
    _payout(conn, d1["id"], key="payout:a")
    d2 = _pay(conn, 20, key="pay:b", task="tb")
    _refund(conn, d2["id"], key="refund:b")
    rows = conn.execute("SELECT id, kind, task_id, data FROM events ORDER BY id").fetchall()
    assert [r["kind"] for r in rows] == [
        "pay.mint.succeeded",
        "pay.deal.opened", "pay.payout.succeeded", "pay.deal.closed",
        "pay.deal.opened", "pay.refund.succeeded", "pay.deal.closed",
    ]
    assert all(r["kind"].startswith("pay.") for r in rows)
    assert conn.execute("SELECT COUNT(*) FROM event_delivery").fetchone()[0] == 0
    assert store.pending_deliveries(conn) == []
    # task_id берётся из metadata сделки; данные события — объект ХаатПэй
    assert [r["task_id"] for r in rows] == [None, "ta", "ta", "ta", "tb", "tb", "tb"]
    opened = store.loads(rows[1]["data"])
    assert opened["id"] == d1["id"] and opened["status"] == "opened"
    payout = store.loads(rows[2]["data"])
    assert payout["amount"]["value"] == 90 and payout["fee"]["value"] == 10
    closed = store.loads(rows[3]["data"])
    assert closed["id"] == d1["id"] and closed["status"] == "closed" and closed["balance"]["value"] == 0
    refund = store.loads(rows[5]["data"])
    assert refund["amount"]["value"] == 20
    mint = store.loads(rows[0]["data"])
    assert mint["account"] == PRINCIPAL and mint["amount"] == {"value": 10_000, "currency": "HAT"}


# ---------- транзакции ----------

def test_operations_require_open_transaction(funded):
    conn = funded
    deal = _pay(conn, 10)
    e0, ev0 = _n_entries(conn), _n_events(conn)
    calls = [
        lambda: haatpay.mint(conn, PRINCIPAL, 5, "x"),
        lambda: haatpay.create_payment(conn, payer=PRINCIPAL, amount=5, description="d", metadata={}, idem_key="k"),
        lambda: haatpay.create_payout(conn, deal_id=deal["id"], payee=EXECUTOR, fee_pct=10, idem_key="k"),
        lambda: haatpay.create_refund(conn, deal_id=deal["id"], reason="r", idem_key="k"),
    ]
    for call in calls:
        with pytest.raises(RuntimeError):
            call()
    assert (_n_entries(conn), _n_events(conn)) == (e0, ev0)


def test_rollback_leaves_no_trace(funded):
    conn = funded
    e0, ev0 = _n_entries(conn), _n_events(conn)
    with pytest.raises(RuntimeError):
        with store.tx(conn):
            deal = haatpay.create_payment(
                conn, payer=PRINCIPAL, amount=100, description="d", metadata={"task_id": "t9"}, idem_key="pay:t9"
            )
            haatpay.create_payout(conn, deal_id=deal["id"], payee=EXECUTOR, fee_pct=10, idem_key="po:t9")
            raise RuntimeError("сбой после выплаты")
    assert (_n_entries(conn), _n_events(conn)) == (e0, ev0)
    assert store.doc_list(conn, "deal") == [] and store.doc_list(conn, "payout") == []
    assert store.doc_get(conn, "idem", "pay:t9") is None
    assert haatpay.balance(conn, PRINCIPAL) == 10_000


def test_ops_compose_inside_one_outer_tx(funded):
    """Вызывающий (core) делает несколько операций в одной транзакции: всё или ничего."""
    conn = funded
    with store.tx(conn):
        d = haatpay.create_payment(conn, payer=PRINCIPAL, amount=100, description="d", metadata={}, idem_key="a")
        haatpay.create_payout(conn, deal_id=d["id"], payee=EXECUTOR, fee_pct=10, idem_key="b")
    assert haatpay.balance(conn, EXECUTOR) == 90


# ---------- аудит ----------

def test_audit_ok_and_detects_corruption(scenario):
    conn = scenario
    a = haatpay.audit(conn)
    assert a["ok"] is True
    assert a["total"] == 0
    assert a["negative"] == [] and a["open_mismatch"] == [] and a["closed_nonzero"] == []
    # непарная нога
    _raw_entry(conn, "evil_1", EXECUTOR, 7)
    bad = haatpay.audit(conn)
    assert bad["ok"] is False
    assert bad["total"] == 7


def test_audit_total_is_zero_and_emission_equals_minted(funded):
    a = haatpay.audit(funded)
    assert a["ok"] is True and a["total"] == 0
    # emission — единственный счёт в минусе, и это не нарушение
    assert haatpay.balance(funded, haatpay.EMISSION) < 0
    assert a["negative"] == []


def test_audit_detects_negative_account_with_zero_total(scenario):
    conn = scenario
    _raw_entry(conn, "evil_neg", "executor:tg9", -5)
    _raw_entry(conn, "evil_neg", FEE, 5)       # проводка парная, общий итог 0, но кошелёк в минусе
    a = haatpay.audit(conn)
    assert a["total"] == 0
    assert a["negative"] == ["executor:tg9"]
    assert a["ok"] is False


def test_audit_detects_closed_deal_nonzero(scenario):
    conn = scenario
    closed = [d for d in store.doc_list(conn, "deal") if d["status"] == "closed"][0]
    _raw_entry(conn, "evil_c", f"deal:{closed['id']}", 3)
    _raw_entry(conn, "evil_c", haatpay.EMISSION, -3)
    a = haatpay.audit(conn)
    assert a["closed_nonzero"] == [closed["id"]]
    assert a["ok"] is False and a["total"] == 0


def test_audit_detects_open_deal_mismatch(scenario):
    conn = scenario
    opened = [d for d in store.doc_list(conn, "deal") if d["status"] == "opened"][0]
    _raw_entry(conn, "evil_o", f"deal:{opened['id']}", -1)
    _raw_entry(conn, "evil_o", FEE, 1)
    a = haatpay.audit(conn)
    assert a["open_mismatch"] == [opened["id"]]
    assert a["ok"] is False


def test_audit_detects_unbalanced_txns_cancelling_out(scenario):
    conn = scenario
    _raw_entry(conn, "evil_a", EXECUTOR, 4)
    _raw_entry(conn, "evil_b", haatpay.EMISSION, -4)    # итог 0, но обе проводки непарные
    a = haatpay.audit(conn)
    assert a["total"] == 0
    assert sorted(a["unbalanced"]) == ["evil_a", "evil_b"]
    assert a["ok"] is False


def test_audit_detects_non_integer_amounts(scenario):
    conn = scenario
    _raw_entry(conn, "evil_f", EXECUTOR, 0.5)
    _raw_entry(conn, "evil_f", FEE, -0.5)
    a = haatpay.audit(conn)
    assert a["non_integer"] != []
    assert a["ok"] is False


def test_audit_on_empty_book(conn):
    a = haatpay.audit(conn)
    assert a["ok"] is True and a["total"] == 0


# ---------- инварианты на случайных сценариях ----------

@pytest.mark.parametrize("seed", range(8))
def test_random_scenarios_keep_the_book_balanced(conn, seed):
    rnd = random.Random(seed)
    wallets = ["principal:p1", "principal:p2", "executor:e1", "executor:e2"]
    minted = 0
    for w in wallets[:2]:
        amt = rnd.randint(50, 500)
        _mint(conn, w, amt)
        minted += amt
    open_deals = []
    for i in range(60):
        op = rnd.choice(["pay", "pay", "payout", "refund", "mint", "overspend"])
        if op == "pay":
            payer = rnd.choice(wallets[:2])
            amount = rnd.randint(1, 80)
            try:
                d = _pay(conn, amount, payer=payer, key=f"pay:{i}", task=f"t{i}")
                open_deals.append(d["id"])
            except HepError as e:
                assert e.code == "insufficient_funds"
                assert haatpay.balance(conn, payer) < amount
        elif op == "payout" and open_deals:
            _payout(conn, open_deals.pop(rnd.randrange(len(open_deals))), payee=rnd.choice(wallets[2:]),
                    pct=rnd.choice([0, 10, 10, 33, 100]), key=f"po:{i}")
        elif op == "refund" and open_deals:
            _refund(conn, open_deals.pop(rnd.randrange(len(open_deals))), key=f"rf:{i}")
        elif op == "mint":
            amt = rnd.randint(1, 100)
            _mint(conn, rnd.choice(wallets[:2]), amt)
            minted += amt
        elif op == "overspend":
            payer = rnd.choice(wallets[:2])
            with pytest.raises(HepError):
                _pay(conn, haatpay.balance(conn, payer) + 1, payer=payer, key=f"over:{i}")
        a = haatpay.audit(conn)
        assert a["ok"] is True, a
    # сумма всех проводок — ноль; сумма всех остатков вне эмиссии == выпущенному
    assert conn.execute("SELECT SUM(amount) FROM entries").fetchone()[0] == 0
    accounts = [r["account"] for r in conn.execute("SELECT DISTINCT account FROM entries")]
    non_emission = sum(haatpay.balance(conn, a) for a in accounts if a != haatpay.EMISSION)
    assert non_emission == minted
    assert haatpay.balance(conn, haatpay.EMISSION) == -minted
    assert all(haatpay.balance(conn, a) >= 0 for a in accounts if a != haatpay.EMISSION)
    assert all(type(r[0]) is int for r in conn.execute("SELECT amount FROM entries"))
    # открытые сделки держат ровно оплату
    for did in open_deals:
        assert haatpay.get_deal(conn, did)["balance"]["value"] == haatpay.get_deal(conn, did)["payment"]["amount"]["value"]
