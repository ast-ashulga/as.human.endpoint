"""Доставка событий (T12): `event_delivery` → рендерер → адаптер → `mark_delivered`.

Рендерер: `@renderer(kind)` из `hep.bot.app`, вызывается как `fn(conn, cfg, event, recipient, ctx)` (R21) и возвращает
список сообщений `(text, buttons, photos)`; `event` — строка `store.pending_deliveries` (`event_id`, `kind`, `task_id`,
`data`, `created_at`), `recipient` — `'tg<chat_id>'`, `ctx` — обычный `app.Ctx` получателя, собранный на эту доставку
(`ctx.executor` — зарегистрированный исполнитель-получатель или минимальный словарь, `ctx.is_dispatcher` — по `executors.is_dispatcher`
(R10), `ctx.ev` — синтетическое входящее из его чата, `ctx.reply` шлёт ему; нужен, например, для `dialog.start_redo(ctx, …)`). Пустой список — «этому получателю ничего слать» (например, предложение уже
не актуально). Текст — не длиннее лимита Telegram (здесь он ещё и обрезается как страховка), без `parse_mode`.

Гарантии (R13):
- доставка отмечается только после успешной отправки; повтор после перезапуска возможен лишь для сообщения, отправленного
  за миг до сбоя записи (at-least-once);
- временная ошибка (сеть, 429, 5xx, прочие) — доставка остаётся в очереди, шаг прерывается, повтор на следующем шаге;
- постоянная ошибка получателя (403 «бот заблокирован», 400 «чат не найден» и т. п.) — доставка закрывается как
  пропущенная (`mark_delivered` без отправки) со строкой в логе: повторять бесполезно; 401 (плохой токен) к ним не относится;
- неклассифицированная ошибка (рендерер упал, отправка упала не по вине Telegram, например неверные кнопки) считается в памяти бота
  по ключу (event_id, recipient); после `MAX_ATTEMPTS` (5) неудачных шагов доставка закрывается как пропущенная (предупреждение в логе),
  чтобы «ядовитые» строки не забивали окно `pending_deliveries(limit=100)`. Временные ошибки Telegram (сеть, 429, 5xx, 401) в счёт
  не идут: строка остаётся в очереди, пока Telegram недоступен;
- у события нет рендерера — доставка закрывается как пропущенная (лог). Рендереры других видов событий добавляют T44–T46.

Карточки (R76, T54). Рендерер может вернуть четвёртый элемент — `(role, kind)`: такое сообщение — карточка задачи,
её `message_id` и текст запоминаются (`remember_card`; текст нужен для правки — Telegram меняет текст целиком).
После успешной отправки (или пустого рендера) и до `mark_delivered` карточки задачи **в чате получателя** правятся
по виду события (`_card_update`): к тексту дописывается строка исхода, кнопки убираются, карточка забывается
(карточка «📥 Сдано» после `task.disputed` остаётся до решения спора). Сетевой сбой правки (`TelegramNetworkError`) —
WARNING, карточка остаётся в реестре, следующее событие задачи попробует снова; любой другой сбой (сообщение удалено,
слишком старое) — WARNING, карточка забыта, доставка идёт дальше. Сбой альбома фото после отправленной карточки —
WARNING, доставка засчитывается, карточка не повторяется. `template.created` разбирается в конце шага
и не шлётся, если в этом же шаге получателю доставлена карточка `task.pending` той же версии шаблона (R82).
В одном шаге доставки один чат получает альбом фото задачи не больше одного раза (R90, M6); повторная карточка задачи
того же вида (`(role, kind)`) в этом шаге пропускается, только если отправленная раньше ещё открыта в реестре (R90a):
две `task.submitted` подряд дают одну карточку, а после доработки между ними — новую. Карточка «📥 Сдано», с которой
ушёл альбом, помечается `album` = `submitted_at`; карточка спора в тот же чат по той же сдаче альбом не повторяет.
"""
import logging
import re

