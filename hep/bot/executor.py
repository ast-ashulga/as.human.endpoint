"""/start /help, предложение задания, «Взять» / «Скрыть» (T12). /tasks /my /wallet /abort — T43.

Предложение (docs/telegram-bot.md, «Предложение задания») собирает `offer_text`; кнопки — `offer_buttons`.
Рассылает предложения `notify` (рендерер `task.offered`), а `/start` показывает тем же видом то, что человек
может взять сейчас.

Авторизация (R17/R19): `@callback('take')` доступен любому, поэтому решение принимает `core.take` (задача
`offered`, не скрыта, у человека есть навыки и он адресат `route_to`, он не занят). Текст задания чужому не
показывается: детали видны только после успешного `core.take` (их показывает `dialog.start`) или через
`core.available_tasks` (подходящие предложения). Ошибки `HepError` ловим сами (R18); вложенные вызовы ядра
внутри чужой транзакции не глотаем (R11): здесь транзакций обработчик не открывает.
"""
import logging

from hep import clock, core
from hep.bot import dialog
from hep.bot.app import MAX_TEXT, callback, command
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
    """«🙈 Скрыть»: `core.hide` (до T23 — заглушка: «Скрыто» без эффекта), кнопки убираются."""
    task_id = _task_id(ctx)
    try:
        core.hide(ctx.conn, executor_id=ctx.executor["id"], task_id=task_id)
    except NotImplementedError:
        log.info("hide %s: core.hide ещё не реализован (T23)", task_id)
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
    ctx.reply(TEXT_WELCOME)
