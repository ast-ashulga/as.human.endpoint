"""init и seed_walks. init — T07; seed_walks — заглушка до T51."""
from hep import clock, haatpay, store, templates

DEMO_BALANCE = 10000
DEMO_ACCOUNT = "principal:demo"
DEMO_MANDATE = "mnd_demo"


def init(conn, cfg) -> dict:
    """Если meta['initialized'] есть — {'created': False}. Иначе в одной store.tx: стартовые шаблоны,
    mint principal:demo, мандат mnd_demo, meta['initialized']. Возвращает
    {'created': True, 'templates': [...], 'mandate': 'mnd_demo', 'balance': 10000}."""
    with store.tx(conn):
        if store.meta_get(conn, "initialized") is not None:
            return {"created": False}
        refs = templates.load_starters(conn)
        haatpay.mint(conn, DEMO_ACCOUNT, DEMO_BALANCE, "стартовый бюджет")
        store.doc_put(conn, "mandate", DEMO_MANDATE, {
            "id": DEMO_MANDATE,
            "principal": {
                "id": "demo",
                "name": "Демо-принципал HaaT",
                "kind": "individual",
                "telegram": cfg.principal_tg,
            },
            "account": DEMO_ACCOUNT,
            "agent": "*",
            "templates": ["*"],
            "allow_drafts": True,
            "limits": {"per_task": 500, "total": 5000},
            "valid_until": "2027-12-31T23:59:59+00:00",
            "status": "active",
            "ledger": {"reserved": 0, "spent": 0},
        })
        store.meta_set(conn, "initialized", clock.iso(clock.now()))
    return {"created": True, "templates": refs, "mandate": DEMO_MANDATE, "balance": DEMO_BALANCE}


def seed_walks(conn, cfg, route=None) -> list[dict]:
    """Три демо-прогулки через core.human (идемпотентно по ключам seed-walk-*)."""
    raise NotImplementedError
