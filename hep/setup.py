"""init и seed_walks. Заглушка T01; init пишет T07, seed_walks — T51."""


def init(conn, cfg) -> dict:
    """Если meta['initialized'] есть — {'created': False}. Иначе в одной store.tx: стартовые шаблоны,
    mint principal:demo, мандат mnd_demo, meta['initialized']. Возвращает
    {'created': True, 'templates': [...], 'mandate': 'mnd_demo', 'balance': 10000}."""
    raise NotImplementedError


def seed_walks(conn, cfg, route=None) -> list[dict]:
    """Три демо-прогулки через core.human (идемпотентно по ключам seed-walk-*)."""
    raise NotImplementedError
