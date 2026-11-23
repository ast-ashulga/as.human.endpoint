"""T66: приёмочный тест №17 (docs/implementation-plan.md:178) — MCP по stdio целиком.

Агент — настоящий MCP-клиент по stdio (`tests.helpers.McpClient`, подпроцесс `python -m hep.mcp_server`),
человек — бот на `FakeAdapter` с тем же `HEP_DATA` (`BotHarness`). Один сценарий идёт по критерию слово в слово:
десять инструментов → `template` объектом и объектом в строке → `find_templates` → `human` по ссылке дважды →
человек сдаёт три фото → `get_task` без картинок и с ними → `accept` (выплата 90) → повторный `accept`
→ `list_tasks` → `add_template` (с 0.1 реализован: дубль описания возвращает существующий черновик).

R91: тест вызывает `hep_env(monkeypatch, cfg)`; `.env` владельца не читается. R95(7), R95/№11: часы не заморожены —
подпроцесс MCP живёт по настоящему времени.
"""
import json

import pytest
import yaml

from hep import haatpay
from hep.config import REPO_ROOT
from tests.helpers import McpClient, bot_harness, hep_env, init_db  # noqa: F401

CHAT = 1                                  # диспетчер tg1 (@disp) — он же исполнитель сценария
WALK = "hep.demo/walk@0.0.1"
TITLE = "Прогулка: Порт Батуми, Грузия"
NEAR = (41.6501, 41.6451)                 # ~14 м от точки порта Батуми
TEN = ["human", "find_templates", "get_template", "add_template", "fork_template", "get_task", "list_tasks",
       "review_task", "cancel_task", "get_mandate"]
