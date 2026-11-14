"""T12: предложение задания, «Взять», доставка событий (FakeAdapter + настоящая база + Bot.step).

Исполнители, которым должны прийти предложения review_merge, получают навык dev.review прямым
заполнением базы (R5), а не через HEP_DISPATCHERS.
"""
import dataclasses
import logging
import sys

import pytest

from hep import clock, core, haatpay, store, templates
from hep.bot import app
from hep.bot.adapter import FakeAdapter
from hep.bot.telegram import TelegramError, TelegramNetworkError
from hep.core import _task, executors, human

MND = "mnd_demo"
RM = "hep.dev/review_merge@0.0.1"
WALK = "hep.demo/walk@0.0.1"
RM_INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов.",
}
WALK_INPUT = {"place": {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645, "radius_m": 1500},
              "focus": "Суда, краны, променад."}
TOKEN = "123456:SECRET-TOKEN"
MODULES = ("hep.bot.dialog", "hep.bot.executor", "hep.bot.notify")


@pytest.fixture(autouse=True)
def handlers(monkeypatch):
    """Чистые реестры и свежий импорт модулей-обработчиков (как в test_dialog); по окончании sys.modules и атрибуты
    пакета возвращаются к состоянию до теста (иначе повторный импорт в test_scaffold после e2e даст «callback уже
    зарегистрирован», а выброшенные модули не зарегистрировались бы в настоящие реестры)."""
    for name in ("COMMANDS", "CALLBACKS", "AWAITING", "RENDERERS"):
        monkeypatch.setattr(app, name, {})
    monkeypatch.setattr(app, "HANDLER_MODULES", [])
    import hep.bot
    saved = {name: sys.modules.get(name) for name in MODULES}
    for name in MODULES:
        sys.modules.pop(name, None)
    import hep.bot.dialog      # noqa: F401
    import hep.bot.executor    # noqa: F401
    import hep.bot.notify      # noqa: F401
    yield
    for name, module in saved.items():            # вернуть то, что было до теста (другие тесты могли уже зарегистрировать обработчики)
        short = name.rsplit(".", 1)[1]
        if module is None:
            sys.modules.pop(name, None)
            if hasattr(hep.bot, short):
                delattr(hep.bot, short)
        else:
            sys.modules[name] = module
            setattr(hep.bot, short, module)


@pytest.fixture
def notify():
    import hep.bot.notify as module
    return module


@pytest.fixture
def executor_mod():
    import hep.bot.executor as module
    return module


@pytest.fixture
def env(conn, cfg, frozen_clock, monkeypatch):
    monkeypatch.setenv("HEP_DISPATCHERS", "disp")
    monkeypatch.setenv("HEP_MANDATE", MND)
    templates.load_starters(conn)
    store.doc_put(conn, "mandate", MND, {
        "id": MND, "principal": {"id": "demo", "name": "Демо-принципал HaaT", "kind": "individual", "telegram": None},
        "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
        "status": "active", "ledger": {"reserved": 0, "spent": 0}})
    with store.tx(conn):
        haatpay.mint(conn, "principal:demo", 10000, "старт")
    for chat, name in ((1, "Аня"), (2, "Боря")):
        executors.register_executor(conn, chat_id=chat, username=f"user{chat}", name=name)
        executors.set_skills(conn, f"tg{chat}", ["dev.review"])            # R5: прямое заполнение базы
    executors.register_executor(conn, chat_id=3, username="user3", name="Вера")     # без навыков
    return conn


@pytest.fixture
def adapter():
    return FakeAdapter()


@pytest.fixture
def bot(env, adapter, cfg):
    return app.Bot(adapter, cfg, env)


def make(conn, cfg, key="k1", template=RM, input=None, **kw):
    if input is None:
        input = RM_INPUT if template == RM else WALK_INPUT
    return human(conn, agent_id="agent-1", template=template, input=input, idempotency_key=key, cfg=cfg, **kw)["task_id"]


