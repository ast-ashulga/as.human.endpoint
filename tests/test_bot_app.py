"""T10: цикл бота, маршрутизатор, контекст, ожидание текста (FakeAdapter, обработчики из теста)."""
import logging
import sys

import pytest

from hep import store
from hep.bot import app
from hep.bot.adapter import FakeAdapter
from hep.bot.telegram import TelegramError
from hep.config import Config


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """Чистые реестры (обработчики из теста), без реальных модулей-обработчиков и без T12-заглушки."""
    for name in ("COMMANDS", "CALLBACKS", "AWAITING", "RENDERERS"):
        monkeypatch.setattr(app, name, {})
    monkeypatch.setattr(app, "HANDLER_MODULES", [])
    import hep.bot.notify as notify
    monkeypatch.setattr(notify, "deliver_pending", lambda bot: 0)       # R1: до T12 это заглушка


@pytest.fixture
def dialog_calls(monkeypatch):
    import hep.bot.dialog as dialog
    calls = []
    monkeypatch.setattr(dialog, "on_input", lambda ctx: calls.append(ctx))
    return calls


@pytest.fixture
def adapter():
    return FakeAdapter()


@pytest.fixture
def bot(adapter, cfg, conn):
    return app.Bot(adapter, cfg, conn)


def texts(adapter, chat_id):
    return adapter.texts(chat_id)


# --- регистрация -----------------------------------------------------------------------------

def test_first_message_registers_executor(bot, adapter, conn, dialog_calls):
    adapter.push_text(111, "привет", username="Ann", name="Анна К")
    bot.step(0)
    ex = store.doc_get(conn, "executor", "tg111")
    assert ex["username"] == "Ann" and ex["name"] == "Анна К" and ex["chat_id"] == 111
    assert len(dialog_calls) == 1
    ctx = dialog_calls[0]
    assert ctx.executor["id"] == "tg111" and ctx.is_dispatcher is False and ctx.ev.text == "привет"
    # повторное сообщение обновляет имя, не создаёт дубль
    adapter.push_text(111, "ещё", username="Ann2", name="Анна")
    bot.step(0)
    assert store.doc_get(conn, "executor", "tg111")["username"] == "Ann2"
    assert len(store.doc_list(conn, "executor")) == 1


def test_non_text_events_go_to_dialog(bot, adapter, dialog_calls):
    adapter.push_location(5, 1.0, 2.0)
    adapter.push_photo(5, "f1", b"x")
    bot.step(0)
    assert len(dialog_calls) == 2


# --- команды и роли ----------------------------------------------------------------------------

def test_command_routing_and_roles(bot, adapter, conn, cfg, dialog_calls):
    seen = []

    @app.command("x")
    def x(ctx):
        seen.append(("x", ctx.executor["id"]))
        ctx.reply("икс")

    @app.command("d", role="dispatcher")
    def d(ctx):
        seen.append(("d", ctx.executor["id"]))

    @app.command("p", role="principal")
    def p(ctx):
        seen.append(("p", ctx.executor["id"]))

    store.doc_put(conn, "mandate", "mnd_t", {"id": "mnd_t", "principal": {"id": "t", "telegram": "@Boss"}})

    adapter.push_text(1, "/x", username="u1")
    adapter.push_text(1, "/X@HaatBot аргумент", username="u1")       # регистр и @bot отбрасываются
    adapter.push_text(1, "/d", username="u1")                         # не диспетчер
    adapter.push_text(1, "/p", username="u1")                         # не принципал
    adapter.push_text(2, "/d", username="disp")                       # диспетчер из cfg
    adapter.push_text(3, "/p", username="boss")                       # принципал мандата (без учёта регистра)
    adapter.push_text(1, "/nope")
    bot.step(0)

    assert seen == [("x", "tg1"), ("x", "tg1"), ("d", "tg2"), ("p", "tg3")]
    assert texts(adapter, 1) == ["икс", "икс", "Команда недоступна", "Команда недоступна",
                                 "Не знаю такой команды. /help"]
    assert dialog_calls == []                                          # команды не уходят в диалог


