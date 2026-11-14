"""Доставка событий (T12): `event_delivery` → рендерер → адаптер → `mark_delivered`.

Рендерер: `@renderer(kind)` из `hep.bot.app`, вызывается как `fn(conn, cfg, event, recipient, ctx)` (R21) и возвращает
список сообщений `(text, buttons, photos)`; `event` — строка `store.pending_deliveries` (`event_id`, `kind`, `task_id`,
`data`, `created_at`), `recipient` — `'tg<chat_id>'`, `ctx` — обычный `app.Ctx` получателя, собранный на эту доставку
(`ctx.executor` — зарегистрированный исполнитель-получатель или минимальный словарь, `ctx.is_dispatcher` — по `executors.is_dispatcher`
(R10), `ctx.ev` — синтетическое входящее из его чата, `ctx.reply` шлёт ему; нужен, например, для `dialog.start_redo(ctx, …)`). Пустой список — «этому получателю ничего слать» (например, предложение уже
не актуально). Текст — не длиннее лимита Telegram (здесь он ещё и обрезается как страховка), без `parse_mode`.

Гарантии (R13):
- доставка отмечается только после успешной отправки; повтор после перезапуска возможен лишь для сообщения, отправленного
  за миг до сбоя записи (at-least-once);
- временная ошибка (сеть, 429, 5xx, прочие) — доставка остаётся в очереди, шаг прерывается, повтор на следующем шаге;
- постоянная ошибка получателя (403 «бот заблокирован», 400 «чат не найден» и т. п.) — доставка закрывается как
  пропущенная (`mark_delivered` без отправки) со строкой в логе: повторять бесполезно; 401 (плохой токен) к ним не относится;
- неклассифицированная ошибка (рендерер упал, отправка упала не по вине Telegram, например неверные кнопки) считается в памяти бота
  по ключу (event_id, recipient); после `MAX_ATTEMPTS` (5) неудачных шагов доставка закрывается как пропущенная (предупреждение в логе),
  чтобы «ядовитые» строки не забивали окно `pending_deliveries(limit=100)`. Временные ошибки Telegram (сеть, 429, 5xx, 401) в счёт
  не идут: строка остаётся в очереди, пока Telegram недоступен;
- у события нет рендерера — доставка закрывается как пропущенная (лог). Рендереры других видов событий добавляют T44–T46.
"""
import logging
import re

from hep import clock, core, store
from hep.bot import app, dialog, dispatcher, executor
from hep.bot.adapter import Incoming
from hep.bot.app import MAX_TEXT, Ctx, renderer
from hep.bot.telegram import TelegramError, TelegramNetworkError
from hep.core import _task, executors
from hep.errors import HepError

log = logging.getLogger("hep.bot")

PERMANENT_CODES = (400, 403)
MAX_ATTEMPTS = 5          # неудачных шагов (не по вине Telegram) до закрытия доставки как пропущенной
_RECIPIENT = re.compile(r"tg([0-9]+)")


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def _scrub(bot, text: str) -> str:
    token = getattr(bot.cfg, "tg_token", None)
    return text.replace(token, "***") if token else text


def _title(conn, task_id) -> str:
    try:
        return core.executor_view(conn, task_id)["title"] or "Задание"
    except HepError:
        return "Задание"


# --- рендереры скелета ---------------------------------------------------------------------------------------------

@renderer("task.offered")
def render_offered(conn, cfg, event, recipient, ctx):
    """Предложение подходящему исполнителю. Состояние проверяется в момент доставки через `core.available_tasks`
    (R19): задание уже взято/отменено/скрыто/адресовано другому/получатель занят — ничего не шлём."""
    view = next((v for v in core.available_tasks(conn, recipient, cfg) if v["task_id"] == event["task_id"]), None)
    if view is None:
        return []
    who = core.get_executor(conn, recipient)
    for_dispatcher = bool(who) and core.is_dispatcher(who, cfg)
    return [(executor.offer_text(conn, view, cfg, for_dispatcher=for_dispatcher),
             executor.offer_buttons(view["task_id"]), [])]


def _task_of(conn, task_id) -> dict | None:
    if not task_id:
        return None
    with store.tx(conn):
        return _task.load(conn, task_id)


def _local(cfg, iso) -> str:
    return clock.fmt_local(clock.parse_iso(iso), cfg.tz) if iso else "—"


def _clear_dialog(conn, recipient: str, task_id) -> None:
    """«Очистить диалог» (R32): документ диалога сбрасывается, только если он про эту задачу; чужое ожидание текста
    (`await`) остаётся, кроме ожидания причины отказа именно от этой задачи. `dialog.py` не трогаем."""
    if not task_id:
        return
    with store.tx(conn):
        cur = store.doc_get(conn, "dialog", recipient)
        if not cur:
            return
        wait = cur.get("await")
        stale_wait = (isinstance(wait, dict) and wait.get("kind") == "abort_other"
                      and (wait.get("payload") or {}).get("task_id") == task_id)
        if cur.get("task_id") == task_id:
            store.doc_put(conn, "dialog", recipient, {"await": None if stale_wait else wait})
        elif stale_wait:
            cur["await"] = None
            store.doc_put(conn, "dialog", recipient, cur)


