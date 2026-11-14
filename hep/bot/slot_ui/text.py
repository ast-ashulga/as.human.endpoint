"""Слот text: prompt (+ «⏭ Пропустить» у необязательного), принимает текст. Длину проверяет движок."""
from hep.bot import slot_ui
from hep.bot.adapter import InText

TYPE = "text"
HINT = "Нужен текст"


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    """В доработке (R75) — строка «Было: …» и кнопка «↩️ Оставить как было» (`task['previous']`, кладёт движок)."""
    text, rows = slot_ui.header(task, idx) + slot["prompt"], []
    previous = task.get("previous")
    if previous:
        text += "\n" + previous["text"]
        rows.append(list(previous["keep"]))
    if slot.get("optional"):
        rows.append(slot_ui.skip_row(task, idx))
    ctx.reply(text, rows or None)


def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]:
    if isinstance(ev, InText):
        return "done", ev.text
    ctx.reply(HINT)
    return "stay", None


def summary(slot: dict, value) -> str:
    return slot_ui.one_line(value)
