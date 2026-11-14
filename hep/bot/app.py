"""Цикл бота, маршрутизатор, контекст, ожидание текста (T10).

Бот не знает ни ролей, ни шаблонов: модули-обработчики (executor, dialog, principal, dispatcher, notify)
регистрируют себя декораторами `command`, `callback`, `awaiting`, `renderer`, а `Bot.step` раздаёт им
входящие. Всё состояние — в базе (`doc('dialog', <executor_id>)`), память процесса ничего не держит.

Обработчики:
    @command(name, role)     handler(ctx)            — текст «/name …»; текст команды — ctx.ev.text, `command_args`
    @callback(prefix)        handler(ctx)            — кнопка «prefix:…»; данные — ctx.ev.data
    @awaiting(kind)          handler(ctx, payload)   — следующий обычный текст после ctx.expect_text(kind, payload)
    @renderer(kind)          определяет и вызывает notify (T12): (conn, cfg, event, recipient) → [(text, buttons, photos)]

Проверку роли в `@callback` и `@awaiting` обработчик делает сам (`ctx.is_dispatcher`, `is_principal`):
маршрутизатор проверяет роль только у команд.

Ожидания текста (R57) — единый механизм для всех ролей: одно `await` на человека, payload хранит
`until = wait_until()` (10 минут, `wait_expired`); просроченное ожидание обработчик снимает и отдаёт текст в
`dialog.on_input`. Любая команда (до проверки роли) и каждая «✖️ Отмена» сбрасывают ожидание через `drop_wait`;
«Отменено» отвечают, только если ожидание действительно было снято, иначе «Кнопка устарела». Каждый вид ожидания
объявляет свой поток (`wait_flow`, R63/R63a): ожидание переживает только кнопку своего потока по той же задаче
(`data.split(':')[1] == payload['task_id']`), и не окончательное решение. Любая другая кнопка сначала сбрасывает
ожидание (молча, `ctx.dropped_wait = True`), потом обрабатывается как обычно.
"""
import logging
import sqlite3
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from importlib import import_module

from hep import clock, core, haatpay, store
from hep.bot.adapter import ChatAdapter, Incoming, InButton, InText
from hep.bot.telegram import TelegramError, TelegramNetworkError
from hep.config import Config
from hep.core import executors

log = logging.getLogger("hep.bot")

HANDLER_MODULES = ["hep.bot.executor", "hep.bot.dialog", "hep.bot.principal", "hep.bot.dispatcher", "hep.bot.notify"]

MAX_TEXT = 4096              # лимит сообщения Telegram
ERROR_SLEEP = 5              # пауза run_forever после ошибки Telegram, секунды
ERROR_SLEEP_MAX = 30

ROLES = ("any", "principal", "dispatcher")

COMMANDS: dict[str, tuple] = {}      # name → (handler, role)
CALLBACKS: dict[str, object] = {}    # prefix → handler
AWAITING: dict[str, object] = {}     # kind → handler
RENDERERS: dict[str, object] = {}    # kind → handler
WAIT_FLOWS: dict[str, dict] = {}     # вид ожидания → {what, cancel, buttons: {префикс: окончательные действия}} (R63)

TEXT_ERROR = "Что-то пошло не так, попробуйте ещё раз"
TEXT_FORBIDDEN = "Команда недоступна"
TEXT_UNKNOWN_COMMAND = "Не знаю такой команды. /help"
TEXT_STALE_BUTTON = "Кнопка устарела"
TEXT_CANCELLED = "Отменено"

WAIT_TTL = timedelta(minutes=10)     # R54/R57: сколько живёт любое ожидание текста

MENU_COMMANDS = [                    # R83: меню «/» (команды диспетчера в него не входят)
    ("tasks", "Доступные задачи"),
    ("my", "Мои задачи"),
    ("wallet", "Кошелёк и заработок"),
    ("help", "Справка"),
]


# --- реестр карточек (R76) -----------------------------------------------------------------------------------

