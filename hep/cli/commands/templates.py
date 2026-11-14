"""templates [--status …] и template <ref> — каталог и просмотр шаблонов от имени консоли (только чтение)."""
from hep import store
from hep.config import load_config
from hep.core import find_templates, get_template


def _agent(cfg) -> str:
    return cfg.agent_id or "console"


def _templates(args):
    cfg = load_config()
    status = [s.strip() for s in args.status.split(",") if s.strip()] if args.status else None
    conn = store.connect(cfg.db_path)
    try:
        return find_templates(conn, agent_id=_agent(cfg), status=status)
    finally:
        conn.close()


def _template(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return get_template(conn, agent_id=_agent(cfg), ref=args.ref)
    finally:
        conn.close()


def register(subparsers) -> None:
    p = subparsers.add_parser("templates", help="Каталог шаблонов")
    p.add_argument("--status", default=None, help="статусы через запятую, например verified,draft")
    p.set_defaults(func=_templates)

    p = subparsers.add_parser("template", help="Шаблон целиком")
    p.add_argument("ref", help="id шаблона с версией, например hep.dev/review_merge@0.0.1")
    p.set_defaults(func=_template)