def push_press(bot, adapter, chat, data, message_id=0):
    adapter.push_button(chat, data, message_id=message_id, username=f"user{chat}")
    bot.step(0)


def say(bot, adapter, chat, text):
    adapter.push_text(chat, text, username=f"user{chat}")
    bot.step(0)


def pending_count(conn):
    return conn.execute("SELECT COUNT(*) FROM event_delivery WHERE delivered_at IS NULL").fetchone()[0]


def all_text(adapter, chat):
    return "\n".join(adapter.texts(chat))


def offer_message(adapter, chat):
    return next(m for m in adapter.outbox if m["chat_id"] == chat and m["buttons"])


class FailingAdapter(FakeAdapter):
    """send падает заданным исключением, пока список `errors` не пуст (по одному на вызов)."""

    def __init__(self, errors):
        super().__init__()
        self.errors = list(errors)
        self.calls = 0

    def send(self, chat_id, text, buttons=None):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return super().send(chat_id, text, buttons)


# --- предложение --------------------------------------------------------------------------------------------

def test_offer_contains_required_parts(env, bot, adapter, cfg):
    tid = make(env, cfg, template=WALK)
    bot.step(0)
    msg = offer_message(adapter, 1)
    text = msg["text"]
    assert text.startswith("🧭 Прогулка: Порт Батуми, Грузия")
    assert "ИИ-агент" in text and "Демо-принципал HaaT" in text
    assert "Награда: 100 ħ (на кошелёк 90 ħ после комиссии)" in text
    assert "Прогуляйтесь: Порт Батуми, Грузия" in text                       # brief (rendered)
    task = _task.load(env, tid)
    assert f"Взять до: {clock.fmt_local(clock.parse_iso(task['accept_by']), cfg.tz)}" in text
    assert "Нельзя: " in text and "съёмка людей крупным планом без согласия" in text
    assert [d for _, d in adapter.buttons(1)] == [f"take:{tid}", f"hide:{tid}"]
    assert [t for t, _ in adapter.buttons(1)] == ["✅ Взять", "🙈 Скрыть"]


def test_offer_review_merge_net(env, bot, adapter, cfg):
    make(env, cfg)
    bot.step(0)
    text = offer_message(adapter, 1)["text"]
    assert "на кошелёк 18 ħ после комиссии" in text and "ИИ-агент" in text and "Демо-принципал HaaT" in text


def test_offer_only_to_eligible_executors(env, bot, adapter, cfg):
    make(env, cfg)
    bot.step(0)
    assert adapter.texts(1) and adapter.texts(2)
    assert adapter.texts(3) == []                    # нет навыка dev.review


def test_offer_with_route_to_goes_to_addressee_only(env, bot, adapter, cfg):
    make(env, cfg, route_to="@user2")
    bot.step(0)
    assert adapter.texts(1) == [] and adapter.texts(2)


def test_offer_text_marks(env, cfg, executor_mod):
    tid = make(env, cfg)
    view = core.executor_view(env, tid)
    base = executor_mod.offer_text(env, view, cfg)
    assert "🧪" not in base and "🔁" not in base
    with store.tx(env):
        templates.set_status(env, "hep.dev/review_merge", "0.0.1", status="draft")
    view = core.executor_view(env, tid)                  # M1: пометки — из самого вида (is_draft, draft_to_dispatcher)
    assert "🧪 новый тип задания" in executor_mod.offer_text(env, view, cfg)
    disp = executor_mod.offer_text(env, view, cfg, for_dispatcher=True)
    assert "🧪 новый тип задания" in disp and "одобряете" not in disp     # черновик не адресован диспетчеру
    view["draft_to_dispatcher"] = True
    disp = executor_mod.offer_text(env, view, cfg, for_dispatcher=True)
    assert "🧪 Взяв задание, вы одобряете черновик" in disp and "новый тип" not in disp
    assert "одобряете" not in executor_mod.offer_text(env, view, cfg)
    view["parent_task"] = "tsk_parent0001"
    assert "🔁 продолжение задания tsk_parent0001" in executor_mod.offer_text(env, view, cfg)


