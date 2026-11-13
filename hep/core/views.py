"""Представления задачи для агента и для бота (T14 — скелет; полный вид и `next` — T26).

Вид для агента — `docs/agent-interface.md#задача-в-ответе`. Агент не видит: `executor_id`, `chat_id`,
ник исполнителя, пути к файлам (`path` у фото). Исполнитель в виде — псевдоним; в истории вместо
идентификатора исполнителя тоже псевдоним. `result` и `evidence` — только после первой сдачи.
Чужая и несуществующая задача для агента одинаково `task_not_found`.
"""
import re
from pathlib import Path

from hep import store, templates
from hep.core import _task, executors, mandate, timers
from hep.errors import HepError

PHOTO_LIMIT = 12
_EXECUTOR_ID = re.compile(r"tg[0-9]+")

_NEXT = {
    "pending": "задача ждёт одобрения диспетчера: проверяйте через get_task (wait_seconds до 55)",
    "offered": "ждите через get_task (wait_seconds до 55): исполнитель ещё не взял задачу; "
               "до сдачи её можно отменить через cancel_task",
    "accepted": "исполнитель выполняет задачу: ждите сдачи через get_task (wait_seconds до 55)",
    "submitted": "проверьте result (фото — get_task с include_photos: true) и вызовите review_task: "
                 "accept, redo (только если результат неполный) или dispute; молчание до review_by — согласие",
    "settled": "результат принят, исполнитель получил выплату; задача закрыта",
    "disputed": "спор: решает диспетчер, дождитесь решения через get_task",
    "refunded": "спор решён в вашу пользу, хаатики возвращены принципалу; задача закрыта",
    "rejected": "диспетчер не одобрил черновик (причина в rejection); хаатики возвращены принципалу",
    "cancelled": "задача отменена, хаатики возвращены принципалу",
    "expired": "никто не выполнил задачу в срок, хаатики возвращены принципалу",
}


def template_of(conn, task: dict) -> dict:
    """Запись версии шаблона задачи (по `template_ref`)."""
    template_id, version = templates.parse_ref(task["template_ref"])
    record = templates.get_version(conn, template_id, version) if version else None
    if record is None:
        raise HepError("template_not_found", "Шаблон задачи не найден", {"ref": task["template_ref"]})
    return record


def _alias(conn, executor_id):
    executor = executors.get_executor(conn, executor_id) if executor_id else None
    return executor["alias"] if executor else None


def _strip_paths(value):
    """Фото в результате — списки словарей с внутренним полем `path`: агенту его не показываем."""
    if isinstance(value, list):
        return [{k: v for k, v in item.items() if k != "path"} if isinstance(item, dict) else item
                for item in value]
    return value


def _history(conn, task: dict) -> list[dict]:
    out = []
    for entry in task.get("history") or []:
        actor = entry.get("actor")
        if isinstance(actor, str) and _EXECUTOR_ID.fullmatch(actor):
            actor = _alias(conn, actor) or "исполнитель"
        out.append({"state": entry.get("state"), "at": entry.get("at"), "actor": actor,
                    "note": entry.get("note", "")})
    return out


def terms_view(task: dict) -> dict:
    """Фактические условия задачи (блок `terms` ответа `human`)."""
    terms = task.get("terms") or {}
    return {
        "reward": task["reward"], "net_to_executor": terms.get("net_to_executor"),
        "risk": terms.get("risk"), "evidence": terms.get("evidence"), "offered_to": terms.get("offered_to"),
        "accept_by": task.get("accept_by"), "deadline_at": task.get("deadline_at"),
    }


def agent_view(conn, task: dict) -> dict:
    """Вид задачи для агента. `task` загружен в той же транзакции."""
    record = template_of(conn, task)
    content = record["content"]
    terms = task.get("terms") or {}
    alias = _alias(conn, task.get("executor_id"))
    view = {
        "task_id": task["id"],
        "template": {"ref": record["ref"], "status": record["status"]},
        "state": task["state"],
        "terminal": task["state"] in _task.TERMINAL,
        "reward": task["reward"],
        "parent_task": task.get("parent_task"),
        "brief": (task.get("rendered") or {}).get("brief", ""),
        "created_at": task["created_at"],
        "deadline_at": task["deadline_at"],
        "work_by": task["work_by"],
        "accept_by": task.get("accept_by"),
        "complete_by": task.get("complete_by"),
        "review_by": task.get("review_by"),
        "executor": alias,
        "redo": f"{task.get('redo_count', 0)}/{content.get('redo_limit', 1)}",
    }
    if task.get("ever_submitted"):
        executor = executors.get_executor(conn, task.get("executor_id")) or {}
        accepted_at = next((h["at"] for h in task.get("history") or [] if h.get("state") == "accepted"), None)
        view["result"] = {k: _strip_paths(v) for k, v in (task.get("result") or {}).items()}
        view["evidence"] = {
            "level": terms.get("evidence"), "channel": "telegram", "lenient": bool(terms.get("lenient")),
            "executor": {"alias": alias, "legal_status": executor.get("legal_status")},
            "accepted_at": accepted_at, "submitted_at": task.get("submitted_at"),
        }
    extra = task.get("extra") or {}
    view["aborts"] = [{"alias": a.get("alias"), "reason": a.get("reason"), "at": a.get("at")}
                      for a in task.get("aborts") or []]
    view["decided_by"] = task.get("decided_by")
    payout = extra.get("payout")
    view["payout"] = ({"id": payout["id"], "status": "succeeded", "net": payout["net"], "fee": payout["fee"],
                       "receipt": None} if payout and task["state"] == "settled" else None)
    if task["state"] == "rejected":
        view["rejection"] = extra.get("rejection") or {"reason": None}
    view["history"] = _history(conn, task)
    view["next"] = _NEXT.get(task["state"], "")
    return view