INLINE = yaml.safe_load((REPO_ROOT / "spec" / "examples" / "inline-template.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    yield cfg, conn
    conn.close()


def _ok(result) -> dict:
    data, _images, is_error = result
    assert not is_error, data
    return data


def _task_row(conn, task_id) -> dict:
    return dict(conn.execute("SELECT * FROM task WHERE id = ?", (task_id,)).fetchone())


def test_mcp_end_to_end(world, bot_harness):
    cfg, conn = world
    bot = bot_harness(cfg)

    with McpClient(cfg, timeout=60) as agent:
        # --- 1. десять инструментов в списке ----------------------------------------------------------
        names = [t.name for t in agent.list_tools()]
        assert len(names) == 10 and set(names) == set(TEN), names

        # --- 2. template объектом и объектом в строке — одна и та же задача и один черновик -------------
        as_object = _ok(agent.call("human", template=INLINE["template"], input=INLINE["input"],
                                   reward=INLINE["reward"], idempotency_key="ac-mcp-inline"))
        as_string = _ok(agent.call("human", template=json.dumps(INLINE["template"], ensure_ascii=False),
                                   input=INLINE["input"], reward=INLINE["reward"],
                                   idempotency_key="ac-mcp-inline"))
        assert as_object["template"]["created"] is True
        assert as_object["state"] == "pending"                       # первая задача нового черновика — на одобрение
        assert as_string["template"]["created"] is False
        assert as_string["task_id"] == as_object["task_id"]          # одна и та же задача
        assert as_string["template"]["ref"] == as_object["template"]["ref"] == "p.demo/ocenka-kapuchino@0.0.1"
        assert as_string["state"] == "pending" and as_string["title"] == as_object["title"] == "Оценка капучино"
        assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 1

        # и тот же черновик (а не второй) под другим ключом — новая задача по тому же шаблону
        again = _ok(agent.call("human", template=json.dumps(INLINE["template"], ensure_ascii=False),
                               input=INLINE["input"], reward=INLINE["reward"], idempotency_key="ac-mcp-inline-2"))
        assert again["template"]["ref"] == as_object["template"]["ref"] and again["template"]["created"] is False
        assert again["task_id"] != as_object["task_id"]
        drafts = conn.execute("SELECT COUNT(*) FROM template WHERE id LIKE 'p.demo/%'").fetchone()[0]
        assert drafts == 1                                           # черновик один

        # --- 3. find_templates → human по ссылке (walk) дважды с одним ключом — одна задача --------------
        found = _ok(agent.call("find_templates"))["templates"]
        walk = next(t for t in found if t["ref"] == WALK)
        assert walk["status"] == "verified"
        call = dict(walk["example"])                                 # {"template": ref, "input": {...}} из каталога
        assert call["template"] == WALK
        first = _ok(agent.call("human", idempotency_key="ac-mcp-walk", **call))
        second = _ok(agent.call("human", idempotency_key="ac-mcp-walk", **call))
        tid = first["task_id"]
        assert second["task_id"] == tid                              # одна задача
        walk_tasks = conn.execute("SELECT COUNT(*) FROM task WHERE template_ref = ?", (WALK,)).fetchone()[0]
        assert walk_tasks == 1
        assert first["state"] == second["state"] == "offered"
        assert first["title"] == TITLE                               # в ответе human есть title...
        assert first["terms"]["near"] == {"checkin": 1500}           # ...и terms.near
        assert first["terms"]["reward"] == 100 and first["terms"]["net_to_executor"] == 90
        assert second["notices"] != first["notices"]                 # повтор помечен как повтор, оплата одна
        deals = conn.execute("SELECT COUNT(*) FROM doc WHERE kind = 'deal'").fetchone()[0]
        assert deals == 3                                            # две задачи капучино + одна прогулка

        # --- 4. человек (бот) берёт задачу и сдаёт три фото -----------------------------------------------
        bot.step()
        bot.press_label(CHAT, "Взять")
        assert _task_row(conn, tid)["state"] == "accepted"
        assert _task_row(conn, tid)["executor_id"] == f"tg{CHAT}"
        bot.send_location(CHAT, *NEAR)
        sent_photos = [f"mcp-photo-{n}".encode() for n in range(3)]  # разные байты: дубль по sha256 отклоняется
        for n, content in enumerate(sent_photos):
            bot.send_photo(CHAT, f"ph{n}", content)
        bot.press_label(CHAT, "Готово")
        bot.send_text(CHAT, "Порт большой, суда стоят у причалов, краны работают, на променаде людно. " * 2)
        assert "Проверьте ответы" in bot.last_text(CHAT)
        bot.press_label(CHAT, "Сдать")
        assert _task_row(conn, tid)["state"] == "submitted"

        # --- 5. get_task без include_photos — картинок нет; с ним — ровно три ImageContent ------------------
        plain, images, is_error = agent.call("get_task", task_id=tid)
        assert not is_error and plain["state"] == "submitted"
        assert images == []
        assert len(plain["result"]["photos"]) == 3                   # метаданные есть, картинок нет
        explicit_off, images_off, _ = agent.call("get_task", task_id=tid, include_photos=False)
        assert images_off == [] and explicit_off["state"] == "submitted"
        with_photos, images, is_error = agent.call("get_task", task_id=tid, include_photos=True)
        assert not is_error and with_photos["state"] == "submitted"
        assert len(images) == 3                                      # ровно три
        assert {mime for _, mime in images} == {"image/jpeg"}
        assert sorted(data for data, _ in images) == sorted(sent_photos)
        assert str(cfg.media_dir) not in json.dumps(with_photos)     # путей в тексте ответа нет

        # --- 6. accept → payout.net == 90; повторный accept → nothing_to_review -----------------------------
        accepted = _ok(agent.call("review_task", task_id=tid, decision="accept"))
        assert accepted["state"] == "settled"
        assert accepted["payout"]["net"] == 90
        again_data, _, again_err = agent.call("review_task", task_id=tid, decision="accept")
        assert again_err and again_data["error"] == "nothing_to_review"
        assert _task_row(conn, tid)["state"] == "settled"
        assert haatpay.balance(conn, f"executor:tg{CHAT}") == 90     # выплата не удвоилась
        bot.step()
        assert bot.last_text(CHAT) == f"✅ „{TITLE}“ принято! +90 ħ на кошелёк."

        # --- 7. list_tasks находит задачу -----------------------------------------------------------------
        listed = _ok(agent.call("list_tasks"))["tasks"]
        assert tid in [t["task_id"] for t in listed]
        by_state = _ok(agent.call("list_tasks", state="settled"))["tasks"]
        assert [t["task_id"] for t in by_state] == [tid]

        # --- 8. add_template: то же описание, что уже ушло в human, — точный дубль (черновик не плодится) --------
        data = _ok(agent.call("add_template", template=INLINE["template"]))
        assert data["template"]["created"] is False and data["template"]["status"] == "draft" and data["similar"] == []

        stderr = agent.stderr

    assert "Traceback" not in stderr, stderr
    audit = haatpay.audit(conn)
    assert audit["ok"] is True, audit
