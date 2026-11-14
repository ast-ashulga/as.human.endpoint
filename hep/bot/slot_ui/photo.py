"""Слот photo: фото и картинки-файлы, sha256, счётчик, «✅ Готово» / «⏭ Пропустить».

Прогресс — `state['photos']` (список артефактов; движок хранит его в базе, перезапуск ничего не теряет).
Файл лежит в `cfg.media_dir/<task_id>/<sha256>.jpg`; `path` агенту не показывается (это делает views).
Кнопки `ph:<task_id>:<idx>:done|skip` регистрирует dialog.py (BUTTON_PREFIX).
"""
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


def _limits(slot: dict) -> tuple[int, int]:
    return slot.get("min", DEFAULT_MIN), slot.get("max", DEFAULT_MAX)


def _done_row(task: dict, idx: int) -> list[tuple[str, str]]:
    return [("✅ Готово", f"ph:{task['task_id']}:{idx}:done")]


def _progress(slot: dict, n: int) -> str:
    lo, hi = _limits(slot)
    return f"Фото {n}, нужно минимум {lo}" if n < lo else f"Фото {n}/{hi}"


def _buttons(task: dict, slot: dict, idx: int, n: int) -> list[list[tuple[str, str]]] | None:
    """«Готово» — когда фото хоть одно и минимум набран; «Пропустить» — пока фото нет."""
    lo, _ = _limits(slot)
    if n and n >= lo:
        return [_done_row(task, idx)]
    if n:
        return None
    if lo == 0:
        return [[("⏭ Пропустить", f"ph:{task['task_id']}:{idx}:skip")]]
    return [slot_ui.skip_row(task, idx)] if slot.get("optional") else None


def ask(ctx, task: dict, slot: dict, idx: int, state: dict) -> None:
    n = len(state.get("photos", []))
    text = slot_ui.header(task, idx) + slot["prompt"]
    if n:                                                  # повтор вопроса после перезапуска или «Продолжить»
        text += "\n" + _progress(slot, n)
    ctx.reply(text, _buttons(task, slot, idx, n))


def _on_button(ctx, task: dict, slot: dict, idx: int, state: dict, ev: InButton) -> tuple[str, object]:
    photos = state.get("photos", [])
    action = ev.data.split(":")[3] if ev.data.count(":") == 3 else None
    lo, _ = _limits(slot)
    n = len(photos)
    if action == "done" and n >= lo:
        return "done", list(photos)
    if action == "skip" and lo == 0 and not n:
        return ("skip", None) if slot.get("optional") else ("done", [])
    if action in ("done", "skip") and n:                   # рано «Готово» или «Пропустить» при уже присланных фото
        ctx.reply(_progress(slot, n), _buttons(task, slot, idx, n))
    elif action in ("done", "skip"):
        ctx.reply(_progress(slot, 0))
    else:
        ctx.reply(TEXT_STALE)
    return "stay", None


def _on_photo(ctx, task: dict, slot: dict, idx: int, state: dict, ev: InPhoto) -> tuple[str, object]:
    photos = state.setdefault("photos", [])
    _, hi = _limits(slot)
    if len(photos) >= hi:
        return "done", list(photos)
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
    if len(photos) >= hi:
        return "done", list(photos)
    ctx.reply(_progress(slot, len(photos)), _buttons(task, slot, idx, len(photos)))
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
