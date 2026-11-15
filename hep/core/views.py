"""Представления задачи для агента и для бота (T14 — скелет; T26 — полный вид, `next`, список).

Вид для агента — `docs/agent-interface.md#задача-в-ответе`. Агент не видит: `executor_id`, `chat_id`,
ник исполнителя, пути к файлам (`path` у фото). Исполнитель в виде — псевдоним; в истории вместо
идентификатора исполнителя тоже псевдоним, действия диспетчера — `dispatcher` (R61, R77). `result` и `evidence` —
только после первой сдачи.
Чужая и несуществующая задача для агента одинаково `task_not_found`.
"""
import re
from pathlib import Path

from hep import haatpay, store, templates
from hep.core import _task, executors, mandate, timers
from hep.errors import HepError

PHOTO_LIMIT = 12
DISPATCHER_ACTOR = "dispatcher"      # действие диспетчера в истории для агента (R61; латиницей — R77)
WALLET_ROWS = 5                      # сколько последних движений кошелька отдаёт wallet_view (как /wallet)
_HOLD_STATES = ("accepted", "submitted")    # задачи, по которым выплата ещё ожидается (R78)
_EXECUTOR_ID = re.compile(r"tg[0-9]+")

_WAIT = "ждите через get_task (wait_seconds до 55)"
_REVIEW = "проверьте result (фото — get_task с include_photos: true) и вызовите review_task: "
_DONE = "задача завершена"
# R73/R75a: в `aborts` пишут и отказ исполнителя, и таймаут (`lifecycle.timeout`, «срок вышел»); признака вида записи
# нет, а причина отказа — свободный текст, поэтому формулировка нейтральная
_AFTER_ABORT = "исполнитель не завершил задачу (причина в aborts): ждите другого исполнителя или отмените cancel_task"
_NEXT = {
    "pending": "ждите одобрения диспетчером через get_task (wait_seconds до 55)",
    "offered": _WAIT,
    "accepted": _WAIT,
    "settled": _DONE, "refunded": _DONE, "rejected": _DONE, "cancelled": _DONE, "expired": _DONE,
}
# `list_tasks`: верхняя граница `limit` в ядре. Консоль (`hep/cli/commands/tasks.py`) просит 200;
# агентский MCP-слой отдаёт 1..100 (`hep/mcp_tools/tasks.py`, R27, R52). Граница ядра — 200.
LIST_LIMIT_MAX = 200
# состояния, в которых результат уже сдавался хотя бы раз (конструкторы тестов не всегда ставят ever_submitted)
_SUBMITTED_STATES = {"submitted", "disputed", "settled", "refunded"}


def template_of(conn, task: dict) -> dict:
    """Запись версии шаблона задачи (по `template_ref`)."""
    template_id, version = templates.parse_ref(task["template_ref"])
    record = templates.get_version(conn, template_id, version) if version else None
    if record is None:
        raise HepError("template_not_found", "Шаблон задачи не найден", {"ref": task["template_ref"]})
    return record


def task_title(task: dict, content: dict) -> str:
    """Название задачи (R69): `rendered.title`; у задач, созданных до него, — `title` шаблона."""
    return (task.get("rendered") or {}).get("title") or content.get("title") or ""


def _alias(conn, executor_id):
    executor = executors.get_executor(conn, executor_id) if executor_id else None
    return executor["alias"] if executor else None


def _strip_paths(value):
    """Фото в результате — списки словарей с внутренним полем `path`: агенту его не показываем."""
    if isinstance(value, list):
        return [{k: v for k, v in item.items() if k != "path"} if isinstance(item, dict) else item
                for item in value]
    return value


def _dispatcher_step(entry: dict, previous: dict | None) -> bool:
    """Переход, который делает только диспетчер: одобрение (pending → offered), отклонение (rejected),
    решение спора (disputed → settled | refunded)."""
    state = entry.get("state")
    before = (previous or {}).get("state")
    return (state in ("rejected", "refunded") or (state == "offered" and before == "pending")
            or (state == "settled" and before == "disputed"))


