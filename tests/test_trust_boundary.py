"""Граница доверия: действия диспетчера доступны только боту."""
import re

from hep.config import PACKAGE_DIR

FORBIDDEN = [
    re.compile(r"core\.dispatch"),
    re.compile(r"from\s+hep\.core\s+import\s+[^\n]*\bdispatch\b"),
    re.compile(r"import\s+hep\.core\.dispatch"),
    re.compile(r"from\s+hep\.core\.dispatch\s+import"),
    re.compile(r"from\s+\.\s*dispatch\s+import"),
]


def _py_files(sub):
    files = sorted((PACKAGE_DIR / sub).rglob("*.py"))
    assert files, f"в hep/{sub} нет файлов"
    return files


def test_cli_and_mcp_do_not_import_dispatch():
    for sub in ("cli", "mcp_tools"):
        for path in _py_files(sub):
            text = path.read_text(encoding="utf-8")
            for pat in FORBIDDEN:
                assert not pat.search(text), f"{path}: запрещённый импорт dispatch ({pat.pattern})"
    mcp_server = (PACKAGE_DIR / "mcp_server.py").read_text(encoding="utf-8")
    for pat in FORBIDDEN:
        assert not pat.search(mcp_server)


def test_core_facade_does_not_export_dispatch():
    text = (PACKAGE_DIR / "core" / "__init__.py").read_text(encoding="utf-8")
    # слово «dispatch» целиком (is_dispatcher и т. п. — публичная функция исполнителя, не подмодуль)
    assert not re.search(r"\bdispatch\b", text)


def test_core_facade_does_not_reexport_dispatcher_actions():
    import hep.core as core
    assert not hasattr(core, "approve_pending")
    assert not hasattr(core, "resolve_dispute")
