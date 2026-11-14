"""T50: полный MCP-интерфейс агента — десять инструментов, get_task с ожиданием и фото, not_implemented.
Большинство проверок идут через `run_tool` (тот же путь, что у сервера: своё соединение, JSON-ответ);
список инструментов, фото-картинки и ожидание — настоящим клиентом по stdio (`McpClient`).

Не здесь (ждут T21/T23, волна 3): описание задачи на месте в `human`, take/abort в рамках get_task."""
import base64
import hashlib
import json
import threading
import time

import pytest

from hep import core, store
from hep.errors import HepError
from hep.mcp_server import INSTRUCTIONS, run_tool
from hep.mcp_tools import TOOLS, ToolCtx, tasks as tasks_tool
from hep.mcp_tools.common import parse_template
from tests.helpers import McpClient, hep_env, init_db, make_task

REF = "hep.dev/review_merge@0.0.1"
UI_REF = "hep.dev/ui_test@0.0.1"
TEN = {"human", "find_templates", "get_template", "add_template", "fork_template", "get_task", "list_tasks",
       "review_task", "cancel_task", "get_mandate"}
BY_NAME = {t.name: t for t in TOOLS}
JPEG = b"\xff\xd8\xff\xe0fake-jpeg-bytes"


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg, HEP_AGENT_ID="claude-code")
    yield cfg, conn
    conn.close()


@pytest.fixture
def ctx(world):
    cfg, _ = world
    return ToolCtx(agent_id="claude-code", cfg=cfg)


def tool(ctx, name, **args):
    """-> (data, images, is_error) через run_tool."""
    r = run_tool(BY_NAME, name, args, ctx)
    texts = [c.text for c in r.content if c.type == "text"]
    assert len(texts) == 1
    images = [c for c in r.content if c.type == "image"]
    return json.loads(texts[0]), images, bool(r.is_error)


def err(ctx, name, code, **args):
    data, _, is_error = tool(ctx, name, **args)
    assert is_error and data["error"] == code, data
    return data


def photo_task(conn, cfg, state="submitted", count=2, missing=0):
    """Задача с фото-результатом; файлы лежат в media_dir, как их кладёт слот photo."""
    arts = []
    for i in range(count):
        content = JPEG + bytes([i])
        digest = hashlib.sha256(content).hexdigest()
        path = cfg.media_dir / "tsk_p" / f"{digest}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        if i >= count - missing:
            arts.append({"sha256": digest, "path": str(path)})        # файла нет на диске
            continue
        path.write_bytes(content)
        arts.append({"sha256": digest, "path": str(path)})
    result = {"verdict": "pass", "screenshots": arts}
    return make_task(conn, template_ref=UI_REF, state=state, executor_id="tg1", result=result, cfg=cfg)


# ---------------------------------------------------------------- список инструментов

def test_ten_tools_listed(world):
    assert {t.name for t in TOOLS} == TEN and len(TOOLS) == 10
    cfg, _ = world
    with McpClient(cfg) as client:
        tools = {t.name: t for t in client.list_tools()}
        assert set(tools) == TEN
        assert client.init_result.instructions == INSTRUCTIONS
    for name, t in tools.items():
        if name != "human":
            assert t.description.startswith("Human Endpoint: "), name
    for name in TEN - {"human"}:                      # human.py вне карточки: его схема без этого флага
        assert tools[name].input_schema["additionalProperties"] is False, name
    wait = tools["get_task"].input_schema["properties"]["wait_seconds"]
    assert (wait["type"], wait["minimum"], wait["maximum"]) == ("integer", 0, 55)
    assert tools["get_task"].input_schema["properties"]["include_photos"]["default"] is False
    assert "следующем этапе" not in tools["get_task"].description


def test_human_schema_closed_and_unknown_arg_rejected(world, ctx):
    assert BY_NAME["human"].input_schema["additionalProperties"] is False
    assert BY_NAME["human"].input_schema["properties"]["template"]["oneOf"] == [
        {"type": "string"}, {"type": "object"}]
    cfg, _ = world
    with McpClient(cfg) as client:
        listed = {t.name: t for t in client.list_tools()}
        assert listed["human"].input_schema["additionalProperties"] is False
        data, _, is_error = client.call("human", template=REF, bogus=1)
    assert is_error and data["error"] == "bad_input"


def test_no_dispatcher_tools():
    names = {t.name for t in TOOLS}
    for bad in ("approve", "verify", "block", "grant", "resolve", "deprecate", "topup"):
        assert not any(bad in n for n in names)