def test_offer_routed_marker_under_title(env, cfg, executor_mod):
    """R78: адресное предложение — «📌 Предложено лично вам» сразу под заголовком; без route_to пометки нет."""
    plain = executor_mod.offer_text(env, core.executor_view(env, make(env, cfg)), cfg)
    assert "📌" not in plain
    tid = make(env, cfg, key="routed-marker", route_to="@user2")
    view = core.executor_view(env, tid)
    assert view["is_routed"] is True
    lines = executor_mod.offer_text(env, view, cfg).splitlines()
    assert lines[0].startswith("🧭 ") and lines[1] == "📌 Предложено лично вам"
    view["parent_task"] = "tsk_parent0001"
    view["is_draft"] = True
    lines = executor_mod.offer_text(env, view, cfg).splitlines()
    assert lines[1] == "📌 Предложено лично вам" and lines[2] == "🧪 новый тип задания"


def test_routed_offer_sent_with_marker(env, bot, adapter, cfg):
    make(env, cfg, route_to="@user2")
    bot.step(0)
    assert offer_message(adapter, 2)["text"].splitlines()[1] == "📌 Предложено лично вам"


def test_offer_draft_marker_for_dispatcher_follows_view(env, bot, adapter, cfg):
    """M1 (T48): «вы одобряете черновик» — только на черновике, адресованном диспетчеру (`draft_to_dispatcher`);
    неадресованный черновик диспетчер видит как «новый тип задания», как все."""
    executors.register_executor(env, chat_id=9, username="disp", name="Диспетчер")
    executors.set_skills(env, "tg9", ["dev.review"])
    open_tid = make(env, cfg, key="open")
    routed_tid = make(env, cfg, key="routed", route_to="@disp")
    with store.tx(env):
        templates.set_status(env, "hep.dev/review_merge", "0.0.1", status="draft")
    bot.step(0)
    offers = {d.split(":")[1]: m["text"] for m in adapter.outbox if m["chat_id"] == 9 and m["buttons"]
              for row in m["buttons"] for _, d in row if d.startswith("take:")}
    assert "🧪 новый тип задания" in offers[open_tid] and "одобряете" not in offers[open_tid]
    assert "🧪 Взяв задание, вы одобряете черновик" in offers[routed_tid]
    assert "одобряете" not in all_text(adapter, 1) and "🧪 новый тип задания" in all_text(adapter, 1)


def test_offer_text_truncated_to_telegram_limit(env, cfg, executor_mod):
    tid = make(env, cfg)
    view = core.executor_view(env, tid)
    view["brief"] = "очень длинный текст " * 400
    view["prohibited"] = ["не делать " + "x" * 200] * 5
    text = executor_mod.offer_text(env, view, cfg)
    assert len(text) <= 4096 and "…" in text
    assert "Награда:" in text and "Взять до:" in text          # хвост не обрезан


def test_offer_skipped_if_cancelled_before_delivery(env, bot, adapter, cfg):
    tid = make(env, cfg)
    core.cancel_task(env, agent_id="agent-1", task_id=tid, reason="не нужно")
    bot.step(0)
    assert adapter.outbox == [] and pending_count(env) == 0


def test_offer_not_sent_to_busy_executor(env, bot, adapter, cfg):
    first = make(env, cfg, key="k1", route_to="@user1")
    core.take(env, executor_id="tg1", task_id=first, cfg=cfg)
    make(env, cfg, key="k2")                                      # tg1 занят уже при создании
    bot.step(0)
    assert adapter.texts(1) == [] and adapter.texts(2)


# --- «Взять» -------------------------------------------------------------------------------------------------