def remember_card(conn, task_id: str, chat_id: int, role: str, kind: str, message_id: int) -> None:
    """Запомнить сообщение-карточку задачи в doc('cards', task_id) = {"cards": [{chat_id, message_id, role, kind}]}.
    Запись с тем же (chat_id, message_id) заменяется. Короткая транзакция (вложенная — в текущей)."""
    with store.tx(conn):
        data = store.doc_get(conn, "cards", task_id) or {}
        cards = [c for c in data.get("cards", []) if (c["chat_id"], c["message_id"]) != (chat_id, message_id)]
        cards.append({"chat_id": chat_id, "message_id": message_id, "role": role, "kind": kind})
        store.doc_put(conn, "cards", task_id, {"cards": cards})


def cards_of(conn, task_id: str) -> list[dict]:
    """Карточки задачи в порядке запоминания; нет документа — пустой список."""
    return list((store.doc_get(conn, "cards", task_id) or {}).get("cards", []))


def _card_key(item) -> tuple[int, int]:
    """(chat_id, message_id) из пары или из словаря с этими ключами (например, самой карточки)."""
    if isinstance(item, dict):
        return item["chat_id"], item["message_id"]
    chat_id, message_id = item
    return chat_id, message_id


def forget_cards(conn, task_id: str, targets) -> None:
    """Убрать карточки задачи по парам `(chat_id, message_id)` (или словарям с этими ключами): message_id у Telegram
    свой в каждом чате, поэтому совпадение только по паре (R79b). Нет документа — ничего не делает."""
    drop = {_card_key(t) for t in targets}
    with store.tx(conn):
        data = store.doc_get(conn, "cards", task_id)
        if data is None:
            return
        store.doc_put(conn, "cards", task_id,
                      {"cards": [c for c in data.get("cards", []) if (c["chat_id"], c["message_id"]) not in drop]})


# --- реестры -----------------------------------------------------------------------------------

def _register(registry: dict, key: str, value, what: str) -> None:
    if key in registry:
        raise ValueError(f"{what} {key!r} уже зарегистрирован")
    registry[key] = value


def command(name: str, role: str = "any"):
    """Регистрирует /name. role: any | principal | dispatcher; чужая роль → «Команда недоступна»."""
    if role not in ROLES:
        raise ValueError(f"неизвестная роль {role!r}")
    key = name.lstrip("/").lower()
    if not key:
        raise ValueError("пустое имя команды")

    def deco(fn):
        _register(COMMANDS, key, (fn, role), "command")
        return fn
    return deco


def callback(prefix: str):
    """InButton с data 'prefix:…'."""
    if not prefix or ":" in prefix:
        raise ValueError(f"префикс кнопки не может быть пустым или содержать ':': {prefix!r}")

    def deco(fn):
        _register(CALLBACKS, prefix, fn, "callback")
        return fn
    return deco


def awaiting(kind: str):
    """Обработчик ожидаемого текста."""
    def deco(fn):
        _register(AWAITING, kind, fn, "awaiting")
        return fn
    return deco


def wait_flow(kind: str, *, what: str, cancel: str, buttons: dict) -> None:
    """R63/R63a: поток ожидания `kind`. `buttons` — {префикс кнопки: окончательные действия (последняя часть data)};
    `what` — что ждём («комментарий»), `cancel` — шаблон data кнопки «✖️ Отмена» с `{task_id}` (для напоминания
    при старте диалога). Повторная регистрация (повторный импорт модуля) заменяет запись."""
    WAIT_FLOWS[kind] = {"what": what, "cancel": cancel,
                        "buttons": {prefix: set(final) for prefix, final in buttons.items()}}


def keeps_wait(wait: dict, data: str) -> bool:
    """Кнопка `data` не сбрасывает ожидание `wait`: её префикс из потока этого вида, задача — та же, что в payload,
    и действие не окончательное (R63a)."""
    flow = WAIT_FLOWS.get(wait.get("kind"))
    parts = data.split(":")
    if flow is None or parts[0] not in flow["buttons"] or len(parts) < 2:
        return False
    if parts[1] != (wait.get("payload") or {}).get("task_id"):
        return False
    return len(parts) < 3 or parts[-1] not in flow["buttons"][parts[0]]


