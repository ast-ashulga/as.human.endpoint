"""Слот location: кнопка «📍 Отправить геопозицию» (reply-клавиатура), значение проверяет движок.

Радиус, `strict` и lenient решает `slots.check_value`; lenient берётся из снимка задачи `task['lenient']`
(R25), а не из конфига. Своих inline-кнопок нет, `BUTTON_PREFIX` не нужен."""
import logging
from datetime import datetime

from hep import clock, slots
from hep.bot import slot_ui
from hep.bot.adapter import InLocation
from hep.slots import SlotError

log = logging.getLogger("hep.bot")

TYPE = "location"
LIVE_HINT = "Нужна живая трансляция: 📎 → Геопозиция → „Транслировать геопозицию“"
HINT = "Сейчас нужна геопозиция: нажмите кнопку „📍 Отправить геопозицию“"
SKIP_HINT = "Или пропустите этот шаг:"
TEXT_KEPT = "📍 Оставлено как было"


def _dist(m) -> str:
    return f"{round(m)} м" if m < 1000 else f"{m / 1000:.1f}".replace(".", ",") + " км"


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    text = slot_ui.header(task, idx) + slot["prompt"]
    if slot.get("live"):
        text += "\n\n" + LIVE_HINT
    ctx.adapter.request_location(ctx.ev.chat_id, text)
    # у reply-клавиатуры нет inline-кнопок: «Оставить как было» (R75) и пропуск — одним отдельным сообщением
    previous = task.get("previous")
    if previous:
        rows = [list(previous["keep"])] + ([slot_ui.skip_row(task, idx)] if slot.get("optional") else [])
        ctx.reply(previous["text"], rows)
    elif slot.get("optional"):
        ctx.reply(SKIP_HINT, [slot_ui.skip_row(task, idx)])


def on_keep(ctx, slot: dict, value) -> None:
    """Прежняя геопозиция оставлена (R75): убрать кнопку «📍 Отправить геопозицию». Сбой — только в лог: ответ уже
    принят, движок сохранит его и пойдёт дальше (R68: ничего не теряется)."""
    try:
        ctx.adapter.remove_keyboard(ctx.ev.chat_id, TEXT_KEPT)
    except Exception:
        log.warning("не удалось убрать кнопку геопозиции после «Оставить как было»", exc_info=True)


def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]:
    if not isinstance(ev, InLocation):
        ctx.reply(HINT)
        return "stay", None
    when = clock.now() if not ev.date else datetime.fromtimestamp(ev.date, clock.UTC)
    value = {"lat": ev.lat, "lon": ev.lon, "at": clock.iso(when), "live": bool(ev.live)}
    try:
        checked = slots.check_value(slot, value, rendered=task["rendered"], lenient=bool(task.get("lenient")))
    except SlotError as e:
        # обновления живой трансляции приходят непрерывно: об отказе говорим один раз, пока человек не пришлёт точку
        if not (ev.live and state.get("told")):
            ctx.reply(e.message)
        state["told"] = bool(ev.live)
        return "stay", None
    state.pop("told", None)
    if checked["distance_m"] is None:
        text = "📍 Принято"
    elif checked["within"] is False:
        text = "📍 Принято с пометкой: вне радиуса"
    else:
        text = f"📍 Принято: {_dist(checked['distance_m'])} от места"
    ctx.adapter.remove_keyboard(ev.chat_id, text)
    return "done", checked


def summary(slot: dict, value) -> str:
    if value.get("within") is False:
        return "📍 вне радиуса (lenient)"
    if value.get("distance_m") is not None:
        return f"📍 {_dist(value['distance_m'])} от места"
    return "📍 отмечено"
