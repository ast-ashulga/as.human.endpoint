"""seed-walks [--route @user] — три демо-прогулки от имени консоли; повтор не создаёт дублей."""
from hep import setup, store
from hep.config import load_config


def _run(args) -> list[dict]:
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return setup.seed_walks(conn, cfg, route=args.route)
    finally:
        conn.close()


def register(subparsers) -> None:
    p = subparsers.add_parser("seed-walks", help="Три демо-прогулки (повтор не создаёт дублей)")
    p.add_argument("--route", default=None, help="адресат, например @user")
    p.set_defaults(func=_run)
