"""Слот checklist: пункты по одному. Кнопки `ck:<task_id>:<idx>:<номер пункта>:y|n`, подписи — slot['labels']."""
from hep.bot import slot_ui
from hep.bot.adapter import InButton, InText

TYPE = "checklist"
BUTTON_PREFIX = "ck"
HINT = "Отметьте пункт кнопкой"
STALE = "Это уже неактуально"
EMPTY_HINT = "Пунктов нет: ответьте текстовым сообщением."
DEFAULT_LABELS = {"yes": "✅ Да", "no": "❌ Нет"}


def _items(task: dict, slot: dict) -> list[str]:
    return task["rendered"]["items"][slot["name"]]


def _question(task: dict, slot: dict, idx: int, state: dict) -> tuple[str, list[list[tuple[str, str]]] | None]:
    """Текст и кнопки текущего (первого неотвеченного) пункта. Пунктов нет — текст без кнопок (см. handle)."""
    items = _items(task, slot)
    n = len(state.get("answers", []))
    if not items:
        return f"{slot['prompt']}\n{EMPTY_HINT}", None
    labels = {**DEFAULT_LABELS, **(slot.get("labels") or {})}
    text = f"{slot['prompt']}\nПункт {n + 1}/{len(items)}: {items[n]}"
    buttons = [[(labels["yes"], f"ck:{task['task_id']}:{idx}:{n}:y"),
                (labels["no"], f"ck:{task['task_id']}:{idx}:{n}:n")]]
    return text, buttons


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    text, buttons = _question(task, slot, idx, state)
    ctx.reply(slot_ui.header(task, idx) + text, buttons)


def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]:
    items = _items(task, slot)
    if not items:
        # пустой список пунктов: слот закрывается только ответом текстом (значение [] проходит check_value);
        # фото, геопозиция и прочее его не закрывают
        if isinstance(ev, InText):
            return "done", []
        ctx.reply(STALE if isinstance(ev, InButton) else EMPTY_HINT)
        return "stay", None
    if not isinstance(ev, InButton):
        _, buttons = _question(task, slot, idx, state)
        ctx.reply(HINT, buttons)
        return "stay", None
    parts = ev.data.split(":")
    n = len(state.get("answers", []))
    if (len(parts) != 5 or not parts[3].isdigit() or int(parts[3]) != n
            or parts[4] not in ("y", "n")):
        ctx.reply(STALE)
        return "stay", None
    answers = state.setdefault("answers", [])
    answers.append({"item": items[n], "ok": parts[4] == "y"})
    if len(answers) == len(items):
        return "done", list(answers)
    ask(ctx, task, slot, idx, state)
    return "stay", None


def summary(slot: dict, value) -> str:
    """Иконки пунктов; пустой список — «—»."""
    return " ".join("✅" if row["ok"] else "❌" for row in value) or "—"
