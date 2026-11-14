"""Команды, кнопки и уведомления диспетчера (T45). Единственный (вместе с остальными hep.bot.*) потребитель
`hep.core.dispatch`: граница доверия, действия диспетчера есть только здесь.

Роль. Команды регистрируются с `role='dispatcher'` (проверяет маршрутизатор), а каждый обработчик ещё и сам
проверяет `ctx.is_dispatcher` (R17/R18, R10: ник вида `tg<цифры>` диспетчером не считается). Маршрутизатор роль у
`@callback` и `@awaiting` не проверяет, поэтому первой строкой каждой кнопки и ожидания стоит `_guard`: не
диспетчер — «Действие недоступно» и ни одного вызова `dispatch`. `callback_data` доказательством роли не служит:
пересланную кнопку нажмёт кто угодно. Кроме того, в `dispatch` всегда уходит `dispatcher_id` нажавшего (R50), и
сама `dispatch` повторно проверяет роль (защита в глубину).

Кнопки: `dp:<task_id>:ok|no|cx` (одобрить / отклонить / отменить ввод причины), `dr:<task_id>:executor|caller`
(решение спора), `tv:<ref>` (посмотреть шаблон).

Ожидание текста (единственное — причина отклонения, `reject_reason`) по R53/R54/R57: живёт в базе
(`ctx.expect_text` → `doc('dialog').await`, переживает перезапуск), у запроса есть кнопка «✖️ Отмена»
(`app.drop_wait`), в payload лежат `until` (`app.wait_until()`) и `message_id` карточки; пришёл текст позже `until`
или человек уже не диспетчер — ожидание снято, текст уходит в `dialog.on_input` как обычный ввод (демо-владелец
одновременно диспетчер и исполнитель: ответ на слот не перехватывается); при неожиданной ошибке ожидание
восстанавливается. После отклонения кнопки карточки `task.pending` убираются. Тексты — без `parse_mode`.
"""
import functools
import logging
import re

from hep import clock, core
from hep.bot import app, dialog
from hep.bot.app import (TEXT_FORBIDDEN, TEXT_STALE_BUTTON, awaiting, callback, command, command_args, renderer,
                         wait_flow)
from hep.core import dispatch
from hep.errors import HepError

log = logging.getLogger("hep.bot")

MAX_LIST = 10                             # сколько карточек шлёт /pending
BRIEF_LIMIT = 1500
RESULT_LIMIT = 600
CALLBACK_DATA_MAX = 64

TEXT_UNAVAILABLE = "Действие недоступно"
TEXT_TASK_DONE = "Задание уже обработано"
TEXT_DISPUTE_STALE = "Спор уже решён или задание недоступно"
TEXT_APPROVED = "Одобрено, задание разослано"
TEXT_ASK_REASON = "Напишите причину одним сообщением"
TEXT_REJECTED = "Задание отклонено, деньги вернулись заказчику"
TEXT_CANCELLED = app.TEXT_CANCELLED
TEXT_NO_PENDING = "Нет задач, ждущих одобрения"
TEXT_NO_DRAFTS = "Черновиков нет"
TEXT_NO_TASKS = "Открытых задач нет"

USAGE = {
    "template": "Использование: /template <ref>",
    "verify": "Использование: /verify <ref> [public|private]",
    "deprecate": "Использование: /deprecate <ref> [преемник]",
    "block": "Использование: /block <ref> <причина…>",
    "grant": "Использование: /grant <@user> <навыки…>",
    "resolve": "Использование: /resolve <task_id> executor|caller [заметка…]",
}
WINNERS = {"executor": "исполнителя", "caller": "заказчика"}

# R63/R63a: ожидание держат только dp: той же задачи, кроме «Одобрить» (окончательное решение)
wait_flow("reject_reason", what="причину отклонения", cancel="dp:{task_id}:cx", buttons={"dp": ("ok",)})


# --- общее ------------------------------------------------------------------------------------------