def test_take_starts_dialog(env, bot, adapter, cfg):
    tid = make(env, cfg)
    bot.step(0)
    msg = offer_message(adapter, 1)
    push_press(bot, adapter, 1, f"take:{tid}", message_id=msg["message_id"])
    task = _task.load(env, tid)
    assert task["state"] == "accepted" and task["executor_id"] == "tg1"
    assert (1, msg["message_id"]) in adapter.cleared
    dlg = store.doc_get(env, "dialog", "tg1")
    assert dlg["task_id"] == tid and dlg["phase"] == "slots"
    assert "Ваше решение по MR?" in all_text(adapter, 1)           # первый слот показан
    assert adapter.answers[-1][1] is None


def test_take_race_second_sees_unavailable(env, bot, adapter, cfg):
    tid = make(env, cfg)
    bot.step(0)
    adapter.push_button(1, f"take:{tid}", message_id=1, username="user1")
    adapter.push_button(2, f"take:{tid}", message_id=2, username="user2")
    bot.step(0)
    assert _task.load(env, tid)["executor_id"] == "tg1"
    assert store.doc_get(env, "dialog", "tg1")["task_id"] == tid
    assert store.doc_get(env, "dialog", "tg2") is None
    assert adapter.last(2)["text"] == "Задание уже недоступно"
    assert "Ваше решение" not in all_text(adapter, 2)
    assert sum(1 for h in _task.load(env, tid)["history"] if h["state"] == "accepted") == 1


def test_stale_offer_after_cancel(env, bot, adapter, cfg):
    tid = make(env, cfg)
    bot.step(0)
    msg = offer_message(adapter, 1)
    core.cancel_task(env, agent_id="agent-1", task_id=tid, reason="не нужно")
    bot.step(0)                                                    # предложение было доставлено: отмена придёт (R40)
    cancel_text = adapter.last(1)["text"]
    assert cancel_text.startswith("⛔") and "отмен" in cancel_text
    assert env.execute("SELECT COUNT(*) FROM event_delivery d JOIN events e ON e.id = d.event_id "
                       "WHERE e.kind = 'task.cancelled' AND d.recipient = 'tg1'").fetchone()[0] == 1
    push_press(bot, adapter, 1, f"take:{tid}", message_id=msg["message_id"])
    assert adapter.last(1)["text"] == "Задание уже недоступно"
    assert (1, msg["message_id"]) in adapter.cleared
    assert _task.load(env, tid)["state"] == "cancelled"


def test_take_unknown_task(env, bot, adapter):
    push_press(bot, adapter, 1, "take:tsk_nope000000")
    assert adapter.last(1)["text"] == "Задание уже недоступно"


def test_replayed_take_from_ineligible_user(env, bot, adapter, cfg):
    tid = make(env, cfg)
    push_press(bot, adapter, 3, f"take:{tid}", message_id=5)       # нет навыка dev.review
    text = adapter.last(3)["text"]
    assert "навык" in text or "недоступно" in text
    assert "Ревью и мерж" not in text and RM_INPUT["mr_url"] not in all_text(adapter, 3)
    task = _task.load(env, tid)
    assert task["state"] == "offered" and task["executor_id"] is None
    assert store.doc_get(env, "dialog", "tg3") is None


def test_replayed_take_when_routed_to_someone_else(env, bot, adapter, cfg):
    tid = make(env, cfg, route_to="@user2")
    push_press(bot, adapter, 1, f"take:{tid}")
    assert RM_INPUT["mr_url"] not in all_text(adapter, 1)
    assert _task.load(env, tid)["state"] == "offered"