def test_dispatcher_and_principal_namespaces_do_not_collide(bot, adapter, conn, cfg):
    """R10: ник 'tg999' не равен идентификатору чата 999, и наоборот."""
    cfg2 = Config(data_dir=cfg.data_dir, dispatchers=("tg999",))
    adapter2 = FakeAdapter()
    b = app.Bot(adapter2, cfg2, conn)
    seen = []
    app.command("d", role="dispatcher")(lambda ctx: seen.append(ctx.executor["id"]))
    app.command("p", role="principal")(lambda ctx: seen.append("p:" + ctx.executor["id"]))
    store.doc_put(conn, "mandate", "m1", {"id": "m1", "principal": {"telegram": "tg777"}})
    adapter2.push_text(500, "/d", username="tg999")      # ник, похожий на id: не диспетчер
    adapter2.push_text(999, "/d", username="someone")    # настоящий id: диспетчер
    adapter2.push_text(501, "/p", username="tg777")      # ник, похожий на id принципала: не принципал
    adapter2.push_text(777, "/p", username="other")      # настоящий id: принципал
    b.step(0)
    assert seen == ["tg999", "p:tg777"]
    assert texts(adapter2, 500) == ["Команда недоступна"] and texts(adapter2, 501) == ["Команда недоступна"]


def test_is_principal(conn):
    store.doc_put(conn, "mandate", "m1", {"id": "m1", "principal": {"telegram": "@boss"}})
    store.doc_put(conn, "mandate", "m2", {"id": "m2", "principal": {"telegram": None}})
    store.doc_put(conn, "mandate", "m3", {"id": "m3"})
    assert app.is_principal(conn, {"id": "tg1", "username": "Boss"})
    assert not app.is_principal(conn, {"id": "tg1", "username": "boss2"})
    assert not app.is_principal(conn, {"id": "tg1", "username": None})


def test_command_args_helper():
    assert app.command_args("/grant @u dev.qa") == "@u dev.qa"
    assert app.command_args("/grant@Bot  x ") == "x"
    assert app.command_args("/grant") == ""


# --- кнопки ----------------------------------------------------------------------------------

def test_callback_routing_and_unknown_prefix(bot, adapter, dialog_calls):
    got = []
    app.callback("zz")(lambda ctx: got.append(ctx.ev.data))
    adapter.push_button(1, "zz:tsk_1:2", callback_id="c1")
    adapter.push_button(1, "old:tsk_1", callback_id="c2")
    adapter.push_button(1, "zz", callback_id="c3")          # префикс без данных
    bot.step(0)
    assert got == ["zz:tsk_1:2", "zz"]
    assert adapter.answers == [("c1", None), ("c2", "Кнопка устарела"), ("c3", None)]
    assert dialog_calls == []


def test_callback_exception_still_answers_button(bot, adapter):
    def boom(ctx):
        raise RuntimeError("x")
    app.callback("zz")(boom)
    adapter.push_button(1, "zz:1", callback_id="c1")
    bot.step(0)
    assert adapter.answers == [("c1", None)]
    assert texts(adapter, 1) == ["Что-то пошло не так, попробуйте ещё раз"]


# --- ожидание текста -----------------------------------------------------------------------------

def test_expect_text_survives_restart(adapter, cfg, conn, dialog_calls):
    got = []
    app.awaiting("name")(lambda ctx, payload: got.append((ctx.ev.text, payload)))
    app.command("ask")(lambda ctx: ctx.expect_text("name", {"task": "tsk_1", "n": 2}))
    bot1 = app.Bot(adapter, cfg, conn)
    adapter.push_text(7, "/ask")
    bot1.step(0)
    assert store.doc_get(conn, "dialog", "tg7")["await"] == {"kind": "name", "payload": {"task": "tsk_1", "n": 2}}
    conn.close()

    conn2 = store.connect(cfg.db_path)                  # «рестарт»: новый Bot, новое соединение, та же база
    bot2 = app.Bot(adapter, cfg, conn2)
    adapter.push_text(7, "Вася")
    bot2.step(0)
    assert got == [("Вася", {"task": "tsk_1", "n": 2})]
    assert dialog_calls == []
    assert store.doc_get(conn2, "dialog", "tg7")["await"] is None
    adapter.push_text(7, "ещё")                         # ожидание снято: дальше обычный диалог
    bot2.step(0)
    assert got == [("Вася", {"task": "tsk_1", "n": 2})] and len(dialog_calls) == 1
    conn2.close()


