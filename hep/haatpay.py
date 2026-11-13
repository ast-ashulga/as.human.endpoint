"""ХаатПэй — заглушка платёжного контура (T05). Источник правил — docs/haatpay.md.

Деньги — только целые хаатики (HAT, ħ); `float` в денежных путях запрещён. Каждое движение —
проводка: несколько строк `entries` с одним `txn`, сумма ног равна нулю. Баланс счёта — сумма
его ног. Объекты (`deal`, `payment`, `payout`, `refund`) лежат в `doc`.

Все функции работают внутри транзакции вызывающего (contracts.md §2) и сами её не открывают;
вызов вне транзакции — ошибка программиста (`RuntimeError`), чтобы многоножная проводка
не записалась частично. Ошибки предметной области: `insufficient_funds`, `bad_amount`,
`bad_state` (HepError), для повтора ключа с другими параметрами — `idempotency_conflict`.
"""
from hep import clock, store
from hep.errors import HepError

FEE_ACCOUNT = "fee:haat"
EMISSION = "emission"
MAX_AMOUNT = 10**12   # потолок одной суммы: далеко от границы int64 в SQLite, суммы не переполнят SUM
CURRENCY = "HAT"
_WALLET_PREFIXES = ("principal:", "executor:")


# ---------- проверки ----------

def _require_tx(conn) -> None:
    if not conn.in_transaction:
        raise RuntimeError("haatpay: операция вызвана вне транзакции (store.tx)")


def _check_amount(amount) -> int:
    """Сумма операции: целое (не bool), 1 ≤ amount ≤ MAX_AMOUNT; иначе bad_amount."""
    if type(amount) is not int or amount < 1 or amount > MAX_AMOUNT:
        raise HepError(
            "bad_amount",
            f"Сумма должна быть целым числом хаатиков от 1 до {MAX_AMOUNT}",
            {"amount": repr(amount)},
        )
    return amount


def _check_pct(pct) -> int:
    if type(pct) is not int or pct < 0 or pct > 100:
        raise HepError("bad_amount", "Комиссия — целое число процентов от 0 до 100", {"fee_pct": pct})
    return pct


def _check_wallet(account) -> str:
    """Кошелёк принципала или исполнителя; эмиссия, комиссия и счета сделок — не кошельки."""
    if (
        not isinstance(account, str)
        or not account.startswith(_WALLET_PREFIXES)
        or not account.split(":", 1)[1]
    ):
        raise HepError("bad_state", "Счёт должен быть кошельком: principal:<id> или executor:<id>", {"account": account})
    return account


def _check_key(idem_key) -> str:
    if not isinstance(idem_key, str) or not idem_key:
        raise HepError("bad_input", "Нужен непустой ключ идемпотентности (idem_key)")
    return idem_key


def _now() -> str:
    return clock.iso(clock.now())


def _amt(value: int) -> dict:
    return {"value": value, "currency": CURRENCY}


def _deal_account(deal_id: str) -> str:
    return f"deal:{deal_id}"


def _fresh_id(conn, prefix: str, kind: str | None) -> str:
    """Новый id; у doc — проверка на занятость, у проводок (kind=None) — по entries.txn."""
    while True:
        new = store.new_id(prefix)
        if kind is not None:
            taken = store.doc_get(conn, kind, new) is not None
        else:
            taken = conn.execute("SELECT 1 FROM entries WHERE txn = ? LIMIT 1", (new,)).fetchone() is not None
        if not taken:
            return new


# ---------- книга ----------

def balance(conn, account: str) -> int:
    """Сумма ног счёта (0, если ног нет)."""
    row = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM entries WHERE account = ?", (account,)).fetchone()
    return int(row[0])


def history(conn, account: str, limit: int = 10) -> list[dict]:
    """[{txn, amount, memo, created_at}] новые сверху."""
    rows = conn.execute(
        "SELECT txn, amount, memo, created_at FROM entries WHERE account = ? ORDER BY id DESC LIMIT ?",
        (account, int(limit)),
    )
    return [{"txn": r["txn"], "amount": r["amount"], "memo": r["memo"], "created_at": r["created_at"]} for r in rows]