def renderer(kind: str):
    """notify: рендер события для получателя → список (text, buttons, photos)."""
    def deco(fn):
        _register(RENDERERS, kind, fn, "renderer")
        return fn
    return deco


# --- роли и разбор команд ------------------------------------------------------------------------

def is_principal(conn, executor: dict) -> bool:
    """Исполнитель совпадает с principal.telegram хотя бы одного мандата (вид адреса не смешивается, R10)."""
    for mandate in store.doc_list(conn, "mandate"):
        handle = (mandate.get("principal") or {}).get("telegram")
        if handle and executors.handle_matches(executor, handle):
            return True
    return False


def _command_name(text: str) -> str:
    first = text.split(None, 1)[0] if text.strip() else "/"
    return first[1:].split("@", 1)[0].lower()


def command_args(text: str) -> str:
    """'/grant@Bot @u dev.qa' → '@u dev.qa'."""
    parts = text.split(None, 1)
    return parts[1].strip() if len(parts) > 1 else ""


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


# --- контекст ---------------------------------------------------------------------------------------

@dataclass
class Ctx:
    conn: sqlite3.Connection
    adapter: ChatAdapter
    cfg: Config
    executor: dict
    is_dispatcher: bool
    ev: Incoming
    dropped_wait: bool = False       # маршрутизатор сбросил ожидание до кнопки (R63): «Отмена» отвечает «Отменено»

    def reply(self, text, buttons=None) -> int:
        """Сообщение в чат события; текст длиннее лимита Telegram обрезается с «…». Возвращает message_id."""
        return self.adapter.send(self.ev.chat_id, _clip(text), buttons)

    def remember_card(self, task_id: str, role: str, kind: str, message_id: int, chat_id: int | None = None) -> None:
        """R76: запомнить карточку задачи (чат — чат события, либо `chat_id`). Для T52–T54."""
        remember_card(self.conn, task_id, self.ev.chat_id if chat_id is None else chat_id, role, kind, message_id)

    def cards(self, task_id: str) -> list[dict]:
        """R76: карточки задачи — список {chat_id, message_id, role, kind}."""
        return cards_of(self.conn, task_id)

    def forget_cards(self, task_id: str, targets) -> None:
        """R76/R79b: убрать карточки по парам `(chat_id, message_id)` или словарям с этими ключами."""
        forget_cards(self.conn, task_id, targets)

    def expect_text(self, kind: str, payload: dict) -> None:
        """Следующий InText этого чата уйдёт обработчику @awaiting(kind).
        Пишется в doc('dialog', executor_id).await — переживает перезапуск; документ создаётся, если его нет."""
        with store.tx(self.conn):
            data = store.doc_get(self.conn, "dialog", self.executor["id"]) or {}
            data["await"] = {"kind": kind, "payload": payload}
            store.doc_put(self.conn, "dialog", self.executor["id"], data)


def wait_until() -> str:
    """Срок ожидания текста для payload (`until`): сейчас + 10 минут."""
    return clock.iso(clock.now() + WAIT_TTL)