def get_task(conn, *, agent_id, task_id, mandate_id=None) -> dict:
    """Вид задачи для агента (agent-interface.md#задача-в-ответе). Мандат проверяется первым."""
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id)
        timers.apply_due(conn, task_id)
        task = _task.load_for_mandate(conn, task_id, m["id"])
        return agent_view(conn, task)


def list_tasks(conn, *, agent_id, mandate_id=None, state=None, template=None, limit=20) -> list[dict]:
    """Задачи мандата, новые сверху; фильтры — состояние и шаблон (id или ref)."""
    if state is not None and state not in _task.STATES:
        raise HepError("bad_input", "Неизвестное состояние задачи", {"state": repr(state)})
    if template is not None and not isinstance(template, str):
        raise HepError("bad_input", "template — строка", {"template": repr(template)})
    if type(limit) is not int or not 1 <= limit <= 200:
        raise HepError("bad_input", "limit — целое от 1 до 200", {"limit": repr(limit)})
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id)
        sql, args = "SELECT id FROM task WHERE mandate_id = ?", [m["id"]]
        if state is not None:
            sql += " AND state = ?"
            args.append(state)
        if template is not None:
            sql += " AND (template_ref = ? OR template_ref LIKE ? ESCAPE '\\')"
            escaped = template.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            args += [template, escaped + "@%"]
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(limit)
        ids = [r["id"] for r in conn.execute(sql, args).fetchall()]
        for task_id in ids:
            timers.apply_due(conn, task_id)
        # состояние могло смениться ленивым таймером: фильтр по состоянию применён до него, вид — по факту
        return [agent_view(conn, _task.load(conn, task_id)) for task_id in ids]


def view_for_executor(conn, task: dict) -> dict:
    """executor_view по уже загруженной (в этой же транзакции) задаче."""
    record = template_of(conn, task)
    content = record["content"]
    terms = task.get("terms") or {}
    mandate_doc = store.doc_get(conn, "mandate", task["mandate_id"]) or {}
    return {
        "task_id": task["id"], "state": task["state"], "template_ref": record["ref"],
        "title": content.get("title"), "brief": (task.get("rendered") or {}).get("brief", ""),
        "slots": content.get("slots", []), "rendered": task.get("rendered") or {},
        "reward": task["reward"], "net": terms.get("net_to_executor"),
        "principal_name": (mandate_doc.get("principal") or {}).get("name"),
        "prohibited": list((content.get("safety") or {}).get("prohibited") or []),
        "lenient": bool(terms.get("lenient")), "parent_task": task.get("parent_task"),
        "created_at": task["created_at"], "deadline_at": task["deadline_at"], "work_by": task["work_by"],
        "accept_by": task.get("accept_by"), "complete_by": task.get("complete_by"),
        "review_by": task.get("review_by"),
    }


def executor_view(conn, task_id) -> dict:
    """Задание для бота: brief, слоты, rendered, сроки, награда, пометки (минимальный вид T14)."""
    with store.tx(conn):
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is None:
            raise HepError("task_not_found", "Задача не найдена", {"task_id": task_id})
        return view_for_executor(conn, task)


def task_photos(conn, task_id) -> list[Path]:
    """Внутреннее: пути фото из результата (поле `path` у артефактов), не больше 12."""
    with store.tx(conn):
        task = _task.load(conn, task_id)
    paths: list[Path] = []
    for value in ((task or {}).get("result") or {}).values():
        if isinstance(value, list):
            paths += [Path(item["path"]) for item in value
                      if isinstance(item, dict) and isinstance(item.get("path"), str)]
    return paths[:PHOTO_LIMIT]