def _guard(ctx) -> bool:
    """Первая строка каждой кнопки и ожидания: не диспетчер — отказ без обращения к `dispatch`."""
    if ctx.is_dispatcher:
        return True
    ctx.reply(TEXT_UNAVAILABLE)
    return False


def _pid(ctx) -> str:
    return ctx.executor["id"]


def _clear(ctx) -> None:
    if getattr(ctx.ev, "message_id", 0):
        ctx.adapter.clear_buttons(ctx.ev.chat_id, ctx.ev.message_id)


def _bad_button(ctx) -> None:
    ctx.reply(TEXT_STALE_BUTTON)


def _fail(ctx, e: HepError, stale: str = TEXT_TASK_DONE) -> None:
    """Ошибка ядра → текст человеку: «уже обработано» для `task_unavailable`, иначе `message`."""
    if e.code == "forbidden":
        ctx.reply(TEXT_UNAVAILABLE)
    elif e.code == "task_unavailable":
        ctx.reply(stale)
    else:
        log.info("диспетчер: %s %s", e.code, e.message)
        ctx.reply(e.message or e.code)


def _handle_of(executor: dict) -> str:
    username = executor.get("username")
    return f"@{username}" if username else executor.get("id", "?")


def _yes(flag) -> str:
    return "да" if flag else "нет"


def _slot_label(slot: dict) -> str:
    parts = [slot.get("type", "?")]
    lo, hi = slot.get("min"), slot.get("max")
    if slot.get("type") == "photo" and (lo or hi):
        parts.append(str(lo or hi) if lo == hi or not (lo and hi) else f"{lo}–{hi}")
    if slot.get("when"):
        key, value = next(iter(slot["when"].items()))
        parts.append(f"если {key} = {value}")
    if slot.get("optional"):
        parts.append("необязательно")
    return f"{slot.get('name', '?')} ({', '.join(parts)})"


def _slots_line(slots) -> str:
    return " → ".join(_slot_label(s) for s in slots or []) or "—"


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _view(conn, task_id: str) -> dict:
    try:
        return core.executor_view(conn, task_id)
    except HepError:
        return {}


def _local(cfg, iso: str | None) -> str:
    return clock.fmt_local(clock.parse_iso(iso), cfg.tz) if iso else "—"


# --- task.pending: одобрение первой задачи черновика ---------------------------------------------------------------

def _pending_item(conn, cfg, dispatcher_id: str, task_id: str) -> dict | None:
    """Строка `dispatch.list_pending` по задаче; None — задача уже не `pending` (или нет роли)."""
    try:
        return next((i for i in dispatch.list_pending(conn, dispatcher_id=dispatcher_id, cfg=cfg)
                     if i["id"] == task_id), None)
    except HepError:
        return None


def _pending_text(conn, cfg, item: dict) -> str:
    view = _view(conn, item["id"])
    terms = item.get("terms") or {}
    owner = f" для «{view['principal_name']}»" if view.get("principal_name") else ""
    brief = _clip((item.get("rendered") or {}).get("brief") or view.get("brief") or "", BRIEF_LIMIT)
    header = "🧪 Новый черновик ждёт одобрения" if view.get("is_draft", True) else "Задание ждёт одобрения"
    return "\n".join([
        header, "",
        f"Шаблон: {item['template_ref']} (создал {item['created_by']}{owner})",
        f"Задание: {brief}",
        f"Слоты: {_slots_line(view.get('slots'))}",
        f"Награда: {item['reward']} ħ · риск {terms.get('risk') or '—'} (оценка платформы) · "
        f"доказательность {terms.get('evidence') or '—'}",
        f"Адресовано: {item.get('route_to') or 'всем исполнителям'}",
        f"Задача: {item['id']}",
    ])


def _pending_buttons(task_id: str) -> list[list[tuple[str, str]]]:
    return [[("✅ Одобрить", f"dp:{task_id}:ok"), ("⛔ Отклонить", f"dp:{task_id}:no")]]


