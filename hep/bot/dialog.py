"""Движок диалога по слотам (T11): ведёт исполнителя по активным слотам взятой задачи, хранит прогресс в базе,
показывает сводку и сдаёт результат через core.submit ровно один раз.

Состояние — `doc('dialog', executor_id)` (переживает перезапуск, §8 контракта):
    {task_id, phase: 'slots' | 'summary', index, answers, scratch, prev, pass, live, await}
`index` — номер текущего слота среди активных (`slots.active_slots` по уже данным ответам); он же `slot_idx` в
`callback_data`. `scratch[имя слота]` — то, что слот положил в `state`; пустое не хранится. Поле `await` принадлежит
`Ctx.expect_text` (T10) — движок его только сохраняет, в том числе при старте и рестарте диалога (R57: ожидание
другой роли не теряется); старт снимает лишь `abort_other` той же задачи.

Доработка (R75): `prev` — прежний результат (`executor_view["previous_result"]`, `{}` вне доработки), берётся при
старте диалога любым путём (`start`, `start_redo`, `resume`) и живёт в документе до сдачи. Слоту с прежним ответом
движок кладёт в `task["previous"] = {value, text: "Было: …", keep: [кнопка kp:<task_id>:<idx>:<pass>]}`; кнопка
«↩️ Оставить как было» (`kp`, регистрирует этот модуль) записывает прежнее значение без проверки (её сделает
core.submit). `pass` — номер прохода диалога (поле `pass` документа): новый при каждом старте диалога и при «Заново»,
так что кнопка прежнего круга (до «Заново» или прошлой доработки) и старая 3-частная `kp:<task_id>:<idx>` — «Это уже
неактуально». Номер — число секунд на момент начала прохода, но строго больше прежнего: документ мог быть очищен
после сдачи, а кнопки доработки того же задания живут в чате.
Необязательные хуки слот-модуля: `can_keep(state) -> bool` (кнопка ещё актуальна), `on_keep(ctx, slot, value)`.

Кнопки вопроса слота (R90, M3): `live` — `message_id` сообщений с inline-кнопками, которые отправил `ask` текущего
слота (вопрос с «↩️ Оставить как было» / «⏭ Пропустить», отдельное сообщение с ними у геопозиции). Ответ пришёл
текстом, ссылкой или геопозицией — при переходе к следующему слоту у этих сообщений кнопки убираются (best-effort);
ответ кнопкой — кнопки нажатого сообщения убирает `_clear_buttons`, как раньше.

Авторизация (R17/R19): диалог принадлежит исполнителю, чей это документ; на каждый ввод и каждую кнопку задание
перепроверяется через `core.my_tasks` (только свои, `accepted`) — чужому и закрытому заданию текст не показывается.
Кнопки идемпотентны: чужой `task_id`, не тот индекс, не та фаза или не тот тип слота → «Это уже неактуально», без
изменений. Ошибки `HepError` обработчики ловят сами (R18); вложенные вызовы core не глотаются внутри `store.tx` (R11).

Слот-модули: см. `hep/bot/slot_ui/__init__.py`. Кнопки слотов (`BUTTON_PREFIX`) регистрирует этот модуль.

Для T12/T43/T46:
    dialog.start(ctx, task_id)               — после `core.take`: интро + первый слот;
    dialog.start_redo(ctx, task_id, comment) — доработка (T46): то же с заголовком «✏️ Заказчик просит доработать…»;
    dialog.resume(ctx)                       — «▶️ Продолжить»: повторить вопрос (или сводку); нет диалога у
                                               взятой задачи — начать заново.
"""
import copy
import functools
import logging
from importlib import import_module

from hep import clock, core, slots, store
from hep.bot.adapter import InButton, InLocation, InText
from hep.bot import app
from hep.bot.app import callback
from hep.bot.slot_ui import one_line, slot_label
from hep.errors import HepError
from hep.slots import SlotError

log = logging.getLogger("hep.bot")

TEXT_NO_TASK = "Сейчас у вас нет задания. /tasks"
TEXT_SUMMARY_HINT = "Нажмите „Сдать“ или „Заново“"
TEXT_STALE = "Это уже неактуально"
TEXT_UNAVAILABLE = "Задание уже недоступно"
TEXT_ALREADY_SUBMITTED = "Задание уже сдано"
TEXT_DISPUTED = "Задание на рассмотрении у диспетчера"
TEXT_CANT_SKIP = "Этот вопрос нельзя пропустить"
TEXT_AGAIN = "↩️ Начнём заново"
TEXT_CONFIRM = "Нажимая „Сдать“, вы подтверждаете, что сделали это сами и ничего не нарушили"
TEXT_SUBMITTED = ("📤 Сдано! Заказчик проверит до {review_by}; если не успеет — результат примется автоматически. "
                  "Награду пришлю сюда")
