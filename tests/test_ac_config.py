"""T67: приёмочные тесты этапа 5 (docs/implementation-plan.md:154) — флаги выключены, стартовые шаблоны,
граница доверия (решение №31 — флаги, №30 — граница доверия: консоль и MCP не несут команд диспетчера).

Ядро — `hep.core.human` с `hep_env` (R91); `load_config` — только `env={}, dotenv=None`. MCP — настоящий сервер
по stdio (`McpClient`), консоль — подпроцесс `python -m hep.cli --help` с временным HEP_DATA.
"""
import os
import re
import subprocess
import sys

import pytest
import yaml

from hep import store
from hep.config import REPO_ROOT, Config, load_config
from hep.core import human, mandate
from hep.errors import HepError
from tests.helpers import McpClient, hep_env, hep_env_values, init_db

AGENT = "claude-code"
INLINE = yaml.safe_load((REPO_ROOT / "spec" / "examples" / "inline-template.yaml").read_text(encoding="utf-8"))["template"]
CAFE = yaml.safe_load((REPO_ROOT / "spec" / "examples" / "inline-template.yaml").read_text(encoding="utf-8"))["input"]

# команды диспетчера (решение №30): их нет ни в консоли, ни в наборе инструментов MCP
DISPATCHER_WORDS = ("approve", "verify", "deprecate", "block", "grant", "resolve", "topup")


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    try:
        yield cfg, conn
    finally:
        conn.close()


# ---------------------------------------------------------------------------------------------- флаги

def test_flags_default_off(world):
    """Пустое окружение (без .env): флаг HEP_GEO_LENIENT выключен; include_photos по умолчанию false;
    мандат без allow_drafts не пускает черновик (drafts_denied)."""
    cfg, conn = world

    # 1. пустое окружение, .env не читается
    assert load_config(env={}, dotenv=None).geo_lenient is False

    # 2. MCP: у include_photos в схеме get_task default false (или нет default при серверном false)
    with McpClient(cfg) as client:
        tools = {t.name: t for t in client.list_tools()}
    prop = tools["get_task"].input_schema["properties"]["include_photos"]
    assert prop.get("type") == "boolean"
    assert prop.get("default", False) is False

    # 3. мандат без allow_drafts → drafts_denied; черновик не создан, задача не появилась
    with store.tx(conn):
        store.doc_put(conn, "mandate", "mnd_nodraft", {
            "id": "mnd_nodraft",
            "principal": {"id": "demo", "name": "Демо-принципал", "kind": "individual", "telegram": None},
            "account": "principal:demo", "agent": "*", "templates": ["*"],
            "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
            "status": "active", "ledger": {"reserved": 0, "spent": 0},
        })
    with pytest.raises(HepError) as err:
        human(conn, agent_id=AGENT, template=dict(INLINE), input=dict(CAFE), mandate_id="mnd_nodraft",
              idempotency_key="flags-nodraft", cfg=cfg)
    assert err.value.code == "drafts_denied"
    assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM template WHERE id LIKE 'p.%'").fetchone()[0] == 0

    # то же правило на уровне маски: без allow_drafts черновик запрещён, с allow_drafts True — нет
    draft_ref = {"templates": ["*"]}
    with pytest.raises(HepError) as err2:
        mandate.check_template(draft_ref, "p.demo/kofe@0.0.1", True)
    assert err2.value.code == "drafts_denied"
    mandate.check_template({"templates": ["*"], "allow_drafts": True}, "p.demo/kofe@0.0.1", True)


def test_env_example_flags_off():
    lines = [line.strip() for line in (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()]
    assert "HEP_GEO_LENIENT=0" in lines


# ---------------------------------------------------------------------------------------------- стартовые шаблоны

def test_starters_description_ge_40():
    paths = sorted((REPO_ROOT / "spec" / "templates").glob("*.yaml"))
    assert len(paths) >= 3, "стартовые шаблоны не найдены"
    for path in paths:
        description = yaml.safe_load(path.read_text(encoding="utf-8"))["description"]
        assert isinstance(description, str)
        assert len(description) >= 40, f"{path.name}: description короче 40 символов ({len(description)})"


# ---------------------------------------------------------------------------------------------- данные не в git

def test_data_dir_not_in_git():
    lines = [line.strip() for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
    assert "data/" in lines
    assert ".env" in lines
    # и git действительно игнорирует оба пути
    for path in ("data/hep.sqlite3", ".env"):
        rc = subprocess.run(["git", "check-ignore", "-q", path], cwd=REPO_ROOT).returncode
        assert rc == 0, f"git не игнорирует {path}"


# ---------------------------------------------------------------------------------------------- граница доверия

def test_no_dispatcher_entrypoints(tmp_path, monkeypatch):
    cfg = Config(data_dir=tmp_path, dispatchers=("disp",), principal_tg=None)
    # все HEP_* заданы явно (пусто = не задано): .env владельца не читается (R91)
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEP_")}
    env.update(hep_env_values(cfg))
    proc = subprocess.run([sys.executable, "-m", "hep.cli", "--help"], cwd=REPO_ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    help_text = proc.stdout + proc.stderr
    for word in DISPATCHER_WORDS:
        assert not re.search(rf"\b{word}\b", help_text, re.IGNORECASE), f"в --help есть «{word}»"

    cfg2, conn = init_db(tmp_path / "mcp")
    hep_env(monkeypatch, cfg2)
    conn.close()
    with McpClient(cfg2) as client:
        names = [t.name for t in client.list_tools()]
    assert names, "MCP-сервер не отдал инструменты"
    for name in names:
        tokens = set(name.split("_"))
        assert not tokens & set(DISPATCHER_WORDS), f"инструмент MCP «{name}» похож на команду диспетчера"
