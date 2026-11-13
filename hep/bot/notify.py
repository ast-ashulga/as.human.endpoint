"""Доставка событий (T12): `event_delivery` → рендерер → адаптер → `mark_delivered`.

Рендерер: `@renderer(kind)` из `hep.bot.app`, вызывается как `fn(conn, cfg, event, recipient)` и возвращает список
сообщений `(text, buttons, photos)`; `event` — строка `store.pending_deliveries` (`event_id`, `kind`, `task_id`, `data`,
`created_at`), `recipient` — `'tg<chat_id>'`. Пустой список — «этому получателю ничего слать» (например, предложение уже
не актуально). Текст — не длиннее лимита Telegram (здесь он ещё и обрезается как страховка), без `parse_mode`.

Гарантии (R13):
- доставка отмечается только после успешной отправки; повтор после перезапуска возможен лишь для сообщения, отправленного
  за миг до сбоя записи (at-least-once);
- временная ошибка (сеть, 429, 5xx, прочие) — доставка остаётся в очереди, шаг прерывается, повтор на следующем шаге;
- постоянная ошибка получателя (403 «бот заблокирован», 400 «чат не найден» и т. п.) — доставка закрывается как
  пропущенная (`mark_delivered` без отправки) со строкой в логе: повторять бесполезно; 401 (плохой токен) к ним не относится;
- у события нет рендерера — доставка закрывается как пропущенная (лог). Рендереры других видов событий добавляют T44–T46.
"""
import logging
import re

from hep import core, store
from hep.bot import app, executor
from hep.bot.app import MAX_TEXT, renderer
from hep.bot.telegram import TelegramError, TelegramNetworkError
from hep.errors import HepError

log = logging.getLogger("hep.bot")

PERMANENT_CODES = (400, 403)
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
def render_offered(conn, cfg, event, recipient):
    """Предложение подходящему исполнителю. Состояние проверяется в момент доставки через `core.available_tasks`
    (R19): задание уже взято/отменено/скрыто/адресовано другому/получатель занят — ничего не шлём."""
    view = next((v for v in core.available_tasks(conn, recipient, cfg) if v["task_id"] == event["task_id"]), None)
    if view is None:
        return []
    who = core.get_executor(conn, recipient)
    for_dispatcher = bool(who) and core.is_dispatcher(who, cfg)
    return [(executor.offer_text(conn, view, cfg, for_dispatcher=for_dispatcher),
             executor.offer_buttons(view["task_id"]), [])]


@renderer("task.settled")
def render_settled(conn, cfg, event, recipient):
    net = (event.get("data") or {}).get("net")
    return [(_clip(f"✅ „{_title(conn, event['task_id'])}“ принято! +{net} ħ на кошелёк."), None, [])]


@renderer("task.cancelled")
def render_cancelled(conn, cfg, event, recipient):
    reason = (event.get("data") or {}).get("reason") or "причина не указана"
    return [(_clip(f"⛔ „{_title(conn, event['task_id'])}“ — отменено агентом: {reason}"), None, [])]


# --- доставка ---------------------------------------------------------------------------------------------------------

def _mark(conn, row) -> None:
    with store.tx(conn):
        store.mark_delivered(conn, row["event_id"], row["recipient"])


def _is_permanent(e: Exception) -> bool:
    return (isinstance(e, TelegramError) and not isinstance(e, TelegramNetworkError)
            and e.error_code in PERMANENT_CODES)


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
        try:
            messages = handler(bot.conn, bot.cfg, row, recipient)
        except Exception:
            log.exception("%s: рендерер упал, доставка остаётся в очереди", what)
            continue
        if not messages:
            log.info("%s: слать нечего (неактуально), доставка закрыта без отправки", what)
            _mark(bot.conn, row)
            continue
        chat_id = int(match.group(1))
        try:
            for text, buttons, photos in messages:
                bot.adapter.send(chat_id, _clip(text), buttons or None)
                if photos:
                    bot.adapter.send_photos(chat_id, photos)
        except Exception as e:
            reason = _scrub(bot, str(e))
            if _is_permanent(e):
                log.warning("%s: постоянная ошибка отправки (%s), доставка закрыта без повторов", what, reason)
                _mark(bot.conn, row)
                continue
            log.warning("%s: ошибка отправки (%s), доставка остаётся в очереди", what, reason)
            if isinstance(e, TelegramError):
                break          # сеть / лимит / сервер: повторим на следующем шаге, остальные не пробуем
            continue           # прочее (например, неверные кнопки): строка остаётся, остальные получатели идут
        _mark(bot.conn, row)
        delivered += 1
    return delivered
