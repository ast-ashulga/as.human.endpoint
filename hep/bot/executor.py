"""/start /help, предложение задания, «Взять» / «Скрыть» (T12). /tasks /my /wallet /abort, «Продолжить»,
отказ с причиной (T43).

Предложение (docs/telegram-bot.md, «Предложение задания») собирает `offer_text`; кнопки — `offer_buttons`.
Рассылает предложения `notify` (рендерер `task.offered`), а `/start` показывает тем же видом то, что человек
может взять сейчас.

Авторизация (R17/R19): `@callback('take')` доступен любому, поэтому решение принимает `core.take` (задача
`offered`, не скрыта, у человека есть навыки и он адресат `route_to`, он не занят). Текст задания чужому не
показывается: детали видны только после успешного `core.take` (их показывает `dialog.start`) или через
`core.available_tasks` (подходящие предложения). Ошибки `HepError` ловим сами (R18); вложенные вызовы ядра
внутри чужой транзакции не глотаем (R11): здесь транзакций обработчик не открывает.

Кнопки `my`, `abort`, `abr` и ожидание `abort_other` роль не проверяют (R17): `task_id` из `callback_data` ничему
не доверяем — задание сверяется с `core.my_tasks` этого исполнителя, а отказ дополнительно проверяет `core.abort`
(`forbidden` для чужого). Чужое, закрытое и сданное задание → «Задание уже недоступно».
"""
import logging
from datetime import timedelta

from hep import clock, core, haatpay, store
from hep.bot import dialog
from hep.bot.app import MAX_TEXT, awaiting, callback, command
from hep.errors import HepError

log = logging.getLogger("hep.bot")

TEXT_UNAVAILABLE = "Задание уже недоступно"
TEXT_BUSY = "Сначала сдайте текущее задание или откажитесь от него: /my"
TEXT_FORBIDDEN = "Это задание вам недоступно"
TEXT_HIDDEN = "Скрыто"
TEXT_WELCOME = (
    "Привет! Это HaaT — прототип: задания здесь дают ИИ-агенты, а выполняют люди.\n"
    "Награда считается в хаатиках (ħ) — это внутренняя валюта прототипа, не деньги.\n\n"
    "Как это работает: бот присылает предложение с наградой и сроком, вы нажимаете «✅ Взять», отвечаете на "
    "вопросы по шагам и сдаёте результат. После приёмки хаатики приходят на ваш кошелёк."
)
TEXT_NO_TASKS = "Сейчас подходящих заданий нет — как только появятся, бот пришлёт предложение."
TEXT_MORE = "И ещё заданий: {n}. Остальные покажет /tasks"
MAX_LIST = 5          # сколько предложений показывает /start
MAX_TASKS = 10        # сколько предложений показывает /tasks
WALLET_ROWS = 5       # сколько последних движений показывает /wallet
MAX_REASON = 500      # длиннее причину отказа не храним (её видит агент)

TEXT_TASKS_EMPTY = "Сейчас заданий нет. Пришлю, когда появятся"
TEXT_TASKS_MORE = "И ещё заданий: {n}. Остальные появятся здесь, когда освободятся места в списке"
TEXT_MY_EMPTY = "У вас нет заданий в работе. Посмотреть доступные: /tasks"
TEXT_MY_ACCEPTED = "{title} — сдать до {until}"
TEXT_MY_SUBMITTED = "{title} — на проверке до {until}"
TEXT_ABORT_NONE = "Сейчас у вас нет задания в работе. /tasks"
TEXT_ABORT_WHICH = "От какого задания отказываетесь?"
TEXT_ABORT_WHY = "Почему отказываетесь?"
TEXT_ABORT_OTHER = "Напишите причину одним сообщением"
TEXT_ABORT_CANCEL = "✖️ Отмена"
TEXT_ABORT_CANCELLED = "Отменено"
TEXT_FINISH_CURRENT = "Сначала завершите текущее задание или откажитесь: /my"
ABORT_WAIT_TTL = timedelta(minutes=10)       # R54: ожидание причины «Другое» не вечное
ABORT_CANCEL = "x"
TEXT_STALE = "Это уже неактуально"
TEXT_NO_PENALTY = "Штрафа нет"
ABORT_REASONS = ("Не успеваю", "Не могу попасть на место", "Задание непонятно", "Другое")
ABORT_OTHER = len(ABORT_REASONS) - 1
ABORT_OUTCOMES = {
    "returned": "Задание вернулось заказчику с вашим прежним результатом",
    "closed": "Задание закрыто",
    "requeued": "Задание вернулось в очередь",
}
TEXT_WALLET = "Баланс: {balance} ħ"
TEXT_WALLET_ROWS = "Последние движения:"
TEXT_WALLET_EMPTY = "Движений пока нет"
TEXT_HELP = (
    "Это HaaT — прототип: задания здесь дают ИИ-агенты, а выполняют люди.\n"
    "Награда считается в хаатиках (ħ) — это внутренняя валюта прототипа, не деньги.\n\n"
    "Команды:\n"
    "/tasks — доступные задания\n"
    "/my — ваши задания: продолжить или отказаться\n"
    "/wallet — баланс хаатиков и последние движения\n"
    "/abort — отказаться от задания в работе, без штрафа\n"
    "/help — эта справка"
)


