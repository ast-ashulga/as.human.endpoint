"""ХаатПэй. Все функции — внутри транзакции вызывающего. Заглушка T01; пишет T05."""
FEE_ACCOUNT = "fee:haat"
EMISSION = "emission"


def balance(conn, account: str) -> int:
    raise NotImplementedError


def history(conn, account: str, limit: int = 10) -> list[dict]:
    """[{txn, amount, memo, created_at}] новые сверху."""
    raise NotImplementedError


def fee_for(gross: int, pct: int) -> int:
    """gross * pct // 100."""
    raise NotImplementedError


def mint(conn, account: str, amount: int, memo: str) -> str:
    """txn id; emission −amount, account +amount."""
    raise NotImplementedError


def create_payment(conn, *, payer: str, amount: int, description: str, metadata: dict, idem_key: str) -> dict:
    """Открыть сделку и оплатить: payer −amount, deal:<id> +amount. Повтор idem_key → тот же deal.
    amount < 1 → bad_amount; balance(payer) < amount → insufficient_funds. Событие pay.deal.opened."""
    raise NotImplementedError


def create_payout(conn, *, deal_id: str, payee: str, fee_pct: int, idem_key: str, seller=None, buyer=None) -> dict:
    """Весь баланс сделки: deal −gross, payee +net, fee:haat +fee. Сделка closed. status 'succeeded',
    receipt None. Сделка не opened → bad_state (кроме повтора по idem_key).
    События pay.payout.succeeded, pay.deal.closed."""
    raise NotImplementedError


def create_refund(conn, *, deal_id: str, reason: str, idem_key: str) -> dict:
    """Весь баланс сделки обратно плательщику. Сделка closed. События pay.refund.succeeded, pay.deal.closed."""
    raise NotImplementedError


def get_deal(conn, deal_id) -> dict:
    raise NotImplementedError


def audit(conn) -> dict:
    """{ok, total, negative: [account…] (кроме emission), open_mismatch: [...], closed_nonzero: [deal…]}."""
    raise NotImplementedError