from hep import clock, core, store
from hep.bot import app, dialog, dispatcher, executor
from hep.bot.adapter import Incoming
from hep.bot.app import MAX_TEXT, Ctx, renderer
from hep.bot.telegram import TelegramError, TelegramNetworkError
from hep.core import _task, executors
from hep.errors import HepError

log = logging.getLogger("hep.bot")

PERMANENT_CODES = (400, 403)
MAX_ATTEMPTS = 5          # неудачных шагов (не по вине Telegram) до закрытия доставки как пропущенной
_RECIPIENT = re.compile(r"tg([0-9]+)")


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def _scrub(bot, text: str) -> str:
    token = getattr(bot.cfg, "tg_token", None)
    return text.replace(token, "***") if token else text


def _sentence(text: str) -> str:
    """Текст как законченная фраза: точка дописывается, только если в конце нет «.», «!», «?», «…» (R80)."""
    text = str(text).strip()
    return text if text.endswith((".", "!", "?", "…")) else text + "."


def _title(conn, task_id) -> str:
    try:
        return core.executor_view(conn, task_id)["title"] or "Задание"
    except HepError:
        return "Задание"


# --- рендереры скелета ---------------------------------------------------------------------------------------------

@renderer("task.offered")
def render_offered(conn, cfg, event, recipient, ctx):
    """Предложение подходящему исполнителю. Состояние проверяется в момент доставки через `core.available_tasks`
    (R19): задание уже взято/отменено/скрыто/адресовано другому/получатель занят — ничего не шлём."""
    view = next((v for v in core.available_tasks(conn, recipient, cfg) if v["task_id"] == event["task_id"]), None)
    if view is None:
        return []
    who = core.get_executor(conn, recipient)
    for_dispatcher = bool(who) and core.is_dispatcher(who, cfg)
    return [(executor.offer_text(conn, view, cfg, for_dispatcher=for_dispatcher),
             executor.offer_buttons(view["task_id"]), [], ("executor", "offer"))]


def _task_of(conn, task_id) -> dict | None:
    if not task_id:
        return None
    with store.tx(conn):
        return _task.load(conn, task_id)


def _local(cfg, iso) -> str:
    return clock.fmt_local(clock.parse_iso(iso), cfg.tz) if iso else "—"


def _clear_dialog(conn, recipient: str, task_id) -> None:
    """«Очистить диалог» (R32): документ диалога сбрасывается, только если он про эту задачу; чужое ожидание текста
    (`await`) остаётся, кроме ожидания причины отказа именно от этой задачи. `dialog.py` не трогаем."""
    if not task_id:
        return
    with store.tx(conn):
        cur = store.doc_get(conn, "dialog", recipient)
        if not cur:
            return
        wait = cur.get("await")
        stale_wait = (isinstance(wait, dict) and wait.get("kind") == "abort_other"
                      and (wait.get("payload") or {}).get("task_id") == task_id)
        if cur.get("task_id") == task_id:
            store.doc_put(conn, "dialog", recipient, {"await": None if stale_wait else wait})
        elif stale_wait:
            cur["await"] = None
            store.doc_put(conn, "dialog", recipient, cur)


def _untaken_for(conn, event, recipient: str) -> bool:
    """Предложение, которое получатель не брал (R35): у задачи есть строка в базе, и исполнитель — не он."""
    task = _task_of(conn, event["task_id"])
    return task is not None and task.get("executor_id") != recipient


def _delivered_to(conn, kind: str, task_id, recipient: str) -> bool:
    """Доставлено ли получателю событие `kind` этой задачи (`delivered_at` не NULL)."""
    with store.tx(conn):
        return conn.execute(
            "SELECT 1 FROM event_delivery d JOIN events e ON e.id = d.event_id WHERE e.kind = ? "
            "AND e.task_id = ? AND d.recipient = ? AND d.delivered_at IS NOT NULL LIMIT 1",
            (kind, task_id, recipient)).fetchone() is not None


