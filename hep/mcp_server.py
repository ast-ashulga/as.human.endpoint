"""python -m hep.mcp_server: низкоуровневый Server (mcp 2.x), list_tools, call_tool по stdio.
В stdout идут только сообщения протокола; журнал — в stderr."""
import base64
import functools
import json
import logging
import sys

import anyio
import anyio.to_thread
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from hep.config import load_config
from hep.errors import HepError
from hep.mcp_tools import TOOLS, Tool, ToolCtx
from hep.mcp_tools.common import connect

log = logging.getLogger("hep.mcp_server")

INSTRUCTIONS = (
    "Human Endpoint (HEP 0.1): вызов человека для того, что вы сами сделать не можете, — побывать в месте, "
    "посмотреть глазами, проверить UI руками, принять решение и отвечать за него. Сначала посмотрите каталог "
    "через `find_templates` и вызовите `human` с `ref` подходящего шаблона. Если подходящего нет, передайте в "
    "`human` описание задачи (`title`, `brief`, `slots`): оно сохранится как черновик, и первую такую задачу "
    "одобрит диспетчер. Для следующих задач того же вида передавайте `ref` из ответа, а не описание заново. "
    "Черновик без задачи — `add_template` (при похожих шаблонах вернёт кандидатов), доработка своего или "
    "чужого публичного шаблона — `fork_template`. "
    "Всегда передавайте `idempotency_key`. Задача асинхронная и живёт не дольше 48 часов: ждите через "
    "`get_task` с `wait_seconds`, фото запрашивайте `include_photos: true`, когда задача в `submitted`. "
    "Сданный результат примите (`review_task accept`). `redo` — только если результат неполный или не по "
    "заданию; если работа сделана, но нужен следующий шаг, примите и создайте новую задачу с `parent_task`. "
    "Награда — целые хаатики (ħ) из мандата принципала; остаток показывает `get_mandate`."
)


def _text(data: dict) -> types.TextContent:
    return types.TextContent(type="text", text=json.dumps(data, ensure_ascii=False))


def _error(data: dict) -> types.CallToolResult:
    return types.CallToolResult(is_error=True, content=[_text(data)])


def run_tool(tools: dict[str, Tool], name: str, arguments: dict | None, ctx: ToolCtx) -> types.CallToolResult:
    """Синхронно: своё соединение на вызов, handler, результат в CallToolResult. Не бросает исключений."""
    tool = tools.get(name)
    if tool is None:
        return _error({"error": "bad_input", "message": f"Неизвестный инструмент: {name}"})
    conn = None
    try:
        conn = connect()
        result = tool.handler(conn, arguments or {}, ctx)
        content: list = [_text(result.data)]
        content += [types.ImageContent(type="image", data=base64.b64encode(raw).decode("ascii"), mime_type=mime)
                    for raw, mime in result.images]
        return types.CallToolResult(content=content)
    except HepError as e:
        return _error(e.to_dict())
    except Exception as e:  # noqa: BLE001 — агент получает ошибку, не traceback; подробности в stderr
        log.exception("tool %s failed", name)
        return _error({"error": "internal", "message": str(e)})
    finally:
        if conn is not None:
            conn.close()


def build_server(tools: list[Tool] | None = None, ctx: ToolCtx | None = None) -> Server:
    tools = TOOLS if tools is None else tools
    by_name = {t.name: t for t in tools}
    if ctx is None:
        cfg = load_config()
        ctx = ToolCtx(agent_id=cfg.agent_id or "mcp-agent", cfg=cfg)

    async def on_list_tools(_rc, _params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=t.name, description=t.description, input_schema=t.input_schema) for t in tools
        ])

    async def on_call_tool(_rc, params: types.CallToolRequestParams) -> types.CallToolResult:
        return await anyio.to_thread.run_sync(
            functools.partial(run_tool, by_name, params.name, params.arguments, ctx))

    return Server("humanendpoint", instructions=INSTRUCTIONS,
                  on_list_tools=on_list_tools, on_call_tool=on_call_tool)


async def serve() -> None:
    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    anyio.run(serve)


if __name__ == "__main__":
    main()
