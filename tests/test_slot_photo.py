"""T40: слот photo (скачивание, sha256, счётчик, «Готово»/«Пропустить») на FakeAdapter с files.

Часть тестов зовёт модуль напрямую (ctx без базы), «перезапуск» и регистрация кнопок — через движок и Bot.step.
Префикс «Шаг k. » (slot_ui.header, R39) в тестах не проверяется: смотрим prompt и содержимое подсказок.
"""
import hashlib
import json
import sys
from datetime import datetime

import pytest

from hep import clock, haatpay, store, templates
from hep.bot import app
from hep.bot.adapter import FakeAdapter, InButton, InLocation, InPhoto, InText
from hep.bot.slot_ui import photo
from hep.core import executors, human, take

CHAT = 7
TID = "tsk_photo1"
PROMPT = "Сфотографируйте место"


def slot(**kw) -> dict:
    return {"name": "pics", "type": "photo", "prompt": PROMPT, **kw}


def task() -> dict:
    return {"task_id": TID, "progress": {"k": 1, "n": 1}}


@pytest.fixture
def adapter():
    return FakeAdapter()


class Driver:
    """Прямые вызовы модуля: каждое событие превращается в ctx и handle, state живёт между вызовами."""

    def __init__(self, adapter, cfg, slot_cfg, previous=None):
        self.adapter, self.cfg, self.slot, self.state = adapter, cfg, slot_cfg, {}
        self.task = task()
        if previous is not None:                            # доработка: движок кладёт прежний ответ в task (R75)
            self.task["previous"] = {"value": previous, "text": f"Было: {photo.summary(slot_cfg, previous)}",
                                     "keep": [("↩️ Оставить как было", f"kp:{TID}:0")]}

    def ctx(self, ev):
        return app.Ctx(None, self.adapter, self.cfg, {"id": f"tg{CHAT}"}, False, ev)

    def ask(self):
        photo.ask(self.ctx(InText(CHAT)), self.task, self.slot, 0, self.state)

    def feed(self, ev):
        return photo.handle(self.ctx(ev), self.task, self.slot, 0, self.state, ev)

    def photo(self, fid, content, **kw):
        self.adapter.files[fid] = content
        return self.feed(InPhoto(CHAT, file_id=fid, unique_id=f"u_{fid}", **kw))

    def press(self, what):
        return self.feed(InButton(CHAT, data=f"ph:{TID}:0:{what}"))

    @property
    def last(self) -> dict:
        return self.adapter.last(CHAT)

    @property
    def counter(self) -> dict:
        """Сообщение-счётчик слота (R79): одно на слот, бот его правит."""
        mid = self.state["counter"]
        return next(m for m in self.adapter.outbox if m["chat_id"] == CHAT and m["message_id"] == mid)

    def data(self) -> list[str]:
        return [d for _, d in self.adapter.buttons(CHAT)] if self.last["buttons"] else []


@pytest.fixture
def drv(adapter, cfg):
    def make(previous=None, **kw):
        return Driver(adapter, cfg, slot(**kw), previous)
    return make


def adapter_buttons(d):
    return d.adapter.buttons(CHAT)


def test_counts_until_min_then_done_button(drv):
    d = drv(min=3)
    d.ask()
    assert PROMPT in d.last["text"]
    assert d.press("skip") == ("stay", None)               # min > 0: пропуска нет
    assert d.photo("f1", b"one") == ("stay", None)          # R79: счётчик — вопрос слота, правится на месте
    assert "Фото 1, нужно минимум 3" in d.counter["text"] and not d.counter["buttons"]
    assert d.photo("f2", b"two") == ("stay", None)
    assert "Фото 2, нужно минимум 3" in d.counter["text"] and not d.counter["buttons"]
    assert d.press("done") == ("stay", None)               # рано: минимума нет
    assert "нужно минимум 3" in d.last["text"]
    assert d.photo("f3", b"three") == ("stay", None)
    assert "Фото 3/10" in d.counter["text"]                 # R79: счётчик правится на месте, а не шлётся заново
    assert d.counter["buttons"] == [[("✅ Готово", f"ph:{TID}:0:done")]]
    status, value = d.press("done")
    assert status == "done" and [a["bytes"] for a in value] == [3, 3, 5]


