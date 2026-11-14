"""T43: команды исполнителя — /tasks /my /wallet /abort /help, «Скрыть», кнопки my:/abort:/abr:, доработка.

Предусловия строятся `tests/helpers.make_task` (задача сразу в нужном состоянии), бот — `BotHarness` (настоящий
`Bot.step` на FakeAdapter). Исполнители: tg1 — диспетчер @disp, tg2 @u2, tg3 @u3, tg4 @u4.
"""

import pytest

from datetime import timedelta

from hep import clock, core, haatpay, store
from hep.core import _task, executors
from tests.helpers import BotHarness, hep_env, init_db, make_task

WALK = "hep.demo/walk@0.0.1"            # без навыков: предлагается всем
REVIEW = "hep.dev/review_merge@0.0.1"   # навык dev.review; первый вопрос — «Ваше решение по MR?»
AGENT = "test-agent"
TEXT_UNAVAILABLE = "Задание уже недоступно"
REASONS = ["Не успеваю", "Не могу попасть на место", "Задание непонятно", "Другое"]


@pytest.fixture
def env(tmp_path, frozen_clock, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    for chat in (2, 3, 4):
        executors.register_executor(conn, chat_id=chat, username=f"u{chat}", name=f"Исполнитель {chat}")
    harness = BotHarness(cfg)
    harness.adapter.outbox.clear()
    try:
        yield cfg, conn, harness
    finally:
        harness.close()
        conn.close()


def mk(conn, cfg, state="offered", ref=WALK, **kw):
    return make_task(conn, template_ref=ref, state=state, cfg=cfg, **kw)


def load(conn, task_id):
    with store.tx(conn):
        return _task.load(conn, task_id)


def dialog_doc(conn, executor_id):
    return store.doc_get(conn, "dialog", executor_id)


def take_buttons(bot, chat):
    return [d for _, d in bot.adapter.buttons(chat) if d.startswith("take:")]


def offers_sent(bot, chat):
    """callback_data «Взять» у каждого отправленного сообщения-предложения."""
    return [d for m in bot.adapter.outbox if m["chat_id"] == chat and m["buttons"]
            for row in m["buttons"] for _, d in row if d.startswith("take:")]


def abort_with_button(bot, chat, task_id, n):
    bot.press(chat, f"abr:{task_id}:{n}")


# ---------------------------------------------------------------------------------------------- /tasks

def test_tasks_lists_available_only(env):
    cfg, conn, bot = env
    ok = mk(conn, cfg)
    routed_elsewhere = mk(conn, cfg, route_to="@u3")
    hidden = mk(conn, cfg, excluded=["tg2"])
    cancelled = mk(conn, cfg, "cancelled")
    taken = mk(conn, cfg, "accepted", executor_id="tg3")
    bot.send_text(2, "/tasks")
    sent = offers_sent(bot, 2)
    assert sent == [f"take:{ok['id']}"]
    for other in (routed_elsewhere, hidden, cancelled, taken):
        assert other["id"] not in " ".join(sent)
    buttons = [d for _, d in bot.adapter.buttons(2)]
    assert f"hide:{ok['id']}" in buttons
    assert "Награда" in bot.adapter.texts(2)[-1]


def test_tasks_empty(env):
    cfg, conn, bot = env
    bot.send_text(2, "/tasks")
    assert bot.texts(2) == ["Сейчас заданий нет. Пришлю, когда появятся"]


def test_tasks_shows_at_most_ten(env):
    cfg, conn, bot = env
    for _ in range(12):
        mk(conn, cfg)
    bot.send_text(2, "/tasks")
    assert len(offers_sent(bot, 2)) == 10
    assert "2" in bot.last_text(2) and not bot.adapter.last(2)["buttons"]


def test_tasks_without_work_has_no_work_line(env):
    cfg, conn, bot = env
    mk(conn, cfg)
    mk(conn, cfg, "submitted", executor_id="tg2", ever_submitted=1)     # на проверке — не «в работе»
    bot.send_text(2, "/tasks")
    assert not any("в работе" in t for t in bot.texts(2))


def test_tasks_empty_with_one_in_work_mentions_it(env):
    """R78: при пустом списке тоже — «У вас в работе: „<название>“ — /my» (R69: название задачи)."""
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    title = core.executor_view(conn, acc["id"])["title"]
    bot.send_text(2, "/tasks")
    assert bot.texts(2) == [f"Сейчас заданий нет. Пришлю, когда появятся\nУ вас в работе: „{title}“ — /my"]


def _offer_views_even_when_busy(monkeypatch, conn, tasks):
    """`core.available_tasks` занятому исполнителю ничего не отдаёт (eligible_executors); подставляем виды,
    чтобы проверить хвост /tasks, когда предложения всё же есть."""
    views = [core.executor_view(conn, t["id"]) for t in tasks]
    monkeypatch.setattr(core, "available_tasks", lambda *_a, **_k: views)


def test_tasks_with_offers_and_work_ends_with_work_line(env, monkeypatch):
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    offer = mk(conn, cfg)
    _offer_views_even_when_busy(monkeypatch, conn, [offer])
    title = core.executor_view(conn, acc["id"])["title"]
    bot.send_text(2, "/tasks")
    assert offers_sent(bot, 2) == [f"take:{offer['id']}"]
    last = bot.adapter.last(2)
    assert last["text"] == f"У вас в работе: „{title}“ — /my" and not last["buttons"]


def test_tasks_more_line_and_work_line(env, monkeypatch):
    cfg, conn, bot = env
    offers = [mk(conn, cfg) for _ in range(12)]
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    _offer_views_even_when_busy(monkeypatch, conn, offers)
    bot.send_text(2, "/tasks")
    assert len(offers_sent(bot, 2)) == 10
    last = bot.texts(2)[-1]
    assert last.startswith("И ещё заданий: 2") and last.endswith(
        "У вас в работе: „" + core.executor_view(conn, acc["id"])["title"] + "“ — /my")


def test_tasks_several_in_work_counts_them(env):
    cfg, conn, bot = env
    mk(conn, cfg, "accepted", executor_id="tg2")
    mk(conn, cfg, "accepted", executor_id="tg2", redo_count=1, ever_submitted=1)
    bot.send_text(2, "/tasks")
    assert bot.texts(2)[-1].endswith("У вас в работе 2 задания — /my")
    assert "„" not in bot.texts(2)[-1]


# ---------------------------------------------------------------------------------------------- /my

def test_my_shows_continue_and_abort(env):
    """R78: по каждой задаче — название, состояние, «💰 придёт N ħ», срок; кнопки прежние."""
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    sub = mk(conn, cfg, "submitted", executor_id="tg2", ever_submitted=1)
    mk(conn, cfg, "accepted", executor_id="tg3")                      # чужое не показывается
    bot.send_text(2, "/my")
    msgs = [m for m in bot.adapter.outbox if m["chat_id"] == 2]
    assert len(msgs) == 2
    by_id = {}
    for m in msgs:
        by_id[acc["id"] if m["buttons"] else sub["id"]] = m
    view = core.executor_view(conn, acc["id"])
    complete_by = clock.fmt_local(clock.parse_iso(load(conn, acc["id"])["complete_by"]), cfg.tz)
    review_by = clock.fmt_local(clock.parse_iso(load(conn, sub["id"])["review_by"]), cfg.tz)
    assert by_id[acc["id"]]["text"] == f"{view['title']}\nв работе\n💰 придёт {view['net']} ħ\nСдать до {complete_by}"
    assert by_id[acc["id"]]["buttons"] == [[("▶️ Продолжить", f"my:{acc['id']}"), ("Отказаться", f"abort:{acc['id']}")]]
    assert by_id[sub["id"]]["text"] == f"{view['title']}\nна проверке до {review_by}\n💰 придёт {view['net']} ħ"
    assert not by_id[sub["id"]]["buttons"]


def test_my_accepted_shows_dialog_step(env):
    """«в работе, шаг k» — k из документа диалога, если он про эту задачу (index + 1)."""
    cfg, conn, bot = env
    tid = mk(conn, cfg, "offered", ref=REVIEW)["id"]
    executors.set_skills(conn, "tg2", ["dev.review"])
    bot.press(2, f"take:{tid}")
    bot.adapter.outbox.clear()
    bot.send_text(2, "/my")
    assert bot.texts(2)[0].splitlines()[1] == "в работе, шаг 1"
    with store.tx(conn):
        doc = store.doc_get(conn, "dialog", "tg2")
        doc["index"] = 2
        store.doc_put(conn, "dialog", "tg2", doc)
    bot.adapter.outbox.clear()
    bot.send_text(2, "/my")
    assert bot.texts(2)[0].splitlines()[1] == "в работе, шаг 3"


def test_my_ignores_dialog_of_other_task(env):
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    with store.tx(conn):
        store.doc_put(conn, "dialog", "tg2", {"task_id": "tsk_other", "phase": "slots", "index": 4,
                                              "answers": {}, "scratch": {}, "await": None})
    bot.send_text(2, "/my")
    assert bot.texts(2)[0].splitlines()[1] == "в работе"
    assert "шаг" not in bot.texts(2)[0]


def test_my_dialog_summary_phase_has_no_step_number(env):
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    with store.tx(conn):
        store.doc_put(conn, "dialog", "tg2", {"task_id": acc["id"], "phase": "summary", "index": 3,
                                              "answers": {}, "scratch": {}, "await": None})
    bot.send_text(2, "/my")
    line = bot.texts(2)[0].splitlines()[1]
    assert line.startswith("в работе") and "шаг 4" not in line


def test_my_disputed_state_text(env, monkeypatch):
    """«спор — решит диспетчер»: `core.my_tasks` споров не отдаёт, но вид с `state=disputed` текст получает."""
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    real = core.my_tasks

    def fake(conn_, executor_id):
        return [dict(v, state="disputed") for v in real(conn_, executor_id)]

    monkeypatch.setattr(core, "my_tasks", fake)
    bot.send_text(2, "/my")
    msg = bot.adapter.last(2)
    net = core.executor_view(conn, acc["id"])["net"]
    # R89: деньги по спору не обещаются — одна строка вместо «спор» + «💰 придёт»
    assert msg["text"].splitlines()[1:] == [f"⚖️ спор — решит диспетчер; в вашу пользу — {net} ħ"]
    assert not msg["buttons"]


def test_my_real_disputed_task(env):
    """`core.my_tasks` отдаёт и `disputed` (T38): строка спора без «💰 придёт» и без кнопок."""
    cfg, conn, bot = env
    task = mk(conn, cfg, "disputed", executor_id="tg2", ever_submitted=1)
    bot.send_text(2, "/my")
    msg = bot.adapter.last(2)
    net = core.executor_view(conn, task["id"])["net"]
    assert msg["text"] == f"{core.executor_view(conn, task['id'])['title']}\n⚖️ спор — решит диспетчер; в вашу пользу — {net} ħ"
    assert "💰" not in msg["text"] and not msg["buttons"]


def test_my_redo_task_keeps_buttons_and_step(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", ref=REVIEW, executor_id="tg2", ever_submitted=1, redo_count=1,
             extra={"last_comment": "добавьте ссылку"})["id"]
    bot.send_text(2, "/my")
    msg = bot.adapter.last(2)
    assert msg["buttons"][0][0] == ("▶️ Продолжить", f"my:{tid}")
    assert msg["text"].splitlines()[1] == "в работе"


def test_my_empty(env):
    cfg, conn, bot = env
    bot.send_text(2, "/my")
    assert bot.texts(2) == ["У вас нет заданий в работе. Посмотреть доступные: /tasks"]


def test_my_continue_resumes_dialog(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "offered", ref=REVIEW)["id"]
    executors.set_skills(conn, "tg2", ["dev.review"])
    bot.press(2, f"take:{tid}")
    assert "Ваше решение по MR?" in bot.last_text(2)
    bot.adapter.outbox.clear()
    bot.send_text(2, "/my")
    bot.press_label(2, "Продолжить")
    assert "Ваше решение по MR?" in bot.last_text(2)
    assert dialog_doc(conn, "tg2")["task_id"] == tid


def test_my_continue_redo_starts_redo_dialog(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", ref=REVIEW, executor_id="tg2", ever_submitted=1, redo_count=1,
             extra={"last_comment": "добавьте ссылку на MR"})["id"]
    bot.press(2, f"my:{tid}")
    texts = bot.texts(2)
    assert any("✏️ Заказчик просит доработать: добавьте ссылку на MR" in t for t in texts)
    assert "Ваше решение по MR?" in texts[-1]
    # повторное «Продолжить» при уже идущем диалоге — просто повтор вопроса, без нового заголовка
    bot.adapter.outbox.clear()
    bot.press(2, f"my:{tid}")
    assert not any("просит доработать" in t for t in bot.texts(2))
    assert "Ваше решение по MR?" in bot.last_text(2)


def test_my_continue_on_submitted_is_unavailable(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "submitted", executor_id="tg2", ever_submitted=1)["id"]
    bot.press(2, f"my:{tid}")
    assert bot.last_text(2) == TEXT_UNAVAILABLE


# ---------------------------------------------------------------------------------------------- /wallet

def test_wallet_after_settle(env):
    cfg, conn, bot = env
    bot.send_text(2, "/wallet")
    assert "0 ħ" in bot.last_text(2) and "пока нет" in bot.last_text(2)
    task = mk(conn, cfg, "submitted", executor_id="tg2", ever_submitted=1, result={"impressions": "ок"})
    core.review_task(conn, task_id=task["id"], decision="accept", actor="agent", actor_id=AGENT, cfg=cfg)
    net = haatpay.balance(conn, "executor:tg2")
    assert net > 0
    bot.adapter.outbox.clear()
    bot.send_text(2, "/wallet")
    text = bot.texts(2)[0]                                            # дальше — уведомление о приёмке
    assert f"Баланс: {net} ħ" in text and f"+{net} ħ — за „{core.executor_view(conn, task['id'])['title']}“" in text
    when = clock.fmt_local(clock.parse_iso(core.wallet_view(conn, "tg2")["movements"][0]["at"]), cfg.tz)
    assert f"({when})" in text
    assert "Ожидается" not in text and "deal_" not in text


def test_wallet_pending_line_for_tasks_in_work(env):
    """R78/№18: «Ожидается: N ħ» — по задачам accepted|submitted (wallet_view.pending); 0 — строки нет."""
    cfg, conn, bot = env
    bot.send_text(2, "/wallet")
    assert "Ожидается" not in bot.last_text(2)
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    sub = mk(conn, cfg, "submitted", executor_id="tg2", ever_submitted=1)
    pending = core.executor_view(conn, acc["id"])["net"] + core.executor_view(conn, sub["id"])["net"]
    assert pending > 0 and core.wallet_view(conn, "tg2")["pending"] == pending
    bot.send_text(2, "/wallet")
    lines = bot.last_text(2).splitlines()
    assert lines[0] == "Баланс: 0 ħ" and lines[1] == f"Ожидается: {pending} ħ"


def test_wallet_disputed_line_apart_from_pending(env):
    """R89: задачи в споре — «На споре: N ħ», в «Ожидается» не входят; 0 — строки нет."""
    cfg, conn, bot = env
    acc = mk(conn, cfg, "accepted", executor_id="tg2")
    bot.send_text(2, "/wallet")
    assert "На споре" not in bot.last_text(2)
    disp = mk(conn, cfg, "disputed", executor_id="tg2", ever_submitted=1)
    pending, disputed = core.executor_view(conn, acc["id"])["net"], core.executor_view(conn, disp["id"])["net"]
    bot.send_text(2, "/wallet")
    lines = bot.last_text(2).splitlines()
    assert lines[:3] == ["Баланс: 0 ħ", f"Ожидается: {pending} ħ", f"На споре: {disputed} ħ"]


def test_wallet_only_disputed(env):
    cfg, conn, bot = env
    disp = mk(conn, cfg, "disputed", executor_id="tg2", ever_submitted=1)
    bot.send_text(2, "/wallet")
    lines = bot.last_text(2).splitlines()
    assert lines[:3] == ["Баланс: 0 ħ", f"На споре: {core.executor_view(conn, disp['id'])['net']} ħ", ""]


def test_wallet_movement_without_title_keeps_memo(env):
    cfg, conn, bot = env
    with store.tx(conn):
        haatpay.mint(conn, "executor:tg2", 10, "подарок")
    bot.send_text(2, "/wallet")
    text = bot.last_text(2)
    assert "+10 ħ — подарок (" in text and "за „" not in text


def test_wallet_shows_only_five_movements(env):
    cfg, conn, bot = env
    with store.tx(conn):
        for i in range(8):
            haatpay.mint(conn, "executor:tg2", 10, f"движение-{i}")
    bot.send_text(2, "/wallet")
    text = bot.last_text(2)
    assert "80 ħ" in text
    assert text.count("движение-") == 5 and "движение-7" in text and "движение-2" not in text


# ---------------------------------------------------------------------------------------------- /abort

def test_abort_reason_buttons_and_other_text(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    bot.send_text(2, "/abort")
    assert bot.last_text(2) == "Почему отказываетесь?"
    assert bot.adapter.buttons(2) == [(label, f"abr:{tid}:{i}") for i, label in enumerate(REASONS)]
    abort_with_button(bot, 2, tid, 1)
    agent_view = core.get_task(conn, agent_id=AGENT, task_id=tid)
    assert [a["reason"] for a in agent_view["aborts"]] == ["Не могу попасть на место"]
    assert "Исполнитель 2" not in str(agent_view["aborts"]) and "tg2" not in str(agent_view["aborts"])
    # «Другое»: причина приходит следующим сообщением
    tid2 = mk(conn, cfg, "accepted", executor_id="tg3")["id"]
    bot.press(3, f"abort:{tid2}")
    assert bot.last_text(3) == "Почему отказываетесь?"
    bot.press(3, f"abr:{tid2}:3")
    assert bot.last_text(3) == "Напишите причину одним сообщением"
    assert load(conn, tid2)["state"] == "accepted"
    bot.send_text(3, "сломалась машина")
    assert load(conn, tid2)["state"] == "offered"
    reasons = [a["reason"] for a in core.get_task(conn, agent_id=AGENT, task_id=tid2)["aborts"]]
    assert reasons == ["сломалась машина"]
    # ожидание снято: следующий текст — не причина отказа
    assert dialog_doc(conn, "tg3").get("await") is None


def test_abort_without_task(env):
    cfg, conn, bot = env
    bot.send_text(2, "/abort")
    assert bot.last_text(2) == "Сейчас у вас нет задания в работе. /tasks"


def test_abort_with_several_tasks_asks_which(env):
    cfg, conn, bot = env
    a = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    b = mk(conn, cfg, "accepted", executor_id="tg2", ever_submitted=1, redo_count=1)["id"]
    bot.send_text(2, "/abort")
    assert bot.last_text(2) == "От какого задания отказываетесь?"
    assert sorted(d for _, d in bot.adapter.buttons(2)) == sorted([f"abort:{a}", f"abort:{b}"])
    bot.press(2, f"abort:{b}")
    assert bot.last_text(2) == "Почему отказываетесь?"
    assert all(d.startswith(f"abr:{b}:") for _, d in bot.adapter.buttons(2))


def test_abort_outcomes_texts(env):
    cfg, conn, bot = env
    # requeued
    t1 = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    abort_with_button(bot, 2, t1, 0)
    assert bot.texts(2)[-1] == "Задание вернулось в очередь\nШтрафа нет"
    assert load(conn, t1)["state"] == "offered"
    # closed (адресная)
    t2 = mk(conn, cfg, "accepted", executor_id="tg3", route_to="@u3")["id"]
    abort_with_button(bot, 3, t2, 2)
    assert bot.texts(3)[-1] == "Задание закрыто\nШтрафа нет"
    assert load(conn, t2)["state"] == "expired"
    # returned (доработка)
    t3 = mk(conn, cfg, "accepted", executor_id="tg4", ever_submitted=1, redo_count=1,
            result={"impressions": "прежний"})["id"]
    abort_with_button(bot, 4, t3, 0)
    assert bot.texts(4)[-1] == "Задание вернулось заказчику с вашим прежним результатом\nШтрафа нет"
    assert load(conn, t3)["state"] == "submitted"


def test_abort_clears_dialog_of_that_task_only(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "offered", ref=REVIEW)["id"]
    executors.set_skills(conn, "tg2", ["dev.review"])
    bot.press(2, f"take:{tid}")
    assert dialog_doc(conn, "tg2")["task_id"] == tid
    abort_with_button(bot, 2, tid, 0)
    assert not dialog_doc(conn, "tg2").get("task_id")
    # диалог другой задачи не трогаем: документ принадлежит другому заданию
    other = mk(conn, cfg, "accepted", executor_id="tg3")["id"]
    with store.tx(conn):
        store.doc_put(conn, "dialog", "tg3", {"task_id": "tsk_other", "phase": "slots", "index": 1,
                                              "answers": {}, "scratch": {}, "await": None})
    abort_with_button(bot, 3, other, 0)
    assert dialog_doc(conn, "tg3")["task_id"] == "tsk_other"


def test_aborter_not_offered_again(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    abort_with_button(bot, 2, tid, 0)
    bot.adapter.outbox.clear()
    bot.send_text(2, "/tasks")
    assert bot.texts(2) == ["Сейчас заданий нет. Пришлю, когда появятся"]
    bot.adapter.outbox.clear()
    bot.send_text(3, "/tasks")                                        # другой исполнитель задание видит
    assert offers_sent(bot, 3) == [f"take:{tid}"]


def test_abort_other_blank_text_asks_again(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    bot.press(2, f"abr:{tid}:3")
    bot.send_text(2, "   ")
    assert bot.last_text(2) == "Напишите причину одним сообщением"
    assert load(conn, tid)["state"] == "accepted"
    bot.send_text(2, "передумал")
    assert load(conn, tid)["state"] == "offered"


def test_stale_abort_other_wait_dropped_by_commands(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    bot.press(2, f"abr:{tid}:3")
    bot.send_text(2, "/my")                                           # передумал: пошёл смотреть задания
    assert dialog_doc(conn, "tg2").get("await") is None
    bot.send_text(2, "просто текст в диалоге")
    assert load(conn, tid)["state"] == "accepted"                     # не стал причиной отказа


def test_abort_task_already_gone(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    core.cancel_task(conn, agent_id=AGENT, task_id=tid, reason="не нужно")
    bot.adapter.outbox.clear()
    abort_with_button(bot, 2, tid, 0)
    assert bot.texts(2)[0] == TEXT_UNAVAILABLE                        # дальше — уведомление об отмене
    bot.adapter.outbox.clear()
    bot.press(2, f"abort:{tid}")
    assert bot.texts(2)[0] == TEXT_UNAVAILABLE
    assert load(conn, tid)["state"] == "cancelled"


def test_abr_bad_data_is_stale(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    for data in (f"abr:{tid}:9", f"abr:{tid}:y", f"abr:{tid}", "abr", f"abr:{tid}:1:2"):
        bot.press(2, data)
        assert bot.last_text(2) == "Это уже неактуально", data
    assert load(conn, tid)["state"] == "accepted"


# ---------------------------------------------------------------------------------------------- доступ и занятость

def test_busy_cannot_take_second(env):
    cfg, conn, bot = env
    executors.set_skills(conn, "tg2", ["dev.review"])
    first = mk(conn, cfg, "accepted", ref=REVIEW, executor_id="tg2")["id"]
    second = mk(conn, cfg, "offered", ref=REVIEW)["id"]
    bot.press(2, f"take:{second}", message_id=77)
    assert bot.last_text(2) == "Сначала сдайте текущее задание или откажитесь от него: /my"
    assert load(conn, second)["state"] == "offered"
    assert (2, 77) not in bot.adapter.cleared
    assert load(conn, first)["executor_id"] == "tg2"


def test_foreign_user_cannot_abort_or_continue(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", ref=REVIEW, executor_id="tg2")["id"]
    before = load(conn, tid)
    for data in (f"abort:{tid}", f"abr:{tid}:0", f"abr:{tid}:3", f"my:{tid}"):
        bot.adapter.outbox.clear()
        bot.press(3, data)
        assert bot.last_text(3) == TEXT_UNAVAILABLE, data
    bot.send_text(3, "причина")                                       # ожидания от «Другое» не появилось
    after = load(conn, tid)
    assert after["state"] == "accepted" and after["executor_id"] == "tg2"
    assert after["aborts"] == before["aborts"] == []
    assert not (dialog_doc(conn, "tg3") or {}).get("await")
    assert not (dialog_doc(conn, "tg3") or {}).get("task_id")
    assert not any("Ваше решение" in t for t in bot.texts(3))


# ---------------------------------------------------------------------------------------------- «Скрыть», /help

def test_hide_excludes_task_for_that_executor(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg)["id"]
    bot.press(2, f"hide:{tid}", message_id=55)
    assert bot.last_text(2) == "Скрыто" and (2, 55) in bot.adapter.cleared
    assert "tg2" in load(conn, tid)["excluded"] and load(conn, tid)["state"] == "offered"
    bot.send_text(2, "/tasks")
    assert bot.last_text(2) == "Сейчас заданий нет. Пришлю, когда появятся"
    bot.send_text(3, "/tasks")
    assert offers_sent(bot, 3) == [f"take:{tid}"]


def test_hide_by_addressee_expires_task(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, route_to="@u2")["id"]
    bot.press(2, f"hide:{tid}")
    assert bot.last_text(2) == "Скрыто"
    assert load(conn, tid)["state"] == "expired"


def test_hide_unavailable_task(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "cancelled")["id"]
    bot.press(2, f"hide:{tid}", message_id=9)
    assert bot.last_text(2) == TEXT_UNAVAILABLE and (2, 9) in bot.adapter.cleared


def test_help_lists_commands(env):
    cfg, conn, bot = env
    mk(conn, cfg)
    bot.send_text(2, "/help")
    assert len(bot.texts(2)) == 1 and not bot.adapter.last(2)["buttons"]
    text = bot.last_text(2)
    assert "HaaT" in text and "ИИ-агент" in text and "не деньги" in text
    for cmd in ("/tasks", "/my", "/wallet", "/abort", "/help"):
        assert cmd in text


# ---------------------------------------------------------------------------------------------- R54: ожидание причины

def start_review_dialog(conn, cfg, bot, chat=2):
    executors.set_skills(conn, f"tg{chat}", ["dev.review"])
    tid = mk(conn, cfg, "offered", ref=REVIEW)["id"]
    bot.press(chat, f"take:{tid}")
    return tid


def test_abort_other_has_cancel_button_that_clears_wait(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    bot.press(2, f"abr:{tid}:3")
    assert bot.last_text(2) == "Напишите причину одним сообщением"
    assert bot.adapter.buttons(2) == [("✖️ Отмена", f"abr:{tid}:x")]
    assert dialog_doc(conn, "tg2")["await"]["payload"]["task_id"] == tid
    bot.press(2, f"abr:{tid}:x", message_id=31)
    assert bot.last_text(2) == "Отменено" and (2, 31) in bot.adapter.cleared
    assert dialog_doc(conn, "tg2").get("await") is None
    bot.send_text(2, "это не причина")
    assert load(conn, tid)["state"] == "accepted" and load(conn, tid)["aborts"] == []


def test_abort_other_wait_expires_and_text_goes_to_dialog(env):
    cfg, conn, bot = env
    tid = start_review_dialog(conn, cfg, bot)
    bot.press(2, f"abort:{tid}")
    bot.press(2, f"abr:{tid}:3")
    clock.advance(timedelta(minutes=11))
    bot.adapter.outbox.clear()
    bot.send_text(2, "ответ на слот")
    assert load(conn, tid)["state"] == "accepted" and load(conn, tid)["aborts"] == []
    assert not any("Штрафа нет" in t for t in bot.texts(2))
    assert bot.texts(2)                                              # ответил диалог (подсказка слота)
    assert dialog_doc(conn, "tg2")["task_id"] == tid and dialog_doc(conn, "tg2").get("await") is None


def test_abort_other_wait_before_ttl_survives_restart(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    bot.press(2, f"abr:{tid}:3")
    clock.advance(timedelta(minutes=9))
    restarted = BotHarness(cfg)                                      # новый Bot на той же базе
    try:
        restarted.send_text(2, "сломалась машина")
        assert load(conn, tid)["state"] == "offered"
        assert [a["reason"] for a in load(conn, tid)["aborts"]] == ["сломалась машина"]
    finally:
        restarted.close()


def test_abr_button_reason_drops_pending_wait_and_start_drops_wait(env):
    cfg, conn, bot = env
    tid = mk(conn, cfg, "accepted", executor_id="tg2")["id"]
    bot.press(2, f"abr:{tid}:3")
    bot.send_text(2, "/start")
    assert dialog_doc(conn, "tg2").get("await") is None
    bot.press(2, f"abr:{tid}:3")
    bot.press(2, f"abr:{tid}:0")                                     # причина кнопкой при висящем ожидании
    assert load(conn, tid)["state"] == "offered"
    assert dialog_doc(conn, "tg2").get("await") is None


def test_my_other_task_while_dialog_active_is_refused(env):
    cfg, conn, bot = env
    a = start_review_dialog(conn, cfg, bot)
    b = mk(conn, cfg, "accepted", ref=REVIEW, executor_id="tg2", ever_submitted=1, redo_count=1,
           extra={"last_comment": "доработайте"})["id"]
    before = dialog_doc(conn, "tg2")
    assert before["task_id"] == a
    bot.adapter.outbox.clear()
    bot.press(2, f"my:{b}")
    assert bot.texts(2) == ["Сначала завершите текущее задание или откажитесь: /my"]
    assert dialog_doc(conn, "tg2") == before
    bot.adapter.outbox.clear()
    bot.press(2, f"my:{a}")                                          # своя текущая — повтор вопроса
    assert "Ваше решение по MR?" in bot.last_text(2)
    assert dialog_doc(conn, "tg2")["task_id"] == a
