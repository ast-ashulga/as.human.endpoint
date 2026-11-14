"""Слот в боте: по модулю на тип слота (text, url, choice, checklist, photo, location).

Каждый модуль экспортирует (contracts.md §9):
    TYPE                                   — тип слота (имя модуля);
    ask(ctx, task, slot, idx, state)       — показать prompt с номером «Шаг k. » (header) и кнопками;
    handle(ctx, task, slot, idx, state, ev) -> ('stay'|'done'|'skip', значение);
    summary(slot, value) -> str            — строка для сводки;
    BUTTON_PREFIX (необязательно)          — префикс callback_data кнопок слота ('ch', 'ck', 'ph'): движок сам
                                             регистрирует `@callback(BUTTON_PREFIX)` и передаёт кнопку в `handle`
                                             (ev — InButton), предварительно проверив задание, индекс и тип слота.

`task` — executor_view задачи (brief, slots, rendered, lenient, …) плюс `task['progress'] = {'k', 'n'}`;
`idx` — номер слота среди активных (он же `dialog['index']`; в `callback_data` — `<prefix>:<task_id>:<idx>:…`);
`state` — `dialog['scratch'][slot['name']]`: можно менять, движок сохранит его в базу после `ask` и `handle`.
Проверку значения (`slots.check_value`) делает движок: модуль возвращает `('done', значение)`, не проверяя его.
Модули добавляют T11 (text, url, choice), T40–T42 (photo, location, checklist).
"""


def header(task: dict, idx: int) -> str:
    """'Шаг 2. ' — номер шага среди уже показанных, без знаменателя (условные слоты его не фиксируют)."""
    progress = task.get("progress") or {}
    return f"Шаг {progress.get('k', idx + 1)}. "


def skip_row(task: dict, idx: int) -> list[tuple[str, str]]:
    """Ряд кнопок «⏭ Пропустить» для необязательного слота (кнопку обрабатывает движок, префикс `sk`)."""
    return [("⏭ Пропустить", f"sk:{task['task_id']}:{idx}")]


def one_line(text: str, limit: int = 60) -> str:
    """Текст для сводки: пробельные символы схлопнуты, не длиннее `limit` (с «…»)."""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


LABEL_LIMIT = 40


def slot_label(slot: dict) -> str:
    """Подпись слота для сводки и карточек (R79/R79a): первая фраза `prompt` — до первого «.», «?» или «!»
    включительно, если она не длиннее 40 символов; иначе `one_line(prompt, 40)`; пустой `prompt` — `name`.
    Пробельные символы схлопываются."""
    flat = " ".join(str(slot.get("prompt") or "").split())
    if not flat:
        return str(slot.get("name") or "")
    ends = [i for i in (flat.find(ch) for ch in ".?!") if i >= 0]
    if ends:
        first = flat[:min(ends) + 1]
        if len(first) <= LABEL_LIMIT:
            return first
    return one_line(flat, LABEL_LIMIT)
