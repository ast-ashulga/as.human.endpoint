"""T09: адаптеры чата — разбор апдейтов Telegram, FakeAdapter, полезная нагрузка TelegramAdapter.

Сеть не трогаем: urllib.request.urlopen подменяется заглушкой."""
import io
import json
import urllib.error
from pathlib import Path

import pytest

from hep.bot.adapter import (FakeAdapter, InButton, InLocation, InPhoto, InText, InUnsupported)
from hep.bot.telegram import TelegramAdapter, TelegramError, TelegramNetworkError, parse_update

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "tg_updates.json").read_text(encoding="utf-8"))
TOKEN = "123456:SECRET-token-value"


# --- разбор апдейтов ---------------------------------------------------------

def test_parse_text():
    ev = parse_update(FIXTURES["text"])
    assert isinstance(ev, InText)
    assert (ev.chat_id, ev.username, ev.name) == (555001, "olga_p", "Ольга Петрова")
    assert ev.text == "Привет, есть задания?"
    ev = parse_update(FIXTURES["text_no_username"])
    assert (ev.chat_id, ev.username, ev.name, ev.text) == (555002, None, "Иван", "/start")


def test_parse_button():
    ev = parse_update(FIXTURES["button"])
    assert isinstance(ev, InButton)
    assert (ev.chat_id, ev.username, ev.name) == (555001, "olga_p", "Ольга Петрова")
    assert (ev.data, ev.message_id, ev.callback_id) == ("take:tsk_0a1b2c3d4e", 40, "4382901234567890123")


def _photo_update(sizes):
    upd = json.loads(json.dumps(FIXTURES["photo"]))
    upd["message"]["photo"] = [
        {"file_id": f"f{i}", "file_unique_id": f"u{i}", "width": w, "height": h} for i, (w, h) in enumerate(sizes)]
    return upd


def test_parse_photo_picks_largest_le_1600():
    ev = parse_update(FIXTURES["photo"])
    assert isinstance(ev, InPhoto)
    assert ev.file_id == "AgACphoto_l" and ev.unique_id == "AQADl"        # 1280x960, а не 2560x1920
    assert ev.source == "telegram_photo"
    assert ev.caption == "Вход в магазин" and ev.date == 1794560200 and ev.chat_id == 555001
    # ровно 1600 проходит; порядок размеров в апдейте не важен; сравнение по большей стороне
    assert parse_update(_photo_update([(2560, 1440), (1600, 900), (90, 50), (1280, 720)])).file_id == "f1"
    assert parse_update(_photo_update([(1200, 1599), (800, 600), (1700, 100)])).file_id == "f0"
    # все больше 1600 -> самый маленький
    assert parse_update(_photo_update([(3000, 2000), (2000, 1500), (4000, 3000)])).file_id == "f1"


def test_parse_document_image():
    ev = parse_update(FIXTURES["document_image"])
    assert isinstance(ev, InPhoto)
    assert (ev.file_id, ev.unique_id, ev.source) == ("BQACdoc_img", "AgADdoc", "telegram_document")
    other = parse_update(FIXTURES["document_other"])
    assert isinstance(other, InUnsupported) and other.kind == "document"


def test_parse_location_static_vs_live():
    st = parse_update(FIXTURES["location_static"])
    assert isinstance(st, InLocation)
    assert (st.lat, st.lon, st.live, st.accuracy_m, st.date) == (55.751244, 37.618423, False, 35.5, 1794560400)
    lv = parse_update(FIXTURES["location_live"])
    assert isinstance(lv, InLocation) and lv.live is True and lv.accuracy_m == 12.0


def test_parse_live_update_edited_message():
    ev = parse_update(FIXTURES["location_live_update"])
    assert isinstance(ev, InLocation) and ev.live is True
    assert (ev.lat, ev.lon, ev.chat_id, ev.username) == (55.7513, 37.6185, 555001, "olga_p")
    assert ev.date == 1794560560                                           # edit_date
    # правка текста — не событие
    assert parse_update(FIXTURES["edited_text"]) is None


def test_parse_sticker_unsupported():
    ev = parse_update(FIXTURES["sticker"])
    assert isinstance(ev, InUnsupported) and ev.kind == "sticker" and ev.chat_id == 555001


@pytest.mark.parametrize("name", ["group_message", "supergroup_callback", "channel_post", "chat_id_mismatch",
                                  "inline_callback", "group_live_update"])
def test_parse_ignores_non_private_or_mismatched_chat(name):
    # R12: только личные чаты, где chat.id == from.id; идентичность — числовой from.id
    assert parse_update(FIXTURES[name]) is None


