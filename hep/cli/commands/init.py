"""init — создать базу, стартовые шаблоны, демо-мандат. Повтор ничего не меняет."""
from hep import setup, store
from hep.config import load_config


def _run(args) -> dict:
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return setup.init(conn, cfg)
    finally:
        conn.close()


def register(subparsers) -> None:
    p = subparsers.add_parser("init", help="Создать базу и стартовые данные (повтор ничего не меняет)")
    p.set_defaults(func=_run)
