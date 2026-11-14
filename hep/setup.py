"""init и seed_walks. init — T07; seed_walks — T51."""
from hep import clock, haatpay, store, templates

DEMO_BALANCE = 10000
DEMO_ACCOUNT = "principal:demo"
DEMO_MANDATE = "mnd_demo"
WALK_TEMPLATE = "hep.demo/walk@0.0.1"
# docs/examples.md:15-19; ключи идемпотентности — повтор засева не создаёт дублей
SEED_WALKS = (
    {"idempotency_key": "seed-walk-izmailovo",
     "place": {"name": "Измайловский лес, Москва", "lat": 55.7720, "lon": 37.7950, "radius_m": 2500},
     "focus": "Какой лес сегодня: тропы, люди, звуки, запах; что неожиданно для города"},
    {"idempotency_key": "seed-walk-taganrog",
     "place": {"name": "Пушкинская набережная, Таганрог", "lat": 47.2080, "lon": 38.9440, "radius_m": 1500},
     "focus": "Море, ветер, кто гуляет, что изменилось на набережной"},
    {"idempotency_key": "seed-walk-batumi",
     "place": {"name": "Порт Батуми, Грузия", "lat": 41.6500, "lon": 41.6450, "radius_m": 1500},
     "focus": "Суда, краны, променад, атмосфера; в закрытые зоны порта не заходить"},
)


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
    """Три демо-прогулки через core.human (идемпотентно по ключам seed-walk-*). Агент — cfg.agent_id или 'console' (R51)."""
    from hep.core import human                      # локально: hep.core не должен тянуть setup при импорте
    agent_id = cfg.agent_id or "console"
    return [
        human(conn, agent_id=agent_id, template=WALK_TEMPLATE,
              input={"place": dict(item["place"]), "focus": item["focus"]}, route_to=route,
              idempotency_key=item["idempotency_key"], cfg=cfg)
        for item in SEED_WALKS
    ]