def test_expect_text_keeps_existing_dialog_fields(bot, adapter, conn):
    store.doc_put(conn, "dialog", "tg7", {"task_id": "tsk_9", "phase": "slots", "index": 1, "answers": {"a": 1},
                                          "scratch": {}, "await": None})
    app.command("ask")(lambda ctx: ctx.expect_text("k", {}))
    adapter.push_text(7, "/ask")
    bot.step(0)
    d = store.doc_get(conn, "dialog", "tg7")
    assert d["task_id"] == "tsk_9" and d["answers"] == {"a": 1} and d["await"] == {"kind": "k", "payload": {}}


def test_awaiting_ignores_non_text_and_command_drops_it(bot, adapter, conn, dialog_calls):
    got = []
    app.awaiting("k")(lambda ctx, payload: got.append(ctx.ev.text))
    app.command("c")(lambda ctx: got.append("cmd"))
    app.command("ask")(lambda ctx: ctx.expect_text("k", {}))
    adapter.push_text(1, "/ask")
    adapter.push_photo(1, "f1", b"x")                   # не текст: в диалог, ожидание остаётся
    adapter.push_text(1, "ответ")
    bot.step(0)
    assert got == ["ответ"] and len(dialog_calls) == 1
    adapter.push_text(1, "/ask")
    adapter.push_text(1, "/c")                          # R57: любая команда сбрасывает ожидание
    adapter.push_text(1, "просто текст")                # ожидания нет: в диалог
    bot.step(0)
    assert got == ["ответ", "cmd"] and len(dialog_calls) == 2
    assert store.doc_get(conn, "dialog", "tg1")["await"] is None


def test_drop_wait_matches_kind_and_task(bot, adapter, conn):
    from hep.bot.adapter import InText
    ctx = app.Ctx(conn, adapter, bot.cfg, {"id": "tg1"}, False, InText(1, text="x"))
    assert app.drop_wait(ctx) is False                  # ожидания нет
    ctx.expect_text("k", {"task_id": "tsk_1"})
    assert app.drop_wait(ctx, "other") is False
    assert app.drop_wait(ctx, "k", "tsk_2") is False
    assert store.doc_get(conn, "dialog", "tg1")["await"]["kind"] == "k"
    assert app.drop_wait(ctx, "k", "tsk_1") is True
    assert store.doc_get(conn, "dialog", "tg1")["await"] is None
    assert app.drop_wait(ctx) is False


def test_wait_expired_uses_until(frozen_clock):
    from datetime import timedelta
    payload = {"until": app.wait_until()}
    assert app.wait_expired(payload) is False
    frozen_clock.advance(timedelta(minutes=9, seconds=59))
    assert app.wait_expired(payload) is False
    frozen_clock.advance(timedelta(seconds=1))
    assert app.wait_expired(payload) is True
    for broken in (None, {}, {"until": None}, {"until": "кривой"}, {"at": "2026-11-13T09:00:00+00:00"}):
        assert app.wait_expired(broken) is True


def test_awaiting_unknown_kind_is_cleared_and_reported(bot, adapter, conn, dialog_calls):
    app.command("ask")(lambda ctx: ctx.expect_text("gone", {}))
    adapter.push_text(1, "/ask")
    adapter.push_text(1, "текст")
    bot.step(0)
    assert store.doc_get(conn, "dialog", "tg1")["await"] is None
    assert texts(adapter, 1) == ["Что-то пошло не так, попробуйте ещё раз"]
    assert dialog_calls == []


# --- устойчивость ----------------------------------------------------------------------------------

def test_handler_exception_does_not_crash(bot, adapter, conn, capsys, caplog, dialog_calls):
    app.command("boom")(lambda ctx: 1 / 0)
    app.command("ok")(lambda ctx: ctx.reply("жив"))
    adapter.push_text(1, "/boom")
    adapter.push_text(1, "/ok")
    adapter.push_text(2, "/ok")
    with caplog.at_level(logging.ERROR, logger="hep.bot"):
        bot.step(0)
    assert texts(adapter, 1) == ["Что-то пошло не так, попробуйте ещё раз", "жив"]
    assert texts(adapter, 2) == ["жив"]
    assert "ZeroDivisionError" in caplog.text
    assert not conn.in_transaction


