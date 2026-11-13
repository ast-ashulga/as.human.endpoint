"""Инструменты MCP: get_task, review_task, cancel_task (T08; wait_seconds/include_photos, list_tasks — T50)."""
from hep import core
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import check_args, ok

_MANDATE = {"type": "string", "description": "Мандат, под которым создана задача; по умолчанию — мандат сервера."}
_TASK_ID = {"type": "string", "description": "Идентификатор задачи tsk_…"}


def _get_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "mandate_id"}, required=("task_id",))
    return ok(core.get_task(conn, agent_id=ctx.agent_id, task_id=args["task_id"],
                            mandate_id=args.get("mandate_id")))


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
                     "Показывает состояние, условия, результат исполнителя (в submitted) и подсказку next."),
        input_schema={
            "type": "object",
            "properties": {"task_id": _TASK_ID, "mandate_id": _MANDATE},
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