def test_take_while_busy(env, bot, adapter, cfg):
    first = make(env, cfg, key="k1", route_to="@user1")
    core.take(env, executor_id="tg1", task_id=first, cfg=cfg)
    second = make(env, cfg, key="k2")
    bot.step(0)
    msg = offer_message(adapter, 2)
    adapter.push_button(1, f"take:{second}", message_id=99, username="user1")
    bot.step(0)
    assert adapter.last(1)["text"] == "Сначала сдайте текущее задание или откажитесь от него: /my"
    assert _task.load(env, second)["state"] == "offered"
    assert (1, 99) not in adapter.cleared                           # кнопка остаётся: возьмёт позже
    assert msg


def test_double_press_by_owner_resumes_dialog(env, bot, adapter, cfg):
    tid = make(env, cfg)
    bot.step(0)
    push_press(bot, adapter, 1, f"take:{tid}")
    push_press(bot, adapter, 1, f"take:{tid}")
    assert "недоступно" not in all_text(adapter, 1)
    assert adapter.last(1)["text"].count("Ваше решение по MR?") == 1
    assert _task.load(env, tid)["state"] == "accepted"


def test_malformed_take_data(env, bot, adapter):
    push_press(bot, adapter, 1, "take:")
    push_press(bot, adapter, 1, "take")
    assert adapter.last(1)["text"] == "Задание уже недоступно"


def test_hide_clears_buttons(env, bot, adapter, cfg):
    tid = make(env, cfg)
    bot.step(0)
    msg = offer_message(adapter, 1)
    push_press(bot, adapter, 1, f"hide:{tid}", message_id=msg["message_id"])
    assert adapter.last(1)["text"] == "Скрыто"
    assert (1, msg["message_id"]) in adapter.cleared


# --- /start, /help ---------------------------------------------------------------------------------------------

def test_start_greets_and_lists_available_tasks(env, bot, adapter, cfg):
    tid = make(env, cfg)
    bot.step(0)                                                    # предложение уже получено
    adapter.outbox.clear()
    say(bot, adapter, 1, "/start")
    texts = adapter.texts(1)
    assert "HaaT" in texts[0] and "ИИ-агент" in texts[0] and "не деньги" in texts[0]
    assert any(d == f"take:{tid}" for _, d in adapter.buttons(1))
    adapter.outbox.clear()
    say(bot, adapter, 3, "/start")                                 # без навыков: заданий нет
    assert "HaaT" in adapter.texts(3)[0]
    assert not adapter.buttons(3)


def test_help_has_no_task_list(env, bot, adapter, cfg):
    make(env, cfg)
    bot.step(0)                                                    # предложение уже получено
    adapter.outbox.clear()
    say(bot, adapter, 1, "/help")
    assert len(adapter.texts(1)) == 1 and "не деньги" in adapter.texts(1)[0]
    assert not adapter.buttons(1)


# --- события после выполнения ---------------------------------------------------------------------------------------

def submit_review_merge(env, tid, cfg):
    core.submit(env, executor_id="tg1", task_id=tid, result={"decision": "merged", "merge_url": "https://git.example/m/1"},
                cfg=cfg)


def test_settled_message_and_no_double_delivery(env, bot, adapter, cfg):
    tid = make(env, cfg, route_to="@user1")
    bot.step(0)
    core.take(env, executor_id="tg1", task_id=tid, cfg=cfg)
    submit_review_merge(env, tid, cfg)
    adapter.outbox.clear()
    core.review_task(env, task_id=tid, decision="accept", actor_id="agent-1", cfg=cfg)
    bot.step(0)
    msgs = [t for t in adapter.texts(1) if "принято" in t]
    assert msgs == ["✅ „Повтор заказа из истории“ принято! +18 ħ на кошелёк."]
    assert len(adapter.outbox) == 1
    assert pending_count(env) == 0
    bot.step(0)                                                    # тот же бот: ничего нового
    assert len(adapter.outbox) == 1
    adapter.outbox.clear()
    again = app.Bot(adapter, cfg, store.connect(cfg.db_path))      # перезапуск на той же базе
    again.step(0)
    assert adapter.outbox == []