def test_parse_private_chat_still_parsed_and_identity_is_from_id():
    ev = parse_update(FIXTURES["text"])
    assert isinstance(ev, InText) and ev.chat_id == FIXTURES["text"]["message"]["from"]["id"]
    # тот же апдейт, но чат стал группой -> игнор; без from -> игнор
    upd = json.loads(json.dumps(FIXTURES["text"]))
    upd["message"]["chat"]["type"] = "group"
    assert parse_update(upd) is None
    upd = json.loads(json.dumps(FIXTURES["text"]))
    del upd["message"]["from"]
    assert parse_update(upd) is None


def test_poll_advances_offset_for_ignored_updates(tg):
    calls = []
    batches = [[FIXTURES["group_message"], FIXTURES["channel_post"], FIXTURES["supergroup_callback"]], []]

    def fake(method, **params):
        calls.append(params)
        return batches.pop(0)
    tg._call = fake
    assert tg.poll(0) == []
    assert tg.poll(0) == []
    assert calls[1]["offset"] == 100023                                    # max(update_id) + 1, игнорируемые тоже


def test_parse_unknown_update_is_none():
    assert parse_update({"update_id": 1, "my_chat_member": {}}) is None


# --- FakeAdapter -------------------------------------------------------------

def test_fake_adapter_roundtrip():
    fa = FakeAdapter()
    fa.push_text(1, "привет", username="u1", name="Ю Один")
    fa.push_button(1, "take:tsk_1", message_id=7)
    fa.push_location(1, 55.0, 37.0, live=True, accuracy_m=5.0)
    fa.push_photo(1, "ph1", content=b"JPEG1", caption="кап")
    evs = fa.poll(0)
    assert [type(e) for e in evs] == [InText, InButton, InLocation, InPhoto]
    assert evs[0].username == "u1" and evs[0].name == "Ю Один"
    assert evs[1].data == "take:tsk_1" and evs[1].message_id == 7 and evs[1].callback_id
    assert evs[2].live is True and evs[2].accuracy_m == 5.0
    assert evs[3].file_id == "ph1" and evs[3].caption == "кап" and evs[3].source == "telegram_photo"
    assert fa.poll(0) == []                                               # очередь очищена
    assert fa.download("ph1") == b"JPEG1"
    fa.files["x"] = b"X"
    assert fa.download("x") == b"X"

    m1 = fa.send(1, "первое")
    m2 = fa.send(1, "второе", [[("Да", "y"), ("Нет", "n")], [("Ещё", "m")]])
    m3 = fa.send(2, "другому")
    assert m1 < m2 < m3
    assert fa.last(1)["text"] == "второе" and fa.last(1)["message_id"] == m2 and fa.last(1)["kind"] == "text"
    assert fa.buttons(1) == [("Да", "y"), ("Нет", "n"), ("Ещё", "m")]
    assert fa.texts(1) == ["первое", "второе"] and fa.texts(2) == ["другому"]
    assert fa.last(99) is None and fa.buttons(99) == [] and fa.texts(99) == []

    fa.send(1, "без кнопок")
    assert fa.buttons(1) == [("Да", "y"), ("Нет", "n"), ("Ещё", "m")]     # последнее сообщение С кнопками
    fa.clear_buttons(1, m2)
    assert fa.buttons(1) == []
    assert fa.cleared == [(1, m2)]

    rl = fa.request_location(1, "где вы?")
    rk = fa.remove_keyboard(1, "ок")
    assert fa.outbox[-2]["kind"] == "request_location" and fa.outbox[-2]["message_id"] == rl
    assert fa.outbox[-1]["kind"] == "remove_keyboard" and fa.outbox[-1]["message_id"] == rk > rl
    fa.send_photos(1, [b"a", b"b"])
    assert fa.outbox[-1]["kind"] == "photos" and fa.outbox[-1]["photos"] == [b"a", b"b"]
    fa.answer_button("cb1", "готово")
    assert fa.answers == [("cb1", "готово")]
    with pytest.raises(TelegramError, match="file not found"):
        fa.download("нет-такого")


@pytest.mark.parametrize("bad", ["", "x" * 65, "я" * 33])                  # пусто; 65 байт; 66 байт (кириллица — 2 байта)
def test_fake_send_rejects_bad_callback_data(bad):
    fa = FakeAdapter()
    with pytest.raises(ValueError):
        fa.send(1, "текст", [[("Кнопка", bad)]])
    assert fa.outbox == []                                                 # ничего не записано
    fa.send(1, "ок", [[("Кнопка", "x" * 64)]])                             # ровно 64 байта допустимо
    fa.send(1, "ок", [[("Кнопка", "я" * 32)]])