def _card_only(conn, event, recipient: str) -> bool:
    """R88: отмена/истечение задачи, которую получатель не брал, а получал не предложение (`task.offered`), а
    запрос одобрения (`task.pending`) — он здесь как диспетчер с карточкой «на одобрение»: только правка карточки
    (`_refresh_cards`), нового сообщения нет. То же правило, по которому ядро выбирает этих получателей."""
    task_id = event["task_id"]
    return (_untaken_for(conn, event, recipient) and _delivered_to(conn, "task.pending", task_id, recipient)
            and not _delivered_to(conn, "task.offered", task_id, recipient))


@renderer("task.settled")
def render_settled(conn, cfg, event, recipient, ctx):
    """Исполнителю — «принято, +N ħ». Принципал (R76) тоже получатель, но ему — только правка карточки «📥 Сдано»:
    денежный текст исполнителя ему не шлём (если он сам исполнитель задачи — шлём, он получает как исполнитель)."""
    task = _task_of(conn, event["task_id"])
    if task is not None and task.get("executor_id") != recipient:
        return []
    net = (event.get("data") or {}).get("net")
    return [(_clip(f"✅ „{_title(conn, event['task_id'])}“ принято! +{net} ħ на кошелёк."), None, [])]


@renderer("task.cancelled")
def render_cancelled(conn, cfg, event, recipient, ctx):
    if _card_only(conn, event, recipient):
        return []
    title = _title(conn, event["task_id"])
    if _untaken_for(conn, event, recipient):
        return [(_clip(f"⛔ Предложение „{title}“ отменено"), None, [])]
    reason = (event.get("data") or {}).get("reason") or "причина не указана"
    _clear_dialog(conn, recipient, event["task_id"])
    return [(_clip(f"⛔ „{title}“ — отменено агентом: {reason}"), None, [])]


@renderer("task.expired")
def render_expired(conn, cfg, event, recipient, ctx):
    if _card_only(conn, event, recipient):
        return []
    title = _title(conn, event["task_id"])
    if _untaken_for(conn, event, recipient):
        return [(_clip(f"⛔ Предложение „{title}“ закрыто: срок вышел"), None, [])]
    _clear_dialog(conn, recipient, event["task_id"])
    return [(_clip(f"⛔ „{title}“ — закрыто: срок задания вышел"), None, [])]


@renderer("task.timeout")
def render_timeout(conn, cfg, event, recipient, ctx):
    text = f"⛔ „{_title(conn, event['task_id'])}“ — срок вышел"
    outcome = executor.ABORT_OUTCOMES.get((event.get("data") or {}).get("outcome"))
    _clear_dialog(conn, recipient, event["task_id"])
    return [(_clip(f"{text}\n{outcome}" if outcome else text), None, [])]


def _busy_with_other(ctx, task_id) -> bool:
    """Идёт диалог по другой взятой задаче этого исполнителя (как в `executor.on_my`, R54): её не сбиваем."""
    other = (store.doc_get(ctx.conn, "dialog", ctx.executor["id"]) or {}).get("task_id")
    if not other or other == task_id:
        return False
    return any(v["task_id"] == other and v["state"] == "accepted" for v in core.my_tasks(ctx.conn, ctx.executor["id"]))


@renderer("task.redo")
def render_redo(conn, cfg, event, recipient, ctx):
    """Доработка одним сообщением (R80): диалог стартует сразу (`dialog.start_redo`, комментарий и срок — в его шапке),
    отдельного уведомления нет, рендерер возвращает пустой список. Занят другим заданием — одно сообщение с
    комментарием, сроком и отсылкой к /my. Комментарий — из `executor_view['redo_comment']` (R43). Состояние
    проверяется при доставке: задача уже не `accepted` у этого получателя (сдана снова, отказ, отмена, срок) — слать
    нечего (принципал, R76, сюда тоже попадает: ему только правка карточки)."""
    task_id = event["task_id"]
    try:
        view = core.executor_view(conn, task_id)              # применяет просроченные таймеры задачи
    except HepError:
        return []
    task = _task_of(conn, task_id)
    if task is None or task.get("state") != "accepted" or task.get("executor_id") != recipient:
        return []
    comment = view.get("redo_comment") or (event.get("data") or {}).get("comment") or "без комментария"
    if _busy_with_other(ctx, task_id):
        notice = (f"✏️ Заказчик просит доработать „{view['title'] or 'Задание'}“: {_sentence(comment)} "
                  f"Сдать до {_local(cfg, view.get('complete_by'))}")
        return [(_clip(f"{notice}\nВернитесь к доработке через /my"), None, [])]
    dialog.start_redo(ctx, task_id, comment)
    return []


