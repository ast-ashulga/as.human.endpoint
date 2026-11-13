"""Инструменты MCP: get_task, review_task, cancel_task (T08; list_tasks — T50).
get_task: wait_seconds (серверное ожидание смены состояния) и include_photos (фото — этап 2+) — финальное ревью этапа 1."""
import time

from hep import core
from hep.core import _task
from hep.errors import HepError
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import check_args, ok

_MANDATE = {"type": "string", "description": "Мандат, под которым создана задача; по умолчанию — мандат сервера."}
_TASK_ID = {"type": "string", "description": "Идентификатор задачи tsk_…"}


WAIT_MAX = 55          # agent-interface.md: wait_seconds 0–55 (укладывается в таймауты клиентов)
POLL_INTERVAL = 1.0    # опрос состояния раз в секунду


def _wait_seconds(args: dict) -> int:
    value = args.get("wait_seconds", 0)
    if type(value) is not int or not 0 <= value <= WAIT_MAX:
        raise HepError("bad_input", f"wait_seconds: целое число от 0–{WAIT_MAX}", {"wait_seconds": repr(value)})
    return value


def _include_photos(args: dict) -> bool:
    value = args.get("include_photos", False)
    if type(value) is not bool:
        raise HepError("bad_input", "include_photos: true или false", {"include_photos": repr(value)})
    return value


def _get_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "mandate_id", "wait_seconds", "include_photos"}, required=("task_id",))
    wait = _wait_seconds(args)
    _include_photos(args)            # принят; фото-результатов в этапе 1 нет, на ответ не влияет
    mandate_id = args.get("mandate_id")

    def view() -> dict:              # core.get_task сам открывает и закрывает короткую транзакцию
        return core.get_task(conn, agent_id=ctx.agent_id, task_id=args["task_id"], mandate_id=mandate_id)

    current = view()
    if wait > 0 and current["state"] not in _task.TERMINAL:
        started = current["state"]
        deadline = time.monotonic() + wait
        while True:                  # между опросами транзакция не держится
            left = deadline - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(POLL_INTERVAL, left))
            current = view()
            if current["state"] != started or current["state"] in _task.TERMINAL:
                break
    return ok(current)


def _review_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "decision", "comment", "mandate_id"}, required=("task_id", "decision"))
    return ok(core.review_task(conn, task_id=args["task_id"], decision=args["decision"],
                               comment=args.get("comment"), actor="agent", actor_id=ctx.agent_id,
                               mandate_id=args.get("mandate_id"), cfg=ctx.cfg))


def _cancel_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "reason", "mandate_id"}, required=("task_id", "reason"))
    return ok(core.cancel_task(conn, agent_id=ctx.agent_id, task_id=args["task_id"], reason=args["reason"],
                               mandate_id=args.get("mandate_id")))


TOOLS: list[Tool] = [
    Tool(
        name="get_task",
        description=("Human Endpoint: задача, созданная вызовом human — состояние и результат. "
                     "Показывает состояние, условия, результат исполнителя (в submitted) и подсказку next. "
                     "wait_seconds (0–55) — держать запрос, пока состояние не изменится. "
                     "include_photos принимается, но фото-результаты приходят на следующем этапе: сейчас на ответ не влияет."),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "wait_seconds": {"type": "integer", "minimum": 0, "maximum": WAIT_MAX, "default": 0,
                                 "description": "0–55: держать запрос, пока состояние задачи не изменится "
                                                "(или не выйдет время); 0 — ответить сразу."},
                "include_photos": {"type": "boolean", "default": False,
                                   "description": "Приложить фото результата; фото приходят на следующем этапе."},
                "mandate_id": _MANDATE,
            },
            "required": ["task_id"],
        },
        handler=_get_task,
    ),
    Tool(
        name="review_task",
        description=("Human Endpoint: задача, созданная вызовом human — приёмка сданного результата "
                     "(только в состоянии submitted). accept — выплата исполнителю; redo — вернуть на доработку "
                     "(нужен comment); dispute — спор, решает диспетчер (нужен comment)."),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "decision": {"type": "string", "enum": ["accept", "redo", "dispute"]},
                "comment": {"type": "string", "description": "Обязателен для redo и dispute."},
                "mandate_id": _MANDATE,
            },
            "required": ["task_id", "decision"],
        },
        handler=_review_task,
    ),
    Tool(
        name="cancel_task",
        description=("Human Endpoint: задача, созданная вызовом human — отмена. Возможна из pending, offered "
                     "и accepted, пока результат ни разу не сдавался; после первой сдачи — too_late. "
                     "Деньги возвращаются принципалу."),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "reason": {"type": "string", "description": "Причина отмены."},
                "mandate_id": _MANDATE,
            },
            "required": ["task_id", "reason"],
        },
        handler=_cancel_task,
    ),
]
