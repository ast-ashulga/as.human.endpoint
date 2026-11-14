"""T11: движок диалога по слотам и слоты text, url, choice (FakeAdapter + настоящая база + Bot.step).

Путь: human → take (core) → dialog.start (руками, T12 ещё нет) → дальше всё через Bot.step.
"""
import importlib
import json
import logging
import re
import sys

import pytest

from hep import haatpay, store, templates
from hep.bot import app
from hep.bot.adapter import FakeAdapter, InText, InUnsupported
from hep.bot.slot_ui import choice as choice_ui
from hep.bot.slot_ui import text as text_ui
from hep.core import _task, cancel_task, executors, human, take

MND = "mnd_demo"
REF = "hep.dev/review_merge@0.0.1"
INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов.",
}
CHAT = 1
EX = "tg1"
URL_OK = "https://git.example/shop/pull/42#merged"


MODULES = ("hep.bot.dialog", "hep.bot.executor", "hep.bot.notify")


@pytest.fixture(autouse=True)
def handlers(monkeypatch):
    """Чистые реестры и свежий импорт модулей-обработчиков (как в test_offers). Все три модуля сбрасываются разом и
    импортируются один раз (notify тянет executor, а тот dialog): второй импорт зарегистрировал бы кнопки дважды.
    По окончании sys.modules и атрибуты пакета возвращаются к прежнему состоянию (monkeypatch: было — вернуть,
    не было — убрать). R1: deliver_pending — заглушка T12."""
    import hep.bot
    for name in ("COMMANDS", "CALLBACKS", "AWAITING", "RENDERERS"):
        monkeypatch.setattr(app, name, {})
    monkeypatch.setattr(app, "HANDLER_MODULES", [])
    for name in MODULES:
        short = name.rsplit(".", 1)[1]
        monkeypatch.setitem(sys.modules, name, None)       # запомнить прежнее значение для отката
        del sys.modules[name]
        monkeypatch.setattr(hep.bot, short, None, raising=False)
        delattr(hep.bot, short)
    import hep.bot.notify as notify                        # заодно импортирует executor и dialog
    monkeypatch.setattr(notify, "deliver_pending", lambda bot: 0)
    import hep.bot.dialog as dialog
    return dialog


@pytest.fixture
def dialog(handlers):
    return handlers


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
    executors.register_executor(conn, chat_id=CHAT, username="disp", name="Диспетчер")
    return conn


@pytest.fixture
def adapter():
    return FakeAdapter()


@pytest.fixture
def bot(env, adapter, cfg):
    return app.Bot(adapter, cfg, env)


def make_task(conn, cfg, key="k1", executor_id=EX):
    created = human(conn, agent_id="agent-1", template=REF, input=INPUT, route_to="@disp",
                    idempotency_key=key, cfg=cfg)
    take(conn, executor_id=executor_id, task_id=created["task_id"], cfg=cfg)
    return created["task_id"]


def ctx_for(conn, adapter, cfg, chat=CHAT, executor_id=EX):
    return app.Ctx(conn, adapter, cfg, executors.get_executor(conn, executor_id), True, InText(chat, text=""))


@pytest.fixture
def tid(env, cfg):
    return make_task(env, cfg)


@pytest.fixture
def started(dialog, env, adapter, cfg, tid, bot):
    dialog.start(ctx_for(env, adapter, cfg), tid)
    return tid


def say(bot, adapter, text, chat=CHAT):
    adapter.push_text(chat, text, username="disp" if chat == CHAT else None)
    bot.step(0)


def press(bot, adapter, data, chat=CHAT, message_id=0):
    adapter.push_button(chat, data, message_id=message_id, username="disp" if chat == CHAT else None)
    bot.step(0)


def dlg(conn, executor_id=EX):
    return store.doc_get(conn, "dialog", executor_id)


def task_row(conn, tid):
    return _task.load(conn, tid)


def last(adapter, chat=CHAT):
    return adapter.last(chat)["text"]


def button_data(adapter, chat=CHAT):
    return [d for _, d in adapter.buttons(chat)]


def submitted_events(conn):
    return conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'task.submitted'").fetchone()[0]


def patch_template(conn, mutate):
    """Правка содержимого версии шаблона прямо в базе (для необязательного слота и т. п.)."""
    row = conn.execute("SELECT content FROM template_version WHERE id = 'hep.dev/review_merge'").fetchone()
    content = json.loads(row["content"])
    mutate(content)
    conn.execute("UPDATE template_version SET content = ? WHERE id = 'hep.dev/review_merge'", (json.dumps(content),))


# --- реестр -------------------------------------------------------------------------------------

def test_slot_ui_registry(dialog, caplog):
    assert {"text", "url", "choice"} <= set(dialog.SLOT_UI)
    for t in ("text", "url", "choice"):
        assert dialog.SLOT_UI[t].TYPE == t
    assert set(dialog.SLOT_UI) <= {"text", "url", "choice", "photo", "location", "checklist"}


def test_registry_skips_missing_module_with_warning(dialog, caplog, monkeypatch):
    real = importlib.import_module

    def fake(name, *a, **k):
        if name == "hep.bot.slot_ui.url":
            raise ModuleNotFoundError("нет", name=name)
        return real(name, *a, **k)
    monkeypatch.setattr(dialog, "import_module", fake)
    with caplog.at_level(logging.WARNING, logger="hep.bot"):
        reg = dialog._load_slot_ui()
    assert "url" not in reg and "text" in reg
    assert any("url" in r.getMessage() for r in caplog.records)


def test_registry_does_not_hide_real_import_errors(dialog, monkeypatch):
    real = importlib.import_module

    def fake(name, *a, **k):
        if name == "hep.bot.slot_ui.url":
            raise ImportError("сломанный импорт внутри модуля", name="что-то.другое")
        return real(name, *a, **k)
    monkeypatch.setattr(dialog, "import_module", fake)
    with pytest.raises(ImportError):
        dialog._load_slot_ui()


def test_choice_callbacks_registered_by_dialog(dialog):
    assert {"ch", "sk", "sub", "rst"} <= set(app.CALLBACKS)


# --- основной путь ---------------------------------------------------------------------------------