def test_error_reply_failure_does_not_crash(bot, adapter, monkeypatch):
    app.command("boom")(lambda ctx: 1 / 0)
    monkeypatch.setattr(adapter, "send", lambda *a, **k: (_ for _ in ()).throw(TelegramError("Forbidden", 403)))
    adapter.push_text(1, "/boom")
    bot.step(0)                                          # не падает


def test_reply_truncates_to_telegram_limit(bot, adapter):
    app.command("big")(lambda ctx: ctx.reply("я" * 5000))
    adapter.push_text(1, "/big")
    bot.step(0)
    text = adapter.last(1)["text"]
    assert len(text) == 4096 and text.endswith("…")


def test_reply_passes_buttons_and_returns_message_id(bot, adapter):
    ids = []
    app.command("b")(lambda ctx: ids.append(ctx.reply("выбор", [[("Да", "zz:1")]])))
    adapter.push_text(1, "/b")
    bot.step(0)
    assert adapter.buttons(1) == [("Да", "zz:1")] and ids == [adapter.last(1)["message_id"]]


def test_long_callback_data_is_rejected_by_adapter_not_crash(bot, adapter):
    app.command("b")(lambda ctx: ctx.reply("x", [[("Да", "z" * 65)]]))
    adapter.push_text(1, "/b")
    bot.step(0)
    assert texts(adapter, 1) == ["Что-то пошло не так, попробуйте ещё раз"]


def test_step_sweeps_then_delivers_after_events(adapter, cfg, conn, monkeypatch):
    order = []
    import hep.bot.notify as notify
    from hep import core
    monkeypatch.setattr(notify, "deliver_pending", lambda b: order.append(("deliver", b)))
    monkeypatch.setattr(core, "sweep", lambda c, cf=None: order.append(("sweep", c, cf)) or 0)
    b = app.Bot(adapter, cfg, conn)
    app.command("x")(lambda ctx: order.append("handler"))
    adapter.push_text(1, "/x")
    b.step(0)
    assert order == ["handler", ("sweep", conn, cfg), ("deliver", b)]
    order.clear()
    b.step(0)                                            # без входящих таймеры и доставка всё равно работают
    assert [o[0] for o in order] == ["sweep", "deliver"]


def test_step_does_not_swallow_deliver_not_implemented(adapter, cfg, conn, monkeypatch):
    import hep.bot.notify as notify
    monkeypatch.setattr(notify, "deliver_pending", lambda b: (_ for _ in ()).throw(NotImplementedError()))
    b = app.Bot(adapter, cfg, conn)
    with pytest.raises(NotImplementedError):
        b.step(0)


# --- регистрация обработчиков ------------------------------------------------------------------------

def test_duplicate_registration_raises():
    app.command("a")(lambda ctx: None)
    with pytest.raises(ValueError):
        app.command("a")(lambda ctx: None)
    app.callback("p")(lambda ctx: None)
    with pytest.raises(ValueError):
        app.callback("p")(lambda ctx: None)
    app.awaiting("k")(lambda ctx, payload: None)
    with pytest.raises(ValueError):
        app.awaiting("k")(lambda ctx, payload: None)
    app.renderer("task.x")(lambda *a: [])
    with pytest.raises(ValueError):
        app.renderer("task.x")(lambda *a: [])


def test_registry_shapes_and_validation():
    def h(ctx): ...
    assert app.command("/Start", role="principal")(h) is h        # '/' и регистр отбрасываются, функция возвращается
    assert app.COMMANDS == {"start": (h, "principal")}
    with pytest.raises(ValueError):
        app.command("y", role="admin")(h)
    app.callback("take")(h)
    app.awaiting("k")(h)
    app.renderer("task.offered")(h)
    assert app.CALLBACKS == {"take": h} and app.AWAITING == {"k": h} and app.RENDERERS == {"task.offered": h}
    with pytest.raises(ValueError):
        app.callback("a:b")(h)                                     # ':' разделитель, в префикс не годится