def test_cancelled_message(env, bot, adapter, cfg):
    tid = make(env, cfg, route_to="@user1")
    core.take(env, executor_id="tg1", task_id=tid, cfg=cfg)
    adapter.outbox.clear()
    core.cancel_task(env, agent_id="agent-1", task_id=tid, reason="больше не нужно")
    bot.step(0)
    assert adapter.texts(1) == ["⛔ „Повтор заказа из истории“ — отменено агентом: больше не нужно"]


def test_event_without_renderer_is_skipped_not_retried(env, bot, adapter, caplog):
    with store.tx(env):
        eid = store.event_insert(env, "task.pending", None, {}, ["tg1"])
    with caplog.at_level(logging.INFO, logger="hep.bot"):
        bot.step(0)
    assert adapter.outbox == [] and pending_count(env) == 0
    assert any("task.pending" in r.getMessage() for r in caplog.records)
    row = env.execute("SELECT delivered_at FROM event_delivery WHERE event_id = ?", (eid,)).fetchone()
    assert row["delivered_at"] is not None


def test_deliver_pending_returns_number_sent(env, bot, adapter, cfg, notify):
    make(env, cfg)
    assert notify.deliver_pending(bot) == 2                        # tg1 и tg2
    assert notify.deliver_pending(bot) == 0


def test_cancelled_text_is_truncated(env, cfg, notify):
    tid = make(env, cfg, route_to="@user1")
    core.take(env, executor_id="tg1", task_id=tid, cfg=cfg)
    with store.tx(env):
        eid = store.event_insert(env, "task.cancelled", tid, {"reason": "я" * 6000}, ["tg1"])
    renderer = app.RENDERERS["task.cancelled"]
    event = next(d for d in store.pending_deliveries(env) if d["event_id"] == eid)
    ctx = notify._delivery_ctx(app.Bot(FakeAdapter(), cfg, env), "tg1", 1)
    (text, buttons, photos), = renderer(env, cfg, event, "tg1", ctx)
    assert len(text) <= 4096 and text.endswith("…")


# --- надёжность доставки ----------------------------------------------------------------------------------------------

def test_failure_keeps_delivery_pending_then_retries(env, cfg):
    adapter = FailingAdapter([TelegramNetworkError("сеть недоступна")])
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg, route_to="@user1")
    bot.step(0)
    assert adapter.outbox == [] and pending_count(env) == 1
    bot.step(0)
    assert len(adapter.texts(1)) == 1 and pending_count(env) == 0
    bot.step(0)
    assert len(adapter.texts(1)) == 1                              # не дублируется


def test_rate_limit_and_server_errors_are_retried(env, cfg):
    adapter = FailingAdapter([TelegramError("Too Many Requests", 429, 3), TelegramError("Bad Gateway", 502)])
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg, route_to="@user1")
    bot.step(0)
    bot.step(0)
    assert pending_count(env) == 1
    bot.step(0)
    assert len(adapter.texts(1)) == 1 and pending_count(env) == 0


@pytest.mark.parametrize("code,desc", [(403, "Forbidden: bot was blocked by the user"),
                                       (400, "Bad Request: chat not found")])
def test_permanent_error_not_retried_forever(env, cfg, caplog, code, desc):
    adapter = FailingAdapter([TelegramError(desc, code)] * 10)
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg, route_to="@user1")
    with caplog.at_level(logging.INFO, logger="hep.bot"):
        bot.step(0)
        calls = adapter.calls
        bot.step(0)
        bot.step(0)
    assert calls == 1 and adapter.calls == 1                       # после постоянной ошибки больше не пытаемся
    assert pending_count(env) == 0
    assert adapter.outbox == []
    assert any("tg1" in r.getMessage() and desc in r.getMessage() for r in caplog.records)


def test_permanent_error_does_not_block_other_recipients(env, cfg):
    adapter = FailingAdapter([TelegramError("Forbidden: bot was blocked by the user", 403)])
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg)                                                 # tg1 и tg2
    bot.step(0)
    assert adapter.texts(1) == [] and adapter.texts(2)
    assert pending_count(env) == 0