def test_review_merge_merged_path(bot, adapter, env, cfg, started, tid, dialog):
    first = adapter.texts(CHAT)
    assert any("Повтор заказа из истории" in t and "Ревью и мерж" in t for t in first)   # задание целиком
    assert any("Сдать до" in t for t in first)                                           # срок
    assert "Шаг 1. " in last(adapter) and "Ваше решение по MR?" in last(adapter)
    assert button_data(adapter) == [f"ch:{tid}:0:0", f"ch:{tid}:0:1", f"ch:{tid}:0:2"]
    assert [lbl for lbl, _ in adapter.buttons(CHAT)][0] == "✅ Смержил"

    press(bot, adapter, f"ch:{tid}:0:0")
    assert "Шаг 2. " in last(adapter) and "ссылку на merge-коммит" in last(adapter)
    assert dlg(env)["answers"] == {"decision": "merged"} and dlg(env)["index"] == 1

    say(bot, adapter, "abc")                                    # отклонён, слот тот же
    assert "http" in last(adapter) and dlg(env)["index"] == 1 and "merge_url" not in dlg(env)["answers"]

    say(bot, adapter, URL_OK)
    summary = last(adapter)
    assert URL_OK in summary and "Смержил" in summary
    assert "Нажимая „Сдать“, вы подтверждаете, что сделали это сами и ничего не нарушили" in summary
    assert [lbl for lbl, _ in adapter.buttons(CHAT)] == ["📤 Сдать", "↩️ Заново"]
    assert button_data(adapter) == [f"sub:{tid}", f"rst:{tid}"]
    assert dlg(env)["phase"] == "summary"

    press(bot, adapter, f"sub:{tid}")
    row = task_row(env, tid)
    assert row["state"] == "submitted"
    assert row["result"] == {"decision": "merged", "merge_url": URL_OK}
    assert last(adapter).startswith("📤 Сдано! Заказчик проверит до ")
    assert "Награду пришлю сюда" in last(adapter)
    assert not dlg(env).get("task_id")