TEXT_REDO = "✏️ Заказчик просит доработать: {comment}"
TEXT_UNTIL = "⏰ Сдать до {until}"
TEXT_WAS = "Было: {summary}"
KEEP_LABEL = "↩️ Оставить как было"
TEXT_TAKEN = "✅ Задание у вас в работе."
TEXT_WAITING = "Жду {what} по „{title}“ — ✖️ Отмена"
TEXT_UNSUPPORTED = ("Слот «{name}» типа {type} бот пока не умеет, так что это задание здесь не выполнить. "
                    "Откажитесь от него командой /abort")


# --- реестр слот-модулей ------------------------------------------------------------------------------------------

def _load_slot_ui() -> dict:
    """{type: модуль} из hep.bot.slot_ui.<type> для всех шести типов. Модуля ещё нет (T40–T42) — пропуск с
    предупреждением; ошибка импорта внутри существующего модуля не глотается."""
    registry = {}
    for slot_type in slots.SLOT_TYPES:
        name = f"hep.bot.slot_ui.{slot_type}"
        try:
            registry[slot_type] = import_module(name)
        except ModuleNotFoundError as e:
            if e.name != name:
                raise
            log.warning("слот-модуль %s не найден: тип %r бот не поддерживает", name, slot_type)
    return registry


SLOT_UI: dict = _load_slot_ui()


# --- документ диалога ------------------------------------------------------------------------------------------------

_KEYS = ("task_id", "phase", "index", "answers", "scratch", "prev", "pass", "live")


def _get(conn, executor_id) -> dict | None:
    """Документ диалога с заполненными полями; None, если задания в нём нет (документ мог быть только `await`)."""
    data = store.doc_get(conn, "dialog", executor_id)
    if not data or not data.get("task_id"):
        return None
    data.setdefault("phase", "slots")
    data.setdefault("index", 0)
    data.setdefault("answers", {})
    data.setdefault("scratch", {})
    if not isinstance(data.get("live"), list):               # документ до T56: живых кнопок вопроса не знаем
        data["live"] = []
    if not isinstance(data.get("pass"), int):                # документ до T55: проход 0 (3-частные kp неактуальны)
        data["pass"] = 0
    return data                                      # `prev` — в _resolve: старый документ без него берёт его из вида


def _save(ctx, dlg: dict) -> None:
    """Слить поля диалога в документ, не трогая `await` (им владеет Ctx.expect_text)."""
    with store.tx(ctx.conn):
        cur = store.doc_get(ctx.conn, "dialog", ctx.executor["id"]) or {}
        cur.update({k: dlg[k] for k in _KEYS if k in dlg})
        cur.setdefault("await", None)
        store.doc_put(ctx.conn, "dialog", ctx.executor["id"], cur)


def _forget(conn, executor_id) -> None:
    """Диалог окончен: остаются `await` (если он был) и номер последнего прохода (`pass`, чтобы кнопки `kp`
    прежнего круга не совпали с новым). Безопасно внутри внешней store.tx."""
    with store.tx(conn):
        cur = store.doc_get(conn, "dialog", executor_id) or {}
        doc = {"await": cur.get("await")}
        if isinstance(cur.get("pass"), int):
            doc["pass"] = cur["pass"]
        store.doc_put(conn, "dialog", executor_id, doc)


def _state_of(dlg: dict, name: str) -> dict:
    return dlg["scratch"].get(name) or {}


def _next_pass(previous) -> int:
    """Номер нового прохода: время в секундах, но строго больше прежнего (кнопки `kp` прежних кругов не совпадут)."""
    return max(int(clock.now().timestamp()), (previous if isinstance(previous, int) else 0) + 1)


def _keep_state(dlg: dict, name: str, state: dict) -> None:
    if state:
        dlg["scratch"][name] = state
    else:
        dlg["scratch"].pop(name, None)


# --- вспомогательное --------------------------------------------------------------------------------------------------

