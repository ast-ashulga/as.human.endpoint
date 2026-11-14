"""Слот photo: фото и картинки-файлы, sha256, счётчик, «✅ Готово» / «⏭ Пропустить».

Прогресс — `state['photos']` (список артефактов; движок хранит его в базе, перезапуск ничего не теряет).
Файл лежит в `cfg.media_dir/<task_id>/<sha256>.jpg`; `path` агенту не показывается (это делает views).
Кнопки `ph:<task_id>:<idx>:done|skip|reset` регистрирует dialog.py (BUTTON_PREFIX).

Счётчик (R79, №10): одно сообщение на слот — вопрос слота; его `message_id` лежит в `state['counter']`, на каждое фото
бот правит его (`edit_text`): «Фото 2, нужно минимум 3» → «Фото 3/10» с кнопкой «Готово». Нет `message_id` (диалог
до T52) или правка не удалась — новое сообщение становится счётчиком. На `max` — «Это максимум — {max} фото» и дальше.

Доработка (R75): прежние фото (`task['previous']['value']`) засчитываются при первом показе слота (ключа `photos` в
`state` ещё нет), счётчик начинается с их числа, «Готово» сразу доступно при ≥ min, «🗑 Переснять» обнуляет набор.
Отдельной кнопки «Оставить как было» у фото нет: это и есть «Готово» без новых фото.
"""
import copy
import hashlib
import logging
from datetime import datetime

from hep import clock
from hep.bot import slot_ui
from hep.bot.adapter import InButton, InPhoto

log = logging.getLogger("hep.bot")

TYPE = "photo"
BUTTON_PREFIX = "ph"
DEFAULT_MIN = 1
DEFAULT_MAX = 10
TEXT_DUPLICATE = "Это фото уже есть"
TEXT_DOWNLOAD_FAILED = "Не удалось скачать фото, пришлите его ещё раз"
TEXT_STALE = "Это уже неактуально"
MAX_TEXT = 4096                                            # лимит сообщения Telegram (как app.MAX_TEXT)
TEXT_MAX = "Это максимум — {max} фото"
TEXT_MAX_WAIT = TEXT_MAX + ". Нажмите «✅ Готово» или «🗑 Переснять»"


def _limits(slot: dict) -> tuple[int, int]:
    return slot.get("min", DEFAULT_MIN), slot.get("max", DEFAULT_MAX)


def _photos(task: dict, state: dict) -> list[dict]:
    """Набор фото слота; в доработке при первом показе — копия прежних (R75)."""
    if "photos" not in state:
        previous = task.get("previous") or {}
        value = previous.get("value")
        state["photos"] = copy.deepcopy(value) if isinstance(value, list) else []
    return state["photos"]


def _done_row(task: dict, idx: int) -> list[tuple[str, str]]:
    return [("✅ Готово", f"ph:{task['task_id']}:{idx}:done")]


def _progress(slot: dict, n: int) -> str:
    lo, hi = _limits(slot)
    return f"Фото {n}, нужно минимум {lo}" if n < lo else f"Фото {n}/{hi}"


def _buttons(task: dict, slot: dict, idx: int, n: int) -> list[list[tuple[str, str]]] | None:
    """«Готово» — когда фото хоть одно и минимум набран; «Пропустить» — пока фото нет; «🗑 Переснять» — в доработке,
    пока в наборе есть фото."""
    lo, _ = _limits(slot)
    rows = []
    if n and n >= lo:
        rows.append(_done_row(task, idx))
    elif not n and lo == 0:
        rows.append([("⏭ Пропустить", f"ph:{task['task_id']}:{idx}:skip")])
    elif not n and slot.get("optional"):
        rows.append(slot_ui.skip_row(task, idx))
    if n and task.get("previous"):
        rows.append([("🗑 Переснять", f"ph:{task['task_id']}:{idx}:reset")])
    return rows or None


def _text(task: dict, slot: dict, idx: int, n: int) -> str:
    lines = [slot_ui.header(task, idx) + slot["prompt"]]
    if task.get("previous"):
        lines.append(task["previous"]["text"])
    if n:
        lines.append(_progress(slot, n))
    text = "\n".join(lines)
    # правка (edit_text) не проходит через Ctx.reply с его обрезкой: режем сами, иначе счётчик размножится
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def _send_counter(ctx, task: dict, slot: dict, idx: int, state: dict, buttons=True) -> None:
    n = len(state["photos"])
    state["counter"] = ctx.reply(_text(task, slot, idx, n), _buttons(task, slot, idx, n) if buttons else None)


