"""Слот checklist: пункты по одному. Кнопки `ck:<task_id>:<idx>:<номер пункта>:y|n`, подписи — slot['labels'].

«Шаг k. <prompt>» — только в вопросе слота (`ask`), следующие пункты — «Пункт n/N: …» (R79, №19). В доработке (R75)
вопрос несёт «Было: …» и «↩️ Оставить как было» (все пункты разом); после ответа на пункт кнопка неактуальна.

Живые кнопки пунктов (R90, M3): `state['shown']` — `message_id` сообщений с кнопками текущего пункта (вопрос, следующий
пункт, подсказка с кнопками). Ответ на пункт и повторный показ вопроса («/my → ▶️ Продолжить», перезапуск) убирают у
них кнопки (best-effort): на экране одна живая пара кнопок."""
import logging

from hep.bot import slot_ui
from hep.bot.adapter import InButton, InText

TYPE = "checklist"
BUTTON_PREFIX = "ck"
HINT = "Отметьте пункт кнопкой"
STALE = "Это уже неактуально"
EMPTY_HINT = "Пунктов нет: ответьте текстовым сообщением."
DEFAULT_LABELS = {"yes": "✅ Да", "no": "❌ Нет"}
ITEM_LIMIT = 40

log = logging.getLogger("hep.bot")


def _items(task: dict, slot: dict) -> list[str]:
    return task["rendered"]["items"][slot["name"]]


def _item(task: dict, slot: dict, idx: int, state: dict) -> tuple[str, list[list[tuple[str, str]]]]:
    """«Пункт n/N: …» и кнопки текущего (первого неотвеченного) пункта; пункты есть."""
    items = _items(task, slot)
    n = len(state.get("answers", []))
    labels = {**DEFAULT_LABELS, **(slot.get("labels") or {})}
    buttons = [[(labels["yes"], f"ck:{task['task_id']}:{idx}:{n}:y"),
                (labels["no"], f"ck:{task['task_id']}:{idx}:{n}:n")]]
    return f"Пункт {n + 1}/{len(items)}: {items[n]}", buttons


def _question(task: dict, slot: dict, idx: int, state: dict) -> tuple[str, list[list[tuple[str, str]]] | None]:
    """Вопрос слота: prompt, «Было: …» в доработке, текущий пункт; пунктов нет — текст без кнопок (см. handle)."""
    if not _items(task, slot):
        return f"{slot['prompt']}\n{EMPTY_HINT}", None
    item, buttons = _item(task, slot, idx, state)
    previous = task.get("previous")
    lines = [slot["prompt"]]
    if previous:
        lines.append(previous["text"])
        if can_keep(state):
            buttons.append(list(previous["keep"]))
    return "\n".join(lines + [item]), buttons


def _remember(state: dict, message_id) -> None:
    if isinstance(message_id, int) and message_id:
        state.setdefault("shown", []).append(message_id)


def _drop_shown(ctx, state: dict, skip: int = 0) -> None:
    """Убрать кнопки у сообщений пунктов из `state['shown']` (кроме `skip` — его уже правят); список очищается."""
    shown = state.pop("shown", None) or []
    chat_id = getattr(ctx.ev, "chat_id", None)
    for message_id in shown:
        if not isinstance(message_id, int) or not message_id or message_id == skip or chat_id is None:
            continue
        try:
            ctx.adapter.clear_buttons(chat_id, message_id)
        except Exception:
            log.warning("не удалось убрать кнопки у прежнего пункта %s", message_id, exc_info=True)


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    """Повтор вопроса («Продолжить», перезапуск): у прежних сообщений пунктов кнопки убираются (R90, M3)."""
    _drop_shown(ctx, state)
    text, buttons = _question(task, slot, idx, state)
    message_id = ctx.reply(slot_ui.header(task, idx) + text, buttons)
    if buttons:
        _remember(state, message_id)


def can_keep(state: dict) -> bool:
    """«Оставить как было» актуальна, пока ни один пункт не отмечен заново."""
    return not state.get("answers")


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
        _, buttons = _item(task, slot, idx, state)
        _remember(state, ctx.reply(HINT, buttons))
        return "stay", None
    parts = ev.data.split(":")
    n = len(state.get("answers", []))
    if (len(parts) != 5 or not parts[3].isdigit() or int(parts[3]) != n
            or parts[4] not in ("y", "n")):
        ctx.reply(STALE)
        return "stay", None
    answers = state.setdefault("answers", [])
    answers.append({"item": items[n], "ok": parts[4] == "y"})
    if ev.message_id:                                    # отвеченный пункт: его кнопки (и «Оставить») больше не нужны
        try:
            ctx.adapter.clear_buttons(ev.chat_id, ev.message_id)
        except Exception:
            log.warning("не удалось убрать кнопки у сообщения %s", ev.message_id, exc_info=True)
    _drop_shown(ctx, state, skip=ev.message_id)          # подсказки с кнопками того же пункта — тоже (R90)
    if len(answers) == len(items):
        return "done", list(answers)
    _remember(state, ctx.reply(*_item(task, slot, idx, state)))
    return "stay", None


def summary(slot: dict, value) -> str:
    """R79: «4/4 ✅» или «3/4 ✅ · ❌ <пункт>» (каждый ❌ с подписью); пустой список — «—»."""
    if not value:
        return "—"
    ok = sum(1 for row in value if row.get("ok"))
    failed = [f"❌ {slot_ui.one_line(row.get('item', ''), ITEM_LIMIT)}" for row in value if not row.get("ok")]
    return " · ".join([f"{ok}/{len(value)} ✅", *failed])
