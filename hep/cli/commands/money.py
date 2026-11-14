"""wallet <счёт>, mandate [id], audit — чтение денег и полномочий (ничего не пишет)."""
import json

from hep import haatpay, store
from hep.config import load_config
from hep.core import get_mandate


def _wallet(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return {"account": args.account, "balance": haatpay.balance(conn, args.account),
                "history": haatpay.history(conn, args.account)}
    finally:
        conn.close()


def _mandate(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return get_mandate(conn, agent_id=cfg.agent_id or "console", mandate_id=args.mandate_id)
    finally:
        conn.close()


def _audit(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        with store.tx(conn):
            result = haatpay.audit(conn)
    finally:
        conn.close()
    if result["ok"]:
        return result
    # ok: false — отчёт в stdout и код выхода 1 (не ошибка HepError, поэтому печатаем сами)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1


def register(subparsers) -> None:
    p = subparsers.add_parser("wallet", help="Баланс счёта и последние проводки")
    p.add_argument("account", help="счёт, например principal:demo")
    p.set_defaults(func=_wallet)

    p = subparsers.add_parser("mandate", help="Полномочия агента по мандату")
    p.add_argument("mandate_id", nargs="?", default=None, help="id мандата (по умолчанию из настроек)")
    p.set_defaults(func=_mandate)

    p = subparsers.add_parser("audit", help="Сверка книги ХаатПэй (код выхода 1, если не сходится)")
    p.set_defaults(func=_audit)
