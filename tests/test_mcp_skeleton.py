"""T08: MCP-сервер скелет — human, get_task, review_task, cancel_task. Сервер запускается подпроцессом по stdio."""
import asyncio
import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from hep import setup, store
from hep.config import REPO_ROOT
from hep.core import executors, submit, take
from hep.errors import HepError
from hep.mcp_tools import TOOLS, Tool, ToolCtx
from hep.mcp_tools.common import ok, parse_template

REF = "hep.dev/review_merge@0.0.1"
INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов.",
}
HEP_KEYS = ["HEP_AGENT_ID", "HEP_DISPATCHERS", "HEP_DRAFT_REWARD", "HEP_FEE_PCT", "HEP_GEO_LENIENT",
            "HEP_PRINCIPAL_TG", "HEP_TG_TOKEN", "HEP_TZ"]


@pytest.fixture
def env(conn, cfg, monkeypatch):
    """База data_dir уже `init`; окружение сервера без влияния .env; исполнитель tg1 с навыком dev.review (R5)."""
    monkeypatch.setenv("HEP_MANDATE", "mnd_demo")
    monkeypatch.setenv("HEP_DISPATCHERS", "disp")
    setup.init(conn, cfg)
    executors.register_executor(conn, chat_id=1, username="exec1", name="Исполнитель")
    executors.set_skills(conn, "tg1", ["dev.review"])
    return conn