@renderer("task.disputed")
def render_disputed(conn, cfg, event, recipient, ctx):
    """Исполнителю — уведомление, диспетчеру — карточка спора с кнопками (`dispatcher.dispute_message`, R77) и фото
    альбомом следом; человек в двух ролях получает оба. Диспетчерская часть — только пока задача ещё `disputed`
    (решённый спор кнопками не шлём). Принципал (R76) здесь ничего не получает — только правку своей карточки."""
    task = _task_of(conn, event["task_id"])
    if task is None:
        return []
    out = []
    if task.get("executor_id") == recipient:
        reason = ((event.get("data") or {}).get("reason")
                  or ((task.get("extra") or {}).get("dispute") or {}).get("reason") or "причина не указана")
        out.append((_clip(f"⚖️ Заказчик оспорил „{_title(conn, task['id'])}“: {reason}. Решит диспетчер"), None, []))
    if ctx.is_dispatcher and task.get("state") == "disputed":
        text, buttons = dispatcher.dispute_message(ctx, task)
        photos = [] if _album_shown(conn, task, ctx.ev.chat_id) else dispatcher.dispute_photos(ctx, task)
        out.append((_clip(text), buttons or None, photos, ("dispatcher", "dispute")))
    return out


def _album_shown(conn, task: dict, chat_id: int) -> bool:
    """R90a (4): в этот чат уже ушёл альбом этой же сдачи вместе с карточкой «📥 Сдано» (демо-владелец — принципал и
    диспетчер в одном чате). Сдача узнаётся по метке `album` карточки = `submitted_at` задачи: он ставится при каждой
    сдаче и не меняется ни спором, ни возвратом с прежним результатом (R87)."""
    marker = task.get("submitted_at")
    return bool(marker) and any(c["chat_id"] == chat_id and c.get("kind") == "submitted" and c.get("album") == marker
                                for c in app.cards_of(conn, task["id"]))


def mark_album(conn, task_id: str, chat_id: int, message_id: int) -> None:
    """Запомнить на карточке «📥 Сдано», что с ней ушёл альбом этой сдачи (`album` = `submitted_at`, R90a). Сбой —
    WARNING: это только защита от повторного альбома."""
    try:
        task = _task_of(conn, task_id)
        if task and task.get("submitted_at"):
            _patch_card(conn, task_id, chat_id, message_id, album=task["submitted_at"])
    except Exception:
        log.warning("метка альбома карточки %s (задача %s) не записана", message_id, task_id, exc_info=True)


def _resolved_by(task: dict, recipient: str) -> bool:
    """Спор решил сам получатель (последний переход в истории — его, `actor` = id диспетчера): подтверждение он уже
    получил в ответе на кнопку или /resolve, «Спор закрыт» ему не дублируем."""
    history = task.get("history") or []
    return bool(history) and history[-1].get("actor") == recipient


@renderer("task.refunded")
def render_refunded(conn, cfg, event, recipient, ctx):
    task = _task_of(conn, event["task_id"])
    if task is None:
        return []
    out = []
    if task.get("executor_id") == recipient:                   # R77: причина спора и что с наградой
        reason = (((task.get("extra") or {}).get("dispute") or {}).get("reason") or "").strip()
        head = f"⚖️ Спор по „{_title(conn, task['id'])}“ решён в пользу заказчика"
        head = f"{head}: {_sentence(reason)}" if reason else f"{head}."
        out.append((_clip(f"{head} {TEXT_NO_REWARD}"), None, []))
    if ctx.is_dispatcher and not _resolved_by(task, recipient):
        out.append(("Спор закрыт", None, []))
    return out


