"""Инструменты MCP: get_mandate (T50)."""
from hep import core
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import check_args, ok, str_arg


def _get_mandate(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"mandate_id"})
    return ok(core.get_mandate(conn, agent_id=ctx.agent_id, mandate_id=str_arg(args, "mandate_id")))


TOOLS: list[Tool] = [
    Tool(
        name="get_mandate",
        description=("Human Endpoint: мандат принципала — полномочия агента. Статус, срок, разрешённые шаблоны, "
                     "allow_drafts, лимиты, сколько в сделках и потрачено, кошелёк принципала, подключён ли его "
                     "Telegram и available_now — сколько можно потратить на одну задачу прямо сейчас."),
        input_schema={
            "type": "object",
            "properties": {
                "mandate_id": {"type": "string", "description": "Мандат; по умолчанию — мандат сервера."},
            },
            "additionalProperties": False,
        },
        handler=_get_mandate,
    )
]
