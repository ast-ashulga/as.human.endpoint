"""TelegramAdapter (urllib, long polling, разбор апдейтов). Бот ничего не знает о Telegram, кроме этого файла.

Только stdlib; без вебхуков и без parse_mode. Токен нигде не логируется и не попадает в тексты исключений."""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.client import HTTPException

from hep.bot.adapter import (Button, Incoming, InButton, InLocation, InPhoto, InText, InUnsupported,
                             check_buttons)

log = logging.getLogger("hep.bot.telegram")

API = "https://api.telegram.org"
ALLOWED_UPDATES = ["message", "edited_message", "callback_query"]
LOCATION_BUTTON = "📍 Отправить геопозицию"
MAX_PHOTO_SIDE = 1600                       # px: самый крупный размер не больше этого (docs/telegram-bot.md)
ALBUM_MAX = 10
RETRY_PAUSES = (1, 2, 4)                    # секунды между повторами poll при сетевых ошибках
_UNSUPPORTED_KINDS = ("sticker", "video", "voice", "audio", "video_note", "animation", "contact", "poll", "dice")


class TelegramError(Exception):
    """Ответ Bot API с ok=false (или HTTP-ошибка). str() — описание от Telegram, без токена."""

    def __init__(self, description: str, error_code: int | None = None, retry_after: int | None = None):
        super().__init__(description)
        self.description = description
        self.error_code = error_code
        self.retry_after = retry_after


class TelegramNetworkError(TelegramError):
    """Сеть недоступна / таймаут / обрыв. Текст не содержит URL (в нём токен)."""


# --- разбор апдейтов -----------------------------------------------------------

def _name(user: dict) -> str | None:
    return " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p) or None


def _pick_photo_size(sizes: list[dict]) -> dict:
    """Самый крупный размер с max(width, height) <= 1600; если таких нет — самый маленький."""
    def side(s: dict) -> int:
        return max(s.get("width") or 0, s.get("height") or 0)
    fitting = [s for s in sizes if side(s) <= MAX_PHOTO_SIDE]
    return max(fitting, key=side) if fitting else min(sizes, key=side)


def _private_actor(user: dict | None, chat: dict | None) -> tuple[int, str | None, str | None] | None:
    """Личность исполнителя — числовой from.id. Принимаем только личные чаты, где chat.id == from.id (R12):
    в группе chat.id — это группа, а не человек, и по нему нельзя ни считать личность, ни проверять права."""
    user, chat = user or {}, chat or {}
    uid = user.get("id")
    if not isinstance(uid, int) or isinstance(uid, bool):
        return None
    if chat.get("type") != "private" or chat.get("id") != uid:
        return None
    return uid, user.get("username"), _name(user)


def parse_update(update: dict) -> Incoming | None:
    """Чистая функция: апдейт Bot API → Incoming | None (None — апдейт HEP не интересен: не личный чат,
    chat.id != from.id, кнопка без сообщения (inline-режим), правка текста, неизвестный тип)."""
    cq = update.get("callback_query")
    if cq is not None:
        data = cq.get("data")
        msg = cq.get("message")
        if data is None or not msg:
            return None
        who = _private_actor(cq.get("from"), msg.get("chat"))
        if who is None:
            return None
        return InButton(*who, data=data, message_id=msg.get("message_id") or 0, callback_id=str(cq.get("id", "")))

    edited = update.get("edited_message")
    if edited is not None:
        # обновление живой трансляции геопозиции; правки текста и прочего — не события
        loc = edited.get("location")
        if not loc:
            return None
        who = _private_actor(edited.get("from"), edited.get("chat"))
        if who is None:
            return None
        return InLocation(*who, lat=loc["latitude"], lon=loc["longitude"], live=True,
                          accuracy_m=loc.get("horizontal_accuracy"),
                          date=edited.get("edit_date") or edited.get("date") or 0)

    msg = update.get("message")
    if msg is None:
        return None
    who = _private_actor(msg.get("from"), msg.get("chat"))
    if who is None:
        return None

    if "text" in msg:
        return InText(*who, text=msg["text"])
    if "venue" in msg:                                      # venue несёт и location — проверяем до неё
        return InUnsupported(*who, kind="venue")
    loc = msg.get("location")
    if loc:
        return InLocation(*who, lat=loc["latitude"], lon=loc["longitude"], live="live_period" in loc,
                          accuracy_m=loc.get("horizontal_accuracy"), date=msg.get("date") or 0)
    if msg.get("photo"):
        p = _pick_photo_size(msg["photo"])
        return InPhoto(*who, file_id=p["file_id"], unique_id=p.get("file_unique_id") or "",
                       date=msg.get("date") or 0, caption=msg.get("caption"), source="telegram_photo")
    doc = msg.get("document")
    if doc:
        if str(doc.get("mime_type") or "").startswith("image/"):
            return InPhoto(*who, file_id=doc["file_id"], unique_id=doc.get("file_unique_id") or "",
                           date=msg.get("date") or 0, caption=msg.get("caption"), source="telegram_document")
        return InUnsupported(*who, kind="document")
    for kind in _UNSUPPORTED_KINDS:
        if kind in msg:
            return InUnsupported(*who, kind=kind)
    return InUnsupported(*who, kind="other")