# --- текст и кнопки предложения -----------------------------------------------------------------------------------

def offer_text(conn, task: dict, cfg, *, for_dispatcher: bool = False) -> str:
    """Текст предложения. `task` — `executor_view` (`core.available_tasks` / `core.take` / `core.executor_view`).
    Длина не больше лимита Telegram: при необходимости усекается brief (с «…»), срок и награда остаются.
    Пометки (telegram-bot.md): «🧪 новый тип задания» — шаблон-черновик; «🧪 Взяв задание, вы одобряете черновик» —
    то же для диспетчера (`for_dispatcher`); «🔁 продолжение задания …» — есть `parent_task`."""
    head = [f"🧭 {task.get('title') or 'Задание'}"]
    if _template_status(conn, task) == "draft":
        head.append("🧪 Взяв задание, вы одобряете черновик" if for_dispatcher else "🧪 новый тип задания")
    if task.get("parent_task"):
        head.append(f"🔁 продолжение задания {task['parent_task']}")

    reward = f"Награда: {task['reward']} ħ"
    if task.get("net") is not None:
        reward += f" (на кошелёк {task['net']} ħ после комиссии)"
    tail = [reward]
    until = task.get("accept_by") or task.get("work_by")
    if until:
        tail.append(f"Взять до: {clock.fmt_local(clock.parse_iso(until), cfg.tz)}")
    tail.append("Заказчик — ИИ-агент" + (f" от имени: {task['principal_name']}" if task.get("principal_name") else ""))
    if task.get("prohibited"):
        tail.append("Нельзя: " + "; ".join(task["prohibited"]))

    brief = (task.get("brief") or "").strip()
    head_text = "\n".join(head) + "\n\n"
    rest = "\n".join(tail)
    gap = "\n\n" if brief else ""
    budget = MAX_TEXT - len(head_text) - len(gap) - len(rest)
    if len(brief) > budget:
        brief = brief[:max(budget - 1, 0)] + "…"
    text = head_text + brief + gap + rest
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def offer_buttons(task_id: str) -> list[list[tuple[str, str]]]:
    """«✅ Взять» / «🙈 Скрыть»; callback_data `take:<id>` / `hide:<id>` (≤ 64 байт)."""
    return [[("✅ Взять", f"take:{task_id}"), ("🙈 Скрыть", f"hide:{task_id}")]]


def _template_status(conn, task: dict) -> str | None:
    from hep import templates
    ref = task.get("template_ref") or ""
    template_id, _, version = ref.partition("@")
    record = templates.get_version(conn, template_id, version) if template_id and version else None
    return record["status"] if record else None


# --- кнопки ---------------------------------------------------------------------------------------------------------

def _task_id(ctx) -> str:
    return ctx.ev.data.split(":", 1)[1] if ":" in ctx.ev.data else ""


def _clear(ctx) -> None:
    if ctx.ev.message_id:
        ctx.adapter.clear_buttons(ctx.ev.chat_id, ctx.ev.message_id)