def fee_for(gross: int, pct: int) -> int:
    """Комиссия: gross * pct // 100 — вниз до целого хаатика, в пользу исполнителя
    (с 15 ħ при 10% — 1 ħ, с 5 ħ — 0; docs/haatpay.md, счёт fee:haat). Дробей нет."""
    if type(gross) is not int or gross < 0:
        raise HepError("bad_amount", "Сумма должна быть целым неотрицательным числом хаатиков", {"gross": gross})
    return gross * _check_pct(pct) // 100


def _post(conn, txn: str, legs: list[tuple[str, int, str]]) -> None:
    """Записать проводку. legs — [(счёт, сумма, memo)]; нулевые ноги не пишутся; сумма ног — 0;
    списание не уводит счёт (кроме emission) в минус — проверка до записи, частичной проводки нет."""
    legs = [leg for leg in legs if leg[1] != 0]
    if any(type(amount) is not int for _, amount, _ in legs) or sum(amount for _, amount, _ in legs) != 0:
        raise ValueError(f"haatpay: проводка {txn} не сходится или содержит не-целые суммы")
    delta: dict[str, int] = {}
    for account, amount, _ in legs:
        delta[account] = delta.get(account, 0) + amount
    for account, d in delta.items():
        if d < 0 and account != EMISSION and balance(conn, account) + d < 0:
            raise HepError(
                "insufficient_funds",
                "Недостаточно хаатиков на счёте",
                {"account": account, "need": -d, "have": balance(conn, account)},
            )
    created = _now()
    for account, amount, memo in legs:
        conn.execute(
            "INSERT INTO entries (txn, account, amount, memo, created_at) VALUES (?, ?, ?, ?, ?)",
            (txn, account, amount, memo, created),
        )


def _emit(conn, kind: str, data: dict, task_id: str | None = None) -> None:
    """pay.* события в бот не доставляются: получателей нет."""
    store.event_insert(conn, kind, task_id, data, [])


def _task_id(deal: dict) -> str | None:
    meta = deal.get("metadata")
    tid = meta.get("task_id") if isinstance(meta, dict) else None
    return tid if isinstance(tid, str) else None


# ---------- идемпотентность ----------

def _idem_lookup(conn, idem_key: str, kind: str, request: dict) -> str | None:
    """object_id ранее выполненной операции или None. Тот же ключ с другим видом операции
    или другими параметрами — idempotency_conflict (молча вернуть чужой объект нельзя)."""
    rec = store.doc_get(conn, "idem", idem_key)
    if rec is None:
        return None
    if rec.get("kind") != kind or rec.get("request") != request:
        raise HepError(
            "idempotency_conflict",
            "Ключ идемпотентности уже использован для другой операции",
            {"idem_key": idem_key, "kind": rec.get("kind")},
        )
    return rec["object_id"]


def _idem_store(conn, idem_key: str, kind: str, object_id: str, request: dict) -> None:
    store.doc_put(conn, "idem", idem_key, {"kind": kind, "object_id": object_id, "request": request})


# ---------- операции ----------

def mint(conn, account: str, amount: int, memo: str) -> str:
    """Эмиссия: emission −amount, account +amount. Возвращает txn id (mint_…). Событие pay.mint.succeeded."""
    _require_tx(conn)
    _check_amount(amount)
    _check_wallet(account)
    txn = _fresh_id(conn, "mint", None)
    _post(conn, txn, [(EMISSION, -amount, memo), (account, amount, memo)])
    _emit(conn, "pay.mint.succeeded", {"id": txn, "account": account, "amount": _amt(amount), "memo": memo})
    return txn


def get_deal(conn, deal_id) -> dict:
    """Сделка; баланс считается по книге, а не берётся из документа."""
    doc = store.doc_get(conn, "deal", deal_id) if isinstance(deal_id, str) else None
    if doc is None:
        raise HepError("bad_state", "Сделка не найдена", {"deal_id": deal_id})
    doc["balance"] = _amt(balance(conn, _deal_account(deal_id)))
    return doc


