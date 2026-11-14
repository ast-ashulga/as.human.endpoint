"""Чистые функции: слоты, when, подстановка, гео, проверка значений (T03).

Без базы, часов и сети. Не импортирует store, core, bot.
"""
import math
import re
import unicodedata

from .errors import HepError

SLOT_TYPES = ("text", "photo", "location", "choice", "checklist", "url")

CLEAN_MAX_LEN = 1000
TITLE_MAX_LEN = 120                   # отрендеренное название задачи (R69a)
EARTH_RADIUS_M = 6_371_000
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)\}")
_URL = re.compile(r"https?://\S+")
_SPACES = re.compile(r"[ \t]+")
_ANY_SPACE = re.compile(r"\s+")
_URL_MSG = "Нужна ссылка, начинающаяся с http:// или https://"


class SlotError(Exception):
    """Ошибка значения слота; .message — готовый текст для человека по-русски."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# --- пути, очистка, подстановка ----------------------------------------------

def get_path(obj: dict, path: str):
    """'place.name' → obj['place']['name']; нет — KeyError."""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise KeyError(path)
        cur = cur[part]
    return cur


def clean(value: str) -> str:
    """Убрать управляющие символы (Cc/Cf, кроме \\n), обрезать до 1000; см. moderation.clean_substitution."""
    kept = "".join(
        ch for ch in value
        if ch == "\n" or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    return kept[:CLEAN_MAX_LEN]


def _subst(brief: str, input: dict) -> str:
    def repl(m: "re.Match[str]") -> str:
        try:
            v = get_path(input, m.group(1))
        except KeyError:
            return ""  # необязательное поле не передано
        return "" if v is None else clean(str(v))

    return _SPACES.sub(" ", _PLACEHOLDER.sub(repl, brief)).strip()


def _title(template_content: dict, input: dict) -> str:
    """Название задачи (R69, R69a): `task_title` — через `_subst`, затем любые пробельные символы (и `\n`) — один
    пробел, длиннее `TITLE_MAX_LEN` — обрезка с «…». Без `task_title` — `title` шаблона как есть."""
    task_title = template_content.get("task_title")
    if not task_title:
        return template_content.get("title") or ""
    text = _ANY_SPACE.sub(" ", _subst(task_title, input)).strip()
    return text if len(text) <= TITLE_MAX_LEN else text[:TITLE_MAX_LEN - 1].rstrip() + "…"


def _bad_input(message: str, path: str) -> HepError:
    return HepError("bad_input", message, {"path": path})


def _render_items(slot: dict, input: dict) -> list[str]:
    if "items_from" in slot:
        path = slot["items_from"]
        try:
            raw = get_path(input, path)
        except KeyError:
            raise _bad_input(f"В input нет списка пунктов «{path}» для чек-листа «{slot['name']}»", path) from None
        if not isinstance(raw, list):
            raise _bad_input(f"«{path}» в input должно быть списком пунктов", path)
    else:
        raw = slot.get("items", [])
    return [clean(str(x)) for x in raw]


def _render_near(slot: dict, input: dict) -> dict:
    near = slot["near"]
    radius = near.get("radius_m")
    if "from" in near:
        path = near["from"]
        try:
            obj = get_path(input, path)
        except KeyError:
            raise _bad_input(f"В input нет места «{path}» (нужны lat и lon)", path) from None
        if not isinstance(obj, dict) or "lat" not in obj or "lon" not in obj:
            raise _bad_input(f"«{path}» в input должно содержать lat и lon", path)
        lat, lon = obj["lat"], obj["lon"]
        if radius is None:
            radius = obj.get("radius_m")  # радиус слота приоритетнее радиуса из input
    else:
        path = f"slots/{slot['name']}/near"
        lat, lon = near.get("lat"), near.get("lon")
    if not (_is_num(lat) and _is_num(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise _bad_input(f"«{path}»: lat и lon должны быть числами (lat от -90 до 90, lon от -180 до 180)", path)
    if radius is not None and not (_is_num(radius) and radius > 0):
        raise _bad_input(f"«{path}»: radius_m должен быть положительным числом", path)
    strict = near.get("strict", False) is True
    if strict and radius is None:
        raise _bad_input(f"«{path}»: для строгой проверки места нужен radius_m (в шаблоне или в input)", path)
    return {"lat": lat, "lon": lon, "radius_m": radius, "strict": strict}


def render(template_content: dict, input: dict) -> dict:
    """{brief, title, items: {slot: [str…]}, near: {slot: {lat, lon, radius_m, strict}}}.
    {путь} в brief заменяется clean(str(значение)); отсутствующее необязательное поле → ''.
    title — название задачи (R69, R69a): `task_title` шаблона с той же подстановкой и очисткой, что brief, все
    пробельные символы — один пробел, не длиннее 120 (обрезка с «…»); без `task_title` — `title` шаблона как есть.
    Несколько пробелов подряд схлопываются. items берутся из items или get_path(input, items_from).
    near: из near.from (путь к {lat, lon, radius_m?}) или near.lat/lon; radius_m из near или из объекта;
    strict по умолчанию False. Нет items_from / near.from в input, нечисловые lat/lon/radius_m или strict без radius_m →
    HepError('bad_input'). Значения подставляются через str(): True → «True»."""
    items, near = {}, {}
    for slot in template_content.get("slots", []):
        if slot.get("type") == "checklist":
            items[slot["name"]] = _render_items(slot, input)
        if slot.get("type") == "location" and slot.get("near"):
            near[slot["name"]] = _render_near(slot, input)
    return {"brief": _subst(template_content.get("brief", ""), input), "title": _title(template_content, input),
            "items": items, "near": near}


# --- when --------------------------------------------------------------------

def active_slots(slots: list[dict], answers: dict) -> list[dict]:
    """Слоты, у которых when нет или выполнен по уже данным ответам. Порядок шаблона."""
    return [
        s for s in slots
        if all(k in answers and answers[k] == v for k, v in (s.get("when") or {}).items())
    ]


# --- гео и доказательства ----------------------------------------------------

def haversine_m(lat1, lon1, lat2, lon2) -> int:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return int(round(2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))))


def derive_evidence(slots: list[dict]) -> str:
    """'L1', если есть location с near.strict == True, иначе 'L0'."""
    for s in slots:
        if s.get("type") == "location" and (s.get("near") or {}).get("strict") is True:
            return "L1"
    return "L0"


def _fmt_dist(m) -> str:
    if m < 1000:
        return f"{round(m)} м"
    return f"{m / 1000:.1f}".replace(".", ",") + " км"


# --- проверка значений -------------------------------------------------------

def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _check_text(slot: dict, value):
    if not isinstance(value, str):
        raise SlotError("Нужен текст")
    n = len(value.strip())
    if n == 0 and slot.get("optional"):
        return ""
    if n == 0:
        raise SlotError("Нужен непустой текст")
    min_len = slot.get("min_len", 0)
    if n < min_len:
        raise SlotError(f"Нужно не меньше {min_len} символов, сейчас {n}")
    return value.strip()


def _check_photo(slot: dict, value):
    if not isinstance(value, list):
        raise SlotError("Нужен список фото")
    lo, hi = slot.get("min", 1), slot.get("max", 10)
    n = len(value)
    if n < lo:
        raise SlotError(f"Нужно не меньше {lo} фото, сейчас {n}")
    if n > hi:
        raise SlotError(f"Нужно не больше {hi} фото, сейчас {n}")
    for art in value:
        if not isinstance(art, dict) or not isinstance(art.get("sha256"), str) or not art["sha256"]:
            raise SlotError("Фото передано в неверном виде")
    return [dict(a) for a in value]


def _check_location(slot: dict, value, rendered: dict, lenient: bool):
    if not isinstance(value, dict) or not _is_num(value.get("lat")) or not _is_num(value.get("lon")):
        raise SlotError("Нужна геопозиция")
    lat, lon = value["lat"], value["lon"]
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise SlotError("Нужна геопозиция")
    live = bool(value.get("live", False))
    if slot.get("live") and not live:
        raise SlotError("Нужна живая трансляция геопозиции, а не точка")
    out = {"lat": lat, "lon": lon, "at": value.get("at"), "live": live, "distance_m": None, "within": None}
    if slot.get("near"):
        near = rendered["near"][slot["name"]]
        dist = haversine_m(lat, lon, near["lat"], near["lon"])
        radius = near.get("radius_m")
        within = True if radius is None else dist <= radius
        out["distance_m"], out["within"] = dist, within
        if near.get("strict") and not within and not lenient:
            raise SlotError(f"Вы в {_fmt_dist(dist)} от места, нужно не дальше {_fmt_dist(radius)}")
    return out


def _check_choice(slot: dict, value):
    values = [o["value"] for o in slot.get("options", [])]
    if not isinstance(value, str) or value not in values:
        raise SlotError("Выберите один из вариантов: " + ", ".join(values))
    return value


def _check_checklist(slot: dict, value, rendered: dict):
    expected = rendered["items"][slot["name"]]
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise SlotError("Нужен ответ по каждому пункту: да или нет")
    if len(value) != len(expected):
        raise SlotError(f"Нужно ответить по всем пунктам ({len(expected)}), сейчас {len(value)}")
    out = []
    for exp, got in zip(expected, value):
        if got.get("item") != exp:
            raise SlotError("Пункты не совпадают с чек-листом или идут в другом порядке")
        if not isinstance(got.get("ok"), bool):
            raise SlotError(f"По пункту «{exp}» нужен ответ: да или нет")
        out.append({"item": exp, "ok": got["ok"]})
    return out


def _check_url(slot: dict, value):
    if not isinstance(value, str) or not _URL.fullmatch(value.strip()):
        raise SlotError(_URL_MSG)
    return value.strip()


def check_value(slot: dict, value, *, rendered: dict, lenient: bool = False):
    """Проверить одно значение слота в форме result (см. protocol.md#слоты); вернуть нормализованное
    или бросить SlotError.
    location: value {lat, lon, at, live}; дополняет distance_m, within (без near — None);
      strict и не lenient и не within → SlotError «Вы в 3,2 км от места, нужно не дальше 1,5 км»;
      slot.live и not value.live → SlotError.
    photo: список артефактов; len в [min, max]. text: len(strip) ≥ min_len. url: ^https?://\\S+$.
    choice: value среди options[].value. checklist: [{item, ok}] — ровно по пунктам rendered.items[slot]."""
    t = slot.get("type")
    if t == "text":
        return _check_text(slot, value)
    if t == "photo":
        return _check_photo(slot, value)
    if t == "location":
        return _check_location(slot, value, rendered, lenient)
    if t == "choice":
        return _check_choice(slot, value)
    if t == "checklist":
        return _check_checklist(slot, value, rendered)
    if t == "url":
        return _check_url(slot, value)
    raise ValueError(f"неизвестный тип слота: {t!r}")


def check_result(template_content: dict, rendered: dict, result: dict, *, lenient: bool = False) -> dict:
    """Весь результат при submit: все активные необязательные/обязательные слоты, неактивных нет.
    Возвращает нормализованный результат в порядке слотов шаблона.
    Ошибка → HepError('bad_result', …, {'slot': name})."""
    if not isinstance(result, dict):
        raise HepError("bad_result", "Результат должен быть объектом {слот: значение}")
    slots = template_content.get("slots", [])
    known = {s["name"] for s in slots}
    for key in result:
        if key not in known:
            raise HepError("bad_result", f"Лишний ответ «{key}»: такого слота нет", {"slot": key})
    active = {s["name"] for s in active_slots(slots, result)}
    out = {}
    for slot in slots:
        name = slot["name"]
        provided = result.get(name) is not None
        if name not in active:
            if name in result:
                raise HepError("bad_result", f"Слот «{name}» сейчас не нужен: ответ на него лишний", {"slot": name})
            continue
        if not provided:
            if slot.get("optional"):
                continue
            raise HepError("bad_result", f"Не заполнен обязательный слот «{name}»", {"slot": name})
        try:
            out[name] = check_value(slot, result[name], rendered=rendered, lenient=lenient)
        except SlotError as e:
            raise HepError("bad_result", f"{name}: {e.message}", {"slot": name}) from None
    return out