def _untaken_for(conn, event, recipient: str) -> bool:
    """Предложение, которое получатель не брал (R35): у задачи есть строка в базе, и исполнитель — не он."""
    task = _task_of(conn, event["task_id"])
    return task is not None and task.get("executor_id") != recipient


@renderer("task.settled")
def render_settled(conn, cfg, event, recipient, ctx):
    net = (event.get("data") or {}).get("net")
    return [(_clip(f"✅ „{_title(conn, event['task_id'])}“ принято! +{net} ħ на кошелёк."), None, [])]


@renderer("task.cancelled")
def render_cancelled(conn, cfg, event, recipient, ctx):
    title = _title(conn, event["task_id"])
    if _untaken_for(conn, event, recipient):
        return [(_clip(f"⛔ Предложение „{title}“ отменено"), None, [])]
    reason = (event.get("data") or {}).get("reason") or "причина не указана"
    _clear_dialog(conn, recipient, event["task_id"])
    return [(_clip(f"⛔ „{title}“ — отменено агентом: {reason}"), None, [])]


@renderer("task.expired")
def render_expired(conn, cfg, event, recipient, ctx):
    title = _title(conn, event["task_id"])
    if _untaken_for(conn, event, recipient):
        return [(_clip(f"⛔ Предложение „{title}“ закрыто: срок вышел"), None, [])]
    _clear_dialog(conn, recipient, event["task_id"])
    return [(_clip(f"⛔ „{title}“ — закрыто: срок задания вышел"), None, [])]


@renderer("task.timeout")
def render_timeout(conn, cfg, event, recipient, ctx):
    text = f"⛔ „{_title(conn, event['task_id'])}“ — срок вышел"
    outcome = executor.ABORT_OUTCOMES.get((event.get("data") or {}).get("outcome"))
    _clear_dialog(conn, recipient, event["task_id"])
    return [(_clip(f"{text}\n{outcome}" if outcome else text), None, [])]


def _busy_with_other(ctx, task_id) -> bool:
    """Идёт диалог по другой взятой задаче этого исполнителя (как в `executor.on_my`, R54): её не сбиваем."""
    other = (store.doc_get(ctx.conn, "dialog", ctx.executor["id"]) or {}).get("task_id")
    if not other or other == task_id:
        return False
    return any(v["task_id"] == other and v["state"] == "accepted" for v in core.my_tasks(ctx.conn, ctx.executor["id"]))


@renderer("task.redo")
def render_redo(conn, cfg, event, recipient, ctx):
    """Уведомление, затем слоты заново (`dialog.start_redo`, он шлёт через `ctx`, поэтому уведомление тоже уходит через
    `ctx.reply`, чтобы порядок сохранился, а рендерер возвращает пустой список). Занят другим заданием — одно сообщение
    с отсылкой к /my. Комментарий — из `executor_view['redo_comment']` (R43). Состояние проверяется при доставке:
    задача уже не `accepted` у этого получателя (сдана снова, отказ, отмена, срок) — слать нечего."""
    task_id = event["task_id"]
    try:
        view = core.executor_view(conn, task_id)              # применяет просроченные таймеры задачи
    except HepError:
        return []
    task = _task_of(conn, task_id)
    if task is None or task.get("state") != "accepted" or task.get("executor_id") != recipient:
        return []
    comment = view.get("redo_comment") or (event.get("data") or {}).get("comment") or "без комментария"
    notice = (f"✏️ Заказчик просит доработать „{view['title'] or 'Задание'}“: {comment}. "
              f"Сдать до {_local(cfg, view.get('complete_by'))}")
    if _busy_with_other(ctx, task_id):
        return [(_clip(f"{notice}\nВернитесь к доработке через /my"), None, [])]
    ctx.reply(notice)
    dialog.start_redo(ctx, task_id, comment)
    return []


@renderer("task.disputed")
def render_disputed(conn, cfg, event, recipient, ctx):
    """Исполнителю — уведомление, диспетчеру — сообщение с кнопками (`dispatcher.dispute_message`); человек в двух
    ролях получает оба. Диспетчерская часть — только пока задача ещё `disputed` (решённый спор кнопками не шлём)."""
    task = _task_of(conn, event["task_id"])
    if task is None:
        return []
    out = []
    if task.get("executor_id") == recipient:
        reason = ((event.get("data") or {}).get("reason")
                  or ((task.get("extra") or {}).get("dispute") or {}).get("reason") or "причина не указана")
        out.append((_clip(f"⚖️ Заказчик оспорил „{_title(conn, task['id'])}“: {reason}. Решит диспетчер"), None, []))
    if ctx.is_dispatcher and task.get("state") == "disputed":
        text, buttons = dispatcher.dispute_message(ctx, task)
        out.append((_clip(text), buttons or None, []))
    return out


def _resolved_by(task: dict, recipient: str) -> bool:
    """Спор решил сам получатель (последний переход в истории — его, `actor` = id диспетчера): подтверждение он уже
    получил в ответе на кнопку или /resolve, «Спор закрыт» ему не дублируем."""
    history = task.get("history") or []
    return bool(history) and history[-1].get("actor") == recipient


