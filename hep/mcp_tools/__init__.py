"""Реестр инструментов MCP. Tool, ToolCtx, ToolResult живут здесь и определены ДО импорта подмодулей,
чтобы `from hep.mcp_tools import Tool` в human.py, tasks.py и др. не давало циклического импорта."""
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field

from hep.config import Config


@dataclass
class ToolCtx:
    agent_id: str
    cfg: Config


@dataclass
class ToolResult:
    data: dict
    images: list[tuple[bytes, str]] = field(default_factory=list)   # (bytes, mime)


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    handler: Callable[[sqlite3.Connection, dict, ToolCtx], ToolResult]


from hep.mcp_tools import human, mandate, tasks, templates  # noqa: E402  (после определения классов)

TOOLS: list[Tool] = human.TOOLS + tasks.TOOLS + templates.TOOLS + mandate.TOOLS

__all__ = ["Tool", "ToolCtx", "ToolResult", "TOOLS"]