@renderer("task.pending")
def render_pending(conn, cfg, event, recipient, ctx):
    """Запрос одобрения диспетчеру. Задача уже не `pending` (одобрили, отменили, истекла) — слать нечего."""
    if not ctx.is_dispatcher:
        return []
    item = _pending_item(conn, cfg, recipient, event["task_id"])
    if item is None:
        return []
    return [(_pending_text(conn, cfg, item), _pending_buttons(item["id"]), [])]


@callback("dp")
def on_pending_button(ctx) -> None:
    """`dp:<id>:ok` — одобрить, `dp:<id>:no` — спросить причину, `dp:<id>:cx` — отменить ввод причины."""
    if not _guard(ctx):
        return
    parts = ctx.ev.data.split(":")
    if len(parts) != 3 or not parts[1] or parts[2] not in ("ok", "no", "cx"):
        return _bad_button(ctx)
    _, task_id, action = parts
    if action == "ok":
        _approve(ctx, task_id)
    elif action == "no":
        _ask_reason(ctx, task_id)
    else:                                     # R57: «Отмена» снимает текущее ожидание любой роли, если оно есть
        _clear(ctx)
        ctx.reply(TEXT_CANCELLED if app.drop_wait(ctx) or ctx.dropped_wait else TEXT_STALE_BUTTON)