# --- импорт модулей-обработчиков ---------------------------------------------------------------------------

def _fake_module(monkeypatch, name, body):
    monkeypatch.setitem(sys.modules, name, None)       # чтобы monkeypatch убрал модуль из sys.modules после теста
    del sys.modules[name]
    import importlib.abc
    import importlib.util

    class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path, target=None):
            return importlib.util.spec_from_loader(fullname, self) if fullname == name else None

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            body(module)

    finder = Finder()
    monkeypatch.setattr(sys, "meta_path", [finder] + sys.meta_path)


def test_handler_modules_missing_or_not_implemented_only_warn(adapter, cfg, conn, monkeypatch, caplog):
    def not_impl(module):
        app.command("half")(lambda ctx: None)             # успел зарегистрироваться до падения
        raise NotImplementedError

    _fake_module(monkeypatch, "t10_wip", not_impl)
    monkeypatch.setattr(app, "HANDLER_MODULES", ["t10_missing_module", "t10_wip"])
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        app.Bot(adapter, cfg, conn)
    assert "t10_missing_module" in caplog.text and "t10_wip" in caplog.text
    assert app.COMMANDS == {}                              # частичная регистрация откатана
    app.Bot(adapter, cfg, conn)                            # повторный запуск не даёт «дубль»


@pytest.mark.parametrize("exc", [
    ModuleNotFoundError("No module named 'other_dep'", name="other_dep"),    # handler сам импортирует то, чего нет
    ImportError("cannot import name 'x' from 'y'"),                           # обычная ошибка импорта внутри модуля
])
def test_handler_import_error_inside_module_propagates(adapter, cfg, conn, monkeypatch, exc):
    def broken(module):
        raise exc

    _fake_module(monkeypatch, "t10_broken", broken)
    monkeypatch.setattr(app, "HANDLER_MODULES", ["t10_broken"])
    with pytest.raises(ImportError) as info:
        app.Bot(adapter, cfg, conn)
    assert info.value is exc


def test_handler_missing_parent_package_only_warns(adapter, cfg, conn, monkeypatch, caplog):
    monkeypatch.setattr(app, "HANDLER_MODULES", ["t10_no_such_pkg.handler"])
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        app.Bot(adapter, cfg, conn)
    assert "t10_no_such_pkg.handler" in caplog.text


def test_handler_modules_register_and_conflict_is_fatal(adapter, cfg, conn, monkeypatch):
    _fake_module(monkeypatch, "t10_ok", lambda m: app.command("one")(lambda ctx: None))
    monkeypatch.setattr(app, "HANDLER_MODULES", ["t10_ok"])
    app.Bot(adapter, cfg, conn)
    assert "one" in app.COMMANDS

    _fake_module(monkeypatch, "t10_dup", lambda m: app.command("one")(lambda ctx: None))
    monkeypatch.setattr(app, "HANDLER_MODULES", ["t10_dup"])
    with pytest.raises(ValueError):
        app.Bot(adapter, cfg, conn)                        # конфликт между модулями — не глотаем


def test_bot_opens_own_connection_when_not_given(adapter, cfg):
    b = app.Bot(adapter, cfg)
    assert b.conn.execute("SELECT 1").fetchone()[0] == 1
    assert b.adapter is adapter and b.cfg is cfg
    b.conn.close()


# --- run_forever --------------------------------------------------------------------------------------------

class ScriptedBot(app.Bot):
    """Bot, у которого step идёт по сценарию: исключение → поднимается, None → ок."""

    def __init__(self, script):
        self.script = list(script)
        self.cfg = Config(tg_token="123:SECRET")
        self.steps = 0

    def step(self, poll_timeout=25):
        self.steps += 1
        item = self.script.pop(0)
        if item is not None:
            raise item


