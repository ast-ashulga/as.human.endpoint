"""Инструменты MCP: human (T08, полностью — T21)."""
from hep import core
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import check_args, ok, parse_template

_ARGS = {"template", "input", "reward", "route_to", "parent_task", "mandate_id", "idempotency_key"}


def _human(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, _ARGS, required=("template",))
    result = core.human(
        conn,
        agent_id=ctx.agent_id,
        template=parse_template(args["template"]),
        input=args.get("input"),
        reward=args.get("reward"),
        route_to=args.get("route_to"),
        parent_task=args.get("parent_task"),
        mandate_id=args.get("mandate_id"),
        idempotency_key=args.get("idempotency_key"),
        cfg=ctx.cfg,
    )
    return ok(result)


TOOLS: list[Tool] = [
    Tool(
        name="human",
        description=(
            "Human Endpoint: вызвать человека — создать задачу для живого исполнителя по шаблону "
            "(ссылка вида `hep.dev/review_merge@0.0.1`; список — find_templates). Единственный способ "
            "позвать человека. Задача асинхронная и живёт не дольше 48 часов: дальше следите за ней через "
            "get_task, сданный результат примите через review_task. Всегда передавайте idempotency_key. "
            "Награда — целые хаатики (ħ) из мандата принципала."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "template": {
                    "oneOf": [{"type": "string"}, {"type": "object"}],
                    "description": "Строка — ссылка на шаблон (ref); объект — описание задачи на месте. "
                                   "Объект, сериализованный в строку, тоже принимается.",
                },
                "input": {"type": "object", "description": "Аргументы шаблона (по его input_schema)."},
                "reward": {"type": "integer", "description": "Награда в целых хаатиках (ħ)."},
                "route_to": {"type": "string", "description": "@username или id исполнителя, которому адресована задача."},
                "parent_task": {"type": "string", "description": "tsk_… предыдущей задачи той же работы."},
                "mandate_id": {"type": "string", "description": "Мандат; по умолчанию — мандат сервера."},
                "idempotency_key": {"type": "string", "description": "Ключ идемпотентности: повтор с тем же ключом "
                                                                      "возвращает ту же задачу."},
            },
            "required": ["template"],
            "additionalProperties": False,
        },
        handler=_human,
    )
]