def test_add_fork_not_implemented(ctx):
    d = err(ctx, "add_template", "not_implemented", template={"title": "x"})
    assert d["message"] == ("add_template в HEP 0.0 не реализован. Передайте описание задачи прямо в human — "
                            "черновик создастся там.")
    d = err(ctx, "fork_template", "not_implemented", ref=REF, changes={"title": "y"}, force=True, mandate_id="mnd_demo")
    assert d["message"].startswith("fork_template в HEP 0.0 не реализован.")
    err(ctx, "add_template", "not_implemented")                       # пустые аргументы — тоже not_implemented
    err(ctx, "add_template", "bad_input", template={}, bogus=1)       # неизвестный аргумент важнее


# ---------------------------------------------------------------- каталог

def test_find_templates_default_and_filters(ctx):
    data, _, is_error = tool(ctx, "find_templates")
    assert not is_error
    items = data["templates"]
    refs = {i["ref"] for i in items}
    assert REF in refs and {"ref", "title", "slots", "stats", "example"} <= set(items[0])
    data, _, _ = tool(ctx, "find_templates", slot_types=["photo"], limit=1)
    items = data["templates"]
    assert len(items) == 1 and "photo" in items[0]["slots"]


def test_find_templates_bad_args(ctx):
    for bad in ({"limit": "5"}, {"limit": True}, {"limit": 1.5}, {"status": "verified"}, {"status": [1]},
                {"tags": "a"}, {"slot_types": "photo"}, {"own_only": "yes"}, {"nope": 1}):
        err(ctx, "find_templates", "bad_input", **bad)


def test_get_template_passthrough(ctx):
    data, _, is_error = tool(ctx, "get_template", ref="hep.dev/review_merge")
    assert not is_error
    assert data["ref"] == REF and data["content"]["id"] == "hep.dev/review_merge"
    assert {"status", "own", "stats", "versions"} <= set(data) and "title" not in data   # content вложен, не размазан
    err(ctx, "get_template", "template_not_found", ref="no.such/tpl")
    err(ctx, "get_template", "bad_input")
    err(ctx, "get_template", "bad_input", ref=5)


# ---------------------------------------------------------------- мандат

def test_get_mandate_shape(ctx):
    data, _, is_error = tool(ctx, "get_mandate")
    assert not is_error
    assert data["id"] == "mnd_demo"
    assert {"status", "valid_until", "principal", "balance", "templates", "allow_drafts", "limits", "reserved",
            "spent", "telegram_connected", "available_now"} <= set(data)
    assert data["allow_drafts"] is True
    assert tool(ctx, "get_mandate", mandate_id="mnd_demo")[0] == data
    err(ctx, "get_mandate", "no_mandate", mandate_id="mnd_nope")
    err(ctx, "get_mandate", "bad_input", mandate_id=5)
    err(ctx, "get_mandate", "bad_input", extra=1)


# ---------------------------------------------------------------- list_tasks

def test_list_tasks(world, ctx):
    _, conn = world
    a = make_task(conn, template_ref=REF, state="offered")
    b = make_task(conn, template_ref=UI_REF, state="settled")
    data, _, is_error = tool(ctx, "list_tasks")
    assert not is_error
    assert [t["task_id"] for t in data["tasks"]] == [b["id"], a["id"]]
    data, _, _ = tool(ctx, "list_tasks", state="offered")
    assert [t["task_id"] for t in data["tasks"]] == [a["id"]]
    data, _, _ = tool(ctx, "list_tasks", state=["offered", "settled"], template="hep.dev/ui_test", limit=5)
    assert [t["task_id"] for t in data["tasks"]] == [b["id"]]


def test_list_tasks_limit_enforced_by_mcp(world, ctx):
    _, conn = world
    for _ in range(3):
        make_task(conn, template_ref=REF, state="offered")
    for bad in (0, -1, 101, 200, "5", True, 2.0, None):
        err(ctx, "list_tasks", "bad_input", limit=bad)
    assert len(tool(ctx, "list_tasks", limit=100)[0]["tasks"]) == 3
    assert len(tool(ctx, "list_tasks", limit=2)[0]["tasks"]) == 2
    err(ctx, "list_tasks", "bad_input", state="nope")
    err(ctx, "list_tasks", "bad_input", whatever=1)


def test_list_tasks_other_mandate_empty_and_checked(ctx):
    err(ctx, "list_tasks", "no_mandate", mandate_id="mnd_nope")


# ---------------------------------------------------------------- get_task: ожидание

def _handler_get(ctx, conn, **args):
    return tasks_tool._get_task(conn, args, ctx)