@renderer("task.refunded")
def render_refunded(conn, cfg, event, recipient, ctx):
    task = _task_of(conn, event["task_id"])
    if task is None:
        return []
    out = []
    if task.get("executor_id") == recipient:
        out.append((_clip(f"⚖️ Спор по „{_title(conn, task['id'])}“ решён в пользу заказчика"), None, []))
    if ctx.is_dispatcher and not _resolved_by(task, recipient):
        out.append(("Спор закрыт", None, []))
    return out


# --- доставка ---------------------------------------------------------------------------------------------------------

def _mark(conn, row) -> None:
    with store.tx(conn):
        store.mark_delivered(conn, row["event_id"], row["recipient"])


def _is_permanent(e: Exception) -> bool:
    return (isinstance(e, TelegramError) and not isinstance(e, TelegramNetworkError)
            and e.error_code in PERMANENT_CODES)


def _delivery_ctx(bot, recipient: str, chat_id: int) -> Ctx:
    """Ctx получателя для рендерера (R21): исполнитель из базы или минимальный словарь, как у `Bot._handle`."""
    executor_doc = core.get_executor(bot.conn, recipient) or {
        "id": recipient, "chat_id": chat_id, "username": None, "name": recipient, "skills": []}
    return Ctx(bot.conn, bot.adapter, bot.cfg, executor_doc, executors.is_dispatcher(executor_doc, bot.cfg),
               Incoming(chat_id, executor_doc.get("username"), executor_doc.get("name")))


def _failures(bot) -> dict:
    """Счётчик неудач (event_id, recipient) → число; живёт в памяти бота (после перезапуска счёт начинается заново)."""
    if not hasattr(bot, "_delivery_failures"):
        bot._delivery_failures = {}
    return bot._delivery_failures


def _on_error(bot, row, what: str, e: Exception) -> bool:
    """Сбой рендерера или отправки. True — прервать шаг (Telegram временно недоступен), False — идти дальше.
    Постоянная ошибка получателя — доставка закрыта. Временная ошибка Telegram (сеть, 429, 5xx, 401) — строка остаётся
    и в счёт попыток не идёт. Всё прочее (баг рендерера, неверные кнопки) считается: см. `_failed`."""
    reason = _scrub(bot, str(e))
    if _is_permanent(e):
        log.warning("%s: постоянная ошибка отправки (%s), доставка закрыта без повторов", what, reason)
        _mark(bot.conn, row)
        return False
    if isinstance(e, TelegramError):
        log.warning("%s: ошибка Telegram (%s), доставка остаётся в очереди", what, reason)
        return True
    log.error("%s: сбой (%s: %s), доставка остаётся в очереди", what, type(e).__name__, reason, exc_info=True)
    _failed(bot, row, what)
    return False


def _failed(bot, row, what: str) -> None:
    """Неудача не по вине Telegram: считаем попытки; после MAX_ATTEMPTS закрываем доставку как пропущенную."""
    failures = _failures(bot)
    key = (row["event_id"], row["recipient"])
    failures[key] = failures.get(key, 0) + 1
    if failures[key] >= MAX_ATTEMPTS:
        log.warning("%s: %d неудачных попыток подряд, доставка закрыта без отправки", what, failures[key])
        failures.pop(key, None)
        _mark(bot.conn, row)


def deliver_pending(bot) -> int:
    """store.pending_deliveries → renderer → adapter → mark_delivered. Возвращает число доставленных сообщений-событий
    (пропущенные и неудавшиеся не считаются)."""
    delivered = 0
    for row in store.pending_deliveries(bot.conn):
        kind, recipient = row["kind"], row["recipient"]
        what = f"событие {row['event_id']} ({kind}) → {recipient}"
        match = _RECIPIENT.fullmatch(recipient or "")
        if match is None:
            log.warning("%s: получатель не похож на 'tg<chat_id>', доставка пропущена", what)
            _mark(bot.conn, row)
            continue
        handler = app.RENDERERS.get(kind)
        if handler is None:
            log.info("%s: нет рендерера, доставка пропущена", what)
            _mark(bot.conn, row)
            continue
        chat_id = int(match.group(1))
        try:
            messages = handler(bot.conn, bot.cfg, row, recipient, _delivery_ctx(bot, recipient, chat_id))
            if messages:
                for text, buttons, photos in messages:
                    bot.adapter.send(chat_id, _clip(text), buttons or None)
                    if photos:
                        bot.adapter.send_photos(chat_id, photos)
        except Exception as e:
            if _on_error(bot, row, what, e):
                break          # сеть / лимит / сервер: повторим на следующем шаге, остальные не пробуем
            continue
        if not messages:
            log.info("%s: слать нечего (неактуально), доставка закрыта без отправки", what)
            _mark(bot.conn, row)
            continue
        _failures(bot).pop((row["event_id"], recipient), None)
        _mark(bot.conn, row)
        delivered += 1
    return delivered
