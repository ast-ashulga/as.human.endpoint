"""T44: бот принципала — сданный результат, «Принять / Доработать / Оспорить», /review (FakeAdapter + настоящая база).

Предусловия — tests/helpers (`init_db`, `make_task`, `BotHarness`): принципал — исполнитель `tg2` (он же
`principal.telegram` демо-мандата), исполнитель задач — `tg3`, диспетчер — `tg1` (@disp). `hep_env` выставлен
всем тестам (R44: путь через спор и возврат читает настройки из окружения).
"""
import pytest

from hep import clock, core, haatpay, store
from hep.core import _task, events, executors
from tests.helpers import BotHarness, McpClient, hep_env, init_db, make_task

WALK = "hep.demo/walk@0.0.1"
REVIEW = "hep.dev/review_merge@0.0.1"
PRINCIPAL, WORKER, DISP = 2, 3, 1
LONG_TEXT = "Сегодня в порту тихо, краны стоят, на променаде почти никого, только чайки и пара рыбаков у пирса."


@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    """(cfg, conn): принципал tg2 (@boss) указан в мандате, исполнитель tg3 зарегистрирован."""
    cfg, conn = init_db(tmp_path, principal_tg="tg2")
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=PRINCIPAL, username="boss", name="Босс")
    executors.register_executor(conn, chat_id=WORKER, username="worker", name="Рабочий")
    yield cfg, conn
    conn.close()


@pytest.fixture
def bot(env):
    cfg, conn = env
    with BotHarness(cfg) as harness:
        yield harness


def photo_files(cfg, n):
    folder = cfg.media_dir / "pics"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        path = folder / f"p{i}.jpg"
        path.write_bytes(b"jpg-%d" % i)
        out.append({"sha256": f"{i:064d}", "path": str(path), "bytes": 5})
    return out


def walk_result(cfg, photos=4, text=LONG_TEXT):
    return {"checkin": {"lat": 41.65, "lon": 41.645, "at": "2026-11-13T09:00:00+00:00", "live": False,
                        "distance_m": 64, "within": True},
            "photos": photo_files(cfg, photos), "impressions": text}


def submitted(cfg, conn, **kw):
    kw.setdefault("executor_id", f"tg{WORKER}")
    kw.setdefault("result", walk_result(cfg))
    return make_task(conn, template_ref=WALK, state="submitted", cfg=cfg, **kw)


def announce(cfg, conn, task):
    """Событие task.submitted (получатели — по правилам ядра)."""
    with store.tx(conn):
        events.emit(conn, "task.submitted", task, {}, cfg=cfg)


def state_of(conn, task_id):
    with store.tx(conn):
        return _task.load(conn, task_id)


def buttons_data(bot, chat=PRINCIPAL):
    return [data for _, data in bot.buttons(chat)]


def deliver(bot, cfg, conn, task):
    announce(cfg, conn, task)
    bot.step()


def pending_for(conn, kind):
    rows = conn.execute("SELECT d.recipient FROM event_delivery d JOIN events e ON e.id = d.event_id "
                        "WHERE e.kind = ? ORDER BY d.recipient", (kind,)).fetchall()
    return sorted(r["recipient"] for r in rows)


def count_review_calls(monkeypatch):
    calls = []
    real = core.review_task

    def spy(*a, **kw):
        calls.append(kw)
        return real(*a, **kw)
    monkeypatch.setattr(core, "review_task", spy)
    return calls


# --- сообщение ----------------------------------------------------------------------------------------------------

def test_submitted_message_and_album(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)

    text = bot.texts(PRINCIPAL)[0]
    alias = core.get_executor(conn, f"tg{WORKER}")["alias"]
    lines = text.split("\n")
    assert lines[0] == f"📥 Сдано: Прогулка с фото и впечатлениями ({task['id']})"
    assert lines[1] == f"Агент: test-agent · исполнитель {alias} · 100 ħ"
    assert lines[2] == (f"Проверить до {clock.fmt_local(clock.parse_iso(task['review_by']), cfg.tz)}, "
                        f"иначе примется автоматически")
    assert lines[3] == ""
    assert lines[4] == f"📍 64 м от места · 📷 4 фото · 📝 «{LONG_TEXT[:60]}…»"
    assert [label for label, _ in bot.buttons(PRINCIPAL)] == ["✅ Принять", "✏️ Доработать", "⚖️ Оспорить"]
    assert buttons_data(bot) == [f"pr:{task['id']}:acc", f"pr:{task['id']}:redo", f"pr:{task['id']}:disp"]

    albums = [m for m in bot.adapter.outbox if m["chat_id"] == PRINCIPAL and m["kind"] == "photos"]
    assert len(albums) == 1 and albums[0]["photos"] == [b"jpg-0", b"jpg-1", b"jpg-2", b"jpg-3"]
    assert bot.adapter.outbox.index(albums[0]) > bot.adapter.outbox.index(
        next(m for m in bot.adapter.outbox if m["kind"] == "text" and m["chat_id"] == PRINCIPAL))
    assert not bot.adapter.outbox or all(m["chat_id"] == PRINCIPAL for m in bot.adapter.outbox)