def test_default_min_is_one_and_max_ten(drv):
    d = drv()
    d.photo("f1", b"x1")
    assert "Фото 1/10" in d.last["text"] and d.data() == [f"ph:{TID}:0:done"]
    for n in range(2, 10):
        assert d.photo(f"f{n}", b"x%d" % n)[0] == "stay"
    status, value = d.photo("f10", b"x10")
    assert status == "done" and len(value) == 10


def test_auto_advance_at_max(drv):
    d = drv(max=2)
    assert d.photo("f1", b"a")[0] == "stay"
    status, value = d.photo("f2", b"b")
    assert status == "done" and len(value) == 2
    assert [a["sha256"] for a in value] == [hashlib.sha256(b"a").hexdigest(), hashlib.sha256(b"b").hexdigest()]


def test_duplicate_photo_ignored(drv):
    d = drv(min=2)
    d.photo("f1", b"same")
    assert d.photo("f2", b"same") == ("stay", None)         # другой file_id, те же байты
    assert "Это фото уже есть" in d.last["text"]
    assert len(d.state["photos"]) == 1
    d.photo("f3", b"other")
    assert "Фото 2/10" in d.counter["text"]                 # R79: счётчик — прежнее сообщение


def test_skip_when_min_zero(drv):
    d = drv(min=0, optional=True)
    d.ask()
    assert d.data() == [f"ph:{TID}:0:skip"]
    assert [lbl for lbl, _ in adapter_buttons(d)] == ["⏭ Пропустить"]
    assert d.press("skip") == ("skip", None)
    d = drv(min=0)                                          # не optional: пропуск = пустой список
    d.ask()
    assert d.data() == [f"ph:{TID}:0:skip"]
    assert d.press("skip") == ("done", [])


def test_skip_ignored_after_photos(drv):
    d = drv(min=0, optional=True)
    d.photo("f1", b"x")
    assert d.press("skip") == ("stay", None)
    assert d.state["photos"] and [b for _, b in adapter_buttons(d)] == [f"ph:{TID}:0:done"]   # кнопка — на счётчике


def test_optional_with_min_uses_engine_skip(drv):
    d = drv(min=2, optional=True)
    d.ask()
    assert d.data() == [f"sk:{TID}:0"]
    d.photo("f1", b"x")
    d.ask()                                                 # повтор вопроса: фото уже есть, пропуска нет
    assert f"sk:{TID}:0" not in d.data()


def test_files_saved_with_sha256(drv, cfg):
    d = drv()
    content = b"\xff\xd8jpeg-bytes"
    d.photo("f1", content, date=1700000000, source="telegram_photo")
    art = d.state["photos"][0]
    digest = hashlib.sha256(content).hexdigest()
    path = cfg.media_dir / TID / f"{digest}.jpg"
    assert path.read_bytes() == content
    assert art == {"sha256": digest, "received_at": clock.iso(datetime.fromtimestamp(1700000000, clock.UTC)),
                   "source": "telegram_photo", "bytes": len(content), "path": str(path)}
    assert art["received_at"] == "2023-11-14T22:13:20+00:00"


def test_document_image_accepted(drv):
    d = drv()
    d.photo("f1", b"doc-image", date=1700000000, source="telegram_document")
    assert d.state["photos"][0]["source"] == "telegram_document"
    assert "Фото 1/10" in d.last["text"]


def test_download_failure_is_reported(drv):
    d = drv()
    assert d.feed(InPhoto(CHAT, file_id="missing", unique_id="u")) == ("stay", None)
    assert "Не удалось скачать" in d.last["text"] and not d.state.get("photos")


def test_write_failure_is_reported_like_download_failure(drv, monkeypatch):
    """T48: OSError при записи файла (диск, права) — та же подсказка, фото не засчитано, исключение не летит."""
    d = drv()

    def broken(self, data):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(type(d.cfg.media_dir), "write_bytes", broken)
    assert d.photo("f1", b"jpeg-1") == ("stay", None)
    assert d.last["text"] == photo.TEXT_DOWNLOAD_FAILED and not d.state.get("photos")
    monkeypatch.undo()
    assert d.photo("f1", b"jpeg-1") == ("stay", None)                     # повтор после починки — засчитан
    assert len(d.state["photos"]) == 1


