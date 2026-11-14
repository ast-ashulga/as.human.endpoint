"""Приёмка результата принципалом: сообщение `task.submitted`, кнопки «Принять / Доработать / Оспорить», /review (T44).

Принципал — человек из `principal.telegram` мандата задачи (`events.principal_recipient`). Рендерер `task.submitted`
(notify, R21) собирает сообщение и фото-альбом; кнопки `pr:<task_id>:acc|redo|disp`:
- `acc` → `core.review_task(decision='accept', actor='principal')`;
- `redo`/`disp` → `ctx.expect_text('principal_comment', {task_id, decision, message_id})` (хранится в
  `doc('dialog', <executor_id>).await`, переживает перезапуск бота), следующий текст — комментарий для `review_task`.

Граница доверия (R17, R18): `@callback` и `@awaiting` роль не проверяют — это делает первая строка каждого обработчика
(`_authorize`): человек обязан быть принципалом (`app.is_principal`; диспетчер им не считается) именно мандата этой
задачи. Иначе «Это действие вам недоступно» и никаких вызовов `core.review_task`. Состояние задачи решает ядро:
`nothing_to_review` → «Агент уже принял решение: …». `HepError` ловим сами.
"""
import logging
from datetime import timedelta

from hep import clock, core, store
from hep.bot import app
from hep.bot.app import awaiting, callback, command, renderer
from hep.bot.slot_ui import one_line
from hep.core import _task, events, views
from hep.errors import HepError

log = logging.getLogger("hep.bot")

TEXT_FORBIDDEN = "Это действие вам недоступно"
TEXT_NOT_FOUND = "Задание не найдено"
TEXT_ASK_COMMENT = "Напишите комментарий одним сообщением"
TEXT_BLANK = "Комментарий не может быть пустым. Напишите его одним сообщением"
TEXT_REDO_SENT = "✏️ Отправлено на доработку: исполнитель получит комментарий"
TEXT_DISPUTED = "⚖️ Спор открыт: решит диспетчер"
TEXT_REDO_LIMIT = "Лимит доработок исчерпан: остаётся принять или оспорить"
TEXT_TOO_LATE = "Доработку запросить уже нельзя: срок задания прошёл"
TEXT_NOTHING = "Заданий, ждущих приёмки, нет"
TEXT_STALE = "Кнопка устарела"
MAX_SUMMARY_TEXT = 60
TEXT_CANCELLED = "Отменено"
TEXT_EXPIRED = "Время ожидания комментария вышло, текст не принят: нажмите «Доработать» или «Оспорить» заново"
TEXT_RETRY = "Не получилось отправить решение, напишите комментарий ещё раз"
COMMENT_TTL = timedelta(minutes=10)          # R53: ожидание комментария не захватывает чужой текст дольше

ACTIONS = {"acc": "accept", "redo": "redo", "disp": "dispute", "cancel": "cancel"}


# --- сообщение о сданном результате --------------------------------------------------------------------------------

def _dist(m) -> str:
    return f"{round(m)} м" if m < 1000 else f"{m / 1000:.1f}".replace(".", ",") + " км"


def _slot_summary(slot: dict, value) -> str | None:
    """Одна часть сводки или None (слот пуст)."""
    kind = slot.get("type")
    if kind == "location" and isinstance(value, dict):
        if value.get("distance_m") is None:
            return "📍 отмечено"
        text = f"📍 {_dist(value['distance_m'])} от места"
        return text + " (вне радиуса)" if value.get("within") is False else text
    if kind == "photo":
        return f"📷 {len(value)} фото" if value else None
    if kind == "text":
        return f"📝 «{one_line(value, MAX_SUMMARY_TEXT)}»" if str(value).strip() else None
    if kind == "choice":
        label = next((o.get("label") for o in slot.get("options", []) if o.get("value") == value), None)
        return label or str(value)
    if kind == "checklist" and isinstance(value, list):
        return " ".join("✅" if item.get("ok") else "❌" for item in value) or None
    if kind == "url":
        return f"🔗 {value}"
    return None


def _summary(slots: list, result: dict) -> str:
    parts = [_slot_summary(slot, result[slot["name"]]) for slot in slots if result.get(slot["name"]) is not None]
    return " · ".join(p for p in parts if p)


def _buttons(task_id: str, redo_left: bool) -> list[list[tuple[str, str]]]:
    row = [("✅ Принять", f"pr:{task_id}:acc")]
    if redo_left:
        row.append(("✏️ Доработать", f"pr:{task_id}:redo"))
    row.append(("⚖️ Оспорить", f"pr:{task_id}:disp"))
    return [row]


def _photos(conn, cfg, task_id: str) -> list[bytes]:
    """Содержимое фото результата; читаются только файлы внутри `cfg.media_dir`, нечитаемые пропускаются.
    Альбомами по 10 их разбивает адаптер (`send_photos`)."""
    root = cfg.media_dir.resolve()
    out = []
    for path in core.task_photos(conn, task_id):
        try:
            if not path.resolve().is_relative_to(root):
                log.warning("фото %s вне каталога медиа, пропущено", path)
                continue
            out.append(path.read_bytes())
        except OSError as e:
            log.warning("фото %s не прочитано: %s", path, e)
    return out


