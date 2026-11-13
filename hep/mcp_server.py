"""python -m hep.mcp_server: низкоуровневый Server, list_tools, call_tool по stdio. Заглушка T01; пишет T08."""
from hep.mcp_tools import TOOLS  # noqa: F401

INSTRUCTIONS = ""   # дословно из docs/agent-interface.md:422-426 (T08)


def main() -> None:
    raise NotImplementedError


if __name__ == "__main__":
    main()