class _Stop(Exception):
    """Ввод не по адресу (устарел, чужой, задание закрыто): ответить `text` и ничего не менять."""

    def __init__(self, text: str, clear_buttons: bool = True, forgot: bool = False):
        super().__init__(text)
        self.text = text
        self.clear_buttons = clear_buttons
        self.forgot = forgot                         # задание диалога закрыто, диалог очищен


def _clear_buttons(ctx) -> None:
    ev = ctx.ev
    if isinstance(ev, InButton) and ev.message_id:
        try:
            ctx.adapter.clear_buttons(ev.chat_id, ev.message_id)
        except Exception:
            log.warning("не удалось убрать кнопки у сообщения %s", ev.message_id, exc_info=True)


class _Recorder:
    """Ctx для `ui.ask`: запоминает `message_id` ответов с inline-кнопками (R90, M3), остальное — как у ctx."""

    def __init__(self, ctx):
        self._ctx = ctx
        self.sent: list[int] = []

    def __getattr__(self, name):
        return getattr(self._ctx, name)

    def reply(self, text, buttons=None):
        message_id = self._ctx.reply(text, buttons)
        if buttons and isinstance(message_id, int) and message_id:
            self.sent.append(message_id)
        return message_id


def _clear_live(ctx, live) -> None:
    """Убрать кнопки у сообщений вопроса слота (R90, M3). Сбой — WARNING: ответ уже принят."""
    for message_id in live:
        if not isinstance(message_id, int) or not message_id:
            continue
        try:
            ctx.adapter.clear_buttons(ctx.ev.chat_id, message_id)
        except Exception:
            log.warning("не удалось убрать кнопки у вопроса слота %s", message_id, exc_info=True)


def _guarded(fn):
    @functools.wraps(fn)
    def wrapper(ctx, *args, **kwargs):
        try:
            return fn(ctx, *args, **kwargs)
        except _Stop as stop:
            if stop.clear_buttons:
                _clear_buttons(ctx)
            ctx.reply(stop.text)
    return wrapper


def _my_tasks(ctx) -> list[dict]:
    return core.my_tasks(ctx.conn, ctx.executor["id"])


def _accepted(ctx, task_id=None) -> dict | None:
    """Своя задача в `accepted` (с `task_id` — именно она, иначе первая); None — нет такой."""
    for view in _my_tasks(ctx):
        if view["state"] == "accepted" and task_id in (None, view["task_id"]):
            return view
    return None


def _resolve(ctx, task_id=None) -> tuple[dict, dict]:
    """(диалог, executor_view) для текущего исполнителя. С `task_id` (кнопка) он должен совпасть с диалогом."""
    dlg = _get(ctx.conn, ctx.executor["id"])
    if dlg is None:
        raise _Stop(TEXT_STALE if task_id is not None else TEXT_NO_TASK)
    if task_id is not None and dlg["task_id"] != task_id:
        raise _Stop(TEXT_STALE)
    view = next((v for v in _my_tasks(ctx) if v["task_id"] == dlg["task_id"]), None)
    if view is None or view["state"] != "accepted":          # R86: продолжаем только `accepted`
        _forget(ctx.conn, ctx.executor["id"])
        state = view["state"] if view else None
        text = {"submitted": TEXT_ALREADY_SUBMITTED, "disputed": TEXT_DISPUTED}.get(state, TEXT_UNAVAILABLE)
        raise _Stop(text, forgot=True)
    if not isinstance(dlg.get("prev"), dict):                 # диалог начат до T52: прежний результат — из вида
        dlg["prev"] = _previous_of(view)
    return dlg, view


def _resolve_or_begin(ctx) -> tuple[dict, dict] | None:
    """(диалог, executor_view) для ввода без кнопки. Нет диалога или его задание закрыто, а другая взятая задача
    есть (сбой между take и start, новая задача после сдачи) — начинает диалог заново и возвращает None."""
    stop = None
    if _get(ctx.conn, ctx.executor["id"]) is not None:
        try:
            return _resolve(ctx)
        except _Stop as s:
            if not s.forgot:
                raise
            stop = s
    view = _accepted(ctx)
    if view is None:
        raise stop or _Stop(TEXT_NO_TASK)
    _begin(ctx, view)
    return None


def _previous_of(view: dict) -> dict:
    prev = view.get("previous_result")
    return copy.deepcopy(prev) if isinstance(prev, dict) else {}


