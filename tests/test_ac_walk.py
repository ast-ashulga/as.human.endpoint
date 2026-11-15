"""T60: приёмочные тесты №1–2 (docs/implementation-plan.md, «Критерии приёмки»).

№1 — «Прогулка целиком»: агент (ядро в процессе) вызывает `human` по шаблону walk, человек (бот на FakeAdapter)
проходит предложение, геопозицию, фото, текст и сдачу, агент принимает. №2 — «Засев прогулок» дважды.

R91: каждый тест вызывает `hep_env(monkeypatch, cfg)`; `.env` владельца не читается. Часы не заморожены.
"""
import json

import pytest

from hep import core, haatpay, setup, store
from hep.core import views
from tests.helpers import bot_harness, hep_env, init_db  # noqa: F401

CHAT = 1                                  # диспетчер tg1 (@disp) — он же исполнитель сценария
WALK = "hep.demo/walk@0.0.1"
AGENT = "claude-code"
TITLE = "Прогулка: Порт Батуми, Грузия"
PORT = {"name": "Порт Батуми, Грузия", "lat": 41.6500, "lon": 41.6450, "radius_m": 1500}
FAR = (41.6500 + 0.0288, 41.6450)         # ~3,2 км к северу от порта
NEAR = (41.6501, 41.6451)                 # ~14 м от точки


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    yield cfg, conn
    conn.close()


def _task_row(conn, task_id) -> dict:
    return dict(conn.execute("SELECT * FROM task WHERE id = ?", (task_id,)).fetchone())