def create_payment(conn, *, payer: str, amount: int, description: str, metadata: dict, idem_key: str) -> dict:
    """Открыть сделку и оплатить: payer −amount, deal:<id> +amount. Повтор idem_key → тот же deal.
    amount < 1 → bad_amount; balance(payer) < amount → insufficient_funds. Событие pay.deal.opened."""
    _require_tx(conn)
    _check_amount(amount)
    _check_wallet(payer)
    _check_key(idem_key)
    if not isinstance(metadata, dict):
        raise HepError("bad_input", "metadata должен быть объектом")
    request = {"payer": payer, "amount": amount}
    known = _idem_lookup(conn, idem_key, "payment", request)
    if known is not None:
        return get_deal(conn, known)

    have = balance(conn, payer)
    if have < amount:
        raise HepError(
            "insufficient_funds", "Недостаточно хаатиков на кошельке", {"account": payer, "need": amount, "have": have}
        )
    deal_id = _fresh_id(conn, "deal", "deal")
    payment_id = _fresh_id(conn, "pay", "payment")
    now = _now()
    method = {"type": "haat_wallet", "account": payer}
    payment = {
        "id": payment_id, "status": "succeeded", "test": True, "amount": _amt(amount),
        "payment_method": method, "deal": {"id": deal_id}, "description": description,
        "metadata": metadata, "created_at": now,
    }
    deal = {
        "id": deal_id, "status": "opened", "test": True, "balance": _amt(amount),
        "payment": {"id": payment_id, "status": "succeeded", "amount": _amt(amount), "payment_method": method},
        "description": description, "metadata": metadata, "created_at": now,
    }
    _post(conn, payment_id, [
        (payer, -amount, f"Оплата в сделку {deal_id}"),
        (_deal_account(deal_id), amount, f"Оплата от {payer}"),
    ])
    store.doc_put(conn, "payment", payment_id, payment)
    store.doc_put(conn, "deal", deal_id, deal)
    _idem_store(conn, idem_key, "payment", deal_id, request)
    _emit(conn, "pay.deal.opened", deal, _task_id(deal))
    return deal


def _close_deal(conn, deal: dict) -> dict:
    """Пометить сделку закрытой (баланс уже обнулён проводкой) и вернуть её; событие pay.deal.closed."""
    doc = store.doc_get(conn, "deal", deal["id"])
    doc["status"] = "closed"
    doc["balance"] = _amt(0)
    store.doc_put(conn, "deal", deal["id"], doc)
    _emit(conn, "pay.deal.closed", doc, _task_id(doc))
    return doc


def _opened_deal_with_balance(conn, deal_id: str) -> tuple[dict, int]:
    """Открытая сделка и её баланс; не opened или баланс не равен оплате → bad_state."""
    deal = get_deal(conn, deal_id)
    if deal["status"] != "opened":
        raise HepError("bad_state", "Сделка уже закрыта", {"deal_id": deal_id, "status": deal["status"]})
    gross = deal["balance"]["value"]
    if gross < 1 or gross != deal["payment"]["amount"]["value"]:
        raise HepError(
            "bad_state", "Баланс сделки не совпадает с оплатой", {"deal_id": deal_id, "balance": gross}
        )
    return deal, gross


def create_payout(conn, *, deal_id: str, payee: str, fee_pct: int, idem_key: str, seller=None, buyer=None) -> dict:
    """Весь баланс сделки: deal −gross, payee +net, fee:haat +fee. Сделка closed. status 'succeeded',
    receipt None. Сделка не opened → bad_state (кроме повтора по idem_key).
    События pay.payout.succeeded, pay.deal.closed.

    seller/buyer нужны только для чека НПД (этап 7): в 0.0 принимаются и не используются."""
    _require_tx(conn)
    _check_wallet(payee)
    _check_pct(fee_pct)
    _check_key(idem_key)
    request = {"deal_id": deal_id, "payee": payee}
    known = _idem_lookup(conn, idem_key, "payout", request)
    if known is not None:
        return store.doc_get(conn, "payout", known)

    deal, gross = _opened_deal_with_balance(conn, deal_id)
    fee = fee_for(gross, fee_pct)
    net = gross - fee
    payout_id = _fresh_id(conn, "po", "payout")
    _post(conn, payout_id, [
        (_deal_account(deal_id), -gross, f"Выплата {payout_id}"),
        (payee, net, f"Выплата по сделке {deal_id}"),
        (FEE_ACCOUNT, fee, f"Комиссия по сделке {deal_id}"),
    ])
    payout = {
        "id": payout_id, "status": "succeeded", "test": True,
        "gross": _amt(gross), "fee": _amt(fee), "amount": _amt(net),
        "payout_destination": {"type": "haat_wallet", "account": payee},
        "deal": {"id": deal_id}, "receipt": None, "created_at": _now(),
    }
    store.doc_put(conn, "payout", payout_id, payout)
    _idem_store(conn, idem_key, "payout", payout_id, request)
    _emit(conn, "pay.payout.succeeded", payout, _task_id(deal))
    _close_deal(conn, deal)
    return payout