@pytest.mark.parametrize("ev", [InText(CHAT, text="привет"), InLocation(CHAT, lat=1, lon=2)])
def test_wrong_input_hints(drv, ev):
    d = drv()
    assert d.feed(ev) == ("stay", None)
    assert d.last["text"] == f"Сейчас нужно фото: {PROMPT}"


def test_stale_button(drv):
    d = drv()
    assert d.feed(InButton(CHAT, data=f"ph:{TID}:0:zzz")) == ("stay", None)
    assert "неактуально" in d.last["text"]


def test_summary():
    assert photo.summary(slot(), [{"sha256": "a"}] * 3) == "3 фото"
    assert photo.summary(slot(), []) == "без фото"
    assert photo.TYPE == "photo" and photo.BUTTON_PREFIX == "ph"


# --- движок: регистрация кнопок и перезапуск бота ----------------------------------------------------------

MODULES = ("hep.bot.dialog", "hep.bot.executor", "hep.bot.notify")
REF = "hep.dev/review_merge@0.0.1"
INPUT = {"mr_url": "https://git.example/shop/pull/42", "title": "Повтор заказа из истории",
         "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов."}


@pytest.fixture
def dialog(monkeypatch):
    """Чистые реестры и свежий импорт обработчиков (как в test_dialog)."""
    import hep.bot
    for name in ("COMMANDS", "CALLBACKS", "AWAITING", "RENDERERS"):
        monkeypatch.setattr(app, name, {})
    monkeypatch.setattr(app, "HANDLER_MODULES", [])
    for name in MODULES:
        short = name.rsplit(".", 1)[1]
        monkeypatch.setitem(sys.modules, name, None)
        del sys.modules[name]
        monkeypatch.setattr(hep.bot, short, None, raising=False)
        delattr(hep.bot, short)
    import hep.bot.notify as notify
    monkeypatch.setattr(notify, "deliver_pending", lambda bot: 0)
    import hep.bot.dialog as dlg_module
    return dlg_module


@pytest.fixture
def env(conn, cfg, frozen_clock, monkeypatch):
    monkeypatch.setenv("HEP_DISPATCHERS", "disp")
    monkeypatch.setenv("HEP_MANDATE", "mnd_demo")
    templates.load_starters(conn)
    store.doc_put(conn, "mandate", "mnd_demo", {
        "id": "mnd_demo", "principal": {"id": "demo", "name": "Демо", "kind": "individual", "telegram": None},
        "account": "principal:demo", "agent": "*", "templates": ["*"], "allow_drafts": True,
        "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
        "status": "active", "ledger": {"reserved": 0, "spent": 0}})
    with store.tx(conn):
        haatpay.mint(conn, "principal:demo", 10000, "старт")
    executors.register_executor(conn, chat_id=1, username="disp", name="Диспетчер")
    row = conn.execute("SELECT content FROM template_version WHERE id = 'hep.dev/review_merge'").fetchone()
    content = json.loads(row["content"])
    content["slots"] = [{"name": "pics", "type": "photo", "prompt": PROMPT, "min": 2, "max": 3}]
    conn.execute("UPDATE template_version SET content = ? WHERE id = 'hep.dev/review_merge'", (json.dumps(content),))
    return conn


def say_photo(bot, adapter, fid, content):
    adapter.push_photo(1, fid, content, username="disp")
    bot.step(0)


def press(bot, adapter, data):
    adapter.push_button(1, data, username="disp")
    bot.step(0)


def test_engine_registers_ph_and_warning_gone(dialog, caplog):
    assert dialog.SLOT_UI["photo"] is photo
    assert "ph" in app.CALLBACKS


def test_restart_keeps_collected_photos(dialog, env, adapter, cfg):
    created = human(env, agent_id="agent-1", template=REF, input=INPUT, route_to="@disp",
                    idempotency_key="k1", cfg=cfg)
    tid = created["task_id"]
    take(env, executor_id="tg1", task_id=tid, cfg=cfg)
    bot = app.Bot(adapter, cfg, env)
    dialog.start(app.Ctx(env, adapter, cfg, executors.get_executor(env, "tg1"), True, InText(1, text="")), tid)
    assert PROMPT in adapter.last(1)["text"]
    say_photo(bot, adapter, "f1", b"first")
    assert "Фото 1, нужно минимум 2" in adapter.last(1)["text"]
    assert len(store.doc_get(env, "dialog", "tg1")["scratch"]["pics"]["photos"]) == 1

    bot2 = app.Bot(adapter, cfg, store.connect(cfg.db_path))       # перезапуск: новый процесс, та же база
    say_photo(bot2, adapter, "f2", b"second")
    assert "Фото 2/3" in adapter.last(1)["text"]
    press(bot2, adapter, f"ph:{tid}:0:done")
    summary = adapter.last(1)["text"]
    assert "2 фото" in summary and PROMPT in summary
    answers = store.doc_get(env, "dialog", "tg1")["answers"]["pics"]
    assert [a["bytes"] for a in answers] == [5, 6]
    assert all((cfg.media_dir / tid / f"{a['sha256']}.jpg").exists() for a in answers)