def _prev_value(dlg: dict, slot: dict):
    return (dlg.get("prev") or {}).get(slot["name"])


def _short(slot: dict, value) -> str:
    ui = SLOT_UI.get(slot["type"])
    try:
        return ui.summary(slot, value) if ui else str(value)
    except Exception:                                        # прежний ответ странной формы — не роняем показ слота
        log.warning("слот %r: не удалось кратко показать прежний ответ", slot["name"], exc_info=True)
        return one_line(str(value), 60)


def _with_progress(view: dict, idx: int, active: list[dict], dlg: dict | None = None) -> dict:
    """Вид задачи для слот-модуля: + `progress`, а в доработке — `previous` текущего слота (R75)."""
    task = dict(view)
    task["progress"] = {"k": idx + 1, "n": len(active)}
    task.pop("previous", None)
    if dlg is not None and idx < len(active):
        value = _prev_value(dlg, active[idx])
        if value is not None:
            task["previous"] = {"value": copy.deepcopy(value),
                                "text": TEXT_WAS.format(summary=_short(active[idx], value)),
                                "keep": [(KEEP_LABEL, f"kp:{view['task_id']}:{idx}:{dlg.get('pass', 0)}")]}
    return task


def _fmt(ctx, iso: str | None) -> str:
    return clock.fmt_local(clock.parse_iso(iso), ctx.cfg.tz) if iso else "—"


def _unsupported(ctx, slot: dict) -> None:
    log.warning("слот %r: тип %r не поддерживается ботом", slot["name"], slot["type"])
    ctx.reply(TEXT_UNSUPPORTED.format(name=slot["name"], type=slot["type"]))


def _intro(ctx, view: dict, header: str | None) -> str:
    """Интро диалога. Доработка (R80): шапка «✏️ Заказчик просит доработать: …» и сразу под ней срок; в конце срок
    не повторяется."""
    until = TEXT_UNTIL.format(until=_fmt(ctx, view["complete_by"])) if view.get("complete_by") else None
    lines = [header or TEXT_TAKEN]
    if header and until:
        lines.append(until)
    lines += ["", f"📋 {view['title']}", view["brief"]]
    if view.get("prohibited"):
        lines.append("🚫 Нельзя: " + "; ".join(view["prohibited"]))
    if view.get("net") is not None:
        lines.append(f"💰 Вам дойдёт: {view['net']} ħ")
    if until and not header:
        lines.append(until)
    return "\n".join(lines)


def _summary(view: dict, dlg: dict) -> tuple[str, list]:
    lines = ["Проверьте ответы:"]
    for slot in slots.active_slots(view["slots"], dlg["answers"]):
        name = slot["name"]
        if name in dlg["answers"]:
            ui = SLOT_UI.get(slot["type"])
            text = ui.summary(slot, dlg["answers"][name]) if ui else str(dlg["answers"][name])
        else:
            text = "—"
        lines.append(f"• {slot_label(slot)}: {text}")
    lines += ["", TEXT_CONFIRM]
    task_id = view["task_id"]
    return "\n".join(lines), [[("📤 Сдать", f"sub:{task_id}"), ("↩️ Заново", f"rst:{task_id}")]]


# --- показ ---------------------------------------------------------------------------------------------------------------

def _show(ctx, dlg: dict, view: dict) -> None:
    """Показать текущее: вопрос текущего слота или сводку. Сначала сохраняет фазу/индекс, потом отправляет."""
    active = slots.active_slots(view["slots"], dlg["answers"])
    if dlg["index"] >= len(active):
        dlg["phase"] = "summary"
        _save(ctx, dlg)
        text, buttons = _summary(view, dlg)
        ctx.reply(text, buttons)
        return
    dlg["phase"] = "slots"
    _save(ctx, dlg)
    slot = active[dlg["index"]]
    ui = SLOT_UI.get(slot["type"])
    if ui is None:
        return _unsupported(ctx, slot)
    state = _state_of(dlg, slot["name"])
    recorder = _Recorder(ctx)
    ui.ask(recorder, _with_progress(view, dlg["index"], active, dlg), slot, dlg["index"], state)
    dlg["live"] = list(dict.fromkeys([*(dlg.get("live") or []), *recorder.sent]))
    _keep_state(dlg, slot["name"], state)
    _save(ctx, dlg)