@callback("take")
def on_take(ctx) -> None:
    """«✅ Взять»: решает `core.take` (R17). Успех → кнопки убираются, начинается диалог."""
    task_id = _task_id(ctx)
    try:
        core.take(ctx.conn, executor_id=ctx.executor["id"], task_id=task_id, cfg=ctx.cfg)
    except HepError as e:
        if e.code == "task_unavailable":
            _clear(ctx)
            if _owns_accepted(ctx, task_id):          # повторное нажатие владельца: вернуть к вопросу
                dialog.resume(ctx)
            else:
                ctx.reply(TEXT_UNAVAILABLE)
        elif e.code == "executor_busy":
            ctx.reply(TEXT_BUSY)                       # кнопка остаётся: возьмёт позже
        elif e.code == "forbidden":
            _clear(ctx)
            ctx.reply(TEXT_FORBIDDEN)
        else:
            log.warning("take %s: %s %s", task_id, e.code, e.message)
            ctx.reply(e.message or TEXT_UNAVAILABLE)
        return
    _clear(ctx)
    dialog.start(ctx, task_id)


def _owns_accepted(ctx, task_id: str) -> bool:
    return any(t["task_id"] == task_id and t["state"] == "accepted"
               for t in core.my_tasks(ctx.conn, ctx.executor["id"]))


@callback("hide")
def on_hide(ctx) -> None:
    """«🙈 Скрыть»: `core.hide` (адресат адресной задачи закрывает её, остальным она больше не предлагается)."""
    task_id = _task_id(ctx)
    try:
        core.hide(ctx.conn, executor_id=ctx.executor["id"], task_id=task_id)
    except HepError as e:
        _clear(ctx)
        ctx.reply(TEXT_FORBIDDEN if e.code == "forbidden" else TEXT_UNAVAILABLE)
        return
    _clear(ctx)
    ctx.reply(TEXT_HIDDEN)


# --- команды --------------------------------------------------------------------------------------------------------

@command("start")
def cmd_start(ctx) -> None:
    """Приветствие и доступные задания (каждое — предложением с кнопками)."""
    _drop_abort_wait(ctx)
    ctx.reply(TEXT_WELCOME)
    offers = core.available_tasks(ctx.conn, ctx.executor["id"], ctx.cfg)
    if not offers:
        ctx.reply(TEXT_NO_TASKS)
        return
    for view in offers[:MAX_LIST]:
        ctx.reply(offer_text(ctx.conn, view, ctx.cfg, for_dispatcher=ctx.is_dispatcher), offer_buttons(view["task_id"]))
    if len(offers) > MAX_LIST:
        ctx.reply(TEXT_MORE.format(n=len(offers) - MAX_LIST))


@command("help")
def cmd_help(ctx) -> None:
    _drop_abort_wait(ctx)
    ctx.reply(TEXT_HELP)


# --- /tasks /my /wallet --------------------------------------------------------------------------------------------

def _drop_abort_wait(ctx) -> None:
    """Команда отменяет ожидание причины отказа («Другое»): иначе следующий обычный текст — ответ в диалоге —
    ушёл бы агентом как причина и отказал от задания."""
    with store.tx(ctx.conn):
        dlg = store.doc_get(ctx.conn, "dialog", ctx.executor["id"])
        wait = (dlg or {}).get("await")
        if isinstance(wait, dict) and wait.get("kind") == "abort_other":
            dlg["await"] = None
            store.doc_put(ctx.conn, "dialog", ctx.executor["id"], dlg)


def _fmt(ctx, iso: str | None) -> str:
    return clock.fmt_local(clock.parse_iso(iso), ctx.cfg.tz) if iso else "—"


def _mine(ctx, task_id: str, *, state: str = "accepted") -> dict | None:
    """Своё задание в нужном состоянии (по `core.my_tasks`); None — чужое, закрытое или не такое."""
    return next((t for t in core.my_tasks(ctx.conn, ctx.executor["id"])
                 if t["task_id"] == task_id and t["state"] == state), None)