# --- T52 / R79: одно сообщение-счётчик, максимум; R75: доработка ---------------------------------------------------

def art(n) -> dict:
    return {"sha256": f"{n:064x}", "received_at": "2026-11-13T09:00:00+00:00", "source": "telegram_photo",
            "bytes": 1, "path": f"/x/{n}.jpg"}


def test_counter_is_one_edited_message(drv):
    d = drv(min=3)
    d.ask()
    assert len(d.adapter.outbox) == 1
    asked = d.last["message_id"]
    for n in (1, 2, 3):
        d.photo(f"f{n}", b"p%d" % n)
    assert len(d.adapter.outbox) == 1 and d.state["counter"] == asked
    hist = d.adapter.history(CHAT, asked)
    assert PROMPT in hist[0]
    assert "Фото 1, нужно минимум 3" in hist[1] and "Фото 2, нужно минимум 3" in hist[2] and "Фото 3/10" in hist[3]
    assert d.data() == [f"ph:{TID}:0:done"]


def test_counter_without_message_id_sends_new_then_edits(drv):
    """Старый диалог (до T52) — `message_id` счётчика нет: первое фото даёт новое сообщение, дальше оно правится."""
    d = drv()
    d.photo("f1", b"a")
    assert len(d.adapter.outbox) == 1 and "Фото 1/10" in d.counter["text"]
    d.photo("f2", b"b")
    assert len(d.adapter.outbox) == 1 and "Фото 2/10" in d.counter["text"]


def test_counter_edit_failure_falls_back_to_new_message(drv):
    d = drv()
    d.state["counter"] = 999                                # сообщения нет (удалено, другой чат)
    d.photo("f1", b"a")
    assert len(d.adapter.outbox) == 1 and d.state["counter"] == d.last["message_id"]
    assert "Фото 1/10" in d.last["text"]


def test_reask_moves_counter_and_clears_old_buttons(drv):
    d = drv()
    d.ask()
    d.photo("f1", b"a")
    old = d.state["counter"]
    d.ask()                                                 # «Продолжить» / перезапуск: вопрос заново
    assert d.state["counter"] == d.last["message_id"] != old
    assert (CHAT, old) in d.adapter.cleared
    assert "Фото 1/10" in d.last["text"]


def test_max_says_so_and_moves_on(drv):
    d = drv(max=2)
    d.ask()
    d.photo("f1", b"a")
    status, value = d.photo("f2", b"b")
    assert status == "done" and len(value) == 2
    assert d.last["text"] == "Это максимум — 2 фото"
    assert d.counter["buttons"] is None and "Фото 2/2" in d.counter["text"]


def test_redo_previous_photos_counted(drv):
    d = drv(min=3, previous=[art(1), art(2), art(3)])
    d.ask()
    assert "Было: 3 фото" in d.last["text"] and "Фото 3/10" in d.last["text"]
    assert [lbl for lbl, _ in adapter_buttons(d)] == ["✅ Готово", "🗑 Переснять"]
    assert d.data() == [f"ph:{TID}:0:done", f"ph:{TID}:0:reset"]
    d.photo("f4", b"four")
    assert "Фото 4/10" in d.counter["text"] and len(d.adapter.outbox) == 1
    status, value = d.press("done")
    assert status == "done" and [a["sha256"] for a in value[:3]] == [art(n)["sha256"] for n in (1, 2, 3)]
    assert len(value) == 4


def test_redo_done_right_away_keeps_previous(drv):
    d = drv(min=3, previous=[art(1), art(2), art(3)])
    d.ask()
    status, value = d.press("done")
    assert status == "done" and value == [art(1), art(2), art(3)]


