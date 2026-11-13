"""Приёмка результата агентом (T14 — только `accept`; redo, dispute, принципал, автоприёмка — T24).

`accept` из `submitted` → `_task.finish_payout(decided_by='agent')`: переход, выплата и резерв мандата
закрываются одной транзакцией, деньги нигде больше не двигаются. Любое другое состояние —
`nothing_to_review` (внутренний `task_unavailable` агенту не показывается).
"""
from hep import store
from hep.config import load_config
from hep.core import _task, mandate, timers, views
from hep.errors import HepError

DECISIONS = ("accept", "redo", "dispute")


def review_task(conn, *, task_id, decision, comment=None, actor="agent", actor_id, mandate_id=None,
                cfg=None) -> dict:
    """decision: accept | redo | dispute. Своя транзакция. В T14: actor='agent', decision='accept'."""
    if decision not in DECISIONS:
        raise HepError("bad_input", "decision: accept, redo или dispute", {"decision": repr(decision)})
    if comment is not None and not isinstance(comment, str):
        raise HepError("bad_input", "comment должен быть строкой")
    if actor != "agent":
        raise HepError("not_implemented", "Приёмка принципалом появится в T24")
    cfg = cfg or load_config()
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, actor_id, cfg=cfg)
        timers.apply_due(conn, task_id)
        task = _task.load_for_mandate(conn, task_id, m["id"])
        if task["state"] != "submitted":
            raise HepError("nothing_to_review", "Задача не ждёт приёмки",
                           {"state": task["state"], "decided_by": task.get("decided_by")})
        if decision != "accept":
            raise HepError("not_implemented", f"Решение «{decision}» появится в T24")
        if comment:
            task["extra"] = {**(task.get("extra") or {}), "last_comment": comment}
        _task.finish_payout(conn, task, decided_by="agent", actor=actor_id, cfg=cfg, note=comment or "")
        return views.agent_view(conn, task)