@command("tasks")
def cmd_tasks(ctx) -> None:
    """Доступные задания: по сообщению-предложению на задание, не больше десяти."""
    _drop_abort_wait(ctx)
    offers = core.available_tasks(ctx.conn, ctx.executor["id"], ctx.cfg)
    if not offers:
        ctx.reply(TEXT_TASKS_EMPTY)
        return
    for view in offers[:MAX_TASKS]:
        ctx.reply(offer_text(ctx.conn, view, ctx.cfg, for_dispatcher=ctx.is_dispatcher), offer_buttons(view["task_id"]))
    if len(offers) > MAX_TASKS:
        ctx.reply(TEXT_TASKS_MORE.format(n=len(offers) - MAX_TASKS))


@command("my")
def cmd_my(ctx) -> None:
    """Задания в работе («▶️ Продолжить», «Отказаться») и на проверке."""
    _drop_abort_wait(ctx)
    tasks = core.my_tasks(ctx.conn, ctx.executor["id"])
    if not tasks:
        ctx.reply(TEXT_MY_EMPTY)
        return
    for view in tasks:
        tid = view["task_id"]
        if view["state"] == "accepted":
            ctx.reply(TEXT_MY_ACCEPTED.format(title=view["title"], until=_fmt(ctx, view.get("complete_by"))),
                      [[("▶️ Продолжить", f"my:{tid}"), ("Отказаться", f"abort:{tid}")]])
        else:
            ctx.reply(TEXT_MY_SUBMITTED.format(title=view["title"], until=_fmt(ctx, view.get("review_by"))))


@callback("my")
def on_my(ctx) -> None:
    """«▶️ Продолжить»: диалог на этой задаче — повтор вопроса; доработка без диалога — начало заново с комментарием
    (`redo_comment`, R43); иначе `dialog.resume` (нет диалога у взятой задачи — начнёт заново)."""
    task_id = _task_id(ctx)
    view = _mine(ctx, task_id)
    if view is None:
        _clear(ctx)
        ctx.reply(TEXT_UNAVAILABLE)
        return
    dlg = store.doc_get(ctx.conn, "dialog", ctx.executor["id"]) or {}
    other = dlg.get("task_id")
    if other and other != task_id and _mine(ctx, other) is not None:     # R54: диалог другой взятой задачи не трогаем
        ctx.reply(TEXT_FINISH_CURRENT)
        return
    if other != task_id and view.get("redo_comment"):
        dialog.start_redo(ctx, task_id, view["redo_comment"])
    else:
        dialog.resume(ctx)


def _movement(ctx, row: dict) -> str:
    sign = "+" if row["amount"] > 0 else ""
    when = _fmt(ctx, row.get("created_at"))
    return f"{sign}{row['amount']} ħ — {row.get('memo') or 'движение'} ({when})"


@command("wallet")
def cmd_wallet(ctx) -> None:
    """Баланс хаатиков и пять последних движений."""
    _drop_abort_wait(ctx)
    account = f"executor:{ctx.executor['id']}"
    lines = [TEXT_WALLET.format(balance=haatpay.balance(ctx.conn, account)), ""]
    rows = haatpay.history(ctx.conn, account, WALLET_ROWS)
    if rows:
        lines.append(TEXT_WALLET_ROWS)
        lines += [_movement(ctx, row) for row in rows]
    else:
        lines.append(TEXT_WALLET_EMPTY)
    ctx.reply("\n".join(lines))


# --- отказ -----------------------------------------------------------------------------------------------------------

def _parts(ctx, n: int) -> list[str] | None:
    parts = ctx.ev.data.split(":")
    return parts if len(parts) == n and all(parts) else None


def _ask_reason(ctx, task_id: str) -> None:
    ctx.reply(TEXT_ABORT_WHY, [[(label, f"abr:{task_id}:{i}")] for i, label in enumerate(ABORT_REASONS)])


@command("abort")
def cmd_abort(ctx) -> None:
    """Отказ от задания в работе; несколько (доработка при занятом) — сначала выбрать кнопкой `abort:<id>`."""
    _drop_abort_wait(ctx)
    mine = [t for t in core.my_tasks(ctx.conn, ctx.executor["id"]) if t["state"] == "accepted"]
    if not mine:
        ctx.reply(TEXT_ABORT_NONE)
    elif len(mine) == 1:
        _ask_reason(ctx, mine[0]["task_id"])
    else:
        ctx.reply(TEXT_ABORT_WHICH, [[(t["title"], f"abort:{t['task_id']}")] for t in mine])