def create_refund(conn, *, deal_id: str, reason: str, idem_key: str) -> dict:
    """Весь баланс сделки обратно плательщику. Сделка closed. События pay.refund.succeeded, pay.deal.closed."""
    _require_tx(conn)
    _check_key(idem_key)
    request = {"deal_id": deal_id}
    known = _idem_lookup(conn, idem_key, "refund", request)
    if known is not None:
        return store.doc_get(conn, "refund", known)

    deal, amount = _opened_deal_with_balance(conn, deal_id)
    payer = deal["payment"]["payment_method"]["account"]
    refund_id = _fresh_id(conn, "rf", "refund")
    _post(conn, refund_id, [
        (_deal_account(deal_id), -amount, f"Возврат {refund_id}"),
        (payer, amount, f"Возврат по сделке {deal_id}"),
    ])
    refund = {
        "id": refund_id, "status": "succeeded", "test": True, "amount": _amt(amount),
        "deal": {"id": deal_id}, "reason": reason, "created_at": _now(),
    }
    store.doc_put(conn, "refund", refund_id, refund)
    _idem_store(conn, idem_key, "refund", refund_id, request)
    _emit(conn, "pay.refund.succeeded", refund, _task_id(deal))
    _close_deal(conn, deal)
    return refund


# ---------- аудит ----------

def audit(conn) -> dict:
    """Проверка инвариантов книги (только чтение):
    total — сумма всех ног (должна быть 0); negative — счета в минусе, кроме emission;
    open_mismatch — сделки, чей баланс не равен оплате (opened) или в неизвестном статусе;
    closed_nonzero — закрытые сделки с ненулевым балансом;
    unbalanced — проводки (txn), чьи ноги не сходятся в 0 (даже если общий итог 0);
    non_integer — id ног с нецелой суммой. ok — всё чисто."""
    total = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM entries").fetchone()[0]
    sums = {r["account"]: r["s"] for r in conn.execute("SELECT account, SUM(amount) AS s FROM entries GROUP BY account")}
    negative = sorted(a for a, s in sums.items() if a != EMISSION and s < 0)
    unbalanced = [
        r["txn"] for r in conn.execute("SELECT txn FROM entries GROUP BY txn HAVING SUM(amount) != 0 ORDER BY MIN(id)")
    ]
    non_integer = [
        r["id"] for r in conn.execute("SELECT id FROM entries WHERE typeof(amount) != 'integer' ORDER BY id")
    ]
    open_mismatch, closed_nonzero = [], []
    for deal in store.doc_list(conn, "deal"):
        bal = sums.get(_deal_account(deal["id"]), 0)
        if deal["status"] == "opened":
            if bal != deal["payment"]["amount"]["value"]:
                open_mismatch.append(deal["id"])
        elif deal["status"] == "closed":
            if bal != 0:
                closed_nonzero.append(deal["id"])
        else:
            open_mismatch.append(deal["id"])
    ok = total == 0 and not (negative or unbalanced or non_integer or open_mismatch or closed_nonzero)
    return {
        "ok": ok, "total": total, "negative": negative, "open_mismatch": open_mismatch,
        "closed_nonzero": closed_nonzero, "unbalanced": unbalanced, "non_integer": non_integer,
    }
