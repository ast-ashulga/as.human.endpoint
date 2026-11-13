"""T13: сквозной автотест скелета (приёмка этапа 1 без живого Telegram).

Агент — настоящий MCP-клиент по stdio (подпроцесс `python -m hep.mcp_server`), человек — бот на FakeAdapter
с тем же HEP_DATA. Сеть не используется.
"""
import json
import re
import subprocess
import sys
import threading

import pytest

from hep import haatpay, store
from hep.config import REPO_ROOT
from tests.helpers import BotHarness, McpClient, hep_env, hep_env_values, init_db, make_draft, make_task

REF = "hep.dev/review_merge@0.0.1"
INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов и миграцию.",
}
MERGE_URL = "https://git.example/shop/commit/abc123"
CHAT = 1                    # диспетчер tg1, ник disp (R10)


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    yield cfg, conn
    conn.close()


@pytest.fixture
def mcp(world):
    cfg, _ = world
    client = McpClient(cfg)
    client.start()
    try:
        yield client
    finally:
        client.close()


def test_review_merge_end_to_end(world, mcp):
    cfg, conn = world
    with BotHarness(cfg) as bot:    # отдельное соединение к той же базе, как отдельный процесс бота
        _run_end_to_end(cfg, conn, mcp, bot)


def _run_end_to_end(cfg, conn, mcp, bot):
    # 1. агент вызывает human, адресуя диспетчеру
    created, _, is_error = mcp.call("human", template=REF, input=INPUT, route_to="@disp",
                                    idempotency_key="e2e-1")
    assert not is_error, created
    task_id = created["task_id"]
    assert created["state"] == "offered"
    assert created["terms"]["reward"] == 20

    # 2. бот присылает предложение с кнопкой «Взять»
    bot.step()
    offer = bot.last_text(CHAT)
    assert "Повтор заказа из истории" in offer
    assert "18" in offer                                     # человеку причитается 20 − 10% комиссии
    assert any("Взять" in label for label, _ in bot.buttons(CHAT))

    # 3. человек берёт и проходит слоты: решение → ссылка → «Сдать»
    bot.press_label(CHAT, "Взять")
    assert conn.execute("SELECT state, executor_id FROM task WHERE id = ?", (task_id,)).fetchone()["state"] == "accepted"
    assert any("Смержил" in label for label, _ in bot.buttons(CHAT))
    bot.press_label(CHAT, "Смержил")
    assert "ссылку" in bot.last_text(CHAT)
    bot.send_text(CHAT, MERGE_URL)
    assert any("Сдать" in label for label, _ in bot.buttons(CHAT))
    bot.press_label(CHAT, "Сдать")

    # 4. агент видит submitted и результат без пути и имени, без личности исполнителя
    seen, _, is_error = mcp.call("get_task", task_id=task_id)
    assert not is_error, seen
    assert seen["state"] == "submitted"
    assert seen["result"] == {"decision": "merged", "merge_url": MERGE_URL}
    flat = json.dumps(seen, ensure_ascii=False)
    for forbidden in ("path", "name"):
        assert forbidden not in _all_keys(seen["result"])
    assert "tg1" not in flat and "@disp" not in flat
    assert not re.search(r"\bdisp\b", flat)
    assert "Диспетчер" not in flat

    # 5. агент принимает — выплата 18 ħ (20 минус комиссия 10%)
    done, _, is_error = mcp.call("review_task", task_id=task_id, decision="accept")
    assert not is_error, done
    assert done["state"] == "settled"
    assert done["payout"]["net"] == 18

    # 6. человек получает «+18 ħ» после шага бота
    bot.step()
    assert any("+18 ħ" in text for text in bot.texts(CHAT)), bot.texts(CHAT)

    # 7. деньги сходятся
    assert haatpay.balance(conn, "executor:tg1") == 18
    assert haatpay.audit(conn)["ok"] is True

    # 8. протокол чист: сервер не писал мусор в stdout и не падал (traceback в stderr)
    assert "Traceback" not in mcp.stderr