def _update_counter(ctx, task: dict, slot: dict, idx: int, state: dict, buttons=True) -> None:
    """Правит сообщение-счётчик; нет его или правка не удалась — шлёт новое и запоминает его."""
    n = len(state["photos"])
    mid = state.get("counter")
    if isinstance(mid, int) and mid:
        try:
            ctx.adapter.edit_text(ctx.ev.chat_id, mid, _text(task, slot, idx, n),
                                  _buttons(task, slot, idx, n) if buttons else None)
            return
        except Exception:
            log.warning("не удалось поправить счётчик фото %s, шлю новый", mid, exc_info=True)
            _clear_old(ctx, mid)                               # R68: на экране одна живая «Готово»
    _send_counter(ctx, task, slot, idx, state, buttons)


def _clear_old(ctx, message_id: int) -> None:
    """Убрать кнопки у прежнего счётчика (best-effort: сбой — в лог)."""
    try:
        ctx.adapter.clear_buttons(ctx.ev.chat_id, message_id)
    except Exception:
        log.warning("не удалось убрать кнопки у прежнего счётчика %s", message_id, exc_info=True)


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    """Вопрос слота — он же счётчик. Повтор вопроса («Продолжить», перезапуск): у прежнего счётчика кнопки убираются,
    счётчиком становится новое сообщение."""
    _photos(task, state)
    old = state.get("counter")
    if isinstance(old, int) and old:
        _clear_old(ctx, old)
    _send_counter(ctx, task, slot, idx, state)


def _on_button(ctx, task: dict, slot: dict, idx: int, state: dict, ev: InButton) -> tuple[str, object]:
    photos = _photos(task, state)
    action = ev.data.split(":")[3] if ev.data.count(":") == 3 else None
    lo, _ = _limits(slot)
    n = len(photos)
    if action == "done" and n >= lo:
        return "done", list(photos)
    if action == "skip" and lo == 0 and not n:
        return ("skip", None) if slot.get("optional") else ("done", [])
    if action == "reset":                                  # «🗑 Переснять»: набор с нуля, прежние не вернутся
        photos.clear()
        _update_counter(ctx, task, slot, idx, state)
        return "stay", None
    if action in ("done", "skip") and n:                   # рано «Готово» или «Пропустить» при уже присланных фото
        _update_counter(ctx, task, slot, idx, state)        # кнопки остаются на счётчике, подсказка — без кнопок
        ctx.reply(_progress(slot, n))
    elif action in ("done", "skip"):
        ctx.reply(_progress(slot, 0))
    else:
        ctx.reply(TEXT_STALE)
    return "stay", None


def _on_photo(ctx, task: dict, slot: dict, idx: int, state: dict, ev: InPhoto) -> tuple[str, object]:
    photos = _photos(task, state)
    _, hi = _limits(slot)
    if len(photos) >= hi:                                  # доработка: прежних уже максимум — ждём «Готово»/«Переснять»
        ctx.reply(TEXT_MAX_WAIT.format(max=hi))
        return "stay", None
    try:
        data = ctx.adapter.download(ev.file_id)
    except Exception:
        log.warning("не удалось скачать фото %s", ev.file_id, exc_info=True)
        ctx.reply(TEXT_DOWNLOAD_FAILED)
        return "stay", None
    digest = hashlib.sha256(data).hexdigest()
    if any(a["sha256"] == digest for a in photos):
        ctx.reply(TEXT_DUPLICATE)
        return "stay", None
    folder = ctx.cfg.media_dir / task["task_id"]
    path = folder / f"{digest}.jpg"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:                                        # диск, права: та же подсказка, что при сбое скачивания
        log.warning("не удалось сохранить фото %s в %s", ev.file_id, path, exc_info=True)
        ctx.reply(TEXT_DOWNLOAD_FAILED)
        return "stay", None
    photos.append({"sha256": digest, "received_at": clock.iso(datetime.fromtimestamp(ev.date, clock.UTC)),
                   "source": ev.source, "bytes": len(data), "path": str(path)})
    if len(photos) >= hi:                                  # R79/№11: максимум — сказать и идти дальше
        _update_counter(ctx, task, slot, idx, state, buttons=False)
        ctx.reply(TEXT_MAX.format(max=hi))
        return "done", list(photos)
    _update_counter(ctx, task, slot, idx, state)
    return "stay", None


def handle(ctx, task: dict, slot: dict, idx: int, state: dict, ev) -> tuple[str, object]:
    if isinstance(ev, InButton):
        return _on_button(ctx, task, slot, idx, state, ev)
    if isinstance(ev, InPhoto):
        return _on_photo(ctx, task, slot, idx, state, ev)
    ctx.reply(f"Сейчас нужно фото: {slot['prompt']}")
    return "stay", None


def summary(slot: dict, value) -> str:
    return f"{len(value)} фото" if value else "без фото"