@callback("abort")
def on_abort(ctx) -> None:
    """`abort:<id>` — «Отказаться»: спросить причину, если это своё задание в работе."""
    parts = _parts(ctx, 2)
    if parts is None:
        ctx.reply(TEXT_STALE)
        return
    _clear(ctx)
    if _mine(ctx, parts[1]) is None:
        ctx.reply(TEXT_UNAVAILABLE)
        return
    _ask_reason(ctx, parts[1])


@callback("abr")
def on_abort_reason(ctx) -> None:
    """`abr:<id>:<0..3>` — причина кнопкой. «Другое» ждёт следующий текст (`abort_other`)."""
    parts = _parts(ctx, 3)
    if parts is not None and parts[2] == ABORT_CANCEL:
        _clear(ctx)
        _drop_abort_wait(ctx)
        ctx.reply(TEXT_ABORT_CANCELLED)
        return
    if parts is None or not parts[2].isdecimal() or int(parts[2]) >= len(ABORT_REASONS):
        ctx.reply(TEXT_STALE)
        return
    task_id, n = parts[1], int(parts[2])
    _clear(ctx)
    if n == ABORT_OTHER:
        if _mine(ctx, task_id) is None:
            ctx.reply(TEXT_UNAVAILABLE)
            return
        _ask_other(ctx, task_id)
        return
    _drop_abort_wait(ctx)
    _abort(ctx, task_id, ABORT_REASONS[n])


def _ask_other(ctx, task_id: str) -> None:
    """Ждём причину текстом: до `until` (R54), с кнопкой «✖️ Отмена»."""
    until = clock.iso(clock.now() + ABORT_WAIT_TTL)
    ctx.expect_text("abort_other", {"task_id": task_id, "until": until})
    ctx.reply(TEXT_ABORT_OTHER, [[(TEXT_ABORT_CANCEL, f"abr:{task_id}:{ABORT_CANCEL}")]])


def _wait_expired(payload) -> bool:
    until = (payload or {}).get("until")
    try:
        return clock.now() >= clock.parse_iso(until)
    except (AttributeError, TypeError, ValueError):
        return True                                   # нет срока или он кривой — ожидание считаем устаревшим


@awaiting("abort_other")
def on_abort_other(ctx, payload) -> None:
    task_id = (payload or {}).get("task_id")
    reason = (getattr(ctx.ev, "text", "") or "").strip()
    if not isinstance(task_id, str) or not task_id:
        ctx.reply(TEXT_STALE)
        return
    if _wait_expired(payload):                        # R54: человек ушёл в диалог — это ответ на слот, не причина
        dialog.on_input(ctx)
        return
    if not reason:
        _ask_other(ctx, task_id)
        return
    _abort(ctx, task_id, reason[:MAX_REASON])


def _abort(ctx, task_id: str, reason: str) -> None:
    """`core.abort` решает, чьё это задание (R17); после успеха — очистить диалог этой задачи (R32) и сказать исход."""
    try:
        outcome = core.abort(ctx.conn, executor_id=ctx.executor["id"], task_id=task_id, reason=reason, cfg=ctx.cfg)
    except HepError as e:
        if e.code == "bad_input":
            ctx.reply(e.message)
        else:
            if e.code not in ("task_unavailable", "forbidden"):
                log.warning("abort %s: %s %s", task_id, e.code, e.message)
            ctx.reply(TEXT_UNAVAILABLE)
        return
    _forget_dialog(ctx, task_id)
    ctx.reply(f"{ABORT_OUTCOMES.get(outcome, TEXT_UNAVAILABLE)}\n{TEXT_NO_PENALTY}")


def _forget_dialog(ctx, task_id: str) -> None:
    """R32: свой `store.tx`; сбрасываем документ диалога, только если он про эту задачу (остаётся `await`)."""
    with store.tx(ctx.conn):
        dlg = store.doc_get(ctx.conn, "dialog", ctx.executor["id"])
        if dlg and dlg.get("task_id") == task_id:
            store.doc_put(ctx.conn, "dialog", ctx.executor["id"], {"await": dlg.get("await")})