def _history(conn, task: dict) -> list[dict]:
    """История для агента. Сырой `tg<id>` пишут только действия диспетчера (одобрение, отклонение, решение
    спора) — их агент видит как «диспетчер» (R61), не псевдонимом исполнителя; в базе id остаётся (R56).
    Признак — сам переход, а не `HEP_DISPATCHERS`: вид не зависит от настроек на момент чтения.
    Остальные `tg<id>` (старые записи действий исполнителя) — псевдоним."""
    out = []
    previous = None
    for entry in task.get("history") or []:
        actor = entry.get("actor")
        if isinstance(actor, str) and _EXECUTOR_ID.fullmatch(actor):
            if _dispatcher_step(entry, previous):
                actor = DISPATCHER_ACTOR
            else:
                actor = _alias(conn, actor) or "исполнитель"
        previous = entry
        out.append({"state": entry.get("state"), "at": entry.get("at"), "actor": actor,
                    "note": entry.get("note", "")})
    return out


def next_hint(task: dict, redo_limit: int) -> str:
    """Подсказка агенту `next` по состоянию задачи."""
    state = task["state"]
    if state == "submitted":
        exhausted = task.get("redo_count", 0) >= redo_limit
        return _REVIEW + ("accept или dispute" if exhausted
                          else "accept, redo (только если результат неполный) или dispute")
    if state == "disputed":
        return f"спор решает диспетчер до {task.get('deadline_at')}"
    if state == "offered" and task.get("aborts"):
        # R73: в offered с записью в aborts задача попадает только через requeue после отказа или таймаута
        # взявшего — это случилось после последнего предложения (pending → offered — до любого взятия)
        return _AFTER_ABORT
    return _NEXT.get(state, "")


def terms_view(task: dict) -> dict:
    """Фактические условия задачи (блок `terms` ответа `human`). `near` — действующий радиус места по слотам
    `{слот: radius_m}` из отрендеренного `near` (R71); ключа нет, если слотов с `near` нет."""
    terms = task.get("terms") or {}
    out = {
        "reward": task["reward"], "net_to_executor": terms.get("net_to_executor"),
        "risk": terms.get("risk"), "evidence": terms.get("evidence"), "offered_to": terms.get("offered_to"),
        "accept_by": task.get("accept_by"), "deadline_at": task.get("deadline_at"),
    }
    near = (task.get("rendered") or {}).get("near") or {}
    if near:
        radii = {slot: (spec or {}).get("radius_m") for slot, spec in near.items()}
        radii = {slot: r for slot, r in radii.items() if r is not None}       # слоты без радиуса — не показываем (R69a)
        if radii:
            out["near"] = radii
    return out


def agent_view(conn, task: dict) -> dict:
    """Вид задачи для агента. `task` загружен в той же транзакции."""
    record = template_of(conn, task)
    content = record["content"]
    terms = task.get("terms") or {}
    alias = _alias(conn, task.get("executor_id"))
    redo_limit = content.get("redo_limit", 1)
    view = {
        "task_id": task["id"],
        "template": {"ref": record["ref"], "status": record["status"]},
        "title": task_title(task, content),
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
        "redo": f"{task.get('redo_count', 0)}/{redo_limit}",
    }
    if task.get("ever_submitted") or task.get("submitted_at") or task["state"] in _SUBMITTED_STATES:
        executor = executors.get_executor(conn, task.get("executor_id")) or {}
        accepted_at = next((h["at"] for h in task.get("history") or [] if h.get("state") == "accepted"), None)
        view["result"] = {k: _strip_paths(v) for k, v in (task.get("result") or {}).items()}
        view["evidence"] = {
            "level": terms.get("evidence"), "channel": "telegram", "lenient": bool(terms.get("lenient")),
            "executor": {"alias": alias, "legal_status": executor.get("legal_status")},
            "accepted_at": accepted_at, "submitted_at": task.get("submitted_at"),
        }
    extra = task.get("extra") or {}
    view["aborts"] = [{"alias": a.get("alias") or _alias(conn, a.get("executor_id")),
                       "reason": a.get("reason"), "at": a.get("at")} for a in task.get("aborts") or []]
    view["decided_by"] = task.get("decided_by")
    payout = extra.get("payout")
    view["payout"] = ({"id": payout["id"], "status": "succeeded", "net": payout["net"], "fee": payout["fee"],
                       "receipt": None} if payout and task["state"] == "settled" else None)
    if task["state"] == "rejected":
        view["rejection"] = extra.get("rejection") or {"reason": None}
    view["history"] = _history(conn, task)
    view["next"] = next_hint(task, redo_limit)
    return view