def test_run_forever_survives_telegram_errors(monkeypatch, caplog):
    sleeps = []
    monkeypatch.setattr(app.time, "sleep", lambda s: sleeps.append(s))
    b = ScriptedBot([TelegramError("Conflict: terminated by other getUpdates request", 409), None,
                     TelegramError("Bad Gateway", 502), KeyboardInterrupt()])
    with caplog.at_level(logging.ERROR, logger="hep.bot"):
        b.run_forever()                                    # KeyboardInterrupt — тихий выход
    assert b.steps == 4 and len(sleeps) == 2 and all(1 <= s <= 30 for s in sleeps)
    assert "Conflict" in caplog.text


def test_run_forever_does_not_swallow_bugs(monkeypatch):
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    with pytest.raises(NotImplementedError):
        ScriptedBot([NotImplementedError()]).run_forever()


def test_main_without_token_exits_2(monkeypatch, capsys):
    from hep.bot import __main__ as entry
    monkeypatch.setattr(entry, "load_config", lambda: Config(tg_token=None))
    assert entry.main() == 2
    assert "HEP_TG_TOKEN" in capsys.readouterr().err


def test_run_forever_log_never_contains_token(monkeypatch, caplog):
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    b = ScriptedBot([TelegramError("bad url https://api.telegram.org/bot123:SECRET/getUpdates", 404),
                     KeyboardInterrupt()])
    with caplog.at_level(logging.ERROR, logger="hep.bot"):
        b.run_forever()
    assert "123:SECRET" not in caplog.text and "***" in caplog.text


# --- T49: реестр карточек (R76) ------------------------------------------------------------------------------

def test_card_registry_roundtrip_and_forget(bot, adapter, conn, dialog_calls):
    holder = []
    app.command("c")(lambda ctx: holder.append(ctx))
    adapter.push_text(7, "/c")
    bot.step(0)
    ctx = holder[0]
    assert ctx.cards("tsk_1") == []
    ctx.remember_card("tsk_1", "executor", "offer", 11)
    ctx.remember_card("tsk_1", "principal", "submitted", 12, chat_id=99)
    ctx.remember_card("tsk_2", "executor", "offer", 13)
    assert ctx.cards("tsk_1") == [{"chat_id": 7, "message_id": 11, "role": "executor", "kind": "offer"},
                                  {"chat_id": 99, "message_id": 12, "role": "principal", "kind": "submitted"}]
    assert store.doc_get(conn, "cards", "tsk_1") is not None            # хранится в doc('cards', task_id)
    ctx.remember_card("tsk_1", "executor", "offer2", 11)                 # тот же (chat, message) — перезапись
    assert [c["kind"] for c in ctx.cards("tsk_1") if c["message_id"] == 11] == ["offer2"]
    ctx.forget_cards("tsk_1", [(7, 11), (7, 555)])
    assert [c["message_id"] for c in ctx.cards("tsk_1")] == [12]
    assert [c["message_id"] for c in ctx.cards("tsk_2")] == [13]
    ctx.forget_cards("tsk_none", [(7, 1)])                                    # нет документа — не ошибка
    assert not conn.in_transaction


def test_card_registry_survives_bot_restart(adapter, cfg, conn):
    first = app.Bot(adapter, cfg, conn)
    first.remember_card("tsk_9", "dispatcher", "draft", 21, chat_id=5)
    first.conn.close()
    second = app.Bot(FakeAdapter(), cfg)                                 # новая база-соединение на том же файле
    try:
        assert second.cards("tsk_9") == [{"chat_id": 5, "message_id": 21, "role": "dispatcher", "kind": "draft"}]
        second.forget_cards("tsk_9", [{"chat_id": 5, "message_id": 21}])
        assert second.cards("tsk_9") == []
    finally:
        second.conn.close()


def test_forget_cards_matches_chat_and_message_id(bot):
    """R79b: message_id у Telegram свой в каждом чате — убираем только пару (chat_id, message_id)."""
    bot.remember_card("tsk_1", "executor", "offer", 5, chat_id=1)
    bot.remember_card("tsk_1", "principal", "submitted", 5, chat_id=2)
    bot.forget_cards("tsk_1", [(1, 5)])
    assert bot.cards("tsk_1") == [{"chat_id": 2, "message_id": 5, "role": "principal", "kind": "submitted"}]
    bot.forget_cards("tsk_1", [{"chat_id": 3, "message_id": 5}])            # чужой чат — ничего
    assert len(bot.cards("tsk_1")) == 1
    bot.forget_cards("tsk_1", [{"chat_id": 2, "message_id": 5, "role": "x"}])   # словарь карточки тоже годится
    assert bot.cards("tsk_1") == []