def test_validation_retry_relays_russian_error(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    for bad in ("abc", "ftp://x", "http://"):
        say(bot, adapter, bad)
        assert dlg(env)["index"] == 1 and "merge_url" not in dlg(env)["answers"]
        assert "http" in last(adapter)
    say(bot, adapter, URL_OK)
    assert dlg(env)["phase"] == "summary"


def test_when_skips_inactive(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:1")                        # changes
    assert "Что поправить?" in last(adapter) and "Шаг 2. " in last(adapter)
    say(bot, adapter, "коротко")
    assert last(adapter) == "Нужно не меньше 20 символов, сейчас 7"
    assert dlg(env)["index"] == 1
    say(bot, adapter, "Поправьте обработку ошибок в сервисе заказов.")
    assert dlg(env)["phase"] == "summary"
    texts = "\n".join(adapter.texts(CHAT))
    assert "ссылку на merge-коммит" not in texts and "Почему отклоняете" not in texts
    assert "Ваше решение по MR?" in last(adapter) and "Что поправить?" in last(adapter)
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["result"] == {
        "decision": "changes", "comments": "Поправьте обработку ошибок в сервисе заказов."}


# --- перезапуск ---------------------------------------------------------------------------------------

def test_restart_mid_dialog_resumes_same_slot(bot, adapter, env, cfg, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    env.close()
    conn2 = store.connect(cfg.db_path)
    adapter2 = FakeAdapter()
    bot2 = app.Bot(adapter2, cfg, conn2)
    say(bot2, adapter2, URL_OK)
    assert dlg(conn2)["phase"] == "summary"
    assert dlg(conn2)["answers"] == {"decision": "merged", "merge_url": URL_OK}
    assert "Нажимая „Сдать“" in last(adapter2)
    press(bot2, adapter2, f"sub:{tid}")
    assert task_row(conn2, tid)["state"] == "submitted"
    conn2.close()


def test_restart_mid_dialog_stale_button_after_restart(bot, adapter, env, cfg, started, tid):
    """Кнопка, нажатая после перезапуска, продолжает диалог, а повтор её — устарел."""
    env.close()
    conn2 = store.connect(cfg.db_path)
    adapter2 = FakeAdapter()
    bot2 = app.Bot(adapter2, cfg, conn2)
    press(bot2, adapter2, f"ch:{tid}:0:0")
    assert dlg(conn2)["index"] == 1
    press(bot2, adapter2, f"ch:{tid}:0:2")                      # повтор на старом индексе
    assert dlg(conn2)["answers"] == {"decision": "merged"}
    assert last(adapter2) == "Это уже неактуально"
    conn2.close()


def test_resume_repeats_current_question(dialog, bot, adapter, env, cfg, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    before = len(adapter.outbox)
    dialog.resume(ctx_for(env, adapter, cfg))
    assert len(adapter.outbox) == before + 1
    assert "Шаг 2. " in last(adapter) and "ссылку на merge-коммит" in last(adapter)
    assert dlg(env)["index"] == 1


def test_resume_at_summary_shows_summary(dialog, bot, adapter, env, cfg, started, tid):
    press(bot, adapter, f"ch:{tid}:0:1")
    say(bot, adapter, "Поправьте обработку ошибок в сервисе заказов.")
    dialog.resume(ctx_for(env, adapter, cfg))
    assert "Нажимая „Сдать“" in last(adapter)


def test_resume_without_dialog_recovers_accepted_task(dialog, bot, adapter, env, cfg, tid):
    """Взяли, но бот упал до start: resume запускает диалог заново."""
    assert not dlg(env)
    dialog.resume(ctx_for(env, adapter, cfg))
    assert dlg(env)["task_id"] == tid and dlg(env)["index"] == 0
    assert "Ваше решение по MR?" in last(adapter)


def test_restart_button_clears_answers(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    assert dlg(env)["phase"] == "summary"
    press(bot, adapter, f"rst:{tid}")
    d = dlg(env)
    assert d["answers"] == {} and d["index"] == 0 and d["phase"] == "slots" and d["scratch"] == {}
    assert "Шаг 1. " in last(adapter) and "Ваше решение по MR?" in last(adapter)
    assert task_row(env, tid)["state"] == "accepted"
    say(bot, adapter, "что-то")                                 # текст на choice: подсказка
    assert last(adapter).startswith("Выберите вариант кнопкой")


def test_rst_only_in_summary_phase(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    press(bot, adapter, f"rst:{tid}")
    assert dlg(env)["answers"] == {"decision": "merged"} and last(adapter) == "Это уже неактуально"


# --- устаревшие кнопки, чужие и закрытые задания ------------------------------------------------------

def test_stale_button_ignored(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    snapshot = dlg(env)
    adapter.outbox.clear()
    press(bot, adapter, f"ch:{tid}:0:2")                        # индекс 0 уже не текущий
    assert dlg(env) == snapshot
    assert adapter.texts(CHAT) == ["Это уже неактуально"]
    press(bot, adapter, "ch:tsk_other:1:0")                     # чужой task_id
    assert dlg(env) == snapshot
    press(bot, adapter, f"sub:{tid}")                           # «Сдать» не на сводке
    assert dlg(env) == snapshot and task_row(env, tid)["state"] == "accepted"
    press(bot, adapter, f"sk:{tid}:0")
    assert dlg(env) == snapshot
    press(bot, adapter, "ch:мусор")
    press(bot, adapter, f"ch:{tid}:x:y")
    assert dlg(env) == snapshot
    assert set(adapter.texts(CHAT)) == {"Это уже неактуально"}


def test_stale_button_clears_its_buttons(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    mid = adapter.outbox[-1]["message_id"]
    press(bot, adapter, f"ch:{tid}:0:2", message_id=mid)
    assert (CHAT, mid) in adapter.cleared


def test_choice_button_out_of_range_is_stale(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:9")
    assert dlg(env)["answers"] == {} and dlg(env)["index"] == 0
    assert last(adapter) == "Это уже неактуально"


def test_choice_button_clears_buttons_on_answer(bot, adapter, env, started, tid):
    mid = adapter.outbox[-1]["message_id"]
    press(bot, adapter, f"ch:{tid}:0:0", message_id=mid)
    assert (CHAT, mid) in adapter.cleared


def test_no_dialog_text(bot, adapter, env):
    say(bot, adapter, "привет")
    assert last(adapter) == "Сейчас у вас нет задания. /tasks"


def test_no_dialog_buttons_are_stale(bot, adapter, env):
    press(bot, adapter, "sub:tsk_x")
    press(bot, adapter, "rst:tsk_x")
    press(bot, adapter, "ch:tsk_x:0:0")
    assert adapter.texts(CHAT) == ["Это уже неактуально"] * 3


def test_stray_text_with_accepted_task_but_no_dialog_recovers(bot, adapter, env, tid):
    say(bot, adapter, "привет")
    assert dlg(env)["task_id"] == tid
    assert "Ваше решение по MR?" in last(adapter)


def test_wrong_input_type_hint(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")                        # теперь url-слот
    snapshot = dlg(env)
    adapter.push_photo(CHAT, "f1", b"x")
    bot.step(0)
    assert last(adapter) == "Нужна ссылка, начинающаяся с http:// или https://"
    adapter.push_location(CHAT, 1.0, 2.0)
    bot.step(0)
    assert dlg(env) == snapshot
    adapter.inbox.append(InUnsupported(CHAT, kind="sticker"))
    bot.step(0)
    assert dlg(env) == snapshot and last(adapter).startswith("Нужна ссылка")


def test_photo_on_text_slot_hint(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:1")                        # comments: text
    snapshot = dlg(env)
    adapter.push_photo(CHAT, "f1", b"x")
    bot.step(0)
    assert last(adapter) == "Нужен текст"
    assert dlg(env) == snapshot


def test_live_location_silently_ignored(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    snapshot = dlg(env)
    n = len(adapter.outbox)
    adapter.push_location(CHAT, 1.0, 2.0, live=True)
    bot.step(0)
    assert len(adapter.outbox) == n and dlg(env) == snapshot


def test_live_location_ignored_without_dialog_and_on_summary(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    n = len(adapter.outbox)
    adapter.push_location(CHAT, 1.0, 2.0, live=True)
    bot.step(0)
    assert len(adapter.outbox) == n
    press(bot, adapter, f"sub:{tid}")
    n = len(adapter.outbox)
    adapter.push_location(CHAT, 1.0, 2.0, live=True)
    bot.step(0)
    assert len(adapter.outbox) == n                              # диалога уже нет, всё равно молчим


def test_text_on_summary_hint(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    snapshot = dlg(env)
    say(bot, adapter, "ещё что-то")
    assert last(adapter).startswith("Нажмите „Сдать“ или „Заново“")
    assert dlg(env) == snapshot


# --- сдача ---------------------------------------------------------------------------------------------------

def test_double_submit_once(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    adapter.push_button(CHAT, f"sub:{tid}")
    adapter.push_button(CHAT, f"sub:{tid}")
    bot.step(0)
    sent = [t for t in adapter.texts(CHAT) if t.startswith("📤 Сдано!")]
    assert len(sent) == 1
    assert last(adapter) == "Это уже неактуально"
    assert submitted_events(env) == 1
    assert [h for h in task_row(env, tid)["history"] if h["state"] == "submitted"].__len__() == 1


def test_submit_after_task_already_submitted_elsewhere(bot, adapter, env, started, tid):
    """Диалог не успели очистить (сбой между submit и очисткой), задание уже submitted."""
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    from hep.core import submit
    submit(env, executor_id=EX, task_id=tid, result={"decision": "merged", "merge_url": URL_OK}, cfg=bot.cfg)
    press(bot, adapter, f"sub:{tid}")
    assert last(adapter) == "Задание уже сдано"
    assert not dlg(env).get("task_id") and submitted_events(env) == 1


def test_bad_result_returns_to_slot(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    d = dlg(env)                                                # портим сохранённые ответы
    d["answers"]["merge_url"] = "не ссылка"
    with store.tx(env):
        store.doc_put(env, "dialog", EX, d)
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["state"] == "accepted"
    texts = adapter.texts(CHAT)
    assert any("merge_url" in t for t in texts[-3:])             # ошибка с именем слота
    assert "ссылку на merge-коммит" in last(adapter)
    d = dlg(env)
    assert d["phase"] == "slots" and d["index"] == 1 and "merge_url" not in d["answers"]
    say(bot, adapter, URL_OK)
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["state"] == "submitted"


def test_other_executor_cannot_use_or_see_task(dialog, bot, adapter, env, cfg, started, tid):
    other = executors.register_executor(env, chat_id=2, username="eve", name="Ева")
    ctx = app.Ctx(env, adapter, cfg, other, False, InText(2, text=""))
    dialog.start(ctx, tid)
    assert adapter.texts(2) == ["Задание уже недоступно"]
    assert not dlg(env, "tg2")
    press(bot, adapter, f"sub:{tid}", chat=2)
    press(bot, adapter, f"ch:{tid}:0:0", chat=2)
    assert task_row(env, tid)["state"] == "accepted" and dlg(env)["answers"] == {}
    assert "Повтор заказа" not in "\n".join(adapter.texts(2))
    say(bot, adapter, "привет", chat=2)
    assert adapter.texts(2)[-1] == "Сейчас у вас нет задания. /tasks"


def test_task_cancelled_mid_dialog(bot, adapter, env, started, tid):
    cancel_task(env, agent_id="agent-1", task_id=tid, reason="не нужно")
    press(bot, adapter, f"ch:{tid}:0:0")
    assert last(adapter) == "Задание уже недоступно"
    assert not dlg(env).get("task_id")
    say(bot, adapter, "привет")
    assert last(adapter) == "Сейчас у вас нет задания. /tasks"


def test_start_with_unavailable_task(dialog, adapter, env, cfg, tid):
    cancel_task(env, agent_id="agent-1", task_id=tid, reason="не нужно")
    dialog.start(ctx_for(env, adapter, cfg), tid)
    assert adapter.texts(CHAT) == ["Задание уже недоступно"]


def test_start_redo_header(dialog, adapter, env, cfg, tid):
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, "Добавьте ссылку на CI")
    first = adapter.texts(CHAT)[0]
    assert first.startswith("✏️ Заказчик просит доработать") and "Добавьте ссылку на CI" in first
    assert "Повтор заказа из истории" in first
    assert dlg(env)["index"] == 0 and dlg(env)["task_id"] == tid


def test_step_header_has_no_total(bot, adapter, env, started, tid):
    assert last(adapter).startswith("Шаг 1. ") and "Ваше решение по MR?" in last(adapter)
    press(bot, adapter, f"ch:{tid}:0:0")                        # merge_url появился условно
    assert last(adapter).startswith("Шаг 2. ") and "Пришлите ссылку" in last(adapter)
    assert not any(re.search(r"\[\d+/\d+\]|Шаг \d+/\d+", t) for t in adapter.texts(CHAT))


def test_summary_uses_prompt_not_slot_name(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    summary = last(adapter)
    assert "• Ваше решение по MR?: ✅ Смержил" in summary
    assert "decision:" not in summary and "merge_url:" not in summary


def test_summary_long_prompt_truncated(dialog, bot, adapter, env, cfg):
    long = "Пришлите ссылку на merge-коммит или смерженный MR, пожалуйста, сразу после слияния"
    patch_template(env, lambda c: c["slots"][1].update(prompt=long))
    tid = make_task(env, cfg)
    dialog.start(ctx_for(env, adapter, cfg), tid)
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    summary = last(adapter)
    assert f"• {long[:40]}…: {URL_OK}" in summary
    assert long not in summary


def test_await_preserved_by_engine_writes(bot, adapter, env, started, tid, monkeypatch):
    # R63: кнопка чужого потока сбрасывает ожидание в маршрутизаторе — берём вид, чей поток включает `ch:`,
    # чтобы проверить именно записи движка
    monkeypatch.setitem(app.WAIT_FLOWS, "engine_test", {"what": "тест", "cancel": "x:{task_id}", "buttons": {"ch": set()}})
    d = dlg(env)
    d["await"] = {"kind": "engine_test", "payload": {"task_id": tid}}
    with store.tx(env):
        store.doc_put(env, "dialog", EX, d)
    press(bot, adapter, f"ch:{tid}:0:0")
    assert dlg(env)["await"] == {"kind": "engine_test", "payload": {"task_id": tid}}


def test_expect_text_doc_then_start_overwrites(dialog, adapter, env, cfg, tid):
    ctx = ctx_for(env, adapter, cfg)
    ctx.expect_text("abort_other", {"task_id": tid})
    assert dlg(env) == {"await": {"kind": "abort_other", "payload": {"task_id": tid}}}
    dialog.start(ctx, tid)
    assert dlg(env)["task_id"] == tid and dlg(env)["await"] is None


@pytest.mark.parametrize("kind", ["principal_comment", "reject_reason", "abort_other"])
def test_start_keeps_foreign_wait(dialog, adapter, env, cfg, tid, kind):
    """R57: старт и рестарт диалога (в т. ч. доработка из уведомления) не уничтожают ожидание текста другой роли;
    `abort_other` другой задачи — тоже чужое."""
    ctx = ctx_for(env, adapter, cfg)
    wait = {"kind": kind, "payload": {"task_id": "tsk_other", "until": "2099-01-01T00:00:00+00:00"}}
    ctx.expect_text(kind, wait["payload"])
    dialog.start(ctx, tid)
    assert dlg(env)["task_id"] == tid and dlg(env)["await"] == wait
    dialog.start_redo(ctx, tid, "доработайте")
    assert dlg(env)["await"] == wait


# --- необязательный слот и неподдерживаемые типы -----------------------------------------------------------

def add_optional_note(conn):
    def mut(content):
        content["slots"].append({"name": "note", "type": "text", "prompt": "Заметка?", "optional": True})
    patch_template(conn, mut)


def test_optional_skip_button(bot, adapter, env, cfg):
    add_optional_note(env)
    tid = make_task(env, cfg)
    ctx = ctx_for(env, adapter, cfg)
    import hep.bot.dialog as dialog
    dialog.start(ctx, tid)
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    assert "Шаг 3. " in last(adapter) and "Заметка?" in last(adapter)
    assert [(lbl, d) for lbl, d in adapter.buttons(CHAT)] == [("⏭ Пропустить", f"sk:{tid}:2")]
    press(bot, adapter, f"sk:{tid}:2")
    assert dlg(env)["phase"] == "summary" and "note" not in dlg(env)["answers"]
    assert "Заметка?: —" in last(adapter)
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["result"] == {"decision": "merged", "merge_url": URL_OK}


def test_optional_answer_recorded(bot, adapter, env, cfg):
    add_optional_note(env)
    tid = make_task(env, cfg)
    import hep.bot.dialog as dialog
    dialog.start(ctx_for(env, adapter, cfg), tid)
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    say(bot, adapter, "всё хорошо")
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["result"]["note"] == "всё хорошо"


def test_skip_required_slot_refused(bot, adapter, env, started, tid):
    press(bot, adapter, f"sk:{tid}:0")                          # на choice, обязательном
    assert dlg(env)["answers"] == {} and dlg(env)["index"] == 0
    assert last(adapter) == "Этот вопрос нельзя пропустить"
    press(bot, adapter, f"ch:{tid}:0:0")
    press(bot, adapter, f"sk:{tid}:1")                          # merge_url обязателен
    assert dlg(env)["index"] == 1 and "merge_url" not in dlg(env)["answers"]
    assert last(adapter) == "Этот вопрос нельзя пропустить"


def test_unsupported_slot_type_reports_and_does_not_crash(dialog, bot, adapter, env, started, tid, monkeypatch):
    monkeypatch.delitem(dialog.SLOT_UI, "url")
    press(bot, adapter, f"ch:{tid}:0:0")
    assert "url" in last(adapter) and "/abort" in last(adapter)
    say(bot, adapter, URL_OK)
    assert "url" in last(adapter)
    assert dlg(env)["index"] == 1 and "merge_url" not in dlg(env)["answers"]
    assert task_row(env, tid)["state"] == "accepted"


def test_unsupported_slot_type_on_start(dialog, adapter, env, cfg, tid, monkeypatch):
    monkeypatch.delitem(dialog.SLOT_UI, "choice")
    dialog.start(ctx_for(env, adapter, cfg), tid)
    assert "choice" in last(adapter) and "/abort" in last(adapter)


def test_scratch_saved_after_handle(dialog, bot, adapter, env, started, tid, monkeypatch):
    """Состояние слота (state) сохраняется в dialog['scratch'][имя] после handle — для фото и чек-листа."""
    def handle(ctx, task, slot, idx, state, ev):
        state["seen"] = state.get("seen", 0) + 1
        return "stay", None
    monkeypatch.setattr(dialog.SLOT_UI["choice"], "handle", handle)
    say(bot, adapter, "x")
    say(bot, adapter, "y")
    assert dlg(env)["scratch"] == {"decision": {"seen": 2}}


def test_scratch_dropped_when_slot_done(dialog, bot, adapter, env, started, tid):
    d = dlg(env)
    d["scratch"] = {"decision": {"junk": 1}}
    with store.tx(env):
        store.doc_put(env, "dialog", EX, d)
    press(bot, adapter, f"ch:{tid}:0:0")
    assert "decision" not in dlg(env)["scratch"]


# --- модули слотов -----------------------------------------------------------------------------------------------

def test_slot_summaries():
    assert text_ui.summary({"name": "c", "type": "text"}, "коротко") == "коротко"
    long = "а" * 200
    s = text_ui.summary({"name": "c", "type": "text"}, long)
    assert s.endswith("…") and len(s) <= 61
    assert text_ui.summary({"name": "c", "type": "text"}, "строка 1\nстрока 2") == "строка 1 строка 2"
    slot = {"name": "d", "type": "choice", "options": [{"value": "merged", "label": "✅ Смержил"}]}
    assert choice_ui.summary(slot, "merged") == "✅ Смержил"
    assert choice_ui.summary(slot, "other") == "other"


def test_all_callback_data_within_64_bytes(bot, adapter, env, started, tid):
    press(bot, adapter, f"ch:{tid}:0:0")
    for m in adapter.outbox:
        for row in m["buttons"] or []:
            for _, data in row:
                assert len(data.encode()) <= 64


def test_long_task_text_is_clipped(dialog, adapter, env, cfg, tid):
    patch_template(env, lambda c: c["slots"][0].update(prompt="я" * 6000))
    dialog.start(ctx_for(env, adapter, cfg), tid)
    assert all(len(m["text"]) <= 4096 for m in adapter.outbox)


def test_dialog_of_submitted_task_gives_way_to_new_accepted_task(bot, adapter, env, cfg, started, tid):
    """Сдали первую задачу, диалог не очищен (сбой), взяли вторую без start: ввод запускает диалог по второй."""
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    from hep.core import submit
    submit(env, executor_id=EX, task_id=tid, result={"decision": "merged", "merge_url": URL_OK}, cfg=cfg)
    tid2 = make_task(env, cfg, key="k2")
    say(bot, adapter, "привет")
    assert dlg(env)["task_id"] == tid2 and dlg(env)["index"] == 0
    assert "Ваше решение по MR?" in last(adapter)


# --- T52: доработка с прежними ответами (R75), шапка (R80), подписи (R79) ---------------------------------------

from hep import core  # noqa: E402
from tests import helpers  # noqa: E402

WALK = "hep.demo/walk@0.0.1"
NEAR = (41.650576, 41.6450)                    # ≈ 64 м от порта Батуми (радиус example_input — 1500 м)
IMPRESSIONS = ("Ветер с моря, кричат чайки, на причале грузят контейнеры, по променаду гуляют люди с собаками, "
               "пахнет солью и кофе.")
COMMENT = "Добавьте фото причала."


def push_photo(bot, adapter, fid, content, chat=CHAT):
    adapter.push_photo(chat, fid, content, username="disp")
    bot.step(0)


def push_location(bot, adapter, lat, lon, chat=CHAT):
    adapter.push_location(chat, lat, lon, username="disp")
    bot.step(0)


def messages_with(adapter, needle, chat=CHAT):
    return [m for m in adapter.outbox if m["chat_id"] == chat and needle in (m["text"] or "")]


def keep_data(env, tid, idx):
    """Данные кнопки «Оставить как было»: `kp:<task>:<idx>:<проход>` (T55), проход — из документа диалога."""
    return f"kp:{tid}:{idx}:{(dlg(env) or {}).get('pass', 0)}"


def labels(message):
    return [lbl for row in message["buttons"] or [] for lbl, _ in row]


def datas(message):
    return [d for row in message["buttons"] or [] for _, d in row]


def walk_submitted(dialog, bot, adapter, env, cfg):
    """Прогулка сдана через диалог (геопозиция, 3 фото, впечатления) и возвращена агентом на доработку."""
    tid = helpers.make_task(env, template_ref=WALK, state="accepted", executor_id=EX, cfg=cfg)["id"]
    dialog.start(ctx_for(env, adapter, cfg), tid)
    push_location(bot, adapter, *NEAR)
    for n in (1, 2, 3):
        push_photo(bot, adapter, f"old{n}", b"old-photo-%d" % n)
    press(bot, adapter, f"ph:{tid}:1:done")
    say(bot, adapter, IMPRESSIONS)
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["state"] == "submitted"
    core.review_task(env, task_id=tid, decision="redo", comment=COMMENT, actor_id="test-agent", cfg=cfg)
    assert core.executor_view(env, tid).get("previous_result")
    return tid


def test_redo_walk_keep_location_and_text_add_one_photo(dialog, bot, adapter, env, cfg):
    """№9: доработка прогулки — геопозиция и текст «как было», к трём прежним фото одно новое, сдача."""
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    prev = task_row(env, tid)["result"]
    adapter.outbox.clear()
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, COMMENT)

    keep_loc = [m for m in adapter.outbox if keep_data(env, tid, 0) in datas(m)]
    assert len(keep_loc) == 1 and "Было: 📍" in keep_loc[0]["text"]
    assert "↩️ Оставить как было" in labels(keep_loc[0])
    press(bot, adapter, keep_data(env, tid, 0), message_id=keep_loc[0]["message_id"])
    assert any(m["kind"] == "remove_keyboard" for m in adapter.outbox)         # клавиатура геопозиции убрана
    assert dlg(env)["answers"]["checkin"] == prev["checkin"] and dlg(env)["index"] == 1

    counter = adapter.last(CHAT)                                                   # слот фото: прежние засчитаны
    assert "Было: 3 фото" in counter["text"] and "Фото 3/10" in counter["text"]
    assert labels(counter) == ["✅ Готово", "🗑 Переснять"]
    n_out = len(adapter.outbox)
    push_photo(bot, adapter, "new1", b"new-photo-1")
    assert len(adapter.outbox) == n_out                                            # счётчик правится, не множится
    assert "Фото 4/10" in adapter.outbox[-1]["text"]
    press(bot, adapter, f"ph:{tid}:1:done", message_id=counter["message_id"])

    text_q = adapter.last(CHAT)
    assert "Напишите впечатления" in text_q["text"] and "Было: " + IMPRESSIONS[:20] in text_q["text"]
    assert keep_data(env, tid, 2) in datas(text_q)
    press(bot, adapter, keep_data(env, tid, 2), message_id=text_q["message_id"])
    assert dlg(env)["phase"] == "summary"
    press(bot, adapter, f"sub:{tid}")

    row = task_row(env, tid)
    assert row["state"] == "submitted"
    assert row["result"]["checkin"] == prev["checkin"] and row["result"]["impressions"] == IMPRESSIONS
    shas = [p["sha256"] for p in row["result"]["photos"]]
    assert shas[:3] == [p["sha256"] for p in prev["photos"]] and len(shas) == 4


def test_redo_survives_bot_restart(dialog, bot, adapter, env, cfg):
    """Перезапуск посреди доработки: прежние ответы, «Было» и счётчик фото — из базы."""
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, COMMENT)
    old_keep = [m for m in adapter.outbox if keep_data(env, tid, 0) in datas(m)][-1]
    assert "prev" in dlg(env) and dlg(env)["prev"]["impressions"] == IMPRESSIONS

    bot2 = app.Bot(adapter, cfg, store.connect(cfg.db_path))                      # новый процесс, та же база
    press(bot2, adapter, keep_data(env, tid, 0), message_id=old_keep["message_id"])     # кнопка до перезапуска работает
    assert dlg(env)["index"] == 1
    counter_id = dlg(env)["scratch"]["photos"]["counter"]

    bot3 = app.Bot(adapter, cfg, store.connect(cfg.db_path))
    n_out = len(adapter.outbox)
    push_photo(bot3, adapter, "new1", b"new-photo-1")
    assert len(adapter.outbox) == n_out
    assert "Фото 4/10" in adapter.history(CHAT, counter_id)[-1]
    press(bot3, adapter, keep_data(env, tid, 0), message_id=old_keep["message_id"])     # старый индекс — неактуально
    assert last(adapter) == "Это уже неактуально" and dlg(env)["index"] == 1
    assert len(dlg(env)["scratch"]["photos"]["photos"]) == 4

    adapter.outbox.clear()
    bot3_resume = ctx_for(env, adapter, cfg)
    dialog.resume(bot3_resume)                                                     # «Продолжить»: счётчик заново
    counter = adapter.last(CHAT)
    assert "Было: 3 фото" in counter["text"] and "Фото 4/10" in counter["text"]
    assert dlg(env)["scratch"]["photos"]["counter"] == counter["message_id"]


def test_redo_resume_without_dialog_doc_still_offers_previous(dialog, bot, adapter, env, cfg):
    """Диалог доработки потерян (или не стартовал): «Продолжить» начинает его — прежние ответы всё равно предлагаются."""
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    with store.tx(env):
        store.doc_put(env, "dialog", EX, {"await": None})
    adapter.outbox.clear()
    dialog.resume(ctx_for(env, adapter, cfg))
    assert dlg(env)["task_id"] == tid and dlg(env)["prev"]["impressions"] == IMPRESSIONS
    assert any(keep_data(env, tid, 0) in datas(m) for m in adapter.outbox)


def test_redo_old_dialog_doc_without_prev_gets_it_from_view(dialog, bot, adapter, env, cfg):
    """Документ диалога, начатого до T52 (без `prev`), дополняется из вида задачи."""
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    with store.tx(env):
        store.doc_put(env, "dialog", EX, {"task_id": tid, "phase": "slots", "index": 0, "answers": {},
                                          "scratch": {}, "await": None})
    press(bot, adapter, keep_data(env, tid, 0))
    assert dlg(env)["index"] == 1 and dlg(env)["answers"]["checkin"] == task_row(env, tid)["result"]["checkin"]


def test_keep_button_stale_cases(dialog, bot, adapter, env, cfg, started, tid):
    """Без прежнего результата «Оставить как было» не бывает: такая кнопка — «неактуально», ничего не меняется."""
    assert not any(d.startswith("kp:") for m in adapter.outbox for d in datas(m))
    before = dlg(env)
    press(bot, adapter, keep_data(env, tid, 0))
    assert last(adapter) == "Это уже неактуально" and dlg(env) == before
    press(bot, adapter, f"kp:{tid}:x")
    assert last(adapter) == "Это уже неактуально" and dlg(env) == before


def merge_redo(dialog, bot, adapter, env, cfg):
    patch_template(env, lambda c: c.update(redo_limit=1))         # у review_merge доработок нет (0)
    tid = make_task(env, cfg)
    dialog.start(ctx_for(env, adapter, cfg), tid)
    press(bot, adapter, f"ch:{tid}:0:0")
    say(bot, adapter, URL_OK)
    press(bot, adapter, f"sub:{tid}")
    core.review_task(env, task_id=tid, decision="redo", comment="Ссылка не та", actor_id="agent-1", cfg=cfg)
    adapter.outbox.clear()
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, "Ссылка не та")
    return tid


def test_redo_choice_keep_and_conditional_slot(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    q = adapter.last(CHAT)
    assert "Ваше решение по MR?" in q["text"] and "Было: ✅ Смержил" in q["text"]
    assert datas(q)[-1] == keep_data(env, tid, 0) and datas(q)[0] == f"ch:{tid}:0:0"
    press(bot, adapter, keep_data(env, tid, 0), message_id=q["message_id"])
    q = adapter.last(CHAT)                                                         # условный merge_url — от ответа
    assert "Пришлите ссылку" in q["text"] and f"Было: {URL_OK}" in q["text"]
    new_url = "https://git.example/shop/commit/abc"
    say(bot, adapter, new_url)                                                     # новый ответ заменяет прежний
    press(bot, adapter, f"sub:{tid}")
    assert task_row(env, tid)["result"] == {"decision": "merged", "merge_url": new_url}


def test_redo_new_answer_opens_other_conditional_slot_without_previous(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    press(bot, adapter, f"ch:{tid}:0:1")                                           # «Нужны правки»
    q = adapter.last(CHAT)
    assert "Что поправить?" in q["text"] and "Было:" not in q["text"]
    assert not any(d.startswith("kp:") for d in datas(q))


def test_redo_restart_from_summary_offers_previous_again(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    press(bot, adapter, keep_data(env, tid, 0))
    press(bot, adapter, keep_data(env, tid, 1))
    assert dlg(env)["phase"] == "summary"
    press(bot, adapter, f"rst:{tid}")
    assert "Было: ✅ Смержил" in last(adapter) and dlg(env)["prev"]["merge_url"] == URL_OK


def test_redo_header_r80(dialog, adapter, env, cfg, tid):
    """R80: «✏️ Заказчик просит доработать: <комментарий>» без лишней точки и сразу «⏰ Сдать до …»; срок один раз."""
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, "Добавьте ссылку на CI.")
    first = adapter.texts(CHAT)[0]
    lines = first.split("\n")
    assert lines[0] == "✏️ Заказчик просит доработать: Добавьте ссылку на CI."
    assert lines[1].startswith("⏰ Сдать до ") and ".." not in first
    assert first.count("Сдать до") == 1
    assert "📋 Повтор заказа из истории" in first


def test_summary_label_is_first_sentence_r79(dialog, bot, adapter, env, cfg):
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, COMMENT)
    for idx in (0, 1):
        press(bot, adapter, keep_data(env, tid, idx) if idx != 1 else f"ph:{tid}:1:done")
    press(bot, adapter, keep_data(env, tid, 2))
    summary = last(adapter)
    assert "• Вы на месте?: 📍" in summary and "Отправьте геопозицию" not in summary
    assert "• Сделайте от 3 до 10 фото места.: 3 фото" in summary


# --- R86: диалог продолжается только по `accepted` ---------------------------------------------------------------

def _as_disputed(monkeypatch, dialog, tid):
    """T38 отдаёт из my_tasks и `disputed`: подменяем состояние задачи в выдаче."""
    real = core.my_tasks

    def fake(conn, executor_id):
        return [dict(v, state="disputed") if v["task_id"] == tid else v for v in real(conn, executor_id)]
    monkeypatch.setattr(dialog.core, "my_tasks", fake)


@pytest.mark.parametrize("how", ["text", "button"])
def test_disputed_task_dialog_does_not_continue_r86(dialog, bot, adapter, env, started, tid, monkeypatch, how):
    _as_disputed(monkeypatch, dialog, tid)
    if how == "text":
        say(bot, adapter, "что-нибудь")
    else:
        press(bot, adapter, f"ch:{tid}:0:0")
    assert last(adapter) == "Задание на рассмотрении у диспетчера"
    assert "decision" not in (dlg(env).get("answers") or {})
    assert dlg(env).get("task_id") is None                      # диалог закрыт, ожидание (если было) осталось


def test_disputed_task_is_not_started_or_resumed_r86(dialog, adapter, env, cfg, tid, monkeypatch):
    _as_disputed(monkeypatch, dialog, tid)
    dialog.start(ctx_for(env, adapter, cfg), tid)
    assert adapter.texts(CHAT) == ["Задание уже недоступно"]
    dialog.resume(ctx_for(env, adapter, cfg))
    assert dlg(env) is None or dlg(env).get("task_id") is None


# --- T55: «Оставить как было» — кнопка прежнего круга неактуальна ----------------------------------------------------

def test_keep_button_data_has_pass_and_fits_callback_limit(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    q = adapter.last(CHAT)
    keep = datas(q)[-1]
    assert keep == f"kp:{tid}:0:{dlg(env)['pass']}" and len(keep.encode()) <= 64


def test_old_three_part_keep_button_is_stale(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    before = dlg(env)
    press(bot, adapter, f"kp:{tid}:0")                                     # кнопка до T55
    assert last(adapter) == "Это уже неактуально" and dlg(env) == before


def test_keep_button_from_previous_round_is_stale_after_restart(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    old = keep_data(env, tid, 0)
    press(bot, adapter, old)
    press(bot, adapter, keep_data(env, tid, 1))
    assert dlg(env)["phase"] == "summary"
    press(bot, adapter, f"rst:{tid}")                                      # «Заново» начинает новый проход
    assert keep_data(env, tid, 0) != old
    answers = dlg(env)["answers"]
    press(bot, adapter, old)                                               # кнопка круга до «Заново»
    assert last(adapter) == "Это уже неактуально" and dlg(env)["answers"] == answers and dlg(env)["index"] == 0
    press(bot, adapter, keep_data(env, tid, 0))                            # кнопка нового круга работает
    assert dlg(env)["index"] == 1


def test_keep_button_from_previous_redo_is_stale(dialog, bot, adapter, env, cfg):
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    old = keep_data(env, tid, 0)
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, "Ещё раз")          # новый диалог той же доработки
    assert keep_data(env, tid, 0) != old
    press(bot, adapter, old)
    assert last(adapter) == "Это уже неактуально" and dlg(env)["index"] == 0 and not dlg(env)["answers"]


def test_pass_survives_submit_so_next_redo_gets_new_number(dialog, bot, adapter, env, cfg, frozen_clock):
    """Часы стоят, документ диалога после сдачи очищен — номер прохода всё равно растёт."""
    tid = merge_redo(dialog, bot, adapter, env, cfg)
    first = dlg(env)["pass"]
    press(bot, adapter, keep_data(env, tid, 0))
    press(bot, adapter, keep_data(env, tid, 1))
    press(bot, adapter, f"sub:{tid}")
    assert "task_id" not in dlg(env)
    patch_template(env, lambda c: c.update(redo_limit=2))
    core.review_task(env, task_id=tid, decision="redo", comment="Опять", actor_id="agent-1", cfg=cfg)
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, "Опять")
    assert dlg(env)["pass"] > first


def test_old_dialog_doc_without_pass_gets_pass_zero(dialog, bot, adapter, env, cfg):
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    with store.tx(env):
        store.doc_put(env, "dialog", EX, {"task_id": tid, "phase": "slots", "index": 0, "answers": {},
                                          "scratch": {}, "await": None})
    press(bot, adapter, f"kp:{tid}:0")                                     # 3-частная — неактуально
    assert last(adapter) == "Это уже неактуально"
    press(bot, adapter, f"kp:{tid}:0:0")                                   # у документа без `pass` проход 0
    assert dlg(env)["index"] == 1


# --- T56: кнопки вопроса убираются, когда ответ пришёл не кнопкой (R90, M3) -----------------------------------------

def _message(adapter, message_id, chat=CHAT):
    return next(m for m in adapter.outbox if m["chat_id"] == chat and m["message_id"] == message_id)


def test_redo_typed_answers_clear_keep_buttons(dialog, bot, adapter, env, cfg):
    """Доработка: геопозиция прислана заново, впечатления написаны заново — у сообщений с «↩️ Оставить как было»
    кнопок больше нет (раньше оставались живыми до «Это уже неактуально»)."""
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    adapter.outbox.clear()
    adapter.cleared.clear()
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, COMMENT)
    keep_loc = [m for m in adapter.outbox if keep_data(env, tid, 0) in datas(m)][0]
    assert dlg(env)["live"] == [keep_loc["message_id"]]
    push_location(bot, adapter, *NEAR)
    assert dlg(env)["index"] == 1
    assert _message(adapter, keep_loc["message_id"])["buttons"] is None
    assert (CHAT, keep_loc["message_id"]) in adapter.cleared

    counter = adapter.last(CHAT)
    press(bot, adapter, f"ph:{tid}:1:done", message_id=counter["message_id"])
    text_q = adapter.last(CHAT)
    assert keep_data(env, tid, 2) in datas(text_q)
    cleared_before = list(adapter.cleared)
    say(bot, adapter, "Сегодня снова: " + IMPRESSIONS)
    assert dlg(env)["phase"] == "summary"
    assert _message(adapter, text_q["message_id"])["buttons"] is None
    assert adapter.cleared[len(cleared_before):] == [(CHAT, text_q["message_id"])]   # ровно один раз


def test_button_answer_does_not_clear_twice(dialog, bot, adapter, env, cfg):
    """Ответ кнопкой: кнопки нажатого сообщения убирает движок, как раньше, — без повторной правки."""
    tid = walk_submitted(dialog, bot, adapter, env, cfg)
    adapter.cleared.clear()
    dialog.start_redo(ctx_for(env, adapter, cfg), tid, COMMENT)
    keep_loc = [m for m in adapter.outbox if keep_data(env, tid, 0) in datas(m)][-1]
    press(bot, adapter, keep_data(env, tid, 0), message_id=keep_loc["message_id"])
    assert adapter.cleared == [(CHAT, keep_loc["message_id"])]
    assert keep_loc["message_id"] not in dlg(env).get("live", [])


def test_old_dialog_doc_without_live_still_works(dialog, bot, adapter, env, cfg, started):
    """Документ диалога до T56 (без `live`) читается: ответ текстом идёт дальше без сбоев."""
    with store.tx(env):
        doc = store.doc_get(env, "dialog", EX)
        doc.pop("live", None)
        store.doc_put(env, "dialog", EX, doc)
    press(bot, adapter, f"ch:{started}:0:0")
    assert dlg(env)["index"] == 1