# --- TelegramAdapter: нагрузка и транспорт (сеть подменена) -----------------------

class _Resp:
    def __init__(self, body: bytes):
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeNet:
    """Заглушка urllib.request.urlopen: очередь ответов (dict → JSON, bytes — как есть, исключение — бросается)."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append((req, timeout))
        r = self.responses.pop(0)
        if isinstance(r, BaseException):
            raise r
        if isinstance(r, dict):
            r = json.dumps(r).encode()
        return _Resp(r)


@pytest.fixture
def net(monkeypatch):
    def install(*responses):
        n = FakeNet(*responses)
        monkeypatch.setattr("urllib.request.urlopen", n)
        return n
    return install


@pytest.fixture
def tg():
    ad = TelegramAdapter(TOKEN)
    ad._sleep = lambda s: None
    return ad


class _Recorder:
    def __init__(self, result=None):
        self.calls = []
        self.result = result if result is not None else {"message_id": 77}

    def __call__(self, method, **params):
        self.calls.append((method, params))
        return self.result


def test_send_payload_has_no_parse_mode(tg):
    tg._call = rec = _Recorder()
    assert tg.send(5, "текст") == 77
    assert tg.send(5, "с кнопками", [[("Взять", "take:t1"), ("Скрыть", "hide:t1")], [("Ещё", "x")]]) == 77
    assert tg.request_location(5, "где вы?") == 77
    assert tg.remove_keyboard(5, "ок") == 77
    for method, params in rec.calls:
        assert method == "sendMessage"
        assert "parse_mode" not in params
        assert params["chat_id"] == 5
    assert "reply_markup" not in rec.calls[0][1]
    assert rec.calls[1][1]["reply_markup"] == {"inline_keyboard": [
        [{"text": "Взять", "callback_data": "take:t1"}, {"text": "Скрыть", "callback_data": "hide:t1"}],
        [{"text": "Ещё", "callback_data": "x"}]]}
    assert rec.calls[2][1]["reply_markup"] == {
        "keyboard": [[{"text": "📍 Отправить геопозицию", "request_location": True}]],
        "resize_keyboard": True, "one_time_keyboard": True}
    assert rec.calls[3][1]["reply_markup"] == {"remove_keyboard": True}


@pytest.mark.parametrize("bad", ["", "x" * 65, "я" * 33])
def test_telegram_send_rejects_bad_callback_data(tg, bad):
    tg._call = rec = _Recorder()
    with pytest.raises(ValueError):
        tg.send(5, "текст", [[("Кнопка", bad)]])
    assert rec.calls == []
    tg.send(5, "ок", [[("Кнопка", "x" * 64)]])
    assert len(rec.calls) == 1


def test_clear_buttons_and_answer(tg):
    tg._call = rec = _Recorder(True)
    tg.clear_buttons(5, 40)
    tg.answer_button("cb", "ок")
    tg.answer_button("cb2")
    assert rec.calls[0] == ("editMessageReplyMarkup", {"chat_id": 5, "message_id": 40,
                                                       "reply_markup": {"inline_keyboard": []}})
    assert rec.calls[1] == ("answerCallbackQuery", {"callback_query_id": "cb", "text": "ок"})
    assert rec.calls[2] == ("answerCallbackQuery", {"callback_query_id": "cb2"})


def test_clear_buttons_ignores_not_modified(tg):
    def boom(method, **p):
        raise TelegramError("Bad Request: message is not modified: specified new message content ...", 400)
    tg._call = boom
    tg.clear_buttons(5, 40)                                                # не падает

    def other(method, **p):
        raise TelegramError("Bad Request: chat not found", 400)
    tg._call = other
    with pytest.raises(TelegramError):
        tg.clear_buttons(5, 40)


def test_call_posts_json_and_returns_result(tg, net):
    n = net({"ok": True, "result": {"message_id": 9}})
    assert tg._call("sendMessage", chat_id=1, text="привет") == {"message_id": 9}
    req, _ = n.requests[0]
    assert req.full_url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert req.get_method() == "POST"
    assert req.get_header("Content-type") == "application/json"
    assert json.loads(req.data.decode("utf-8")) == {"chat_id": 1, "text": "привет"}


def test_call_not_ok_raises_with_description_without_token(tg, net):
    net({"ok": False, "error_code": 400, "description": "Bad Request: chat not found"})
    with pytest.raises(TelegramError) as ei:
        tg._call("sendMessage", chat_id=1, text="x")
    assert "chat not found" in str(ei.value) and ei.value.error_code == 400
    assert TOKEN not in str(ei.value) and TOKEN not in repr(ei.value)
    assert not isinstance(ei.value, TelegramNetworkError)


def test_call_http_error_body_parsed(tg, net):
    body = json.dumps({"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"})
    err = urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", 403, "Forbidden", {},
                                 io.BytesIO(body.encode()))
    net(err)
    with pytest.raises(TelegramError) as ei:
        tg._call("sendMessage", chat_id=1, text="x")
    assert "blocked by the user" in str(ei.value) and ei.value.error_code == 403
    assert TOKEN not in str(ei.value)


def test_call_network_error_hides_token(tg, net):
    net(urllib.error.URLError(f"connection refused to https://api.telegram.org/bot{TOKEN}/getMe"))
    with pytest.raises(TelegramNetworkError) as ei:
        tg._call("getMe")
    assert TOKEN not in str(ei.value) and TOKEN not in repr(ei.value)
    assert TOKEN not in repr(tg) and TOKEN not in str(tg)


def test_poll_offset_and_allowed_updates(tg):
    calls = []
    batches = [[FIXTURES["text"], FIXTURES["sticker"], {"update_id": 100012, "my_chat_member": {}}], []]

    def fake(method, **params):
        calls.append((method, params))
        return batches.pop(0)
    tg._call = fake
    evs = tg.poll(25)
    assert [type(e) for e in evs] == [InText, InUnsupported]               # лишний апдейт отфильтрован
    assert calls[0][0] == "getUpdates"
    assert calls[0][1]["timeout"] == 25
    assert calls[0][1]["allowed_updates"] == ["message", "edited_message", "callback_query"]
    assert not calls[0][1].get("offset")
    assert tg.poll(25) == []
    assert calls[1][1]["offset"] == 100013                                 # последний update_id + 1


def test_poll_skips_malformed_update(tg):
    tg._call = lambda method, **p: [{"update_id": 5, "message": "мусор"}, FIXTURES["text"]]
    evs = tg.poll(0)
    assert len(evs) == 1 and isinstance(evs[0], InText)


def test_poll_retries_network_errors_with_pause(tg):
    sleeps, calls = [], []
    tg._sleep = sleeps.append

    def flaky(method, **params):
        calls.append(method)
        if len(calls) < 3:
            raise TelegramNetworkError("сеть недоступна")
        return [FIXTURES["text"]]
    tg._call = flaky
    evs = tg.poll(25)
    assert len(evs) == 1 and len(calls) == 3 and len(sleeps) == 2 and all(s > 0 for s in sleeps)


def test_poll_gives_up_after_retries_returns_empty(tg):
    sleeps = []
    tg._sleep = sleeps.append

    def down(method, **params):
        raise TelegramNetworkError("сеть недоступна")
    tg._call = down
    assert tg.poll(25) == []                                               # цикл бота не падает
    assert sleeps


def test_poll_api_error_propagates(tg):
    def conflict(method, **params):
        raise TelegramError("Conflict: terminated by other getUpdates request", 409)
    tg._call = conflict
    with pytest.raises(TelegramError):
        tg.poll(0)


def test_send_photos_multipart(tg, net):
    n = net({"ok": True, "result": [{"message_id": 1}, {"message_id": 2}]})
    tg.send_photos(5, [b"\xff\xd8AAA", b"\xff\xd8BBB"])
    req, _ = n.requests[0]
    assert req.full_url.endswith("/sendMediaGroup")
    ctype = req.get_header("Content-type")
    assert ctype.startswith("multipart/form-data; boundary=")
    body = req.data
    assert b"\xff\xd8AAA" in body and b"\xff\xd8BBB" in body
    assert b'name="chat_id"' in body and b'name="media"' in body
    boundary = ctype.split("boundary=")[1].encode()
    assert body.count(b"--" + boundary) == 5                               # chat_id, media, 2 файла, закрытие
    assert b"parse_mode" not in body
    media = body.split(b'name="media"')[1].split(b"\r\n\r\n", 1)[1].split(b"\r\n--", 1)[0]
    assert [m["type"] for m in json.loads(media)] == ["photo", "photo"]
    assert all(m["media"].startswith("attach://") for m in json.loads(media))


def test_send_photos_chunks_and_single(tg):
    calls = []

    def rec(method, _files=None, **params):
        calls.append((method, len(_files or {}), params))
        return []
    tg._call = rec
    tg.send_photos(5, [b"%d" % i for i in range(11)])                      # 10 + 1
    assert [(c[0], c[1]) for c in calls] == [("sendMediaGroup", 10), ("sendPhoto", 1)]   # в альбоме минимум 2
    calls.clear()
    tg.send_photos(5, [])
    assert calls == []


def test_download(tg, net):
    n = net({"ok": True, "result": {"file_id": "F", "file_path": "photos/file_1.jpg"}}, b"\xff\xd8IMG")
    assert tg.download("F") == b"\xff\xd8IMG"
    assert n.requests[0][0].full_url.endswith("/getFile")
    assert json.loads(n.requests[0][0].data) == {"file_id": "F"}
    assert n.requests[1][0].full_url == f"https://api.telegram.org/file/bot{TOKEN}/photos/file_1.jpg"


# --- T49: edit_text, set_commands, get_me ---------------------------------------------------

def test_fake_edit_text_changes_text_and_buttons_and_keeps_history():
    fa = FakeAdapter()
    mid = fa.send(5, "Счётчик: 1", [[("Дальше", "x:1")]])
    fa.edit_text(5, mid, "Счётчик: 2", [[("Дальше", "x:2")]])
    assert fa.last(5)["text"] == "Счётчик: 2" and fa.last(5)["buttons"] == [[("Дальше", "x:2")]]
    fa.edit_text(5, mid, "Счётчик: 3")                                  # buttons=None — кнопки убраны
    assert fa.last(5)["text"] == "Счётчик: 3" and fa.last(5)["buttons"] is None
    assert [(e["chat_id"], e["message_id"], e["text"], e["buttons"]) for e in fa.edits] == [
        (5, mid, "Счётчик: 2", [[("Дальше", "x:2")]]), (5, mid, "Счётчик: 3", None)]
    assert fa.history(5, mid) == ["Счётчик: 1", "Счётчик: 2", "Счётчик: 3"]
    assert len(fa.outbox) == 1                                          # правка — не новое сообщение


def test_fake_edit_text_unknown_message_and_bad_buttons():
    fa = FakeAdapter()
    mid = fa.send(5, "текст")
    with pytest.raises(TelegramError):
        fa.edit_text(5, mid + 100, "нет такого")
    with pytest.raises(TelegramError):
        fa.edit_text(6, mid, "чужой чат")
    with pytest.raises(ValueError):
        fa.edit_text(5, mid, "кнопка", [[("Плохая", "я" * 40)]])
    assert fa.last(5)["text"] == "текст"


def test_fake_set_commands_and_get_me():
    fa = FakeAdapter()
    assert fa.get_me()["username"] == "fake_bot"
    fa.set_commands([("tasks", "Задачи"), ("my", "Мои")])
    assert fa.commands == [("tasks", "Задачи"), ("my", "Мои")]


def test_edit_text_payload(tg):
    tg._call = rec = _Recorder(True)
    tg.edit_text(5, 40, "Новый текст", [[("Да", "y:1")]])
    tg.edit_text(5, 40, "Без кнопок")
    assert rec.calls[0] == ("editMessageText", {
        "chat_id": 5, "message_id": 40, "text": "Новый текст",
        "reply_markup": {"inline_keyboard": [[{"text": "Да", "callback_data": "y:1"}]]}})
    assert rec.calls[1] == ("editMessageText", {"chat_id": 5, "message_id": 40, "text": "Без кнопок",
                                                "reply_markup": {"inline_keyboard": []}})
    assert all("parse_mode" not in p for _, p in rec.calls)


def test_edit_text_rejects_bad_callback_data(tg):
    tg._call = rec = _Recorder(True)
    with pytest.raises(ValueError):
        tg.edit_text(5, 40, "текст", [[("Кнопка", "x" * 65)]])
    assert rec.calls == []


def test_edit_text_ignores_not_modified_only(tg):
    def not_modified(method, **p):
        raise TelegramError("Bad Request: message is not modified: specified new message content ...", 400)
    tg._call = not_modified
    tg.edit_text(5, 40, "тот же текст")                                  # не падает

    def other(method, **p):
        raise TelegramError("Bad Request: message to edit not found", 400)
    tg._call = other
    with pytest.raises(TelegramError):
        tg.edit_text(5, 40, "текст")


def test_set_commands_and_get_me_payload(tg):
    tg._call = rec = _Recorder(True)
    tg.set_commands([("tasks", "Доступные задачи"), ("my", "Мои задачи")])
    assert rec.calls[0] == ("setMyCommands", {"commands": [
        {"command": "tasks", "description": "Доступные задачи"},
        {"command": "my", "description": "Мои задачи"}]})
    tg._call = rec = _Recorder({"id": 1, "username": "hep_bot", "first_name": "HEP"})
    assert tg.get_me()["username"] == "hep_bot"
    assert rec.calls == [("getMe", {})]