def submitted_message(conn, cfg, task_id: str):
    """(text, buttons, photos) сданной задачи или None, если задачи нет или она уже не ждёт приёмки.
    Вид исполнителя (`core.executor_view`) даёт заголовок, срок, награду и алиас; `agent_id` и результат — из
    самой задачи (R41: `executor_view` agent_id не содержит, принципал не исполнитель)."""
    try:
        view = core.executor_view(conn, task_id)
    except HepError:
        return None
    if view["state"] != "submitted":
        return None
    with store.tx(conn):
        task = _task.load(conn, task_id)
        redo_limit = views.template_of(conn, task)["content"].get("redo_limit", 1) if task else 0
    if task is None:
        return None
    review_by = clock.fmt_local(clock.parse_iso(view["review_by"]), cfg.tz) if view.get("review_by") else "срока"
    head = [
        f"📥 Сдано: {view['title']} ({task_id})",
        f"Агент: {task.get('agent_id')} · исполнитель {view.get('executor_alias')} · {view['reward']} ħ",
        f"Проверить до {review_by}, иначе примется автоматически",
    ]
    summary = _summary(view["slots"], task.get("result") or {})
    text = "\n".join(head) + ("\n\n" + summary if summary else "")
    return text, _buttons(task_id, (task.get("redo_count") or 0) < redo_limit), _photos(conn, cfg, task_id)


@renderer("task.submitted")
def render_submitted(conn, cfg, event, recipient, ctx):
    """Сданный результат принципалу. Агент успел раньше (задача уже не `submitted`) — слать нечего."""
    message = submitted_message(conn, cfg, event["task_id"])
    return [message] if message else []


# --- права -------------------------------------------------------------------------------------------------------------

def _authorize(ctx, task_id: str):
    """(task, None) — действие разрешено; (None, текст отказа) — нет. Первая строка каждого обработчика: человек —
    принципал мандата самой задачи. Ничего не меняет и таймеры не трогает (R45)."""
    if not app.is_principal(ctx.conn, ctx.executor):
        return None, TEXT_FORBIDDEN
    with store.tx(ctx.conn):
        task = _task.load(ctx.conn, task_id) if task_id else None
        mandate = store.doc_get(ctx.conn, "mandate", task["mandate_id"]) if task else None
        recipient = events.principal_recipient(ctx.conn, mandate) if mandate else None
    if task is None:
        return None, TEXT_NOT_FOUND
    if recipient != ctx.executor["id"]:
        return None, TEXT_FORBIDDEN
    return task, None


def _clear(ctx, message_id) -> None:
    if message_id:
        try:
            ctx.adapter.clear_buttons(ctx.ev.chat_id, message_id)
        except Exception:                     # убрать кнопки — удобство, не повод ронять решение
            log.warning("не удалось убрать кнопки сообщения %s", message_id, exc_info=True)


def _decided_text(conn, task_id: str) -> str:
    """«Агент уже принял решение: …» (или «Вы уже приняли решение: …», если решал сам принципал)."""
    with store.tx(conn):
        task = _task.load(conn, task_id) or {}
    state, decided_by = task.get("state"), task.get("decided_by")
    history = task.get("history") or []
    mine = decided_by == "principal" or (bool(history) and history[-1].get("actor") == "principal")
    if decided_by == "auto":
        outcome = "закрыто автоматически"
    else:
        outcome = {"settled": "принято", "accepted": "доработка", "disputed": "спор",
                   "refunded": "спор"}.get(state, "закрыто")
    return f"{'Вы уже приняли' if mine else 'Агент уже принял'} решение: {outcome}"


def _failure_text(ctx, task_id: str, e: HepError) -> str:
    if e.code == "nothing_to_review":
        return _decided_text(ctx.conn, task_id)
    if e.code == "forbidden":
        return TEXT_FORBIDDEN
    if e.code == "task_not_found":
        return TEXT_NOT_FOUND
    if e.code == "redo_limit":
        return TEXT_REDO_LIMIT
    if e.code == "too_late":
        return TEXT_TOO_LATE
    log.warning("review %s: %s %s", task_id, e.code, e.message)
    return e.message or TEXT_STALE


# --- ожидание комментария (R53) --------------------------------------------------------------------------------------

def _expect_comment(ctx, task_id: str, decision: str, message_id) -> None:
    ctx.expect_text("principal_comment", {"task_id": task_id, "decision": decision, "message_id": message_id,
                                          "at": clock.iso(clock.now())})


def _drop_pending(ctx) -> None:
    """Снять ожидание комментария этого человека (чужое ожидание, например диалога, не трогаем)."""
    with store.tx(ctx.conn):
        data = store.doc_get(ctx.conn, "dialog", ctx.executor["id"])
        wait = data.get("await") if data else None
        if isinstance(wait, dict) and wait.get("kind") == "principal_comment":
            data["await"] = None
            store.doc_put(ctx.conn, "dialog", ctx.executor["id"], data)