# --- T49: баннер, меню команд, getMe (R83) --------------------------------------------------------------------

@pytest.fixture
def seeded(tmp_path):
    from tests.helpers import init_db
    cfg, conn = init_db(tmp_path)
    cfg = Config(**{**cfg.__dict__, "tg_token": "123456:SECRET-token-value"})
    try:
        yield cfg, conn
    finally:
        conn.close()


def test_startup_banner_and_commands(seeded, adapter):
    import io
    cfg, conn = seeded
    adapter.me = {"id": 5, "username": "hep_test_bot", "first_name": "HEP"}
    out = io.StringIO()
    app.Bot(adapter, cfg, conn).startup(out)
    text = out.getvalue()
    assert "@hep_test_bot" in text
    assert str(cfg.db_path) in text
    assert "disp" in text                                                 # диспетчеры
    assert "mnd_demo" in text and "10000" in text                         # мандат и баланс
    n = conn.execute("SELECT COUNT(*) FROM template_version WHERE status = 'verified'").fetchone()[0]
    assert n > 0 and f"· {n} {app._templates_word(n)} ·" in text
    assert [app._templates_word(k) for k in (1, 3, 5, 11, 21, 22, 112)] == \
        ["шаблон", "шаблона", "шаблонов", "шаблонов", "шаблон", "шаблона", "шаблонов"]
    assert "Готов, жду сообщений" in text
    assert "SECRET" not in text and "123456" not in text
    assert "\x1b[" not in text                                            # StringIO — не терминал
    assert [c for c, _ in adapter.commands] == ["tasks", "my", "wallet", "help"]
    assert all(d and any("а" <= ch.lower() <= "я" for ch in d) for _, d in adapter.commands)


def test_startup_banner_color_only_on_tty(seeded, adapter):
    import io

    class Tty(io.StringIO):
        def isatty(self):
            return True
    cfg, conn = seeded
    out = Tty()
    app.Bot(adapter, cfg, conn).startup(out)
    assert "\x1b[" in out.getvalue() and "Готов, жду сообщений" in out.getvalue()


def test_startup_survives_telegram_failures(seeded, adapter, caplog):
    import io
    cfg, conn = seeded

    def boom(*a, **k):
        raise TelegramError("Unauthorized: token 123456:SECRET-token-value", 401)
    adapter.get_me = boom
    adapter.set_commands = boom
    out = io.StringIO()
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        app.Bot(adapter, cfg, conn).startup(out)
    assert "Готов, жду сообщений" in out.getvalue()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2 and not any(r.exc_info for r in warnings)
    assert "SECRET" not in caplog.text and "SECRET" not in out.getvalue()


def test_startup_works_on_empty_database(cfg, conn, adapter):
    import io
    out = io.StringIO()
    app.Bot(adapter, cfg, conn).startup(out)                              # нет init: ни мандата, ни шаблонов
    assert "Готов, жду сообщений" in out.getvalue()


# --- T49: сетевой сбой Telegram — одна строка WARNING (R83) --------------------------------------------------

def test_network_error_in_answer_is_one_line_warning(bot, adapter, caplog, monkeypatch):
    from hep.bot.telegram import TelegramNetworkError
    monkeypatch.setattr(adapter, "answer_button",
                        lambda *a, **k: (_ for _ in ()).throw(TelegramNetworkError("сетевая ошибка: URLError")))
    app.callback("zz")(lambda ctx: None)
    adapter.push_button(1, "zz:1")
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        bot.step(0)
    recs = [r for r in caplog.records if r.name == "hep.bot"]
    assert len(recs) == 1 and recs[0].levelno == logging.WARNING
    assert "Traceback" not in caplog.text and not recs[0].exc_info
    assert "\n" not in recs[0].getMessage()