def test_unauthorized_does_not_mass_skip(env, cfg):
    """401 (плохой токен) — не вина получателя: доставки остаются в очереди."""
    adapter = FailingAdapter([TelegramError("Unauthorized", 401)] * 5)
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg)
    bot.step(0)
    assert pending_count(env) == 2


def test_restart_between_event_insert_and_delivery(env, cfg):
    tid = make(env, cfg, route_to="@user1")                        # событие записано, бота ещё нет
    assert pending_count(env) == 1
    adapter = FakeAdapter()
    first = app.Bot(adapter, cfg, store.connect(cfg.db_path))
    first.step(0)
    assert len(adapter.texts(1)) == 1
    adapter2 = FakeAdapter()
    second = app.Bot(adapter2, cfg, store.connect(cfg.db_path))    # «перезапуск»
    second.step(0)
    assert adapter2.outbox == [] and tid


def test_restart_before_delivery_delivers_once(env, cfg):
    make(env, cfg, route_to="@user1")
    adapter = FakeAdapter()
    bot = app.Bot(adapter, cfg, store.connect(cfg.db_path))        # новый процесс: доставка идёт из базы
    bot.step(0)
    assert len(adapter.texts(1)) == 1 and pending_count(env) == 0


def test_bad_recipient_is_skipped(env, bot, adapter, caplog):
    with store.tx(env):
        store.event_insert(env, "task.cancelled", None, {"reason": "x"}, ["not-a-chat"])
    with caplog.at_level(logging.INFO, logger="hep.bot"):
        bot.step(0)
    assert adapter.outbox == [] and pending_count(env) == 0


def test_token_not_logged_on_failure(env, cfg, caplog):
    cfg2 = dataclasses.replace(cfg, tg_token=TOKEN)
    adapter = FailingAdapter([TelegramError(f"oops {TOKEN}", 403)])
    bot = app.Bot(adapter, cfg2, env)
    make(env, cfg, route_to="@user1")
    with caplog.at_level(logging.DEBUG, logger="hep.bot"):
        bot.step(0)
    assert TOKEN not in caplog.text


# --- ctx для рендерера (R21) -------------------------------------------------------------------------------------------

def test_renderer_receives_working_ctx(env, bot, adapter, notify, cfg):
    seen = []

    @app.renderer("test.ctx")
    def render(conn, cfg_, event, recipient, ctx):
        seen.append((recipient, ctx))
        ctx.reply("через ctx")
        return [("из рендерера", None, [])]

    with store.tx(env):
        store.event_insert(env, "test.ctx", None, {}, ["tg2"])
    assert notify.deliver_pending(bot) == 1
    (recipient, ctx), = seen
    assert recipient == "tg2" and ctx.conn is env and ctx.cfg is cfg and ctx.adapter is adapter
    assert ctx.executor["id"] == "tg2" and ctx.executor["name"] == "Боря"
    assert ctx.is_dispatcher is False and ctx.ev.chat_id == 2
    assert adapter.texts(2) == ["через ctx", "из рендерера"] and adapter.texts(1) == []


def test_ctx_is_dispatcher_and_unregistered_recipient(env, bot, adapter, notify):
    executors.register_executor(env, chat_id=7, username="disp", name="Диспетчер")
    seen = {}

    @app.renderer("test.ctx")
    def render(conn, cfg_, event, recipient, ctx):
        seen[recipient] = ctx
        return []

    with store.tx(env):
        store.event_insert(env, "test.ctx", None, {}, ["tg7", "tg99"])
    notify.deliver_pending(bot)
    assert seen["tg7"].is_dispatcher is True
    assert seen["tg99"].executor["id"] == "tg99" and seen["tg99"].is_dispatcher is False
    assert seen["tg99"].ev.chat_id == 99
    assert pending_count(env) == 0