def test_template_stringified_object_rejected_cleanly(world, mcp):
    """Описание на месте появится в T21; пока объект, пришедший строкой, даёт понятную ошибку, а сервер живёт."""
    stringified = json.dumps({"title": "Проверить вывеску", "brief": "Сфотографируйте вывеску у входа.",
                              "slots": [{"name": "photo", "type": "text", "prompt": "Что на вывеске?"}]},
                             ensure_ascii=False)
    data, _, is_error = mcp.call("human", template=stringified, idempotency_key="e2e-str")
    assert is_error
    assert data["error"] in ("bad_template", "not_implemented")
    assert data["error"] != "internal"
    assert data["message"] and "Traceback" not in data["message"]

    # сломанный JSON — тоже понятная ошибка, не падение
    data, _, is_error = mcp.call("human", template='{"title": ', idempotency_key="e2e-str-2")
    assert is_error and data["error"] == "bad_input"

    # сервер после ошибок отвечает как прежде
    data, _, is_error = mcp.call("get_task", task_id="tsk_nope")
    assert is_error and data["error"] == "task_not_found"
    assert "Traceback" not in mcp.stderr


def test_mcp_stdout_is_protocol_only(world):
    """Сырой stdio без SDK: каждая строка stdout сервера — JSON-RPC (в stdout нет логов и print)."""
    cfg, _ = world
    import os

    env = {k: v for k, v in os.environ.items() if not k.startswith("HEP_")}
    env.update(hep_env_values(cfg, HEP_AGENT_ID="claude-code"))
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "t13-raw", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "human", "arguments": {"template": "no.such/template@0.0.1"}}},
    ]
    proc = subprocess.Popen([sys.executable, "-m", "hep.mcp_server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env, cwd=str(REPO_ROOT))
    watchdog = threading.Timer(20, proc.kill)
    watchdog.start()
    lines = []
    try:
        for request in requests:
            proc.stdin.write(json.dumps(request) + "\n")
        proc.stdin.flush()
        answered = set()
        while answered != {1, 2, 3}:
            line = proc.stdout.readline()
            assert line, "сервер закрыл stdout до ответов на все запросы"
            lines.append(line)
            message = json.loads(line)                       # не JSON — ошибка парсинга
            if "id" in message:
                answered.add(message["id"])
        proc.stdin.close()
        proc.wait(timeout=10)
    finally:
        watchdog.cancel()
        proc.kill()
        stderr = proc.stderr.read()
        proc.stdout.close()
        proc.stderr.close()
    messages = [json.loads(line) for line in lines]
    assert all(m.get("jsonrpc") == "2.0" for m in messages)
    by_id = {m["id"]: m for m in messages if "id" in m}
    assert by_id[3]["result"]["isError"] is True              # неизвестный шаблон — ошибка инструмента, не протокола
    assert "Traceback" not in stderr


def test_helpers_make_task_and_draft(world):
    """Конструкторы предусловий для волны 2: деньги, резерв, состояние, отсутствие событий."""
    _, conn = world
    task = make_task(conn, template_ref=REF, state="accepted", executor_id="tg1", ever_submitted=1, redo_count=1,
                     input=INPUT, extra={"note": 1})
    assert task["state"] == "accepted" and task["executor_id"] == "tg1" and task["redo_count"] == 1
    assert task["rendered"]["brief"].startswith("Ревью и мерж")
    assert task["extra"] == {"note": 1}
    assert haatpay.balance(conn, "principal:demo") == 10000 - 20
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"]["reserved"] == 20
    assert haatpay.audit(conn)["ok"]
    with pytest.raises(ValueError):
        make_task(conn, template_ref=REF, state="submitted")          # нужен executor_id

    draft = make_draft(conn, inline={"title": "Проверить вывеску", "brief": "Сфотографируйте вывеску.",
                                     "slots": [{"name": "answer", "type": "text", "prompt": "Что на вывеске?"}]},
                       screened=True)
    assert draft["status"] == "draft" and draft["screened"] and draft["visibility"] == "private"
    assert draft["ref"].startswith("p.demo/") and draft["owner"] == "demo"
    pending = make_task(conn, template_ref=draft["ref"], state="pending")
    assert pending["state"] == "pending" and pending["offered_at"] is None
    blocked = make_draft(conn, inline={"title": "Проверить вывеску", "brief": "Сфотографируйте афишу рядом.",
                                       "slots": [{"name": "answer", "type": "text", "prompt": "Что?"}]},
                         status="blocked", blocked_reason="стоп-слово")
    assert blocked["ref"] != draft["ref"] and blocked["status"] == "blocked"
    assert blocked["blocked_reason"] == "стоп-слово"


def _all_keys(value) -> set:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _all_keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _all_keys(v)}
    return set()
