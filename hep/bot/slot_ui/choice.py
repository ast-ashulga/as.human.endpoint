"""Слот choice: кнопка на каждый вариант `ch:<task_id>:<idx>:<номер варианта>`."""
from hep.bot import slot_ui
from hep.bot.adapter import InButton

TYPE = "choice"
BUTTON_PREFIX = "ch"
HINT = "Выберите вариант кнопкой"


def _buttons(task: dict, slot: dict, idx: int) -> list[list[tuple[str, str]]]:
    return [[(opt.get("label") or opt["value"], f"ch:{task['task_id']}:{idx}:{n}")]
            for n, opt in enumerate(slot["options"])]


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    """В доработке (R75) — «Было: …» и под вариантами кнопка «↩️ Оставить как было» (`task['previous']`)."""
    text, buttons = slot_ui.header(task, idx) + slot["prompt"], _buttons(task, slot, idx)
    previous = task.get("previous")
    if previous:
        text += "\n" + previous["text"]
        buttons.append(list(previous["keep"]))
    ctx.reply(text, buttons)


def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]:
    if not isinstance(ev, InButton):
        ctx.reply(HINT, _buttons(task, slot, idx))
        return "stay", None
    parts = ev.data.split(":")
    options = slot["options"]
    if len(parts) != 4 or not parts[3].isdigit() or int(parts[3]) >= len(options):
        ctx.reply("Это уже неактуально")
        return "stay", None
    return "done", options[int(parts[3])]["value"]


def summary(slot: dict, value) -> str:
    for opt in slot.get("options", []):
        if opt["value"] == value:
            return opt.get("label") or str(value)
    return str(value)