def test_get_task_wait_timeout_unchanged(world, ctx, monkeypatch):
    cfg, conn = world
    monkeypatch.setattr(tasks_tool, "POLL_INTERVAL", 0.1)
    t = make_task(conn, template_ref=REF, state="offered")
    started = time.monotonic()
    res = _handler_get(ctx, conn, task_id=t["id"], wait_seconds=1)
    assert 0.9 <= time.monotonic() - started < 3
    assert res.data["state"] == "offered"


def test_get_task_wait_zero_returns_immediately(world, ctx):
    _, conn = world
    t = make_task(conn, template_ref=REF, state="offered")
    started = time.monotonic()
    _handler_get(ctx, conn, task_id=t["id"])
    assert time.monotonic() - started < 1


def test_get_task_wait_wakes_on_updated_at_only(world, ctx, monkeypatch):
    """Состояние то же, `updated_at` сменился (например, новая попытка) → ответ раньше таймаута."""
    cfg, conn = world
    monkeypatch.setattr(tasks_tool, "POLL_INTERVAL", 0.1)
    t = make_task(conn, template_ref=REF, state="offered")

    def touch():
        time.sleep(0.5)
        other = store.connect(cfg.db_path)
        try:
            with store.tx(other):
                other.execute("UPDATE task SET updated_at = ? WHERE id = ?", ("2099-01-01T00:00:00Z", t["id"]))
        finally:
            other.close()

    th = threading.Thread(target=touch)
    th.start()
    started = time.monotonic()
    res = _handler_get(ctx, conn, task_id=t["id"], wait_seconds=30)
    th.join()
    assert time.monotonic() - started < 10
    assert res.data["state"] == "offered"


def test_get_task_wait_does_not_hold_transaction(world, ctx, monkeypatch):
    """Пока get_task ждёт, другой писатель не блокируется (между опросами транзакции нет)."""
    cfg, conn = world
    monkeypatch.setattr(tasks_tool, "POLL_INTERVAL", 0.1)
    t = make_task(conn, template_ref=REF, state="offered")
    done = []

    def cancel():
        time.sleep(0.4)
        other = store.connect(cfg.db_path)
        try:
            core.cancel_task(other, agent_id="claude-code", task_id=t["id"], reason="не нужно")
            done.append(time.monotonic())
        finally:
            other.close()

    th = threading.Thread(target=cancel)
    th.start()
    res = _handler_get(ctx, conn, task_id=t["id"], wait_seconds=30)
    th.join()
    assert done and res.data["state"] == "cancelled"


def test_get_task_wait_returns_on_change(world):
    """По stdio: состояние меняется из другого потока во время ожидания — ответ раньше таймаута."""
    cfg, conn = world
    t = make_task(conn, template_ref=REF, state="offered")

    def cancel():
        time.sleep(1.5)
        other = store.connect(cfg.db_path)
        try:
            core.cancel_task(other, agent_id="claude-code", task_id=t["id"], reason="не нужно")
        finally:
            other.close()

    with McpClient(cfg, timeout=60) as client:
        th = threading.Thread(target=cancel)
        th.start()
        started = time.monotonic()
        data, _, is_error = client.call("get_task", task_id=t["id"], wait_seconds=30)
        elapsed = time.monotonic() - started
        th.join()
    assert not is_error and data["state"] == "cancelled"
    assert elapsed < 20


def test_get_task_wait_foreign_task_not_found(world, ctx):
    err(ctx, "get_task", "task_not_found", task_id="tsk_nope", wait_seconds=5)


def test_get_task_bad_wait_and_photos_args(world, ctx):
    _, conn = world
    t = make_task(conn, template_ref=REF, state="offered")
    for bad in (-1, 56, "5", True, 1.5):
        err(ctx, "get_task", "bad_input", task_id=t["id"], wait_seconds=bad)
    for bad in ("true", 1, None):
        err(ctx, "get_task", "bad_input", task_id=t["id"], include_photos=bad)


# ---------------------------------------------------------------- get_task: фото

def test_include_photos_false_by_default(world, ctx):
    cfg, conn = world
    t = photo_task(conn, cfg)
    data, images, is_error = tool(ctx, "get_task", task_id=t["id"])
    assert not is_error and data["state"] == "submitted" and images == []
    data, images, _ = tool(ctx, "get_task", task_id=t["id"], include_photos=False)
    assert images == []
    assert [a["sha256"] for a in data["result"]["screenshots"]] and "path" not in json.dumps(data)