# --- карточки (R76) --------------------------------------------------------------------------------------------------

TEXT_NO_REWARD = "Награды не будет — хаатики вернулись заказчику"
LINE_ACCEPTED = {"agent": "✅ Принято агентом", "principal": "✅ Принято вами", "auto": "✅ Принято автоматически"}
LINE_REDO = "✏️ Возвращено на доработку"
LINE_DISPUTED = "⚖️ Открыт спор"
LINE_EXECUTOR_WON = "⚖️ Спор решён в пользу исполнителя"
LINE_CALLER_WON = "⚖️ Спор решён в пользу заказчика"
LINE_CANCELLED = "⛔ Отменено"
LINE_EXPIRED = "⏰ Срок вышел"
LINE_APPROVED = "✅ Одобрено"
LINE_REJECTED = "⛔ Отклонено"
LINE_BLOCKED = "⛔ Отклонено: черновик заблокирован"
_ENDED = {"task.cancelled": LINE_CANCELLED, "task.expired": LINE_EXPIRED}


def remember_card(conn, task_id: str, chat_id: int, role: str, kind: str, message_id: int, text: str) -> None:
    """Запомнить карточку (`app.remember_card`) и её текст: в запись реестра добавляется `text` (исходный) и
    `lines` (строки исхода, дописанные правками). Одна транзакция."""
    with store.tx(conn):
        app.remember_card(conn, task_id, chat_id, role, kind, message_id)
        _patch_card(conn, task_id, chat_id, message_id, text=text, lines=[])


def _patch_card(conn, task_id: str, chat_id: int, message_id: int, **fields) -> None:
    with store.tx(conn):
        data = store.doc_get(conn, "cards", task_id) or {"cards": []}
        for card in data.get("cards", []):
            if (card["chat_id"], card["message_id"]) == (chat_id, message_id):
                card.update(fields)
        store.doc_put(conn, "cards", task_id, data)


def _forget(conn, task_id: str, card: dict) -> None:
    app.forget_cards(conn, task_id, [(card["chat_id"], card["message_id"])])


def _with_outcome(base: str, lines: list[str]) -> str:
    """Текст карточки со строками исхода; длинный исходный текст обрезается так, чтобы исход остался виден."""
    tail = "\n\n" + "\n".join(lines)
    if len(base) + len(tail) > MAX_TEXT:
        base = base[:MAX_TEXT - len(tail) - 1] + "…"
    return base + tail


def close_card(conn, adapter, task_id: str, card: dict, line: str | None, keep: bool = False) -> None:
    """Дописать к карточке строку исхода и убрать кнопки, затем забыть её (`keep` — оставить с новым текстом, чтобы
    дописать следующий исход). Текста в реестре нет (карточку запомнили без него) или `line` пуст — только убрать
    кнопки. Сетевой сбой (`TelegramNetworkError`) — WARNING, карточка остаётся в реестре без изменений (строка исхода
    не записана): следующее событие задачи попробует снова. Любой другой сбой — WARNING, карточка забыта: правка —
    удобство, она не должна ронять доставку или решение."""
    chat_id, message_id, base = card["chat_id"], card["message_id"], card.get("text")
    lines = list(card.get("lines") or [])
    try:
        if base is None or not line:
            keep = False
            adapter.clear_buttons(chat_id, message_id)
        elif line not in lines:
            lines.append(line)
            adapter.edit_text(chat_id, message_id, _with_outcome(base, lines), None)
    except TelegramNetworkError as e:         # сеть: карточка цела, следующее событие задачи попробует снова (R76)
        log.warning("карточка %s в чате %s (задача %s): сеть недоступна, правка отложена: %s", message_id, chat_id,
                    task_id, type(e).__name__)
        return
    except Exception as e:                    # сообщение удалено, слишком старое — не повод терять доставку
        log.warning("карточка %s в чате %s (задача %s) не поправлена: %s", message_id, chat_id, task_id,
                    type(e).__name__)
        keep = False
    try:
        if keep:
            _patch_card(conn, task_id, chat_id, message_id, lines=lines)
        else:
            _forget(conn, task_id, card)
    except Exception:
        log.warning("реестр карточек задачи %s не обновлён", task_id, exc_info=True)