def test_summary_of_every_slot_kind(env, bot):
    cfg, conn = env
    mandate = "hep.dev/ui_test@0.0.1"
    result = {"steps": [{"item": "Открыть /orders", "ok": True}, {"item": "Нажать «Повторить»", "ok": False},
                        {"item": "В корзине те же позиции", "ok": True}],
              "verdict": "fail", "screenshots": photo_files(cfg, 2), "notes": "Кнопка не нажимается, ничего не происходит"}
    task = make_task(conn, template_ref=mandate, state="submitted", executor_id=f"tg{WORKER}", cfg=cfg, result=result)
    deliver(bot, cfg, conn, task)
    summary = bot.texts(PRINCIPAL)[0].split("\n\n", 1)[1]
    assert summary == "✅ ❌ ✅ · ❌ Нужна доработка · 📷 2 фото · 📝 «Кнопка не нажимается, ничего не происходит»"

    review = make_task(conn, template_ref=REVIEW, state="submitted", executor_id=f"tg{WORKER}", cfg=cfg,
                       result={"decision": "merged", "merge_url": "https://git.example/shop/pull/42#merged"})
    deliver(bot, cfg, conn, review)
    assert "🔗 https://git.example/shop/pull/42#merged" in bot.texts(PRINCIPAL)[-1]


def test_redo_button_hidden_when_no_redo_left(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn, redo_count=1)
    deliver(bot, cfg, conn, task)
    assert buttons_data(bot) == [f"pr:{task['id']}:acc", f"pr:{task['id']}:disp"]


def test_no_principal_tg_no_message(tmp_path, monkeypatch, frozen_clock):
    cfg, conn = init_db(tmp_path, principal_tg=None)
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=WORKER, username="worker", name="Рабочий")
    with BotHarness(cfg) as bot:
        task = submitted(cfg, conn)
        deliver(bot, cfg, conn, task)
        assert [m for m in bot.adapter.outbox if m["chat_id"] != DISP] == []
        assert conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0] == 0
    conn.close()