def test_other_errors_in_answer_keep_traceback(bot, adapter, caplog, monkeypatch):
    monkeypatch.setattr(adapter, "answer_button",
                        lambda *a, **k: (_ for _ in ()).throw(TelegramError("Bad Request: boom", 400)))
    app.callback("zz")(lambda ctx: None)
    adapter.push_button(1, "zz:1")
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        bot.step(0)
    assert "Traceback" in caplog.text


def test_run_forever_network_error_is_one_line_warning(monkeypatch, caplog):
    from hep.bot.telegram import TelegramNetworkError
    sleeps = []
    monkeypatch.setattr(app.time, "sleep", lambda s: sleeps.append(s))
    b = ScriptedBot([TelegramNetworkError("сетевая ошибка: URLError"), None, KeyboardInterrupt()])
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        b.run_forever()
    recs = [r for r in caplog.records if r.name == "hep.bot"]
    assert b.steps == 3 and len(sleeps) == 1
    assert len(recs) == 1 and recs[0].levelno == logging.WARNING and "Traceback" not in caplog.text
    assert "сетевая ошибка" in recs[0].getMessage()


# --- T49: подпись слота (R79a) ---------------------------------------------------------------------------------

@pytest.mark.parametrize("prompt, expected", [
    ("Вы на месте? Отправьте геопозицию кнопкой ниже.", "Вы на месте?"),
    ("Сфотографируйте вход. Кадр целиком.", "Сфотографируйте вход."),
    ("Всё работает! Проверьте.", "Всё работает!"),
    ("Без знака в конце", "Без знака в конце"),
    ("Укажите 1.5 метра до входа", "Укажите 1.5 метра до входа"),
    ("Укажите 1.5 метра до входа. Потом фото.", "Укажите 1.5 метра до входа."),
    ("Версия v2.0 готова? Да.", "Версия v2.0 готова?"),
    ("...", "..."),
    ("?? что", "?? что"),
    ("Я. Отправьте геопозицию кнопкой ниже, пожалуйста.", "Я. Отправьте геопозицию кнопкой ниже, по…"),
    ("Да. Отправьте геопозицию.", "Да."),
    ("Ок!", "Ок!"),
    ("  Многострочный\n  текст  без знака ", "Многострочный текст без знака"),
    ("Опишите, что вы увидели на витрине магазина. Подробно.", "Опишите, что вы увидели на витрине магаз…"),
    ("Очень длинная первая фраза без единого знака конца вообще", "Очень длинная первая фраза без единого з…"),
])
def test_slot_label(prompt, expected):
    from hep.bot.slot_ui import slot_label
    assert slot_label({"name": "n", "prompt": prompt}) == expected


def test_slot_label_limit_is_40_chars_inclusive():
    from hep.bot.slot_ui import slot_label
    exact = "а" * 39 + "?"                                              # ровно 40 символов, с «?»
    assert slot_label({"name": "n", "prompt": exact + " Дальше."}) == exact
    over = "а" * 40 + "?"                                               # 41 — первая фраза не влезла
    assert slot_label({"name": "n", "prompt": over}) == "а" * 40 + "…"


@pytest.mark.parametrize("slot", [{"name": "photo_front", "prompt": ""}, {"name": "photo_front", "prompt": "  \n "},
                                  {"name": "photo_front"}])
def test_slot_label_empty_prompt_falls_back_to_name(slot):
    from hep.bot.slot_ui import slot_label
    assert slot_label(slot) == "photo_front"


def test_python_m_hep_bot_calls_startup_before_run_forever(monkeypatch):
    """R79b: `python -m hep.bot` печатает баннер так же, как `hep.cli bot`."""
    from hep.bot import __main__ as entry
    calls = []
    monkeypatch.setattr(entry, "load_config", lambda: Config(tg_token="123:SECRET"))
    monkeypatch.setattr(entry, "TelegramAdapter", lambda token: FakeAdapter())
    monkeypatch.setattr(app.Bot, "__init__", lambda self, adapter, cfg, conn=None: None)
    monkeypatch.setattr(app.Bot, "startup", lambda self, out=None: calls.append("startup"))
    monkeypatch.setattr(app.Bot, "run_forever", lambda self: calls.append("run_forever"))
    assert entry.main() == 0
    assert calls == ["startup", "run_forever"]