def close_cards(conn, adapter, task_id: str, chat_id: int, kinds, line: str | None, *,
                message_id: int | None = None) -> bool:
    """Закрыть карточки задачи вида из `kinds` в чате (и с этим `message_id`, если задан). True — хоть одна нашлась."""
    found = False
    for card in app.cards_of(conn, task_id):
        if card["chat_id"] != chat_id or card.get("kind") not in kinds:
            continue
        if message_id is not None and card["message_id"] != message_id:
            continue
        found = True
        close_card(conn, adapter, task_id, card, line)
    return found


def close_pressed(ctx, task_id: str, kinds, line: str | None, message_id: int | None = None) -> None:
    """Кнопка правит свою карточку сразу (R76): карточка из реестра — строка исхода; не из реестра (например,
    сообщение старше реестра) — только убрать кнопки. `message_id` по умолчанию — сообщение нажатой кнопки."""
    message_id = message_id if message_id is not None else getattr(ctx.ev, "message_id", 0)
    if not message_id:
        return
    if close_cards(ctx.conn, ctx.adapter, task_id, ctx.ev.chat_id, kinds, line, message_id=message_id):
        return
    try:
        ctx.adapter.clear_buttons(ctx.ev.chat_id, message_id)
    except Exception:
        log.warning("не удалось убрать кнопки сообщения %s", message_id, exc_info=True)


def _was_disputed(task: dict) -> bool:
    return any(h.get("state") == "disputed" for h in task.get("history") or [])


def settled_line(task: dict) -> str:
    """Строка исхода для `settled`: после спора — «в пользу исполнителя», иначе — кто принял."""
    if _was_disputed(task):
        return LINE_EXECUTOR_WON
    return LINE_ACCEPTED.get(task.get("decided_by"), "✅ Принято")


def _card_update(card: dict, kind: str, task: dict, recipient: str):
    """Что событие `kind` делает с карточкой: (строка исхода, оставить ли карточку) или None — не касается.
    Предложение (`offer`) правится только у тех, кто его не брал, при отмене/сроке; у взявшего — молча забывается
    (кнопки уже убрала «Взять»)."""
    which = card.get("kind")
    if which == "offer":
        if task.get("executor_id") == recipient:
            return "forget", False
        return (_ENDED[kind], False) if kind in _ENDED else None
    if which == "submitted":
        lines = {"task.redo": LINE_REDO, "task.refunded": LINE_CALLER_WON, **_ENDED}
        if kind == "task.disputed":
            return LINE_DISPUTED, True
        if kind == "task.settled":
            return settled_line(task), False
        return (lines[kind], False) if kind in lines else None
    if which == "pending":
        lines = {"task.offered": LINE_APPROVED, **_ENDED}
        return (lines[kind], False) if kind in lines else None
    if which == "dispute":
        if kind == "task.settled":
            return LINE_EXECUTOR_WON, False
        lines = {"task.refunded": LINE_CALLER_WON, **_ENDED}
        return (lines[kind], False) if kind in lines else None
    return None


def _refresh_cards(bot, row, recipient: str, chat_id: int) -> None:
    """Правка карточек задачи в чате получателя после доставки события (R76). Никогда не поднимает исключение."""
    task_id = row.get("task_id")
    if not task_id:
        return
    try:
        cards = [c for c in app.cards_of(bot.conn, task_id) if c["chat_id"] == chat_id]
        if not cards:
            return
        task = _task_of(bot.conn, task_id)
        if task is None:
            return
        for card in cards:
            update = _card_update(card, row["kind"], task, recipient)
            if update is None:
                continue
            line, keep = update
            if line == "forget":
                _forget(bot.conn, task_id, card)
            else:
                close_card(bot.conn, bot.adapter, task_id, card, line, keep)
    except Exception:
        log.warning("карточки задачи %s не поправлены после %s", task_id, row.get("kind"), exc_info=True)