def test_decided_before_delivery_sends_nothing(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    announce(cfg, conn, task)
    core.review_task(conn, task_id=task["id"], decision="accept", actor="agent", actor_id="claude-code", cfg=cfg)
    bot.step()
    assert [m for m in bot.adapter.outbox if m["chat_id"] == PRINCIPAL] == []


# --- принять -------------------------------------------------------------------------------------------------------

def test_principal_accept_decided_by_principal(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    mid = next(m["message_id"] for m in bot.adapter.outbox if m["kind"] == "text")

    bot.press(PRINCIPAL, f"pr:{task['id']}:acc", message_id=mid)
    net = task["terms"]["net_to_executor"]
    assert bot.last_text(PRINCIPAL) == f"✅ Принято, исполнитель получит {net} ħ"
    assert (PRINCIPAL, mid) in bot.adapter.cleared
    after = state_of(conn, task["id"])
    assert after["state"] == "settled" and after["decided_by"] == "principal"

    bot.step()
    assert f"+{net} ħ" in bot.last_text(WORKER)          # исполнитель получил «принято»

    with McpClient(cfg) as client:                       # агент опоздал: решение принципала окончательное
        data, _, is_error = client.call("review_task", task_id=task["id"], decision="accept")
    assert is_error and data["error"] == "nothing_to_review"
    assert data["details"]["decided_by"] == "principal"


def test_second_press_after_own_decision(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:acc")
    bot.press(PRINCIPAL, f"pr:{task['id']}:acc")
    assert bot.last_text(PRINCIPAL) == "Вы уже приняли решение: принято"


# --- доработка и спор: комментарий отдельным сообщением --------------------------------------------------------------

def test_principal_redo_requires_comment_text(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    mid = next(m["message_id"] for m in bot.adapter.outbox if m["kind"] == "text")

    bot.press(PRINCIPAL, f"pr:{task['id']}:redo", message_id=mid)
    assert bot.last_text(PRINCIPAL) == "Напишите комментарий одним сообщением"
    assert state_of(conn, task["id"])["state"] == "submitted"            # без комментария ничего не меняется

    bot.send_text(PRINCIPAL, "Фото тёмные, переснимите днём")
    after = state_of(conn, task["id"])
    assert after["state"] == "accepted" and after["redo_count"] == 1
    assert after["extra"]["last_comment"] == "Фото тёмные, переснимите днём"      # R43
    assert bot.last_text(PRINCIPAL) == "✏️ Отправлено на доработку: исполнитель получит комментарий"
    assert (PRINCIPAL, mid) in bot.adapter.cleared

    assert pending_for(conn, "task.redo") == [f"tg{WORKER}"]      # рендерер task.redo — не T44

    bot.send_text(PRINCIPAL, "ещё что-то")                              # ожидание снято, это обычный текст
    assert state_of(conn, task["id"])["extra"]["last_comment"] == "Фото тёмные, переснимите днём"


def test_principal_dispute_with_reason(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:disp")
    assert bot.last_text(PRINCIPAL) == "Напишите комментарий одним сообщением"
    bot.send_text(PRINCIPAL, "Фото не с этого места")
    after = state_of(conn, task["id"])
    assert after["state"] == "disputed" and after["extra"]["dispute"]["reason"] == "Фото не с этого места"
    assert after["extra"]["dispute"]["by"] == "principal"
    assert bot.last_text(PRINCIPAL) == "⚖️ Спор открыт: решит диспетчер"
    assert pending_for(conn, "task.disputed") == sorted([f"tg{WORKER}", f"tg{DISP}"])    # исполнитель и диспетчер


def test_comment_survives_bot_restart(env):
    cfg, conn = env
    task = submitted(cfg, conn)
    with BotHarness(cfg) as first:
        deliver(first, cfg, conn, task)
        first.press(PRINCIPAL, f"pr:{task['id']}:redo")
    with BotHarness(cfg) as second:                                    # новый процесс бота, та же база
        second.send_text(PRINCIPAL, "Переснимите")
        assert second.last_text(PRINCIPAL).startswith("✏️ Отправлено на доработку")
    assert state_of(conn, task["id"])["state"] == "accepted"


def test_blank_comment_asks_again(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")
    bot.send_text(PRINCIPAL, "   ")
    assert state_of(conn, task["id"])["state"] == "submitted"
    assert "комментарий" in bot.last_text(PRINCIPAL).lower()
    bot.send_text(PRINCIPAL, "Нормальный комментарий")
    assert state_of(conn, task["id"])["state"] == "accepted"


def test_redo_limit_message_when_comment_arrives(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn, redo_count=1)
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")                       # устаревшая кнопка
    bot.send_text(PRINCIPAL, "Ещё раз")
    assert "Лимит доработок исчерпан" in bot.last_text(PRINCIPAL)
    assert state_of(conn, task["id"])["state"] == "submitted"


# --- агент успел раньше ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how, expected", [
    ("accept", "принято"), ("redo", "доработка"), ("dispute", "спор"), ("auto", "закрыто автоматически")])
def test_agent_decided_first_button_says_so(env, bot, how, expected):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    mid = next(m["message_id"] for m in bot.adapter.outbox if m["kind"] == "text")
    if how == "auto":
        with store.tx(conn):
            fresh = _task.load(conn, task["id"])
            from hep.core import review
            review.auto_settle(conn, fresh)
    else:
        core.review_task(conn, task_id=task["id"], decision=how, comment="не нравится", actor="agent",
                         actor_id="claude-code", cfg=cfg)
    for action in ("acc", "redo", "disp"):
        bot.press(PRINCIPAL, f"pr:{task['id']}:{action}", message_id=mid)
        assert bot.last_text(PRINCIPAL) == f"Агент уже принял решение: {expected}"
    assert (PRINCIPAL, mid) in bot.adapter.cleared
    assert "principal_comment" not in str(store.doc_get(conn, "dialog", f"tg{PRINCIPAL}") or {})


def test_agent_decides_between_press_and_comment(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:disp")
    core.review_task(conn, task_id=task["id"], decision="accept", actor="agent", actor_id="claude-code", cfg=cfg)
    bot.send_text(PRINCIPAL, "Спорю")
    assert bot.last_text(PRINCIPAL) == "Агент уже принял решение: принято"
    assert state_of(conn, task["id"])["state"] == "settled"


def test_unknown_task_does_not_crash(env, bot):
    bot.press(PRINCIPAL, "pr:tsk_nope:acc")
    assert bot.last_text(PRINCIPAL) == "Задание не найдено"


# --- граница доверия -------------------------------------------------------------------------------------------------

def put_await(conn, executor_id, task_id, decision):
    with store.tx(conn):
        doc = store.doc_get(conn, "dialog", executor_id) or {}
        doc["await"] = {"kind": "principal_comment", "payload": {"task_id": task_id, "decision": decision}}
        store.doc_put(conn, "dialog", executor_id, doc)


def test_non_principal_cannot_press_pr_buttons(env, bot, monkeypatch):
    cfg, conn = env
    task = submitted(cfg, conn)
    calls = count_review_calls(monkeypatch)
    for chat in (WORKER, DISP):                                         # посторонний исполнитель и диспетчер
        for action in ("acc", "redo", "disp"):
            bot.press(chat, f"pr:{task['id']}:{action}")
            assert bot.last_text(chat) == "Это действие вам недоступно"
        for decision in ("redo", "dispute", "accept"):
            put_await(conn, f"tg{chat}", task["id"], decision)
            bot.send_text(chat, "Комментарий от постороннего")
            assert bot.last_text(chat) == "Сейчас у вас нет задания. /tasks"     # R63: не принципал — обычный ввод
            assert not await_of(conn, chat)
    assert calls == []
    after = state_of(conn, task["id"])
    assert after["state"] == "submitted" and after["decided_by"] is None and after["redo_count"] == 0
    assert "last_comment" not in after["extra"] and "dispute" not in after["extra"]


def test_principal_of_another_mandate_cannot_decide_this_task(env, bot, monkeypatch):
    cfg, conn = env
    executors.register_executor(conn, chat_id=4, username="other", name="Другой")
    with store.tx(conn):
        haatpay.mint(conn, "principal:other", 1000, "тест")
        store.doc_put(conn, "mandate", "mnd_other", {
            "id": "mnd_other", "principal": {"id": "other", "name": "Другой", "kind": "individual",
                                             "telegram": "tg4"},
            "account": "principal:other", "agent": "*", "templates": ["*"], "allow_drafts": True,
            "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
            "status": "active", "ledger": {"reserved": 0, "spent": 0}})
    mine = submitted(cfg, conn)
    theirs = submitted(cfg, conn, mandate_id="mnd_other")
    calls = count_review_calls(monkeypatch)
    bot.press(4, f"pr:{mine['id']}:acc")                                # принципал другого мандата — чужая задача
    assert bot.last_text(4) == "Это действие вам недоступно"
    bot.press(PRINCIPAL, f"pr:{theirs['id']}:acc")
    assert bot.last_text(PRINCIPAL) == "Это действие вам недоступно"
    assert calls == []
    assert state_of(conn, mine["id"])["state"] == state_of(conn, theirs["id"])["state"] == "submitted"
    bot.press(4, f"pr:{theirs['id']}:acc")                              # своя задача — решает
    assert state_of(conn, theirs["id"])["state"] == "settled"


def test_username_looking_like_chat_id_is_not_principal(env, bot, monkeypatch):
    cfg, conn = env
    executors.register_executor(conn, chat_id=9, username="tg2", name="Самозванец")      # R10
    task = submitted(cfg, conn)
    calls = count_review_calls(monkeypatch)
    for action in ("acc", "redo", "disp"):
        bot.press(9, f"pr:{task['id']}:{action}", username="tg2")
        assert bot.last_text(9) == "Это действие вам недоступно"
    put_await(conn, "tg9", task["id"], "dispute")
    bot.send_text(9, "Спор", username="tg2")
    assert bot.last_text(9) == "Сейчас у вас нет задания. /tasks"               # R63: не принципал — обычный ввод
    bot.send_text(9, "/review", username="tg2")
    assert bot.last_text(9) == "Команда недоступна"
    assert calls == [] and state_of(conn, task["id"])["state"] == "submitted"


# --- /review ---------------------------------------------------------------------------------------------------------

def test_review_command_lists_submitted_with_buttons(env, bot):
    cfg, conn = env
    first = submitted(cfg, conn)
    second = submitted(cfg, conn, result=walk_result(cfg, photos=0, text="Коротко"))
    make_task(conn, template_ref=WALK, state="accepted", executor_id=f"tg{WORKER}", cfg=cfg)      # не сдано
    bot.send_text(PRINCIPAL, "/review")
    texts = [t for t in bot.texts(PRINCIPAL) if t.startswith("📥")]
    assert len(texts) == 2 and first["id"] in texts[0] and second["id"] in texts[1]
    pressed = [m for m in bot.adapter.outbox if m["kind"] == "text" and m["buttons"]]
    assert [row[0][1] for m in pressed for row in m["buttons"][:1]] == [f"pr:{first['id']}:acc",
                                                                           f"pr:{second['id']}:acc"]
    assert any(m["kind"] == "photos" for m in bot.adapter.outbox)
    bot.press(PRINCIPAL, f"pr:{second['id']}:acc")
    assert state_of(conn, second["id"])["state"] == "settled"


def test_review_command_empty(env, bot):
    bot.send_text(PRINCIPAL, "/review")
    assert bot.last_text(PRINCIPAL) == "Заданий, ждущих приёмки, нет"


def test_review_command_for_non_principal(env, bot):
    bot.send_text(WORKER, "/review")
    assert bot.last_text(WORKER) == "Команда недоступна"
    bot.send_text(DISP, "/review")
    assert bot.last_text(DISP) == "Команда недоступна"


def test_review_only_own_mandates(env, bot):
    cfg, conn = env
    submitted(cfg, conn)
    executors.register_executor(conn, chat_id=4, username="other", name="Другой")
    with store.tx(conn):
        store.doc_put(conn, "mandate", "mnd_other", {
            "id": "mnd_other", "principal": {"id": "other", "name": "Другой", "kind": "individual",
                                             "telegram": "tg4"},
            "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
            "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
            "status": "active", "ledger": {"reserved": 0, "spent": 0}})
    bot.send_text(4, "/review")
    assert bot.last_text(4) == "Заданий, ждущих приёмки, нет"



# --- R53: отмена, TTL и сбой при решении --------------------------------------------------------------------------

def await_of(conn, chat=PRINCIPAL):
    return (store.doc_get(conn, "dialog", f"tg{chat}") or {}).get("await")


def test_cancel_button_clears_pending_comment(env, bot, monkeypatch):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")
    assert bot.buttons(PRINCIPAL) == [("✖️ Отмена", f"pr:{task['id']}:cancel")]
    assert await_of(conn)["kind"] == "principal_comment"
    calls = count_review_calls(monkeypatch)
    bot.press(PRINCIPAL, f"pr:{task['id']}:cancel")
    assert bot.last_text(PRINCIPAL) == "Отменено"
    assert not await_of(conn)
    bot.send_text(PRINCIPAL, "Это уже не комментарий")
    assert calls == [] and state_of(conn, task["id"])["state"] == "submitted"


def test_cancel_by_non_principal_refused(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    bot.press(WORKER, f"pr:{task['id']}:cancel")
    assert bot.last_text(WORKER) == "Это действие вам недоступно"


def test_other_pr_press_and_review_command_clear_pending(env, bot, monkeypatch):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")
    bot.send_text(PRINCIPAL, "/review")
    assert not await_of(conn)
    bot.press(PRINCIPAL, f"pr:{task['id']}:disp")
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")                       # новое ожидание заменяет прежнее
    assert await_of(conn)["payload"]["decision"] == "redo"


def test_comment_after_ttl_is_not_sent(env, bot, frozen_clock, monkeypatch):
    """R57 (I2): текст после `until` — не комментарий: ожидание снято, текст ушёл в диалог как обычный ввод."""
    from datetime import timedelta
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")
    assert await_of(conn)["payload"]["until"]
    calls = count_review_calls(monkeypatch)
    frozen_clock.advance(timedelta(minutes=11))
    bot.send_text(PRINCIPAL, "Привет, это не комментарий")
    assert calls == [] and state_of(conn, task["id"])["state"] == "submitted"
    assert bot.last_text(PRINCIPAL) == "Сейчас у вас нет задания. /tasks" and not await_of(conn)


def test_cancel_without_pending_comment_is_stale(env, bot):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:cancel")
    assert bot.last_text(PRINCIPAL) == "Кнопка устарела"


def test_comment_within_ttl_is_sent(env, bot, frozen_clock):
    from datetime import timedelta
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:redo")
    frozen_clock.advance(timedelta(minutes=9))
    bot.send_text(PRINCIPAL, "Переснимите")
    assert state_of(conn, task["id"])["state"] == "accepted"


def test_unexpected_error_rearms_comment(env, bot, monkeypatch):
    cfg, conn = env
    task = submitted(cfg, conn)
    deliver(bot, cfg, conn, task)
    bot.press(PRINCIPAL, f"pr:{task['id']}:disp")
    real = core.review_task

    def boom(*a, **kw):
        raise RuntimeError("сбой")
    monkeypatch.setattr(core, "review_task", boom)
    bot.send_text(PRINCIPAL, "Причина спора")
    assert "ещё раз" in bot.last_text(PRINCIPAL)
    assert await_of(conn)["payload"]["decision"] == "dispute"
    monkeypatch.setattr(core, "review_task", real)
    bot.send_text(PRINCIPAL, "Причина спора")
    assert state_of(conn, task["id"])["state"] == "disputed"