def _expired(payload: dict) -> bool:
    try:
        return clock.now() - clock.parse_iso(payload["at"]) > COMMENT_TTL
    except (KeyError, TypeError, ValueError):
        return True                           # без отметки времени ожидание считаем устаревшим


# --- кнопки ------------------------------------------------------------------------------------------------------------

@callback("pr")
def on_press(ctx) -> None:
    """`pr:<task_id>:acc|redo|disp`."""
    _drop_pending(ctx)                                # любое нажатие pr: заменяет или отменяет прежнее ожидание
    parts = ctx.ev.data.split(":")
    task_id, action = (parts[1], parts[2]) if len(parts) == 3 else ("", "")
    task, refusal = _authorize(ctx, task_id)
    if refusal:
        ctx.reply(refusal)
        return
    decision = ACTIONS.get(action)
    if decision is None:
        ctx.reply(TEXT_STALE)
        return
    message_id = ctx.ev.message_id
    if decision == "cancel":
        _clear(ctx, message_id)
        ctx.reply(TEXT_CANCELLED)
        return
    if decision == "accept":
        _decide(ctx, task_id, "accept", None, message_id)
        return
    if task["state"] != "submitted":                  # агент (или таймер) успел раньше: не просим комментарий впустую
        _clear(ctx, message_id)
        ctx.reply(_decided_text(ctx.conn, task_id))
        return
    _expect_comment(ctx, task_id, decision, message_id)
    ctx.reply(TEXT_ASK_COMMENT, [[("✖️ Отмена", f"pr:{task_id}:cancel")]])


@awaiting("principal_comment")
def on_comment(ctx, payload) -> None:
    """Комментарий для доработки или причина спора; ожидание уже снято маршрутизатором."""
    payload = payload if isinstance(payload, dict) else {}
    task_id, decision, message_id = payload.get("task_id") or "", payload.get("decision"), payload.get("message_id")
    _task_row, refusal = _authorize(ctx, task_id)
    if refusal:
        ctx.reply(refusal)
        return
    if decision not in ("redo", "dispute"):
        ctx.reply(TEXT_STALE)
        return
    if _expired(payload):
        ctx.reply(TEXT_EXPIRED)
        return
    _decide(ctx, task_id, decision, ctx.ev.text, message_id, payload)


def _decide(ctx, task_id: str, decision: str, comment, message_id, payload=None) -> None:
    try:
        view = core.review_task(ctx.conn, task_id=task_id, decision=decision, comment=comment, actor="principal",
                                actor_id=ctx.executor["id"], cfg=ctx.cfg)
    except HepError as e:
        if e.code == "bad_input" and payload is not None:       # пустой комментарий: спросить ещё раз
            _expect_comment(ctx, task_id, decision, message_id)
            ctx.reply(TEXT_BLANK)
            return
        if e.code in ("nothing_to_review", "task_not_found", "forbidden"):
            _clear(ctx, message_id)
        ctx.reply(_failure_text(ctx, task_id, e))
        return
    except Exception:
        if payload is None:
            raise
        log.exception("review %s (%s): неожиданная ошибка, ожидание комментария восстановлено", task_id, decision)
        if ctx.conn.in_transaction:
            ctx.conn.rollback()
        _expect_comment(ctx, task_id, decision, message_id)
        ctx.reply(TEXT_RETRY)
        return
    _clear(ctx, message_id)
    if decision == "accept":
        net = (view.get("payout") or {}).get("net")
        ctx.reply("✅ Принято" + (f", исполнитель получит {net} ħ" if net is not None else ""))
    elif decision == "redo":
        ctx.reply(TEXT_REDO_SENT)
    else:
        ctx.reply(TEXT_DISPUTED)


# --- /review -----------------------------------------------------------------------------------------------------------

@command("review", role="principal")
def cmd_review(ctx) -> None:
    """Задачи в `submitted` мандатов, где человек — принципал, с теми же кнопками (и фото)."""
    _drop_pending(ctx)
    with store.tx(ctx.conn):
        mine, mandates = [], {}
        rows = ctx.conn.execute("SELECT id, mandate_id FROM task WHERE state = 'submitted' "
                                "ORDER BY submitted_at, rowid").fetchall()
        for row in rows:
            if row["mandate_id"] not in mandates:
                doc = store.doc_get(ctx.conn, "mandate", row["mandate_id"])
                mandates[row["mandate_id"]] = events.principal_recipient(ctx.conn, doc) if doc else None
            if mandates[row["mandate_id"]] == ctx.executor["id"]:
                mine.append(row["id"])
    shown = 0
    for task_id in mine:
        message = submitted_message(ctx.conn, ctx.cfg, task_id)
        if message is None:
            continue
        text, buttons, photos = message
        ctx.reply(text, buttons)
        if photos:
            ctx.adapter.send_photos(ctx.ev.chat_id, photos)
        shown += 1
    if not shown:
        ctx.reply(TEXT_NOTHING)