# --- доставка ---------------------------------------------------------------------------------------------------------

def _mark(conn, row) -> None:
    with store.tx(conn):
        store.mark_delivered(conn, row["event_id"], row["recipient"])


def _is_permanent(e: Exception) -> bool:
    return (isinstance(e, TelegramError) and not isinstance(e, TelegramNetworkError)
            and e.error_code in PERMANENT_CODES)


def _delivery_ctx(bot, recipient: str, chat_id: int) -> Ctx:
    """Ctx получателя для рендерера (R21): исполнитель из базы или минимальный словарь, как у `Bot._handle`."""
    executor_doc = core.get_executor(bot.conn, recipient) or {
        "id": recipient, "chat_id": chat_id, "username": None, "name": recipient, "skills": []}
    return Ctx(bot.conn, bot.adapter, bot.cfg, executor_doc, executors.is_dispatcher(executor_doc, bot.cfg),
               Incoming(chat_id, executor_doc.get("username"), executor_doc.get("name")))


def _failures(bot) -> dict:
    """Счётчик неудач (event_id, recipient) → число; живёт в памяти бота (после перезапуска счёт начинается заново)."""
    if not hasattr(bot, "_delivery_failures"):
        bot._delivery_failures = {}
    return bot._delivery_failures


def _on_error(bot, row, what: str, e: Exception) -> bool:
    """Сбой рендерера или отправки. True — прервать шаг (Telegram временно недоступен), False — идти дальше.
    Постоянная ошибка получателя — доставка закрыта. Временная ошибка Telegram (сеть, 429, 5xx, 401) — строка остаётся
    и в счёт попыток не идёт. Всё прочее (баг рендерера, неверные кнопки) считается: см. `_failed`."""
    reason = _scrub(bot, str(e))
    if _is_permanent(e):
        log.warning("%s: постоянная ошибка отправки (%s), доставка закрыта без повторов", what, reason)
        _mark(bot.conn, row)
        return False
    if isinstance(e, TelegramError):
        log.warning("%s: ошибка Telegram (%s), доставка остаётся в очереди", what, reason)
        return True
    log.error("%s: сбой (%s: %s), доставка остаётся в очереди", what, type(e).__name__, reason, exc_info=True)
    _failed(bot, row, what)
    return False


def _failed(bot, row, what: str) -> None:
    """Неудача не по вине Telegram: считаем попытки; после MAX_ATTEMPTS закрываем доставку как пропущенную."""
    failures = _failures(bot)
    key = (row["event_id"], row["recipient"])
    failures[key] = failures.get(key, 0) + 1
    if failures[key] >= MAX_ATTEMPTS:
        log.warning("%s: %d неудачных попыток подряд, доставка закрыта без отправки", what, failures[key])
        failures.pop(key, None)
        _mark(bot.conn, row)


def _unpack(message):
    """(text, buttons, photos[, card]) → (text, buttons, photos, card | None)."""
    text, buttons, photos, *rest = message
    return text, buttons, photos, (rest[0] if rest else None)


def _template_ref(conn, task_id) -> str | None:
    task = _task_of(conn, task_id)
    return task.get("template_ref") if task else None


def _same_cycle_draft(row, shown: set) -> bool:
    """R82: `template.created`, когда получателю в этом шаге уже доставлена карточка `task.pending` той же версии."""
    ref = (row.get("data") or {}).get("ref")
    return row["kind"] == "template.created" and isinstance(ref, str) and (row["recipient"], ref) in shown


def _send_photos(bot, chat_id: int, photos, what: str) -> None:
    """Альбом следом за карточкой. Карточка уже отправлена и запомнена, поэтому сбой альбома не должен повторять её
    при следующем шаге: лог и дальше (доставка засчитывается)."""
    try:
        bot.adapter.send_photos(chat_id, photos)
    except Exception as e:
        log.warning("%s: альбом после карточки не отправлен (%s: %s), карточка не повторяется", what, type(e).__name__,
                    _scrub(bot, str(e)))