def _approve(ctx, task_id: str) -> None:
    try:
        dispatch.approve_pending(ctx.conn, task_id=task_id, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    except HepError as e:
        if e.code in ("task_unavailable", "task_not_found"):
            _clear(ctx)
            ctx.reply(TEXT_TASK_DONE)
        else:
            _fail(ctx, e)
        return
    _clear(ctx)
    ctx.reply(TEXT_APPROVED)


def _ask_reason(ctx, task_id: str) -> None:
    if _pending_item(ctx.conn, ctx.cfg, _pid(ctx), task_id) is None:
        _clear(ctx)
        ctx.reply(TEXT_TASK_DONE)
        return
    ctx.expect_text("reject_reason", {"task_id": task_id, "until": app.wait_until(),
                                      "message_id": getattr(ctx.ev, "message_id", 0) or 0})
    ctx.reply(TEXT_ASK_REASON, [[("✖️ Отмена", f"dp:{task_id}:cx")]])


def _clear_card(ctx, payload: dict) -> None:
    """Убрать кнопки карточки `task.pending`, с которой начался ввод причины (если её сообщение известно)."""
    message_id = payload.get("message_id")
    if message_id:
        try:
            ctx.adapter.clear_buttons(ctx.ev.chat_id, message_id)
        except Exception:                     # удобство, не повод терять результат отклонения
            log.warning("не удалось убрать кнопки карточки %s", message_id, exc_info=True)


@awaiting("reject_reason")
def on_reject_reason(ctx, payload) -> None:
    """Причина отклонения одним сообщением → `dispatch.reject_pending`. Просроченное ожидание или человек, уже не
    диспетчер (R57), — текст не причина: обычный ввод (`dialog.on_input`), `dispatch` не вызывается."""
    if not ctx.is_dispatcher or app.wait_expired(payload) or not isinstance(payload.get("task_id"), str):
        dialog.on_input(ctx)
        return
    try:
        dispatch.reject_pending(ctx.conn, task_id=payload["task_id"], dispatcher_id=_pid(ctx),
                                reason=ctx.ev.text, cfg=ctx.cfg)
    except HepError as e:
        if e.code == "bad_input":
            ctx.expect_text("reject_reason", payload)       # ждём нормальную причину
        elif e.code in ("task_unavailable", "task_not_found"):
            _clear_card(ctx, payload)                       # задача уже не ждёт одобрения: кнопки не нужны
        _fail(ctx, e)
        return
    except Exception:
        ctx.expect_text("reject_reason", payload)           # ожидание не теряем, ошибку покажет маршрутизатор
        raise
    _clear_card(ctx, payload)
    ctx.reply(TEXT_REJECTED)


# --- template.created, tv ------------------------------------------------------------------------------------------

@renderer("template.created")
def render_template_created(conn, cfg, event, recipient, ctx):
    """«🧪 Новый черновик <ref> от <agent_id>» + «Посмотреть»; ref длиннее лимита callback_data — подсказка команды."""
    if not ctx.is_dispatcher:
        return []
    data = event.get("data") or {}
    ref, agent = data.get("ref"), data.get("agent_id")
    if not isinstance(ref, str) or not ref:
        return []
    text = f"🧪 Новый черновик {ref} от {agent or 'неизвестного агента'}"
    callback_data = f"tv:{ref}"
    if len(callback_data.encode("utf-8")) > CALLBACK_DATA_MAX:
        return [(f"{text}\nПосмотреть: /template {ref}", None, [])]
    return [(text, [[("Посмотреть", callback_data)]], [])]


@callback("tv")
def on_view_template(ctx) -> None:
    if not _guard(ctx):
        return
    ref = ctx.ev.data.split(":", 1)[1] if ":" in ctx.ev.data else ""
    if not ref:
        return _bad_button(ctx)
    try:
        _show_template(ctx, ref)
    except HepError as e:
        _fail(ctx, e)


def _show_template(ctx, ref: str) -> None:
    card = dispatch.describe_template(ctx.conn, ref, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    ctx.reply(_template_card(card))


def _reward_text(reward) -> str:
    if not isinstance(reward, dict):
        return "—"
    if reward.get("model") == "fixed":
        return f"{reward.get('amount')} ħ"
    return f"{reward.get('min')}–{reward.get('max')} ħ (по умолчанию {reward.get('default')})"


def _template_card(card: dict) -> str:
    content, assessed, st = card["content"], card.get("assessed") or {}, card.get("stats") or {}
    status = [f"Статус: {card['status']}", f"проверен платформой: {_yes(card.get('screened'))}",
              f"видимость: {card.get('visibility')}"]
    if card.get("blocked_reason"):
        status.append(f"причина блокировки: {card['blocked_reason']}")
    if card.get("successor"):
        status.append(f"преемник: {card['successor']}")
    lines = [f"📄 {content.get('title')} ({card['ref']})", " · ".join(status)]
    if content.get("description"):
        lines.append(f"Описание: {_clip(content['description'], BRIEF_LIMIT)}")
    lines += [
        f"Задание: {_clip(content.get('brief', ''), BRIEF_LIMIT)}",
        f"Слоты: {_slots_line(content.get('slots'))}",
        f"Награда: {_reward_text(assessed.get('reward') or content.get('reward'))} · риск {assessed.get('risk') or '—'} · "
        f"доказательность {assessed.get('evidence') or '—'} (оценка платформы) · "
        f"навыки: {', '.join(assessed.get('skills') or []) or '—'}",
        f"Задач: {st.get('tasks', 0)} · приняты явно: {st.get('accepted_explicit_pct', 0)}% · "
        f"автоматически: {st.get('accepted_auto_pct', 0)}% · споры: {st.get('disputed_pct', 0)}%",
        "Версии: " + (", ".join(f"{v['version']} ({v['status']})" for v in card.get("versions") or []) or "—"),
    ]
    return "\n".join(lines)


# --- споры ---------------------------------------------------------------------------------------------------------

def _result_summary(result) -> str:
    """Краткий результат сдачи: тексты и выбор — в кавычках, фото и списки — счётчиком; пути к файлам не показываем."""
    if not isinstance(result, dict) or not result:
        return "нет"
    parts = []
    for key, value in result.items():
        if isinstance(value, str):
            parts.append(f"{key}: «{_clip(value, 160)}»")
        elif isinstance(value, list):
            parts.append(f"{key}: {len(value)} шт.")
        elif isinstance(value, dict) and "lat" in value and "lon" in value:
            parts.append(f"{key}: 📍")
        else:
            parts.append(f"{key}: {_clip(str(value), 80)}")
    return _clip(" · ".join(parts), RESULT_LIMIT)


def dispute_message(ctx, task: dict) -> tuple[str, list[list[tuple[str, str]]]]:
    """Сообщение о споре для диспетчера (его вызывает рендерер `task.disputed` из T46): причина, краткий результат,
    «решить до <deadline_at>», кнопки решения. Не диспетчеру — отказ без деталей и без кнопок."""
    if not ctx.is_dispatcher:
        return TEXT_UNAVAILABLE, []
    dispute = (task.get("extra") or {}).get("dispute") or {}
    title = _view(ctx.conn, task["id"]).get("title") or "Задание"
    text = "\n".join([
        f"⚖️ Спор по «{title}» ({task['id']})",
        f"Причина: {dispute.get('reason') or 'не указана'}",
        f"Результат: {_result_summary(task.get('result'))}",
        f"Спор нужно решить до {_local(ctx.cfg, task.get('deadline_at'))}: нерешённый, он закроется в пользу исполнителя",
    ])
    return text, [[("В пользу исполнителя", f"dr:{task['id']}:executor"),
                   ("В пользу заказчика", f"dr:{task['id']}:caller")]]


def _resolve(ctx, task_id: str, winner: str, note: str | None, *, button: bool = False) -> None:
    try:
        dispatch.resolve_dispute(ctx.conn, task_id=task_id, winner=winner, note=note, dispatcher_id=_pid(ctx),
                                 cfg=ctx.cfg)
    except HepError as e:
        if button and e.code in ("task_unavailable", "task_not_found"):
            _clear(ctx)
            ctx.reply(TEXT_DISPUTE_STALE)
        else:
            _fail(ctx, e, stale=TEXT_DISPUTE_STALE)
        return
    if button:
        _clear(ctx)
    ctx.reply(f"Спор решён в пользу {WINNERS[winner]}")


@callback("dr")
def on_dispute_button(ctx) -> None:
    if not _guard(ctx):
        return
    parts = ctx.ev.data.split(":")
    if len(parts) != 3 or not parts[1] or parts[2] not in WINNERS:
        return _bad_button(ctx)
    _resolve(ctx, parts[1], parts[2], None, button=True)


# --- команды ---------------------------------------------------------------------------------------------------------

def _cmd(name: str):
    """Команда диспетчера: роль проверяет маршрутизатор, обработчик проверяет ещё раз; `HepError` → его `message`."""
    def deco(fn):
        @command(name, role="dispatcher")
        @functools.wraps(fn)
        def handler(ctx):
            if not ctx.is_dispatcher:
                ctx.reply(TEXT_FORBIDDEN)
                return
            try:
                fn(ctx, command_args(ctx.ev.text))
            except HepError as e:
                _fail(ctx, e)
        return handler
    return deco


@_cmd("pending")
def cmd_pending(ctx, args) -> None:
    items = dispatch.list_pending(ctx.conn, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    if not items:
        ctx.reply(TEXT_NO_PENDING)
        return
    for item in items[:MAX_LIST]:
        ctx.reply(_pending_text(ctx.conn, ctx.cfg, item), _pending_buttons(item["id"]))
    if len(items) > MAX_LIST:
        ctx.reply(f"И ещё задач: {len(items) - MAX_LIST}")


@_cmd("drafts")
def cmd_drafts(ctx, args) -> None:
    drafts = dispatch.list_drafts(ctx.conn, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    if not drafts:
        ctx.reply(TEXT_NO_DRAFTS)
        return
    lines = []
    for d in drafts:
        line = (f"• {d['ref']} — {d['title']} · {d['status']} · проверен платформой: {_yes(d['screened'])} · "
                f"задач {d['tasks']} · явно {d['accepted_explicit_pct']}% · автоматически {d['accepted_auto_pct']}%")
        if d.get("blocked_reason"):
            line += f" · причина: {d['blocked_reason']}"
        lines.append(line)
    ctx.reply("🧪 Черновики\n" + "\n".join(lines) + "\n\nПодробнее: /template <ref>")


@_cmd("template")
def cmd_template(ctx, args) -> None:
    ref = args.split()
    if len(ref) != 1:
        ctx.reply(USAGE["template"])
        return
    _show_template(ctx, ref[0])


@_cmd("verify")
def cmd_verify(ctx, args) -> None:
    parts = args.split()
    visibility = parts[1].lower() if len(parts) == 2 else None
    if not 1 <= len(parts) <= 2 or (visibility is not None and visibility not in dispatch.VISIBILITIES):
        ctx.reply(USAGE["verify"])
        return
    record = dispatch.verify_template(ctx.conn, ref=parts[0], visibility=visibility, dispatcher_id=_pid(ctx),
                                      cfg=ctx.cfg)
    ctx.reply(f"Шаблон {record['ref']} проверен (видимость: {record['visibility']})")


@_cmd("deprecate")
def cmd_deprecate(ctx, args) -> None:
    parts = args.split()
    if not 1 <= len(parts) <= 2:
        ctx.reply(USAGE["deprecate"])
        return
    record = dispatch.deprecate_template(ctx.conn, ref=parts[0], successor=parts[1] if len(parts) == 2 else None,
                                         dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    successor = f", преемник: {record['successor']}" if record.get("successor") else ""
    ctx.reply(f"Шаблон {record['ref']} снят с использования{successor}")


@_cmd("block")
def cmd_block(ctx, args) -> None:
    parts = args.split(None, 1)
    if len(parts) != 2:
        ctx.reply(USAGE["block"])
        return
    reason = " ".join(parts[1].split())
    record = dispatch.block_template(ctx.conn, ref=parts[0], reason=reason, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    ctx.reply(f"Шаблон {record['ref']} заблокирован: {reason}")


@_cmd("grant")
def cmd_grant(ctx, args) -> None:
    parts = args.split(None, 1)
    skills = [s for s in re.split(r"[,\s]+", parts[1]) if s] if len(parts) == 2 else []
    if not skills:
        ctx.reply(USAGE["grant"])
        return
    who = dispatch.grant_skills(ctx.conn, who=parts[0], skills=skills, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    ctx.reply(f"Навыки {_handle_of(who)}: {', '.join(who.get('skills') or []) or '—'}")


@_cmd("executors")
def cmd_executors(ctx, args) -> None:
    rows = dispatch.list_executors(ctx.conn, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    if not rows:
        ctx.reply("Исполнителей пока нет")
        return
    lines = []
    for e in rows:                     # только то, что в карточке: кто, навыки, роль (документ целиком не пересылаем)
        line = f"• {_handle_of(e)} ({e.get('name') or '—'}) · навыки: {', '.join(e.get('skills') or []) or '—'}"
        lines.append(line + (" · диспетчер" if e.get("dispatcher") else ""))
    ctx.reply("Исполнители\n" + "\n".join(lines))


@_cmd("all")
def cmd_all(ctx, args) -> None:
    rows = dispatch.list_open_tasks(ctx.conn, dispatcher_id=_pid(ctx), cfg=ctx.cfg)
    if not rows:
        ctx.reply(TEXT_NO_TASKS)
        return
    lines = [f"• {t['id']} · {t['state']} · {t['template_ref']} · {t['reward']} ħ" for t in rows]
    ctx.reply(f"Открытые задачи: {len(rows)}\n" + "\n".join(lines))


@_cmd("resolve")
def cmd_resolve(ctx, args) -> None:
    parts = args.split(None, 2)
    if len(parts) < 2 or parts[1].lower() not in WINNERS:
        ctx.reply(USAGE["resolve"])
        return
    note = " ".join(parts[2].split()) if len(parts) == 3 else None
    _resolve(ctx, parts[0], parts[1].lower(), note)