def wait_expired(payload) -> bool:
    """Ожидание просрочено: `clock.now() >= payload['until']`. Нет срока или он кривой — тоже просрочено."""
    try:
        return clock.now() >= clock.parse_iso(payload["until"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return True


def drop_wait(ctx: Ctx, kind: str | None = None, task_id: str | None = None) -> bool:
    """Снять текущее ожидание текста этого человека, если оно совпадает по виду (`kind`) и задаче (`task_id`,
    из payload); None — любое. Возвращает, было ли ожидание снято."""
    with store.tx(ctx.conn):
        data = store.doc_get(ctx.conn, "dialog", ctx.executor["id"])
        wait = data.get("await") if data else None
        if not (isinstance(wait, dict) and wait.get("kind")):
            return False
        if kind is not None and wait["kind"] != kind:
            return False
        if task_id is not None and (wait.get("payload") or {}).get("task_id") != task_id:
            return False
        data["await"] = None
        store.doc_put(ctx.conn, "dialog", ctx.executor["id"], data)
    return True


def _take_await(ctx: Ctx) -> dict | None:
    """Снять ожидание текста и вернуть его ({kind, payload}); None, если не ждали."""
    with store.tx(ctx.conn):
        data = store.doc_get(ctx.conn, "dialog", ctx.executor["id"])
        wait = data.get("await") if data else None
        if not (isinstance(wait, dict) and wait.get("kind")):
            return None
        data["await"] = None
        store.doc_put(ctx.conn, "dialog", ctx.executor["id"], data)
    return wait


# --- бот ---------------------------------------------------------------------------------------------

def _templates_word(n: int) -> str:
    """«шаблон / шаблона / шаблонов» по числу."""
    if n % 10 == 1 and n % 100 != 11:
        return "шаблон"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "шаблона"
    return "шаблонов"


class Bot:
    def __init__(self, adapter, cfg, conn=None):
        self.adapter = adapter
        self.cfg = cfg
        self.conn = conn if conn is not None else store.connect(cfg.db_path)
        self._load_handlers()

    def _load_handlers(self) -> None:
        """Импортирует модули-обработчики. Нет самого модуля (или его родительского пакета) либо он ещё заглушка
        (NotImplementedError при импорте) — предупреждение, частичные регистрации откатываются. Конфликт ключей
        (ValueError) и любая другая ошибка импорта внутри модуля (в т. ч. ModuleNotFoundError чужого модуля) не
        глотаются: сломанный обработчик не должен молча пропадать."""
        registries = (COMMANDS, CALLBACKS, AWAITING, RENDERERS)
        for name in HANDLER_MODULES:
            snapshot = [dict(r) for r in registries]
            try:
                import_module(name)
            except (ModuleNotFoundError, NotImplementedError) as e:
                if isinstance(e, ModuleNotFoundError) and not (
                        e.name is not None and (name == e.name or name.startswith(e.name + "."))):
                    raise
                for registry, saved in zip(registries, snapshot):
                    registry.clear()
                    registry.update(saved)
                log.warning("модуль-обработчик %s не загружен: %s: %s", name, type(e).__name__, self._scrub(str(e)))

    def _scrub(self, text: str) -> str:
        token = getattr(self.cfg, "tg_token", None)
        return text.replace(token, "***") if token else text

    def _log_exception(self, what: str) -> None:
        """Ошибка в лог с traceback; сетевой сбой Telegram (R83) — одна строка WARNING без traceback."""
        exc = sys.exc_info()[1]
        if isinstance(exc, TelegramNetworkError):
            log.warning("%s: Telegram недоступен (%s)", what, self._scrub(str(exc)))
            return
        log.error("%s\n%s", what, self._scrub(traceback.format_exc()))

    # --- реестр карточек для кода без Ctx (notify, таймеры): то же, что Ctx.remember_card / cards / forget_cards ---
    def remember_card(self, task_id: str, role: str, kind: str, message_id: int, chat_id: int) -> None:
        remember_card(self.conn, task_id, chat_id, role, kind, message_id)

    def cards(self, task_id: str) -> list[dict]:
        return cards_of(self.conn, task_id)

    def forget_cards(self, task_id: str, targets) -> None:
        forget_cards(self.conn, task_id, targets)

    # --- старт (R83) ---
    def startup(self, out=None) -> None:
        """Перед run_forever: `getMe`, `setMyCommands` (MENU_COMMANDS) и баннер в `out` (по умолчанию stdout; цвет —
        только если `out.isatty()`). Сбой Telegram — WARNING одной строкой, старт продолжается. Токен не печатается."""
        out = out if out is not None else sys.stdout
        me = None
        try:
            me = self.adapter.get_me()
        except Exception as e:
            log.warning("getMe не удался: %s", self._scrub(str(e)))
        try:
            self.adapter.set_commands(MENU_COMMANDS)
        except Exception as e:
            log.warning("setMyCommands не удался: %s", self._scrub(str(e)))
        print(self.banner(me, color=bool(getattr(out, "isatty", lambda: False)())), file=out, flush=True)

    def banner(self, me: dict | None, color: bool = False) -> str:
        """Компактный баннер в духе Claude Code: слева значок-человечек (3 строки), справа — бот, мандат с балансом,
        шаблоны и диспетчеры, база; ниже «Готов, жду сообщений». Цвет — только при `color`."""
        def paint(text: str, code: str) -> str:
            return f"\x1b[{code}m{text}\x1b[0m" if color else text

        username = (me or {}).get("username")
        bot_name = f"@{username}" if username else (((me or {}).get("first_name")) or "бот не опознан (getMe не удался)")
        names = self.cfg.dispatchers
        dispatchers = (f"диспетчер {names[0]}" if len(names) == 1 else
                       f"диспетчеры {', '.join(names)}" if names else "диспетчеры не заданы")
        try:
            mandate = store.doc_get(self.conn, "mandate", self.cfg.mandate)
            if mandate is None:
                mandate_part = f"мандат {self.cfg.mandate} не найден (выполните `python -m hep.cli init`)"
            else:
                balance = haatpay.balance(self.conn, mandate.get("account"))
                status = "" if mandate.get("status") == "active" else f" ({mandate.get('status')})"
                mandate_part = f"{mandate['id']}{status} · {balance} ħ"
            count = self.conn.execute("SELECT COUNT(*) FROM template_version WHERE status = 'verified'").fetchone()[0]
        except Exception as e:
            log.warning("баннер: не удалось прочитать базу: %s", e)
            mandate_part, count = "база не читается", 0
        db = str(self.cfg.db_path)
        home = str(Path.home())
        if db.startswith(home + "/"):
            db = "~" + db[len(home):]
        logo = ["  ▀▀  ", "▀████▀", " ▄▀▀▄ "]                    # человек: голова, плечи, ноги
        text = [paint("HEP 0.0", "1") + " Human Endpoint · " + bot_name,
                paint(f"{mandate_part} · {count} {_templates_word(count)} · {dispatchers}", "2"),
                paint(db, "2")]
        lines = [" " + paint(mark, "38;5;214") + "  " + line for mark, line in zip(logo, text)]
        return "\n".join(lines + ["", paint("Готов, жду сообщений", "32")])

    # --- один шаг ---
    def step(self, poll_timeout: int = 25) -> None:
        """poll → для каждого входящего: register_executor; await → @awaiting; InButton → @callback;
        '/cmd' → сброс ожидания и @command; иначе → dialog.on_input. Затем core.sweep, затем notify.deliver_pending.
        Исключение в обработчике логируется и не роняет цикл (человек получает «Что-то пошло не так»);
        исключения poll, sweep и deliver_pending поднимаются наружу (их ловит run_forever)."""
        from hep.bot import notify
        for ev in self.adapter.poll(poll_timeout):
            self._handle(ev)
        core.sweep(self.conn, self.cfg)
        notify.deliver_pending(self)

    def _handle(self, ev: Incoming) -> None:
        try:
            executor = core.register_executor(self.conn, chat_id=ev.chat_id, username=ev.username, name=ev.name)
            ctx = Ctx(self.conn, self.adapter, self.cfg, executor, executors.is_dispatcher(executor, self.cfg), ev)
        except Exception:
            self._log_exception(f"не удалось зарегистрировать исполнителя (чат {ev.chat_id})")
            if isinstance(ev, InButton):
                self._answer(ev, None)
            return
        try:
            self._route(ctx)
        except Exception:
            self._log_exception(f"ошибка обработчика ({type(ev).__name__}, чат {ev.chat_id})")
            if self.conn.in_transaction:
                self.conn.rollback()
            try:
                ctx.reply(TEXT_ERROR)
            except Exception:
                self._log_exception("не удалось отправить сообщение об ошибке")

    def _route(self, ctx: Ctx) -> None:
        from hep.bot import dialog
        ev = ctx.ev
        if isinstance(ev, InButton):
            return self._on_button(ctx)
        if isinstance(ev, InText):
            if ev.text.startswith("/"):
                return self._on_command(ctx)
            wait = _take_await(ctx)
            if wait is not None:
                handler = AWAITING.get(wait["kind"])
                if handler is None:
                    log.warning("нет обработчика ожидания %r (чат %s), ожидание снято", wait["kind"], ev.chat_id)
                    ctx.reply(TEXT_ERROR)
                    return
                return handler(ctx, wait.get("payload"))
        dialog.on_input(ctx)

    def _drop_foreign_wait(self, ctx: Ctx) -> None:
        """R63/R63a: ожидание есть, а кнопка не держит его (`keeps_wait`) — снять ожидание до обработки кнопки
        (без ответа)."""
        data = store.doc_get(ctx.conn, "dialog", ctx.executor["id"])
        wait = data.get("await") if data else None
        if isinstance(wait, dict) and wait.get("kind") and not keeps_wait(wait, ctx.ev.data):
            ctx.dropped_wait = drop_wait(ctx)

    def _on_button(self, ctx: Ctx) -> None:
        toast = None
        try:
            prefix = ctx.ev.data.split(":")[0]
            self._drop_foreign_wait(ctx)
            handler = CALLBACKS.get(prefix)
            if handler is None:
                toast = TEXT_STALE_BUTTON
            else:
                handler(ctx)
        finally:
            self._answer(ctx.ev, toast)

    def _answer(self, ev: InButton, toast: str | None) -> None:
        try:
            self.adapter.answer_button(ev.callback_id, toast)
        except Exception:
            self._log_exception("не удалось ответить на кнопку")      # сетевой сбой — одна строка WARNING

    def _on_command(self, ctx: Ctx) -> None:
        drop_wait(ctx)                       # R57: любая команда (даже чужая или неизвестная) сбрасывает ожидание
        entry = COMMANDS.get(_command_name(ctx.ev.text))
        if entry is None:
            ctx.reply(TEXT_UNKNOWN_COMMAND)
            return
        handler, role = entry
        if role == "dispatcher" and not ctx.is_dispatcher:
            ctx.reply(TEXT_FORBIDDEN)
        elif role == "principal" and not is_principal(ctx.conn, ctx.executor):
            ctx.reply(TEXT_FORBIDDEN)
        else:
            handler(ctx)

    # --- цикл ---
    def run_forever(self) -> None:
        """step в цикле. Ошибка Telegram (в том числе 409 Conflict при втором боте/рестарте) и ошибка базы
        (занята) — в лог без токена, пауза, дальше. Остальные исключения — баги, процесс падает громко.
        Сетевой сбой (`TelegramNetworkError`) — одна строка WARNING. Ctrl-C — выход без трейсбека."""
        try:
            while True:
                try:
                    self.step()
                except TelegramNetworkError as e:
                    log.warning("Telegram недоступен: %s", self._scrub(str(e)))       # R83: одна строка, без traceback
                    time.sleep(ERROR_SLEEP)
                except TelegramError as e:
                    log.error("ошибка Telegram: %s", self._scrub(str(e)))
                    pause = ERROR_SLEEP
                    if e.retry_after:
                        pause = max(pause, min(e.retry_after, ERROR_SLEEP_MAX))
                    time.sleep(pause)
                except sqlite3.OperationalError as e:
                    log.error("ошибка базы: %s", e)
                    time.sleep(ERROR_SLEEP)
        except KeyboardInterrupt:
            return