def _keys(value):
    """Все ключи словарей на любой глубине."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from _keys(inner)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_walk_full(world, bot_harness, monkeypatch):
    cfg, conn = world
    bot = bot_harness(cfg)

    # --- агент: human(walk, Порт Батуми) -----------------------------------------------------------------
    created = core.human(conn, agent_id=AGENT, template=WALK, input={"place": dict(PORT), "focus": "Суда и краны"},
                         idempotency_key="ac-walk-1", cfg=cfg)
    tid = created["task_id"]
    assert created["state"] == "offered"
    assert created["title"] == TITLE
    assert created["reward"] == 100
    assert created["terms"]["reward"] == 100 and created["terms"]["net_to_executor"] == 90
    assert created["terms"]["near"] == {"checkin": 1500}          # радиус — из place.radius_m (R71)

    # --- предложение в чате, «Взять» -----------------------------------------------------------------------
    bot.step()
    offer = bot.last_text(CHAT)
    assert offer.startswith(f"🧭 {TITLE}"), offer
    assert any("Взять" in label for label, _ in bot.buttons(CHAT))
    bot.press_label(CHAT, "Взять")
    row = _task_row(conn, tid)
    assert (row["state"], row["executor_id"]) == ("accepted", f"tg{CHAT}")

    # --- геопозиция в 3,2 км: отклонена с расстоянием, слот не пройден ------------------------------------
    sent = len(bot.adapter.outbox)
    bot.send_location(CHAT, *FAR)
    rejected = bot.last_text(CHAT)
    assert "3,2 км" in rejected and "1,5 км" in rejected, rejected
    assert len(bot.adapter.outbox) == sent + 1                    # одно сообщение-отказ, шаг 2 не начат
    assert "Принято" not in rejected
    assert _task_row(conn, tid)["state"] == "accepted"

    # --- геопозиция в радиусе: принята, дальше слот фото --------------------------------------------------
    bot.send_location(CHAT, *NEAR)
    texts = bot.texts(CHAT)
    assert any(t.startswith("📍 Принято") for t in texts), texts
    prompt = bot.adapter.last(CHAT)
    assert "Сделайте от 3 до 10 фото" in prompt["text"]
    counter_mid = prompt["message_id"]
    sent = len(bot.adapter.outbox)

    # --- 2 фото: счётчик «Фото 2, нужно минимум 3» — то же сообщение, правится на месте ------------------
    bot.send_photo(CHAT, "ph1", b"batumi-photo-1")
    bot.send_photo(CHAT, "ph2", b"batumi-photo-2")
    assert len(bot.adapter.outbox) == sent                        # нового сообщения нет
    history = bot.adapter.history(CHAT, counter_mid)
    assert "Фото 1, нужно минимум 3" in history[-2]
    assert "Фото 2, нужно минимум 3" in history[-1]
    assert [e for e in bot.adapter.edits if e["message_id"] == counter_mid][-1]["buttons"] is None  # «Готово» рано

    # --- 3-е фото: «Фото 3/10», «Готово» на том же сообщении ------------------------------------------------
    bot.send_photo(CHAT, "ph3", b"batumi-photo-3")
    assert len(bot.adapter.outbox) == sent
    last_edit = [e for e in bot.adapter.edits if e["message_id"] == counter_mid][-1]
    assert "Фото 3/10" in last_edit["text"]
    assert any("Готово" in label for row_ in last_edit["buttons"] for label, _ in row_)
    bot.press_label(CHAT, "Готово")
    assert "Напишите впечатления" in bot.last_text(CHAT)

    # --- текст 50 символов отклонён, 120 принят -------------------------------------------------------------
    bot.send_text(CHAT, "а" * 50)
    short = bot.last_text(CHAT)
    assert "100" in short and "50" in short, short
    assert _task_row(conn, tid)["state"] == "accepted"
    bot.send_text(CHAT, "б" * 120)
    summary = bot.last_text(CHAT)
    assert "Проверьте ответы" in summary
    assert any("Сдать" in label for label, _ in bot.buttons(CHAT))

    # --- «Сдать» → агент видит результат без имени исполнителя и путей ----------------------------------
    bot.press_label(CHAT, "Сдать")
    assert _task_row(conn, tid)["state"] == "submitted"

    photo_calls = []
    for owner in (core, views):                                   # вид для агента не должен трогать картинки
        original = owner.task_photos
        monkeypatch.setattr(owner, "task_photos",
                            lambda *a, _o=original, **kw: photo_calls.append(a) or _o(*a, **kw))
    seen = core.get_task(conn, agent_id=AGENT, task_id=tid)
    assert photo_calls == []                                      # фото нет, пока не запрошены (include_photos)
    assert seen["state"] == "submitted"
    result = seen["result"]
    assert result["impressions"] == "б" * 120
    assert result["checkin"]["within"] is True and result["checkin"]["distance_m"] < 1500
    assert len(result["photos"]) == 3
    assert "path" not in set(_keys(seen))                         # путей нет ни в результате, ни где-либо в виде
    assert all(set(p) == {"sha256", "bytes", "received_at", "source"} for p in result["photos"])
    flat = json.dumps(seen, ensure_ascii=False)
    for private in ("tg1", "@disp", "Диспетчер"):                 # имени и ника исполнителя нет
        assert private not in flat, private
    assert "name" not in set(_keys(result))
    # файлы на диске есть (фильтр не от пустоты): пути хранятся только внутри базы
    stored = core.task_photos(conn, tid)
    assert len(stored) == 3 and all(p.is_file() for p in stored)
    assert len(photo_calls) == 1                                  # шпион рабочий: прямой вызов записан

    # --- accept → бот «+90 ħ», комиссия 10 ħ, сделка закрыта, мандат spent = 100, книга сходится -------
    done = core.review_task(conn, task_id=tid, decision="accept", actor_id=AGENT)
    assert done["state"] == "settled"
    assert done["payout"]["net"] == 90 and done["payout"]["fee"] == 10
    bot.step()
    assert bot.last_text(CHAT) == f"✅ „{TITLE}“ принято! +90 ħ на кошелёк."

    assert haatpay.balance(conn, haatpay.FEE_ACCOUNT) == 10
    assert haatpay.balance(conn, f"executor:tg{CHAT}") == 90
    assert haatpay.get_deal(conn, _task_row(conn, tid)["deal_id"])["status"] == "closed"
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"] == {"reserved": 0, "spent": 100}
    audit = haatpay.audit(conn)
    assert audit["ok"] is True, audit


def test_seed_walks_twice(world):
    cfg, conn = world
    first = setup.seed_walks(conn, cfg)
    second = setup.seed_walks(conn, cfg)
    assert len(first) == len(second) == 3
    assert [t["task_id"] for t in second] == [t["task_id"] for t in first]    # те же задачи, а не новые
    assert len({t["task_id"] for t in first}) == 3

    assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 3        # три задачи, а не шесть
    deals = conn.execute("SELECT COUNT(*) FROM doc WHERE kind = 'deal'").fetchone()[0]
    assert deals == 3                                                          # три сделки
    assert len({_task_row(conn, t["task_id"])["deal_id"] for t in first}) == 3
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"] == {"reserved": 300, "spent": 0}
    assert haatpay.balance(conn, "principal:demo") == 10000 - 300              # деньги списаны один раз
    audit = haatpay.audit(conn)
    assert audit["ok"] is True, audit