def _begin(ctx, view: dict, header: str | None = None) -> None:
    """Новый диалог по задаче. Чужое ожидание текста (`await`) сохраняется (R57); снимается только ожидание причины
    отказа («Другое») от этой же задачи и ожидание комментария принципала по задаче, которая уже не `submitted`
    (R90a). Живое чужое ожидание — в конце одна строка-напоминание с его «✖️ Отмена» (R63a): следующий текст уйдёт
    ему, а не в слот."""
    task_id = view["task_id"]
    stale_comment = _stale_comment_wait(ctx)
    dlg = {"task_id": task_id, "phase": "slots", "index": 0, "answers": {}, "scratch": {}, "prev": _previous_of(view),
           "live": []}
    with store.tx(ctx.conn):
        old = store.doc_get(ctx.conn, "dialog", ctx.executor["id"]) or {}
        dlg["pass"] = _next_pass(old.get("pass"))
        wait = old.get("await")
        if (isinstance(wait, dict) and wait.get("kind") == "abort_other"
                and (wait.get("payload") or {}).get("task_id") == task_id):
            wait = None
        if stale_comment and wait == stale_comment:          # R90a (3): решение по задаче уже принято
            wait = None
        store.doc_put(ctx.conn, "dialog", ctx.executor["id"], {**dlg, "await": wait})
    ctx.reply(_intro(ctx, view, header))
    _show(ctx, dlg, view)
    _remind_wait(ctx, wait)


def _stale_comment_wait(ctx) -> dict | None:
    """Ожидание комментария принципала (`principal_comment`), чья задача уже не `submitted` (агент или таймер
    решили раньше), — его при старте диалога снимаем молча, без напоминания (R90a). Иначе None."""
    wait = (store.doc_get(ctx.conn, "dialog", ctx.executor["id"]) or {}).get("await")
    if not isinstance(wait, dict) or wait.get("kind") != "principal_comment":
        return None
    task_id = (wait.get("payload") or {}).get("task_id")
    if not isinstance(task_id, str):
        return None
    try:
        state = core.executor_view(ctx.conn, task_id)["state"]
    except HepError:                                         # задачи не найти — не решаем за её владельца, ожидание живёт
        return None
    return wait if state != "submitted" else None


def _remind_wait(ctx, wait) -> None:
    """«Жду <что> по „<задание>“ — ✖️ Отмена» с кнопкой отмены этого ожидания (её обработчик — модуль ожидания)."""
    flow = app.WAIT_FLOWS.get(wait.get("kind")) if isinstance(wait, dict) else None
    payload = wait.get("payload") if isinstance(wait, dict) else None
    task_id = payload.get("task_id") if isinstance(payload, dict) else None
    if flow is None or not isinstance(task_id, str) or app.wait_expired(payload):
        return
    try:
        title = core.executor_view(ctx.conn, task_id)["title"] or "Задание"
    except HepError:
        title = "Задание"
    ctx.reply(TEXT_WAITING.format(what=flow["what"], title=title),
              [[("✖️ Отмена", flow["cancel"].format(task_id=task_id))]])


# --- публичный интерфейс ---------------------------------------------------------------------------------------------

def _start(ctx, task_id, header: str | None) -> None:
    view = _accepted(ctx, task_id)
    if view is None:
        ctx.reply(TEXT_UNAVAILABLE)                  # чужое/закрытое задание не показываем (R19)
        return
    _begin(ctx, view, header)


def start(ctx, task_id) -> None:
    """Начать диалог по взятой (accepted) задаче этого исполнителя: интро (задание целиком, срок) и первый слот.
    Прежний прогресс сбрасывается, ожидание текста другой роли — нет (R57). Чужая или недоступная задача —
    «Задание уже недоступно»."""
    _start(ctx, task_id, None)


def start_redo(ctx, task_id, comment) -> None:
    """То же, что start, с шапкой «✏️ Заказчик просит доработать: <комментарий>» и сроком под ней (R80): когда диалог
    стартует сразу, это единственное сообщение о доработке. Комментарий вставляется как есть — без своей точки.
    Прежние ответы предлагаются на каждом слоте (R75)."""
    comment = str(comment or "").strip() or "без комментария"
    _start(ctx, task_id, TEXT_REDO.format(comment=comment))


@_guarded
def resume(ctx) -> None:
    """Повторить вопрос текущего слота (на сводке — сводку). Нет диалога, но есть взятая задача — начать заново."""
    found = _resolve_or_begin(ctx)
    if found is not None:
        _show(ctx, *found)