# --- транспорт -----------------------------------------------------------------

def _multipart(params: dict, files: dict[str, bytes]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = bytearray()
    for k, v in params.items():
        val = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        out += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n').encode("utf-8")
        out += val.encode("utf-8") + b"\r\n"
    for k, content in files.items():
        out += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{k}.jpg"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode("utf-8")
        out += content + b"\r\n"
    out += f"--{boundary}--\r\n".encode("utf-8")
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def _inline_keyboard(buttons: list[list[Button]]) -> dict:
    check_buttons(buttons)                                  # callback_data: 1..64 байта, иначе ValueError
    return {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row]
                                for row in buttons]}


class TelegramAdapter:
    """Реализует ChatAdapter поверх Telegram Bot API (long polling через getUpdates)."""

    def __init__(self, token: str, timeout: int = 25):
        self._token = token
        self.timeout = timeout
        self._offset: int | None = None
        self._sleep = time.sleep

    def __repr__(self) -> str:
        return "TelegramAdapter(token=***)"

    # --- низкий уровень ---
    def _fetch(self, req: urllib.request.Request, timeout: float) -> bytes:
        """urlopen с переводом ошибок в TelegramError / TelegramNetworkError (без URL в тексте)."""
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode("utf-8"))
            except Exception:
                body = {}
            params = body.get("parameters") or {}
            raise TelegramError(body.get("description") or f"HTTP {e.code}", body.get("error_code") or e.code,
                                params.get("retry_after")) from None
        except (urllib.error.URLError, OSError, HTTPException) as e:
            raise TelegramNetworkError(f"сетевая ошибка: {type(e).__name__}") from None

    def _call(self, method: str, _files: dict[str, bytes] | None = None, **params):
        """POST в Bot API: JSON, а с _files (байты) — multipart/form-data. Возвращает result."""
        url = f"{API}/bot{self._token}/{method}"
        if _files:
            data, ctype = _multipart(params, _files)
        else:
            data, ctype = json.dumps(params, ensure_ascii=False).encode("utf-8"), "application/json"
        req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": ctype})
        http_timeout = (params.get("timeout") or 0) + 10 if method == "getUpdates" else self.timeout + 10
        raw = self._fetch(req, http_timeout)
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise TelegramNetworkError("некорректный ответ Telegram") from None
        if not body.get("ok"):
            raise TelegramError(body.get("description") or "unknown error", body.get("error_code"),
                                (body.get("parameters") or {}).get("retry_after"))
        return body.get("result")

    # --- ChatAdapter ---
    def poll(self, timeout: int) -> list[Incoming]:
        params: dict = {"timeout": timeout, "allowed_updates": ALLOWED_UPDATES}
        if self._offset is not None:
            params["offset"] = self._offset
        updates = None
        for attempt in range(len(RETRY_PAUSES) + 1):
            try:
                updates = self._call("getUpdates", **params)
                break
            except TelegramError as e:
                retryable = isinstance(e, TelegramNetworkError) or e.error_code == 429 or (e.error_code or 0) >= 500
                if not retryable:
                    raise
                if attempt == len(RETRY_PAUSES):
                    log.warning("getUpdates: %d неудачных попыток подряд (%s), пропускаем цикл",
                                attempt + 1, e.description)
                    return []
                pause = min(e.retry_after, 30) if e.retry_after else RETRY_PAUSES[attempt]
                log.warning("getUpdates: %s; повтор через %s с", e.description, pause)
                self._sleep(pause)
        out: list[Incoming] = []
        for upd in updates or []:
            uid = upd.get("update_id") if isinstance(upd, dict) else None
            if isinstance(uid, int):
                self._offset = max(self._offset or 0, uid + 1)     # подтверждаем следующим getUpdates
            try:
                ev = parse_update(upd)
            except Exception:
                log.warning("не удалось разобрать апдейт %s, пропущен", uid, exc_info=True)
                continue
            if ev is not None:
                out.append(ev)
        return out

    def send(self, chat_id: int, text: str, buttons: list[list[Button]] | None = None) -> int:
        params: dict = {"chat_id": chat_id, "text": text}
        if buttons:
            params["reply_markup"] = _inline_keyboard(buttons)
        return self._call("sendMessage", **params)["message_id"]

    def request_location(self, chat_id: int, text: str) -> int:
        markup = {"keyboard": [[{"text": LOCATION_BUTTON, "request_location": True}]],
                  "resize_keyboard": True, "one_time_keyboard": True}
        return self._call("sendMessage", chat_id=chat_id, text=text, reply_markup=markup)["message_id"]

    def remove_keyboard(self, chat_id: int, text: str) -> int:
        return self._call("sendMessage", chat_id=chat_id, text=text,
                          reply_markup={"remove_keyboard": True})["message_id"]

    def clear_buttons(self, chat_id: int, message_id: int) -> None:
        try:
            self._call("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id,
                       reply_markup={"inline_keyboard": []})
        except TelegramError as e:
            if "message is not modified" not in e.description:
                raise

    def edit_text(self, chat_id: int, message_id: int, text: str, buttons: list[list[Button]] | None = None) -> None:
        """editMessageText; buttons=None (или пусто) убирает кнопки. «message is not modified» — не ошибка."""
        markup = _inline_keyboard(buttons) if buttons else {"inline_keyboard": []}
        try:
            self._call("editMessageText", chat_id=chat_id, message_id=message_id, text=text, reply_markup=markup)
        except TelegramError as e:
            if "message is not modified" not in e.description:
                raise

    def set_commands(self, commands: list[tuple[str, str]]) -> None:
        """setMyCommands: меню «/» — пары (команда без «/», описание)."""
        self._call("setMyCommands", commands=[{"command": c, "description": d} for c, d in commands])

    def get_me(self) -> dict:
        return self._call("getMe")

    def answer_button(self, callback_id: str, text: str | None = None) -> None:
        params: dict = {"callback_query_id": callback_id}
        if text:
            params["text"] = text
        try:
            self._call("answerCallbackQuery", **params)
        except TelegramError as e:
            # после простоя бота кнопка «протухает» — это не ошибка диалога
            if "query is too old" not in e.description and "query ID is invalid" not in e.description:
                raise
            log.info("answerCallbackQuery: %s", e.description)

    def send_photos(self, chat_id: int, photos: list[bytes]) -> None:
        for i in range(0, len(photos), ALBUM_MAX):
            chunk = photos[i:i + ALBUM_MAX]
            if len(chunk) == 1:                                    # в альбоме минимум 2 элемента
                self._call("sendPhoto", _files={"photo": chunk[0]}, chat_id=chat_id)
                continue
            files = {f"p{n}": b for n, b in enumerate(chunk)}
            media = [{"type": "photo", "media": f"attach://{name}"} for name in files]
            self._call("sendMediaGroup", _files=files, chat_id=chat_id, media=media)

    def download(self, file_id: str) -> bytes:
        info = self._call("getFile", file_id=file_id)
        url = f"{API}/file/bot{self._token}/{urllib.parse.quote(info['file_path'], safe='/')}"
        return self._fetch(urllib.request.Request(url, method="GET"), self.timeout + 10)