def test_include_photos_true_returns_images(world, ctx):
    cfg, conn = world
    t = photo_task(conn, cfg, count=3)
    data, images, is_error = tool(ctx, "get_task", task_id=t["id"], include_photos=True)
    assert not is_error and len(images) == 3 and data["state"] == "submitted"
    assert {i.mime_type for i in images} == {"image/jpeg"}
    assert [base64.b64decode(i.data) for i in images] == [JPEG + bytes([n]) for n in range(3)]
    assert str(cfg.media_dir) not in json.dumps(data)


def test_include_photos_skips_missing_files_and_early_states(world, ctx):
    cfg, conn = world
    t = photo_task(conn, cfg, count=3, missing=1)
    _, images, is_error = tool(ctx, "get_task", task_id=t["id"], include_photos=True)
    assert not is_error and len(images) == 2
    early = make_task(conn, template_ref=UI_REF, state="offered")
    data, images, is_error = tool(ctx, "get_task", task_id=early["id"], include_photos=True)
    assert not is_error and images == [] and data["state"] == "offered"


def test_include_photos_over_stdio(world):
    cfg, conn = world
    t = photo_task(conn, cfg, count=2)
    with McpClient(cfg) as client:
        data, images, is_error = client.call("get_task", task_id=t["id"], include_photos=True)
    assert not is_error and len(images) == 2 and images[0][1] == "image/jpeg"
    assert images[0][0] == JPEG + bytes([0])


# ---------------------------------------------------------------- review/cancel с мандатом

def test_review_cancel_accept_mandate_id(world, ctx):
    _, conn = world
    t = make_task(conn, template_ref=REF, state="offered")
    err(ctx, "cancel_task", "no_mandate", task_id=t["id"], reason="x", mandate_id="mnd_other")
    data, _, is_error = tool(ctx, "cancel_task", task_id=t["id"], reason="x", mandate_id="mnd_demo")
    assert not is_error and data["state"] == "cancelled"
    err(ctx, "review_task", "nothing_to_review", task_id=t["id"], decision="accept", mandate_id="mnd_demo")


# ---------------------------------------------------------------- parse_template, R36

@pytest.mark.parametrize("value", ['"{\\"a\\": 1}"', '  "{\\"a\\": 1}"', '"\\"{\\\\\\"a\\\\\\": 1}\\""'])
def test_parse_template_double_encoded(value):
    with pytest.raises(HepError) as e:
        parse_template(value)
    assert e.value.code == "bad_input"
    assert "template похоже закодирован в JSON дважды: передайте объект или строку JSON один раз" in (
        e.value.message + json.dumps(e.value.details, ensure_ascii=False))


def test_parse_template_single_encoding_still_ok():
    assert parse_template('{"a": 1}') == {"a": 1}
    assert parse_template('"ref"') == '"ref"'        # кавычка не перед `{` — просто (неверная) ссылка
    assert parse_template("hep.dev/walk") == "hep.dev/walk"


def test_human_double_encoded_template_over_run_tool(ctx):
    err(ctx, "human", "bad_input", template='"{\\"title\\": \\"x\\"}"', idempotency_key="k")


# ---------------------------------------------------------------- типы аргументов, путь фото

@pytest.mark.parametrize("bad", [{}, ["a"], 5, True])
@pytest.mark.parametrize("name,base", [
    ("cancel_task", {"reason": "r"}),
    ("review_task", {"decision": "accept"}),
    ("get_task", {}),
])
def test_task_args_types_are_bad_input(world, ctx, name, base, bad):
    _, conn = world
    t = make_task(conn, template_ref=REF, state="offered")
    err(ctx, name, "bad_input", **{**base, "task_id": bad})
    for key in ("reason", "decision", "comment", "mandate_id"):
        if key in base or key in ("comment", "mandate_id"):
            if name == "get_task" and key != "mandate_id":
                continue
            if name == "cancel_task" and key == "comment":
                continue
            err(ctx, name, "bad_input", **{"task_id": t["id"], **base, key: bad})


def test_include_photos_ignores_paths_outside_media_dir(world, ctx, tmp_path_factory):
    cfg, conn = world
    outside = tmp_path_factory.mktemp("outside") / "secret.jpg"
    outside.write_bytes(JPEG + b"secret")
    t = photo_task(conn, cfg, count=1)
    with store.tx(conn):
        row = conn.execute("SELECT result FROM task WHERE id = ?", (t["id"],)).fetchone()
        result = json.loads(row["result"])
        result["screenshots"].append({"sha256": "x" * 64, "path": str(outside)})
        conn.execute("UPDATE task SET result = ? WHERE id = ?", (json.dumps(result), t["id"]))
    _, images, is_error = tool(ctx, "get_task", task_id=t["id"], include_photos=True)
    assert not is_error and len(images) == 1
    assert base64.b64decode(images[0].data) == JPEG + bytes([0])