def get_task(conn, *, agent_id, task_id, mandate_id=None) -> dict:
    """Вид задачи для агента (agent-interface.md#задача-в-ответе). Мандат — `load_owned` (R23): отозванный
    или истёкший мандат не мешает читать свои задачи; чужая и несуществующая задача — `task_not_found`."""
    with store.tx(conn):
        m = mandate.load_owned(conn, mandate_id, agent_id)
        _task.load_for_mandate(conn, task_id, m["id"])      # чужая/несуществующая — task_not_found до таймеров (R45)
        timers.apply_due(conn, task_id)
        return agent_view(conn, _task.load_for_mandate(conn, task_id, m["id"]))


def _states_filter(state) -> list[str] | None:
    if state is None:
        return None
    states = [state] if isinstance(state, str) else state
    if (not isinstance(states, (list, tuple)) or not states
            or any(not isinstance(s, str) or s not in _task.STATES for s in states)):
        raise HepError("bad_input", "state — состояние задачи или непустой список состояний",
                       {"state": repr(state), "allowed": sorted(_task.STATES)})
    return list(dict.fromkeys(states))


def _compact(conn, task: dict) -> dict:
    return {
        "task_id": task["id"], "template": {"ref": task["template_ref"]}, "state": task["state"],
        "reward": task["reward"], "parent_task": task.get("parent_task"), "created_at": task["created_at"],
        "updated_at": task["updated_at"], "deadline_at": task["deadline_at"],
        "executor": _alias(conn, task.get("executor_id")),
    }


def list_tasks(conn, *, agent_id, mandate_id=None, state=None, template=None, limit=20) -> list[dict]:
    """Задачи мандата, новые сверху, краткий вид (R27). `state` — строка или список, `template` — id или ref,
    `limit` — 1..LIST_LIMIT_MAX (по умолчанию 20; MCP-слой отдаёт агенту 1..100). Мандат — `load_owned` (R23)."""
    states = _states_filter(state)
    if template is not None and not isinstance(template, str):
        raise HepError("bad_input", "template — строка", {"template": repr(template)})
    if type(limit) is not int or not 1 <= limit <= LIST_LIMIT_MAX:
        raise HepError("bad_input", f"limit — целое от 1 до {LIST_LIMIT_MAX}", {"limit": repr(limit)})
    with store.tx(conn):
        m = mandate.load_owned(conn, mandate_id, agent_id)
        where, args = "mandate_id = ?", [m["id"]]
        if template is not None:
            escaped = template.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where += " AND (template_ref = ? OR template_ref LIKE ? ESCAPE '\\')"
            args += [template, escaped + "@%"]
        # ленивые таймеры раньше фильтра по состоянию: сменившееся состояние должно попасть в выборку
        closed = ", ".join(f"'{s}'" for s in sorted(_task.TERMINAL))
        for row in conn.execute(f"SELECT id FROM task WHERE {where} AND state NOT IN ({closed})", args).fetchall():
            timers.apply_due(conn, row["id"])
        if states is not None:
            where += f" AND state IN ({', '.join('?' for _ in states)})"
            args += states
        ids = [r["id"] for r in conn.execute(
            f"SELECT id FROM task WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ?", [*args, limit])]
        return [_compact(conn, _task.load(conn, task_id)) for task_id in ids]


def _draft_to_dispatcher(conn, task: dict, is_draft: bool) -> bool:
    """Черновик, адресованный диспетчеру (`route_to` — диспетчер, R58: тот же признак, что у `create`):
    взявший одобряет его (telegram-bot.md)."""
    route_to = task.get("route_to")
    if not is_draft or not route_to:
        return False
    from hep.config import load_config           # без cfg функции вида читают HEP_* из окружения

    return executors.route_is_dispatcher(conn, route_to, load_config())


