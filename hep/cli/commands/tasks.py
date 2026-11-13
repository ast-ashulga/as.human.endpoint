"""tasks [--all] и task <task_id> — чтение задач от имени консоли."""
from hep import store
from hep.config import load_config
from hep.core import get_task
from hep.core import list_tasks as core_list_tasks
from hep.core._task import TERMINAL
from hep.cli.commands.human import CONSOLE_AGENT


def _tasks(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        rows = core_list_tasks(conn, agent_id=cfg.agent_id or CONSOLE_AGENT, limit=200)
    finally:
        conn.close()
    if not args.all:
        rows = [r for r in rows if r.get("state") not in TERMINAL]
    return rows


def _task(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return get_task(conn, agent_id=cfg.agent_id or CONSOLE_AGENT, task_id=args.task_id)
    finally:
        conn.close()


def register(subparsers) -> None:
    p = subparsers.add_parser("tasks", help="Список задач (по умолчанию без завершённых)")
    p.add_argument("--all", action="store_true", help="включить завершённые задачи")
    p.set_defaults(func=_tasks)

    p = subparsers.add_parser("task", help="Детали задачи")
    p.add_argument("task_id", help="id задачи, например tsk_3f2a9c1b0d")
    p.set_defaults(func=_task)
