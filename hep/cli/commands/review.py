"""review <task_id> accept|redo|dispute [комментарий…] и cancel <task_id> <причина…> — действия агента из консоли."""
from hep import store
from hep.config import load_config
from hep.core import cancel_task, review_task


def _review(args):
    cfg = load_config()
    agent_id = cfg.agent_id or "console"
    comment = " ".join(args.comment) or None
    conn = store.connect(cfg.db_path)
    try:
        return review_task(conn, task_id=args.task_id, decision=args.decision, comment=comment,
                           actor="agent", actor_id=agent_id, cfg=cfg)
    finally:
        conn.close()


def _cancel(args):
    cfg = load_config()
    conn = store.connect(cfg.db_path)
    try:
        return cancel_task(conn, agent_id=cfg.agent_id or "console", task_id=args.task_id,
                           reason=" ".join(args.reason))
    finally:
        conn.close()


def register(subparsers) -> None:
    p = subparsers.add_parser("review", help="Приёмка результата вручную")
    p.add_argument("task_id", help="id задачи, например tsk_3f2a9c1b0d")
    p.add_argument("decision", choices=["accept", "redo", "dispute"], help="принять, вернуть на доработку или оспорить")
    p.add_argument("comment", nargs="*", default=[], help="комментарий (для redo и dispute)")
    p.set_defaults(func=_review)

    p = subparsers.add_parser("cancel", help="Отмена задачи")
    p.add_argument("task_id", help="id задачи, например tsk_3f2a9c1b0d")
    p.add_argument("reason", nargs="+", help="причина отмены")
    p.set_defaults(func=_cancel)