def test_ctx_dispatcher_by_username_not_by_chat_handle_collision(env, bot, adapter, notify):
    """R10: ник «tg7» не делает человека диспетчером чата 7 и наоборот."""
    executors.register_executor(env, chat_id=8, username="tg7", name="Хитрый")
    seen = {}

    @app.renderer("test.ctx")
    def render(conn, cfg_, event, recipient, ctx):
        seen[recipient] = ctx.is_dispatcher
        return []

    with store.tx(env):
        store.event_insert(env, "test.ctx", None, {}, ["tg8"])
    notify.deliver_pending(bot)
    assert seen == {"tg8": False}


# --- «ядовитые» доставки (M1) ---------------------------------------------------------------------------------------------

def test_poison_renderer_closed_after_five_attempts(env, bot, adapter, notify, caplog):
    calls = []

    @app.renderer("test.poison")
    def render(conn, cfg_, event, recipient, ctx):
        calls.append(event["event_id"])
        raise RuntimeError("баг рендерера")

    with store.tx(env):
        store.event_insert(env, "test.poison", None, {}, ["tg1"])
        store.event_insert(env, "task.cancelled", None, {"reason": "после яда"}, ["tg1"])
    with caplog.at_level(logging.INFO, logger="hep.bot"):
        for _ in range(4):
            bot.step(0)
        assert pending_count(env) == 1 and len(calls) == 4         # яд ещё в очереди
        bot.step(0)
    assert len(calls) == 5 and pending_count(env) == 0
    assert any("доставка закрыта" in r.getMessage() and "test.poison" in r.getMessage() for r in caplog.records)
    bot.step(0)
    assert len(calls) == 5                                         # больше не вызывается
    assert any("отменено агентом: после яда" in t for t in adapter.texts(1))   # следующая строка доставлена


def test_poison_rows_do_not_starve_window(env, bot, adapter, notify):
    @app.renderer("test.poison")
    def render(conn, cfg_, event, recipient, ctx):
        raise RuntimeError("баг")

    with store.tx(env):
        for _ in range(101):
            store.event_insert(env, "test.poison", None, {}, ["tg1"])
        store.event_insert(env, "task.cancelled", None, {"reason": "дошло"}, ["tg1"])
    for _ in range(12):
        bot.step(0)
    assert any("дошло" in t for t in adapter.texts(1))
    assert pending_count(env) == 0


def test_send_failure_not_from_telegram_is_capped(env, cfg):
    class Broken(FakeAdapter):
        def send(self, chat_id, text, buttons=None):
            raise ValueError("callback_data слишком длинная")

    adapter = Broken()
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg, route_to="@user1")
    for _ in range(4):
        bot.step(0)
    assert pending_count(env) == 1
    bot.step(0)
    assert pending_count(env) == 0


def test_transient_telegram_errors_are_not_counted(env, cfg):
    adapter = FailingAdapter([TelegramNetworkError("сеть")] * 8)
    bot = app.Bot(adapter, cfg, env)
    make(env, cfg, route_to="@user1")
    for _ in range(8):
        bot.step(0)
    assert pending_count(env) == 1 and adapter.outbox == []
    bot.step(0)
    assert len(adapter.texts(1)) == 1 and pending_count(env) == 0


def test_success_resets_failure_counter(env, bot, adapter, notify):
    state = {"n": 0}

    @app.renderer("test.flaky")
    def render(conn, cfg_, event, recipient, ctx):
        state["n"] += 1
        if state["n"] <= 4:
            raise RuntimeError("временный баг")
        return [("наконец", None, [])]

    with store.tx(env):
        store.event_insert(env, "test.flaky", None, {}, ["tg1"])
    for _ in range(5):
        bot.step(0)
    assert adapter.texts(1) == ["наконец"] and pending_count(env) == 0
    assert bot._delivery_failures == {}