def _server_env(cfg, **extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEP_")}
    env.update({k: "" for k in HEP_KEYS})
    env.update({"HEP_DATA": str(cfg.data_dir), "HEP_MANDATE": "mnd_demo", "HEP_AGENT_ID": "test"})
    env.update(extra)
    return env


def run_session(cfg, steps, **extra_env):
    """steps(session) — корутина с вызовами клиента; сервер запускается подпроцессом (cwd — корень репозитория)."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "hep.mcp_server"],
                                   env=_server_env(cfg, **extra_env), cwd=str(REPO_ROOT))

    async def main():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                session.init_result = await session.initialize()
                return await steps(session)

    return asyncio.run(asyncio.wait_for(main(), timeout=60))


def call(cfg, name, args, **extra_env):
    async def steps(session):
        return await session.call_tool(name, args)
    return run_session(cfg, steps, **extra_env)


def body(result) -> dict:
    texts = [c for c in result.content if c.type == "text"]
    assert len(texts) == 1
    return json.loads(texts[0].text)


def human_ok(cfg, key="k1", **over):
    args = {"template": REF, "input": INPUT, "idempotency_key": key}
    args.update(over)
    r = call(cfg, "human", args)
    assert not r.is_error, r.content
    return body(r)


# ---------- инструменты ----------

def test_list_tools_skeleton(env, cfg):
    async def steps(session):
        return await session.list_tools()

    tools = run_session(cfg, steps)
    names = [t.name for t in tools.tools]
    assert names == ["human", "get_task", "review_task", "cancel_task"]
    by = {t.name: t for t in tools.tools}
    assert by["human"].description.startswith("Human Endpoint: вызвать человека")
    for n in ("get_task", "review_task", "cancel_task"):
        assert by[n].description.startswith("Human Endpoint: задача, созданная вызовом human")
    schema = by["human"].input_schema
    assert schema["required"] == ["template"]
    assert schema["properties"]["template"] == {"oneOf": [{"type": "string"}, {"type": "object"}],
                                               "description": schema["properties"]["template"]["description"]}
    assert schema["properties"]["input"]["type"] == "object"
    assert schema["properties"]["reward"]["type"] == "integer"
    for k in ("route_to", "parent_task", "mandate_id", "idempotency_key"):
        assert schema["properties"][k]["type"] == "string"
    assert by["review_task"].input_schema["properties"]["decision"]["enum"] == ["accept", "redo", "dispute"]
    assert by["review_task"].input_schema["required"] == ["task_id", "decision"]
    assert by["cancel_task"].input_schema["required"] == ["task_id", "reason"]
    assert by["get_task"].input_schema["required"] == ["task_id"]


def test_server_instructions_verbatim(env, cfg):
    from hep.mcp_server import INSTRUCTIONS

    assert INSTRUCTIONS.startswith("Human Endpoint (HEP 0.0): вызов человека")
    assert INSTRUCTIONS.rstrip().endswith("остаток показывает `get_mandate`.")
    docs = (REPO_ROOT / "docs" / "agent-interface.md").read_text(encoding="utf-8")
    assert "> " + INSTRUCTIONS in docs

    async def steps(session):
        return session.init_result

    init = run_session(cfg, steps)
    assert init.instructions == INSTRUCTIONS
    assert init.server_info.name == "humanendpoint"


def test_no_dispatcher_tools():
    names = {t.name for t in TOOLS}
    assert names == {"human", "get_task", "review_task", "cancel_task"}
    for bad in ("approve", "verify", "deprecate", "block", "grant", "resolve", "topup"):
        assert not any(bad in n for n in names)


def test_human_ref_string(env, cfg):
    r = human_ok(cfg)
    assert r["state"] == "offered"
    assert r["task_id"].startswith("tsk_")
    assert r["terms"]["reward"] == 20
    assert r["template"]["ref"] == REF


def test_human_without_idempotency_key(env, cfg):
    r = call(cfg, "human", {"template": REF, "input": INPUT})
    assert not r.is_error, r.content
    assert body(r)["state"] == "offered"


def test_human_idempotent_over_stdio(env, cfg):
    a = human_ok(cfg, key="same")
    b = human_ok(cfg, key="same")
    assert a["task_id"] == b["task_id"]
    r = call(cfg, "human", {"template": REF, "input": {**INPUT, "title": "Другое"}, "idempotency_key": "same"})
    assert r.is_error and body(r)["error"] == "idempotency_conflict"


def test_human_agent_id_from_env(env, cfg):
    store.doc_put(env, "mandate", "mnd_demo", {**store.doc_get(env, "mandate", "mnd_demo"), "agent": "claude-code"})
    r = call(cfg, "human", {"template": REF, "input": INPUT, "idempotency_key": "a1"})   # HEP_AGENT_ID=test
    assert r.is_error and body(r)["error"] == "agent_mismatch"
    r = call(cfg, "human", {"template": REF, "input": INPUT, "idempotency_key": "a1"}, HEP_AGENT_ID="claude-code")
    assert not r.is_error, r.content


def test_default_agent_id_when_env_unset(env, cfg):
    store.doc_put(env, "mandate", "mnd_demo", {**store.doc_get(env, "mandate", "mnd_demo"), "agent": "mcp-agent"})
    r = call(cfg, "human", {"template": REF, "input": INPUT, "idempotency_key": "d1"}, HEP_AGENT_ID="")
    assert not r.is_error, r.content


def test_error_is_tool_error(env, cfg):
    r = call(cfg, "human", {"template": "hep.dev/nope@0.0.1", "input": {}, "idempotency_key": "e1"})
    assert r.is_error is True
    b = body(r)
    assert b["error"] == "template_not_found"
    assert b["message"]


def test_error_details_passed(env, cfg):
    r = call(cfg, "human", {"template": REF, "input": {"mr_url": "x"}, "idempotency_key": "e2"})
    assert r.is_error
    b = body(r)
    assert b["error"] == "bad_input"
    assert "details" in b


def test_human_missing_template_is_bad_input(env, cfg):
    r = call(cfg, "human", {"input": INPUT})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_unknown_argument_is_bad_input(env, cfg):
    r = call(cfg, "human", {"template": REF, "input": INPUT, "bogus": 1})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_unknown_tool_is_error(env, cfg):
    r = call(cfg, "approve_task", {})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_stringified_object_template_is_parsed(env, cfg):
    desc = {"title": "Разовая", "brief": "Сделать", "slots": []}
    r = call(cfg, "human", {"template": json.dumps(desc), "input": {}, "idempotency_key": "s1"})
    # описание на месте — этап T21: ядро отвечает не traceback, а ошибкой с кодом
    assert r.is_error
    assert body(r)["error"] in {"bad_template", "not_implemented"}


def test_stringified_bad_json_is_bad_input(env, cfg):
    r = call(cfg, "human", {"template": "{не json", "input": {}, "idempotency_key": "s2"})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_get_task_and_not_found(env, cfg):
    tid = human_ok(cfg)["task_id"]
    r = call(cfg, "get_task", {"task_id": tid})
    assert not r.is_error
    b = body(r)
    assert b["task_id"] == tid and b["state"] == "offered"
    r = call(cfg, "get_task", {"task_id": "tsk_nope"})
    assert r.is_error and body(r)["error"] == "task_not_found"
    r = call(cfg, "get_task", {})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_cancel_task(env, cfg):
    tid = human_ok(cfg)["task_id"]
    r = call(cfg, "cancel_task", {"task_id": tid, "reason": "Не нужно"})
    assert not r.is_error, r.content
    assert body(r)["state"] == "cancelled"
    r = call(cfg, "cancel_task", {"task_id": tid})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_review_nothing_to_review(env, cfg):
    tid = human_ok(cfg)["task_id"]
    r = call(cfg, "review_task", {"task_id": tid, "decision": "accept"})
    assert r.is_error and body(r)["error"] == "nothing_to_review"


def test_review_bad_decision(env, cfg):
    tid = human_ok(cfg)["task_id"]
    r = call(cfg, "review_task", {"task_id": tid, "decision": "maybe"})
    assert r.is_error and body(r)["error"] == "bad_input"


def test_path_human_to_settled_over_stdio(env, cfg):
    """human → (исполнитель в процессе теста) take/submit → get_task: submitted → review_task accept → settled."""
    tid = human_ok(cfg)["task_id"]
    take(env, executor_id="tg1", task_id=tid, cfg=cfg)
    submit(env, executor_id="tg1", task_id=tid, result={"decision": "merged", "merge_url": "https://x/1"}, cfg=cfg)

    async def steps(session):
        got = await session.call_tool("get_task", {"task_id": tid})
        rev = await session.call_tool("review_task", {"task_id": tid, "decision": "accept", "comment": "ок"})
        again = await session.call_tool("get_task", {"task_id": tid})
        return got, rev, again

    got, rev, again = run_session(cfg, steps)
    assert body(got)["state"] == "submitted"
    assert not rev.is_error, rev.content
    b = body(rev)
    assert b["state"] == "settled" and b["decided_by"] == "agent"
    assert b["payout"]["status"] == "succeeded"
    assert body(again)["state"] == "settled"


def test_stdout_carries_only_protocol(env, cfg):
    """Несколько вызовов подряд в одной сессии: поток не ломается; процесс завершается чисто."""
    async def steps(session):
        out = []
        for i in range(3):
            out.append(await session.call_tool("human", {"template": REF, "input": INPUT,
                                                         "idempotency_key": f"seq{i}"}))
        return out

    res = run_session(cfg, steps)
    assert [body(r)["state"] for r in res] == ["offered"] * 3
    assert len({body(r)["task_id"] for r in res}) == 3


# ---------- разбор template (без stdio) ----------

DESC = {"title": "Разовая", "brief": "Сделать", "slots": [{"name": "a", "type": "text", "prompt": "Что?"}]}


def test_template_object_and_stringified_equal():
    assert parse_template(DESC) == DESC
    assert parse_template(json.dumps(DESC)) == DESC
    assert parse_template(json.dumps(DESC, ensure_ascii=False)) == parse_template(DESC)
    assert parse_template("   \n" + json.dumps(DESC)) == DESC


def test_parse_template_ref_passthrough():
    assert parse_template(REF) == REF
    assert parse_template("hep.demo/walk") == "hep.demo/walk"


def test_parse_template_bad_inputs():
    for bad in ("{не json", "{", '{"a": 1', "{1, 2}", 5, None, ["x"]):
        with pytest.raises(HepError) as e:
            parse_template(bad)
        assert e.value.code == "bad_input"


def test_parse_template_non_brace_string_is_ref():
    assert parse_template("[1]") == "[1]"     # не с '{' — ссылка (шаблон не найдётся, ответит ядро)


def test_ok_wraps_data_and_images():
    r = ok({"a": 1})
    assert r.data == {"a": 1} and r.images == []
    r = ok({"a": 1}, [(b"x", "image/png")])
    assert r.images == [(b"x", "image/png")]


# ---------- сборка результата без stdio ----------

def test_run_tool_maps_exceptions(env, cfg, monkeypatch):
    from hep import mcp_server

    def boom(conn, args, ctx):
        raise RuntimeError("взорвалось")

    def hep_err(conn, args, ctx):
        raise HepError("too_late", "Поздно", {"state": "submitted"})

    def good(conn, args, ctx):
        return ok({"x": 1}, [(b"\x89PNG", "image/png")])

    tools = {t.name: t for t in (Tool("boom", "d", {"type": "object"}, boom),
                                 Tool("herr", "d", {"type": "object"}, hep_err),
                                 Tool("good", "d", {"type": "object"}, good))}
    ctx = ToolCtx(agent_id="a", cfg=cfg)

    r = mcp_server.run_tool(tools, "boom", {}, ctx)
    assert r.is_error and json.loads(r.content[0].text) == {"error": "internal", "message": "взорвалось"}
    r = mcp_server.run_tool(tools, "herr", {}, ctx)
    assert r.is_error and json.loads(r.content[0].text) == {"error": "too_late", "message": "Поздно",
                                                           "details": {"state": "submitted"}}
    r = mcp_server.run_tool(tools, "good", None, ctx)
    assert not r.is_error
    assert json.loads(r.content[0].text) == {"x": 1}
    assert r.content[1].type == "image" and r.content[1].mime_type == "image/png"


def test_trust_boundary_files_clean():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "hep"
    for p in [root / "mcp_server.py", *(root / "mcp_tools").glob("*.py")]:
        assert not re.search(r"dispatch\b", p.read_text(encoding="utf-8").replace("dispatcher", "")), p


# ---------- get_task: wait_seconds / include_photos (in-process, handler через run_tool) ----------

def _tool_call(cfg, name, args):
    """Handler напрямую через run_tool (своё соединение на вызов, как на сервере); HEP_DATA выставляет фикстура cfg."""
    from hep.mcp_server import run_tool
    return run_tool({t.name: t for t in TOOLS}, name, args, ToolCtx(agent_id="test", cfg=cfg))


def _new_task(cfg, key="w1"):
    r = _tool_call(cfg, "human", {"template": REF, "input": INPUT, "idempotency_key": key})
    assert not r.is_error, r.content
    return body(r)["task_id"]


def test_get_task_schema_has_wait_and_photos():
    schema = {t.name: t for t in TOOLS}["get_task"].input_schema
    assert schema["properties"]["wait_seconds"] == {
        "type": "integer", "minimum": 0, "maximum": 55, "default": 0,
        "description": schema["properties"]["wait_seconds"]["description"]}
    assert schema["properties"]["include_photos"]["type"] == "boolean"
    assert schema["properties"]["include_photos"]["default"] is False
    assert schema["required"] == ["task_id"]


def test_get_task_wait_zero_is_unchanged(env, cfg):
    tid = _new_task(cfg)
    plain = body(_tool_call(cfg, "get_task", {"task_id": tid}))
    zero = body(_tool_call(cfg, "get_task", {"task_id": tid, "wait_seconds": 0}))
    assert plain == zero and plain["state"] == "offered"


def test_get_task_wait_returns_early_on_change(env, cfg):
    import threading
    import time
    from hep import store as store_mod
    tid = _new_task(cfg)

    def transition():
        time.sleep(0.4)
        c = store_mod.connect(cfg.db_path)
        try:
            take(c, executor_id="tg1", task_id=tid, cfg=cfg)
        finally:
            c.close()

    t = threading.Thread(target=transition)
    t.start()
    started = time.monotonic()
    r = _tool_call(cfg, "get_task", {"task_id": tid, "wait_seconds": 10})
    elapsed = time.monotonic() - started
    t.join()
    assert not r.is_error, r.content
    assert body(r)["state"] == "accepted"
    assert elapsed < 4


def test_get_task_wait_timeout_returns_unchanged(env, cfg):
    import time
    tid = _new_task(cfg)
    started = time.monotonic()
    r = _tool_call(cfg, "get_task", {"task_id": tid, "wait_seconds": 1})
    elapsed = time.monotonic() - started
    assert not r.is_error, r.content
    assert body(r)["state"] == "offered"
    assert 0.8 <= elapsed < 3


def test_get_task_wait_terminal_state_returns_at_once(env, cfg):
    import time
    tid = _new_task(cfg)
    assert not _tool_call(cfg, "cancel_task", {"task_id": tid, "reason": "Не нужно"}).is_error
    started = time.monotonic()
    r = _tool_call(cfg, "get_task", {"task_id": tid, "wait_seconds": 30})
    assert body(r)["state"] == "cancelled"
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("bad", [-1, 56, 1.5, "5", True, None, [1]])
def test_get_task_wait_seconds_invalid_is_bad_input(env, cfg, bad):
    tid = _new_task(cfg)
    r = _tool_call(cfg, "get_task", {"task_id": tid, "wait_seconds": bad})
    assert r.is_error
    b = body(r)
    assert b["error"] == "bad_input" and "wait_seconds" in b["message"] and "0–55" in b["message"]


def test_get_task_wait_keeps_mandate_scoping(env, cfg):
    r = _tool_call(cfg, "get_task", {"task_id": "tsk_nope", "wait_seconds": 1})
    assert r.is_error and body(r)["error"] == "task_not_found"


@pytest.mark.parametrize("flag", [False, True])
def test_get_task_include_photos_accepted(env, cfg, flag):
    tid = _new_task(cfg)
    r = _tool_call(cfg, "get_task", {"task_id": tid, "include_photos": flag})
    assert not r.is_error, r.content
    assert body(r)["state"] == "offered"
    assert [c.type for c in r.content] == ["text"]       # фото в этапе 1 нет


def test_get_task_include_photos_must_be_boolean(env, cfg):
    tid = _new_task(cfg)
    r = _tool_call(cfg, "get_task", {"task_id": tid, "include_photos": "yes"})
    assert r.is_error and body(r)["error"] == "bad_input"
