"""Каркас: модули импортируются, замороженные config/errors/clock работают."""
import importlib
from datetime import datetime, timedelta

import pytest

from hep import clock
from hep.config import REPO_ROOT, load_config
from hep.errors import AGENT_CODES, INTERNAL_CODES, HepError

MODULES = [
    "hep", "hep.config", "hep.errors", "hep.clock", "hep.store", "hep.slots", "hep.templates",
    "hep.drafts", "hep.moderation", "hep.haatpay", "hep.setup",
    "hep.core", "hep.core._task", "hep.core.deadlines", "hep.core.mandate", "hep.core.create",
    "hep.core.lifecycle", "hep.core.review", "hep.core.timers", "hep.core.events",
    "hep.core.views", "hep.core.executors", "hep.core.dispatch",
    "hep.mcp_server", "hep.mcp_tools", "hep.mcp_tools.common", "hep.mcp_tools.human",
    "hep.mcp_tools.tasks", "hep.mcp_tools.templates", "hep.mcp_tools.mandate",
    "hep.cli", "hep.cli.__main__", "hep.cli.commands",
    "hep.bot", "hep.bot.__main__", "hep.bot.adapter", "hep.bot.telegram", "hep.bot.app",
    "hep.bot.dialog", "hep.bot.slot_ui", "hep.bot.executor", "hep.bot.principal",
    "hep.bot.dispatcher", "hep.bot.notify",
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    importlib.import_module(name)


def test_stoplist_exists():
    assert (REPO_ROOT / "hep" / "stoplist.txt").is_file()


# --- config ---

def test_defaults_flags_off():
    cfg = load_config({}, dotenv=None)
    assert cfg.geo_lenient is False
    assert cfg.fee_pct == 10
    assert cfg.data_dir == REPO_ROOT / "data"
    assert cfg.db_path == REPO_ROOT / "data" / "hep.sqlite3"
    assert cfg.media_dir == REPO_ROOT / "data" / "media"
    assert (cfg.draft_reward_min, cfg.draft_reward_max, cfg.draft_reward_default) == (1, 100, 10)
    assert cfg.mandate == "mnd_demo"
    assert cfg.tz == "Europe/Moscow"
    assert cfg.tg_token is None and cfg.principal_tg is None and cfg.agent_id is None
    assert cfg.dispatchers == ()


def test_relative_data_dir_is_repo_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_config({"HEP_DATA": "x"}, dotenv=None).data_dir == REPO_ROOT / "x"


def test_absolute_data_dir(tmp_path):
    assert load_config({"HEP_DATA": str(tmp_path)}, dotenv=None).data_dir == tmp_path


def test_draft_reward_parsed():
    cfg = load_config({"HEP_DRAFT_REWARD": "5-50:7"}, dotenv=None)
    assert (cfg.draft_reward_min, cfg.draft_reward_max, cfg.draft_reward_default) == (5, 50, 7)


def test_draft_reward_bad_value_raises():
    with pytest.raises(ValueError):
        load_config({"HEP_DRAFT_REWARD": "oops"}, dotenv=None)


@pytest.mark.parametrize("raw,expected", [("1", True), ("0", False), ("true", False), ("", False), (" 1 ", True)])
def test_geo_lenient_only_one(raw, expected):
    assert load_config({"HEP_GEO_LENIENT": raw}, dotenv=None).geo_lenient is expected


def test_dispatchers_normalized():
    cfg = load_config({"HEP_DISPATCHERS": "@Andrey, 123 ,tg456, ,"}, dotenv=None)
    assert cfg.dispatchers == ("andrey", "tg123", "tg456")


def test_scalars():
    cfg = load_config({"HEP_TG_TOKEN": "t", "HEP_PRINCIPAL_TG": "@Boss", "HEP_MANDATE": "m2",
                       "HEP_FEE_PCT": "15", "HEP_TZ": "UTC", "HEP_AGENT_ID": "ag"}, dotenv=None)
    assert (cfg.tg_token, cfg.principal_tg, cfg.mandate, cfg.fee_pct, cfg.tz, cfg.agent_id) == (
        "t", "@Boss", "m2", 15, "UTC", "ag")


def test_dotenv_read_and_env_wins(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("# комментарий\nHEP_FEE_PCT=20\nHEP_TZ='UTC'\nHEP_MANDATE = m9\n\nbroken line\n", encoding="utf-8")
    cfg = load_config({"HEP_FEE_PCT": "5"}, dotenv=dotenv)
    assert cfg.fee_pct == 5          # уже заданная переменная не перекрывается
    assert cfg.tz == "UTC"
    assert cfg.mandate == "m9"


def test_dotenv_missing_ok(tmp_path):
    assert load_config({}, dotenv=tmp_path / "nope.env").fee_pct == 10


def test_default_env_is_os_environ(monkeypatch):
    monkeypatch.setenv("HEP_FEE_PCT", "12")
    assert load_config(dotenv=None).fee_pct == 12


# --- errors ---

def test_hep_error_to_dict():
    e = HepError("bad_input", "x")
    assert e.to_dict() == {"error": "bad_input", "message": "x"}
    assert str(e) == "x" and e.code == "bad_input" and e.details == {}


def test_hep_error_details():
    assert HepError("bad_input", "x", {"a": 1}).to_dict() == {
        "error": "bad_input", "message": "x", "details": {"a": 1}}


def test_error_code_sets():
    assert len(AGENT_CODES) == 25 and "not_implemented" in AGENT_CODES
    assert INTERNAL_CODES == {"task_unavailable", "executor_busy", "forbidden", "bad_result", "bad_amount", "bad_state"}
    assert not (AGENT_CODES & INTERNAL_CODES)


# --- clock ---

def test_parse_duration():
    assert clock.parse_duration("PT12H") == timedelta(hours=12)
    assert clock.parse_duration("P1DT2H30M") == timedelta(days=1, hours=2, minutes=30)
    assert clock.parse_duration("PT45S") == timedelta(seconds=45)


@pytest.mark.parametrize("bad", ["", "12H", "P", "PT", "P1H", "PT1X", "pt12h", "P1DT", "-PT1H"])
def test_parse_duration_bad(bad):
    with pytest.raises(ValueError):
        clock.parse_duration(bad)


def test_iso_no_microseconds_utc():
    dt = datetime(2026, 11, 13, 9, 0, 5, 123456, tzinfo=clock.UTC)
    assert clock.iso(dt) == "2026-11-13T09:00:05+00:00"


def test_iso_converts_to_utc():
    from datetime import timezone
    dt = datetime(2026, 11, 13, 12, 0, tzinfo=timezone(timedelta(hours=3)))
    assert clock.iso(dt) == "2026-11-13T09:00:00+00:00"


def test_parse_iso_roundtrip_and_z():
    dt = clock.parse_iso("2026-11-13T09:00:00+00:00")
    assert dt == datetime(2026, 11, 13, 9, 0, tzinfo=clock.UTC)
    assert clock.parse_iso("2026-11-13T09:00:00Z") == dt
    assert clock.parse_iso("2026-11-13T09:00:00").tzinfo is not None


def test_now_real_is_aware_utc():
    assert clock.now().utcoffset() == timedelta(0)


def test_freeze_and_advance(frozen_clock):
    assert clock.now() == datetime(2026, 11, 13, 9, 0, tzinfo=clock.UTC)
    clock.advance(timedelta(hours=1))
    assert clock.now() == datetime(2026, 11, 13, 10, 0, tzinfo=clock.UTC)


def test_advance_requires_freeze():
    clock.freeze(None)
    with pytest.raises(RuntimeError):
        clock.advance(timedelta(hours=1))


def test_freeze_requires_aware():
    with pytest.raises(ValueError):
        clock.freeze(datetime(2026, 1, 1))
    clock.freeze(None)


def test_fmt_local():
    dt = datetime(2026, 11, 14, 9, 0, tzinfo=clock.UTC)
    assert clock.fmt_local(dt, "Europe/Moscow") == "14.11 12:00"


# --- .env.example и фикстуры ---

def test_env_example_matches_defaults():
    cfg = load_config({}, dotenv=REPO_ROOT / ".env.example")
    assert cfg == load_config({}, dotenv=None)
    assert cfg.geo_lenient is False


def test_cfg_fixture(cfg, monkeypatch):
    import os
    assert cfg.dispatchers == ("disp",) and cfg.principal_tg is None
    assert load_config(dotenv=None).data_dir == cfg.data_dir
    assert os.environ["HEP_DATA"] == str(cfg.data_dir)


def test_mcp_tools_exports():
    import hep.mcp_tools as t
    assert t.Tool and t.ToolCtx and t.ToolResult and isinstance(t.TOOLS, list)
