"""Слот url: как text; что это http(s)-ссылка, проверяет движок (slots.check_value)."""
from hep.bot import slot_ui
from hep.bot.adapter import InText

TYPE = "url"
HINT = "Нужна ссылка, начинающаяся с http:// или https://"


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    buttons = [slot_ui.skip_row(task, idx)] if slot.get("optional") else None
    ctx.reply(slot_ui.header(task, idx) + slot["prompt"], buttons)


def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]:
    if isinstance(ev, InText):
        return "done", ev.text
    ctx.reply(HINT)
    return "stay", None


def summary(slot: dict, value) -> str:
    return slot_ui.one_line(value, 80)