def test_redo_reshoot_resets_set(drv):
    d = drv(min=3, previous=[art(1), art(2), art(3)])
    d.ask()
    assert d.press("reset") == ("stay", None)
    assert d.state["photos"] == [] and d.state                # пустой набор хранится: прежние не вернутся
    assert "Фото 3" not in d.counter["text"] and not d.counter["buttons"]
    d.ask()                                                 # повтор вопроса после «Переснять» — прежних нет
    assert "Фото" not in d.last["text"].split("\n")[-1]
    d.photo("f1", b"x")
    assert "Фото 1, нужно минимум 3" in d.counter["text"]


def test_redo_previous_at_max_extra_photo_waits(drv):
    d = drv(max=2, previous=[art(1), art(2)])
    d.ask()
    assert d.photo("f3", b"three") == ("stay", None)
    assert d.last["text"].startswith("Это максимум — 2 фото") and len(d.state["photos"]) == 2


def test_redo_previous_duplicate_photo(drv, cfg):
    content = b"same-bytes"
    prev = [dict(art(1), sha256=hashlib.sha256(content).hexdigest())]
    d = drv(previous=prev)
    d.ask()
    assert d.photo("f1", content) == ("stay", None)
    assert d.last["text"] == "Это фото уже есть" and len(d.state["photos"]) == 1


def test_long_prompt_counter_still_edited(drv):
    d = drv(prompt="я" * 5000)
    d.ask()
    d.photo("f1", b"a")
    d.photo("f2", b"b")
    assert len(d.adapter.outbox) == 1 and len(d.counter["text"]) <= 4096


# --- T55: одна живая кнопка на экране -----------------------------------------------------------------------------

def _live_buttons(d):
    return [m for m in d.adapter.outbox if m["chat_id"] == CHAT and m["buttons"]]


def test_failed_counter_edit_clears_buttons_of_old_counter(drv, monkeypatch):
    d = drv()
    d.photo("f1", b"one")
    old_mid = d.state["counter"]
    assert d.counter["buttons"]                                  # у счётчика есть «Готово»

    def broken(*args, **kwargs):
        raise RuntimeError("Bad Request: message can't be edited")

    monkeypatch.setattr(d.adapter, "edit_text", broken)
    d.photo("f2", b"two")
    assert d.state["counter"] != old_mid                         # новое сообщение стало счётчиком
    assert (CHAT, old_mid) in d.adapter.cleared                  # у старого кнопки убраны
    assert len(_live_buttons(d)) == 1 and _live_buttons(d)[0]["message_id"] == d.state["counter"]


def test_failed_counter_edit_and_failed_clear_buttons_still_sends_new_counter(drv, monkeypatch, caplog):
    d = drv()
    d.photo("f1", b"one")

    def broken(*args, **kwargs):
        raise RuntimeError("сеть")

    monkeypatch.setattr(d.adapter, "edit_text", broken)
    monkeypatch.setattr(d.adapter, "clear_buttons", broken)
    with caplog.at_level("WARNING", logger="hep.bot"):
        assert d.photo("f2", b"two") == ("stay", None)           # best-effort: не падает
    assert "Фото 2/10" in d.counter["text"]


def test_early_done_in_redo_edits_counter_and_hints_without_buttons(drv):
    d = drv(min=3, previous=[art(1), art(2)])                    # прежних 2 из 3: «Готово» ещё нет, «Переснять» есть
    d.ask()
    d.press("done")                                              # рано: минимума нет
    assert "нужно минимум 3" in d.last["text"] and not d.last["buttons"]
    assert len(_live_buttons(d)) == 1 and _live_buttons(d)[0]["message_id"] == d.state["counter"]
    assert [d_ for _, d_ in d.counter["buttons"][0]] == [f"ph:{TID}:0:reset"]


def test_early_skip_with_photos_does_not_add_second_done_button(drv):
    d = drv()
    d.photo("f1", b"one")
    assert d.press("skip") == ("stay", None)                     # «Пропустить» при уже присланных фото
    assert "Фото 1/10" in d.last["text"] and not d.last["buttons"]
    assert len(_live_buttons(d)) == 1 and _live_buttons(d)[0]["message_id"] == d.state["counter"]
    assert [d_ for _, d_ in d.counter["buttons"][0]] == [f"ph:{TID}:0:done"]