# --- ответ на слот ---------------------------------------------------------------------------------------------------

def _apply(ctx, dlg: dict, view: dict, slot: dict, status: str, value) -> None:
    """Результат handle: stay / done / skip. Значение проверяется ещё раз (slots.check_value)."""
    name = slot["name"]
    if status == "stay":
        _save(ctx, dlg)
        return
    if status == "skip":
        if not slot.get("optional"):
            ctx.reply(TEXT_CANT_SKIP)
            _save(ctx, dlg)
            return
    elif status == "done":
        try:
            value = slots.check_value(slot, value, rendered=view["rendered"], lenient=view["lenient"])
        except SlotError as e:
            ctx.reply(e.message)
            _save(ctx, dlg)
            return
        dlg["answers"][name] = value
    else:
        raise ValueError(f"слот {name!r}: handle вернул неизвестный статус {status!r}")
    _next(ctx, dlg, view, name)


def _next(ctx, dlg: dict, view: dict, name: str) -> None:
    dlg["scratch"].pop(name, None)
    dlg["index"] += 1
    _clear_buttons(ctx)
    live, dlg["live"] = dlg.get("live") or [], []
    if isinstance(ctx.ev, (InText, InLocation)):             # R90 (M3): ответ не кнопкой — кнопки вопроса не нужны
        _clear_live(ctx, live)
    _show(ctx, dlg, view)


def _run_slot(ctx, dlg: dict, view: dict, slot: dict) -> None:
    ui = SLOT_UI.get(slot["type"])
    if ui is None:
        return _unsupported(ctx, slot)
    active = slots.active_slots(view["slots"], dlg["answers"])
    state = _state_of(dlg, slot["name"])
    status, value = ui.handle(ctx, _with_progress(view, dlg["index"], active, dlg), slot, dlg["index"], state, ctx.ev)
    _keep_state(dlg, slot["name"], state)
    _apply(ctx, dlg, view, slot, status, value)


def _current(dlg: dict, view: dict) -> dict | None:
    active = slots.active_slots(view["slots"], dlg["answers"])
    return active[dlg["index"]] if dlg["index"] < len(active) else None


@_guarded
def on_input(ctx) -> None:
    """Всё, что не команда, не кнопка и не ожидаемый текст: ответ на текущий слот."""
    ev = ctx.ev
    live = isinstance(ev, InLocation) and ev.live            # обновления живой трансляции — не ответ
    if live:
        try:
            dlg, view = _resolve(ctx)
        except _Stop:
            return                                           # диалога нет или он закрыт: трансляция идёт, молчим
    else:
        found = _resolve_or_begin(ctx)
        if found is None:
            return
        dlg, view = found
    if dlg["phase"] == "summary":
        if not live:
            text, buttons = _summary(view, dlg)
            ctx.reply(TEXT_SUMMARY_HINT, buttons)
        return
    slot = _current(dlg, view)
    if slot is None:
        return _show(ctx, dlg, view)
    if live and slot["type"] != "location":
        return
    _run_slot(ctx, dlg, view, slot)


# --- кнопки ----------------------------------------------------------------------------------------------------------

def _parts(ctx, n_min: int, n_max: int | None = None) -> list[str]:
    parts = ctx.ev.data.split(":")
    if not n_min <= len(parts) <= (n_max or n_min):
        raise _Stop(TEXT_STALE)
    return parts


def _slot_button(ctx) -> tuple[dict, dict, dict]:
    """Кнопка слота `<prefix>:<task_id>:<idx>[:…]`: диалог тот же, фаза slots, индекс — текущий."""
    parts = _parts(ctx, 3, 5)
    if not parts[2].isdigit():
        raise _Stop(TEXT_STALE)
    dlg, view = _resolve(ctx, parts[1])
    slot = _current(dlg, view)
    if dlg["phase"] != "slots" or slot is None or dlg["index"] != int(parts[2]):
        raise _Stop(TEXT_STALE)
    return dlg, view, slot


def _slot_prefix_handler(ui):
    @_guarded
    def handler(ctx) -> None:
        dlg, view, slot = _slot_button(ctx)
        if slot["type"] != ui.TYPE:
            raise _Stop(TEXT_STALE)
        _run_slot(ctx, dlg, view, slot)
    handler.__name__ = f"on_{ui.TYPE}_button"
    return handler