def _open_card_from_step(conn, cards: set, chat_id: int, task_id: str, card) -> bool:
    """R90a (1): повторную карточку пропускаем, только если такая карточка `(chat, role, kind)` задачи ушла в этом
    шаге и ещё открыта в реестре (её не закрыло событие между ними — например, доработка)."""
    if (chat_id, task_id, tuple(card)) not in cards:
        return False
    role, kind = card
    return any(c["chat_id"] == chat_id and c.get("role") == role and c.get("kind") == kind
               for c in app.cards_of(conn, task_id))


def deliver_pending(bot) -> int:
    """store.pending_deliveries → renderer → adapter → правка карточек → mark_delivered. Возвращает число доставленных
    сообщений-событий (пропущенные и неудавшиеся не считаются). `template.created` — в конце шага (R82)."""
    delivered = 0
    rows = store.pending_deliveries(bot.conn)
    rows = ([r for r in rows if r["kind"] != "template.created"]
            + [r for r in rows if r["kind"] == "template.created"])
    shown: set[tuple[str, str]] = set()          # (получатель, ref шаблона) доставленных карточек task.pending
    albums: set[tuple[int, str]] = set()         # (чат, задача): альбом фото задачи уже ушёл в этом шаге (R90, M6)
    cards: set[tuple[int, str, tuple]] = set()   # (чат, задача, (роль, вид)): карточка уже ушла в этом шаге
    for row in rows:
        kind, recipient = row["kind"], row["recipient"]
        what = f"событие {row['event_id']} ({kind}) → {recipient}"
        match = _RECIPIENT.fullmatch(recipient or "")
        if match is None:
            log.warning("%s: получатель не похож на 'tg<chat_id>', доставка пропущена", what)
            _mark(bot.conn, row)
            continue
        handler = app.RENDERERS.get(kind)
        if handler is None:
            log.info("%s: нет рендерера, доставка пропущена", what)
            _mark(bot.conn, row)
            continue
        if _same_cycle_draft(row, shown):
            log.info("%s: карточка task.pending этой версии уже доставлена, «Новый черновик» не шлём", what)
            _mark(bot.conn, row)
            continue
        chat_id = int(match.group(1))
        try:
            messages = handler(bot.conn, bot.cfg, row, recipient, _delivery_ctx(bot, recipient, chat_id))
            for message in messages or []:
                text, buttons, photos, card = _unpack(message)
                task_id = row.get("task_id")
                if card and task_id and _open_card_from_step(bot.conn, cards, chat_id, task_id, card):
                    log.info("%s: такая карточка задачи уже ушла в этот чат в этом шаге и открыта, вторую не шлём",
                             what)
                    continue
                message_id = bot.adapter.send(chat_id, _clip(text), buttons or None)
                if card and task_id:
                    remember_card(bot.conn, task_id, chat_id, card[0], card[1], message_id, _clip(text))
                    cards.add((chat_id, task_id, tuple(card)))
                if photos and task_id and (chat_id, task_id) in albums:
                    log.info("%s: альбом фото задачи уже ушёл в этот чат в этом шаге, повтор не шлём", what)
                elif photos:
                    _send_photos(bot, chat_id, photos, what)
                    if task_id:
                        albums.add((chat_id, task_id))
                        if card and card[1] == "submitted":
                            mark_album(bot.conn, task_id, chat_id, message_id)
        except Exception as e:
            if _on_error(bot, row, what, e):
                break          # сеть / лимит / сервер: повторим на следующем шаге, остальные не пробуем
            continue
        _refresh_cards(bot, row, recipient, chat_id)
        if kind == "task.pending" and messages:
            ref = _template_ref(bot.conn, row["task_id"])
            if ref:
                shown.add((recipient, ref))
        if not messages:
            log.info("%s: слать нечего (неактуально), доставка закрыта без отправки", what)
            _mark(bot.conn, row)
            continue
        _failures(bot).pop((row["event_id"], recipient), None)
        _mark(bot.conn, row)
        delivered += 1
    return delivered