def view_for_executor(conn, task: dict) -> dict:
    """executor_view по уже загруженной (в этой же транзакции) задаче. Только добавляет поля к виду
    этапа 1 (R29): `is_draft`, `draft_to_dispatcher`, `redo_comment`, `executor_alias`; `is_routed` (R78);
    `previous_result` — прежний результат, пока задача `accepted` после `redo` и последнюю сдачу сделал текущий
    исполнитель (R75, R75a; иначе ключа нет). `title` — название задачи (R69)."""
    record = template_of(conn, task)
    content = record["content"]
    terms = task.get("terms") or {}
    mandate_doc = store.doc_get(conn, "mandate", task["mandate_id"]) or {}
    is_draft = record["status"] == "draft"
    extra = task.get("extra") or {}
    view = {
        "task_id": task["id"], "state": task["state"], "template_ref": record["ref"],
        "title": task_title(task, content), "brief": (task.get("rendered") or {}).get("brief", ""),
        "slots": content.get("slots", []), "rendered": task.get("rendered") or {},
        "reward": task["reward"], "net": terms.get("net_to_executor"),
        "principal_name": (mandate_doc.get("principal") or {}).get("name"),
        "prohibited": list((content.get("safety") or {}).get("prohibited") or []),
        "lenient": bool(terms.get("lenient")), "parent_task": task.get("parent_task"),
        "created_at": task["created_at"], "deadline_at": task["deadline_at"], "work_by": task["work_by"],
        "accept_by": task.get("accept_by"), "complete_by": task.get("complete_by"),
        "review_by": task.get("review_by"),
        "is_draft": is_draft, "draft_to_dispatcher": _draft_to_dispatcher(conn, task, is_draft),
        "redo_comment": extra.get("last_comment") if task.get("redo_count") else None,
        "executor_alias": _alias(conn, task.get("executor_id")),
        "is_routed": bool(task.get("route_to")),
    }
    if task["state"] == "accepted" and task.get("redo_count") and _submitted_by_current(task, view["executor_alias"]):
        view["previous_result"] = task.get("result")
    return view


def _submitted_by_current(task: dict, alias) -> bool:
    """R75a: последняя запись `submitted` в истории сделана текущим исполнителем (`actor` — его псевдоним)."""
    last = next((h for h in reversed(task.get("history") or []) if h.get("state") == "submitted"), None)
    return bool(alias) and last is not None and last.get("actor") == alias


def executor_view(conn, task_id) -> dict:
    """Задание для бота: brief, слоты, rendered, сроки, награда, пометки. Без авторизации (R19)."""
    with store.tx(conn):
        timers.apply_due(conn, task_id)
        task = _task.load(conn, task_id)
        if task is None:
            raise HepError("task_not_found", "Задача не найдена", {"task_id": task_id})
        return view_for_executor(conn, task)


def _deal_of_txn(conn, txn: str) -> str | None:
    """Сделка проводки: у выплаты — `deal.id` документа выплаты; у эмиссии и прочего — None."""
    payout = store.doc_get(conn, "payout", txn) if isinstance(txn, str) else None
    deal = (payout or {}).get("deal") or {}
    return deal.get("id") if isinstance(deal.get("id"), str) else None


def _title_by_deal(conn, deal_id: str | None) -> str | None:
    if deal_id is None:
        return None
    row = conn.execute("SELECT id FROM task WHERE deal_id = ?", (deal_id,)).fetchone()
    task = _task.load(conn, row["id"]) if row else None
    if task is None:
        return None
    return task_title(task, template_of(conn, task)["content"]) or None


def wallet_view(conn, executor_id) -> dict:
    """Кошелёк исполнителя для бота (R78, R89): `{balance, pending, disputed, movements: [{amount, title, memo,
    at}]}`. Движения — последние `WALLET_ROWS` ног счёта `executor:<id>`, новые сверху (`haatpay.history`, только
    чтение); `title` — название задачи по сделке выплаты (у эмиссии и прочего — None). `pending` — сумма
    `terms.net_to_executor` задач исполнителя в `accepted | submitted`; `disputed` — та же сумма по задачам в
    `disputed` (деньги по спору не обещаны). Без авторизации (как `executor_view`, R19)."""
    account = f"executor:{executor_id}"
    with store.tx(conn):
        movements = [{"amount": row["amount"], "title": _title_by_deal(conn, _deal_of_txn(conn, row["txn"])),
                      "memo": row["memo"], "at": row["created_at"]}
                     for row in haatpay.history(conn, account, WALLET_ROWS)]

        def net_sum(states):
            marks = ", ".join("?" for _ in states)
            ids = [r["id"] for r in conn.execute(
                f"SELECT id FROM task WHERE executor_id = ? AND state IN ({marks})", (executor_id, *states))]
            return sum(int(((_task.load(conn, i) or {}).get("terms") or {}).get("net_to_executor") or 0)
                       for i in ids)

        return {"balance": haatpay.balance(conn, account), "pending": net_sum(_HOLD_STATES),
                "disputed": net_sum(("disputed",)), "movements": movements}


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