for _ui in SLOT_UI.values():
    if getattr(_ui, "BUTTON_PREFIX", None):
        callback(_ui.BUTTON_PREFIX)(_slot_prefix_handler(_ui))


@callback("sk")
@_guarded
def on_skip(ctx) -> None:
    """`sk:<task_id>:<idx>` — «⏭ Пропустить» необязательного слота."""
    dlg, view, slot = _slot_button(ctx)
    if not slot.get("optional"):
        raise _Stop(TEXT_CANT_SKIP, clear_buttons=False)
    _apply(ctx, dlg, view, slot, "skip", None)


@callback("kp")
@_guarded
def on_keep(ctx) -> None:
    """`kp:<task_id>:<idx>:<pass>` — «↩️ Оставить как было» (R75): прежний ответ слота без новой проверки, дальше. Нет
    прежнего ответа, слот уже начат заново (`can_keep`), кнопка от другого шага или прежнего прохода (до «Заново» или
    прошлой доработки; старые 3-частные — тоже) — «Это уже неактуально»."""
    dlg, view, slot = _slot_button(ctx)
    parts = ctx.ev.data.split(":")
    if len(parts) != 4 or parts[3] != str(dlg["pass"]):
        raise _Stop(TEXT_STALE)
    value = _prev_value(dlg, slot)
    ui = SLOT_UI.get(slot["type"])
    can_keep = getattr(ui, "can_keep", None)
    if value is None or ui is None or (can_keep and not can_keep(_state_of(dlg, slot["name"]))):
        raise _Stop(TEXT_STALE)
    dlg["answers"][slot["name"]] = copy.deepcopy(value)
    on_kept = getattr(ui, "on_keep", None)
    if on_kept:
        on_kept(ctx, slot, value)
    _next(ctx, dlg, view, slot["name"])


@callback("rst")
@_guarded
def on_restart(ctx) -> None:
    """`rst:<task_id>` — «↩️ Заново»: только со сводки; ответы очищаются, слоты идут сначала."""
    dlg, view = _resolve(ctx, _parts(ctx, 2)[1])
    if dlg["phase"] != "summary":
        raise _Stop(TEXT_STALE)
    dlg.update(answers={}, scratch={}, index=0, phase="slots", **{"pass": _next_pass(dlg["pass"])})
    _clear_buttons(ctx)
    _save(ctx, dlg)
    ctx.reply(TEXT_AGAIN)
    _show(ctx, dlg, view)


def _return_to_slot(ctx, dlg: dict, view: dict, slot_name, message: str) -> None:
    """Результат не прошёл проверку при submit: показать ошибку и вернуть к слоту `slot_name` (его ответ и ответы
    после него сбрасываются; нет такого активного слота — с начала)."""
    active = slots.active_slots(view["slots"], dlg["answers"])
    names = [s["name"] for s in active]
    pos = names.index(slot_name) if slot_name in names else 0
    for slot in active[pos:]:
        dlg["answers"].pop(slot["name"], None)
        dlg["scratch"].pop(slot["name"], None)
    dlg.update(index=pos, phase="slots")
    ctx.reply(message)
    _show(ctx, dlg, view)


@callback("sub")
@_guarded
def on_submit(ctx) -> None:
    """`sub:<task_id>` — «📤 Сдать»: только со сводки; core.submit и очистка диалога — в одной транзакции,
    повтор нажатия (диалога уже нет) — «Это уже неактуально»."""
    task_id = _parts(ctx, 2)[1]
    dlg, view = _resolve(ctx, task_id)
    if dlg["phase"] != "summary":
        raise _Stop(TEXT_STALE)
    executor_id = ctx.executor["id"]
    try:
        with store.tx(ctx.conn):
            res = core.submit(ctx.conn, executor_id=executor_id, task_id=task_id,
                              result=copy.deepcopy(dlg["answers"]), cfg=ctx.cfg)
            _forget(ctx.conn, executor_id)
    except HepError as e:
        if e.code == "bad_result":
            _clear_buttons(ctx)
            return _return_to_slot(ctx, dlg, view, e.details.get("slot"), e.message)
        if e.code in ("task_unavailable", "forbidden"):
            _forget(ctx.conn, executor_id)
            raise _Stop(TEXT_UNAVAILABLE) from None
        ctx.reply(e.message)
        return
    _clear_buttons(ctx)
    ctx.reply(TEXT_SUBMITTED.format(review_by=_fmt(ctx, res.get("review_by"))))
