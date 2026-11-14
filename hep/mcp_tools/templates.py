"""Инструменты MCP: find_templates, get_template, add_template, fork_template (T50; add/fork — not_implemented)."""
from hep import core
from hep.errors import HepError
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import bool_arg, check_args, int_arg, ok, str_arg, str_list_arg

_MANDATE = {"type": "string", "description": "Мандат; по умолчанию — мандат сервера."}
_STRINGS = {"type": "array", "items": {"type": "string"}}
_PREFIX = "Human Endpoint: каталог шаблонов вызова человека (human) — "


def _find_templates(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"tags", "status", "slot_types", "own_only", "limit", "mandate_id"})
    filters = {
        "tags": str_list_arg(args, "tags"),
        "status": str_list_arg(args, "status"),
        "slot_types": str_list_arg(args, "slot_types"),
        "own_only": bool_arg(args, "own_only"),
        "limit": int_arg(args, "limit"),               # диапазон ограничивает каталог (≤ 100)
    }
    items = core.find_templates(conn, agent_id=ctx.agent_id, mandate_id=str_arg(args, "mandate_id"), **filters)
    return ok({"templates": items})


def _get_template(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"ref", "mandate_id"}, required=("ref",))
    ref = str_arg(args, "ref")
    return ok(core.get_template(conn, agent_id=ctx.agent_id, ref=ref, mandate_id=str_arg(args, "mandate_id")))


_ADD_ARGS = {"template", "force", "mandate_id"}
_FORK_ARGS = {"ref", "changes", "force", "mandate_id"}


def _not_implemented(name: str, allowed: set[str]):
    def handler(conn, args: dict, ctx: ToolCtx) -> ToolResult:
        check_args(args, allowed)
        raise HepError("not_implemented", f"{name} в HEP 0.0 не реализован. "
                                          "Передайте описание задачи прямо в human — черновик создастся там.")
    return handler

TOOLS: list[Tool] = [
    Tool(
        name="find_templates",
        description=(_PREFIX + "условия, типы слотов, статистика и готовый пример вызова. Возвращает публичные "
                     "проверенные шаблоны и шаблоны вашего принципала: проверенные выше черновиков, затем по числу "
                     "задач. Полнотекстового поиска нет — выбирайте по названию и описанию. Ответ: {templates: [...]}."),
        input_schema={
            "type": "object",
            "properties": {
                "tags": {**_STRINGS, "description": "Все перечисленные теги должны быть у шаблона."},
                "status": {**_STRINGS, "description": "Статусы: verified, draft, deprecated. "
                                                      "По умолчанию [\"verified\", \"draft\"]."},
                "slot_types": {**_STRINGS, "description": "Шаблон должен возвращать слоты этих типов, "
                                                          "например [\"photo\", \"location\"]."},
                "own_only": {"type": "boolean", "default": False, "description": "Только шаблоны принципала."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50,
                          "description": "Сколько шаблонов вернуть (по умолчанию 50, не больше 100)."},
                "mandate_id": _MANDATE,
            },
            "additionalProperties": False,
        },
        handler=_find_templates,
    ),
    Tool(
        name="get_template",
        description=("Human Endpoint: шаблон вызова человека целиком — содержимое (content), статус, "
                     "блокировка, видимость, родитель и преемник, статистика и список версий. "
                     "ref — `id` или `id@version`."),
        input_schema={
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "`id` или `id@version`, например hep.dev/review_merge@0.0.1."},
                "mandate_id": _MANDATE,
            },
            "required": ["ref"],
            "additionalProperties": False,
        },
        handler=_get_template,
    ),
    Tool(
        name="add_template",
        description=("Human Endpoint: добавить шаблон. В HEP 0.0 не реализован — всегда not_implemented; "
                     "передайте описание задачи прямо в human, черновик создастся там."),
        input_schema={
            "type": "object",
            "properties": {
                "template": {"oneOf": [{"type": "string"}, {"type": "object"}], "description": "Описание шаблона."},
                "force": {"type": "boolean", "default": False},
                "mandate_id": _MANDATE,
            },
            "required": ["template"],
            "additionalProperties": False,
        },
        handler=_not_implemented("add_template", _ADD_ARGS),
    ),
    Tool(
        name="fork_template",
        description=("Human Endpoint: форк шаблона с изменениями. В HEP 0.0 не реализован — всегда "
                     "not_implemented; передайте описание задачи прямо в human."),
        input_schema={
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "`id` или `id@version` исходного шаблона."},
                "changes": {"type": "object", "description": "Изменения поверх шаблона."},
                "force": {"type": "boolean", "default": False},
                "mandate_id": _MANDATE,
            },
            "required": ["ref", "changes"],
            "additionalProperties": False,
        },
        handler=_not_implemented("fork_template", _FORK_ARGS),
    ),
]
