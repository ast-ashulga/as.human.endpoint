"""Инструменты MCP: find_templates, get_template (T50), add_template, fork_template (T80)."""
from hep import core
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import bool_arg, check_args, int_arg, ok, parse_template, str_arg, str_list_arg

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


def _add_template(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, _ADD_ARGS, required=("template",))
    return ok(core.add_template(
        conn, agent_id=ctx.agent_id, template=parse_template(args["template"]),
        force=bool_arg(args, "force"), mandate_id=str_arg(args, "mandate_id"), cfg=ctx.cfg))


def _fork_template(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, _FORK_ARGS, required=("ref", "changes"))
    return ok(core.fork_template(
        conn, agent_id=ctx.agent_id, ref=str_arg(args, "ref"), changes=parse_template(args["changes"]),
        force=bool_arg(args, "force"), mandate_id=str_arg(args, "mandate_id"), cfg=ctx.cfg))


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
        description=("Human Endpoint: добавить шаблон-черновик без задачи. Передайте описание на месте (как в human: "
                     "title, brief, slots, по желанию task_title, input_schema, example_input, description, tags, sla). "
                     "Черновик приватный, риск, награду и навыки назначает платформа; первую задачу по нему одобрит "
                     "диспетчер. Если у вас или в каталоге есть похожие шаблоны, черновик не создаётся: ответ содержит "
                     "кандидатов (similar), берите подходящий или повторите с force: true. Ответ: "
                     "{template: {ref, status, screened, created} | null, similar: [...], notices}."),
        input_schema={
            "type": "object",
            "properties": {
                "template": {"oneOf": [{"type": "object"}, {"type": "string"}],
                             "description": "Описание шаблона на месте (объект; объект, сериализованный в строку, "
                                            "тоже принимается)."},
                "force": {"type": "boolean", "default": False,
                          "description": "Создать, даже если найдены похожие шаблоны."},
                "mandate_id": _MANDATE,
            },
            "required": ["template"],
            "additionalProperties": False,
        },
        handler=_add_template,
    ),
    Tool(
        name="fork_template",
        description=("Human Endpoint: форк шаблона с изменениями — доработать свой шаблон или взять за основу "
                     "чужой публичный. Свой: следующая версия того же id (patch + 1). Чужой публичный: новый "
                     "приватный черновик p.<принципал>/… с parent. В любом случае это черновик в песочнице: статус "
                     "verified, навыки и риск выше R1 не наследуются. Ответ: {template: {ref, status, screened, "
                     "created, parent?}, similar: [], notices}."),
        input_schema={
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "`id` или `id@version` исходного шаблона."},
                "changes": {"type": "object",
                            "description": "Поля описания на месте, которые меняются (title, task_title, brief, "
                                           "slots, input_schema, example_input, description, tags, sla): значение "
                                           "заменяет поле целиком, null убирает необязательное поле."},
                "force": {"type": "boolean", "default": False,
                          "description": "Принимается для единообразия с add_template; форк похожих не ищет."},
                "mandate_id": _MANDATE,
            },
            "required": ["ref", "changes"],
            "additionalProperties": False,
        },
        handler=_fork_template,
    ),
]
