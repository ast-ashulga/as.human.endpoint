"""Чистые функции: слоты, when, подстановка, гео, проверка значений. Заглушка T01; пишет T03."""
SLOT_TYPES = ("text", "photo", "location", "choice", "checklist", "url")


class SlotError(Exception):
    """Ошибка значения слота; .message — готовый текст для человека по-русски."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def get_path(obj: dict, path: str):
    """'place.name' → obj['place']['name']; нет — KeyError."""
    raise NotImplementedError


def render(template_content: dict, input: dict) -> dict:
    """{brief, items: {slot: [str…]}, near: {slot: {lat, lon, radius_m, strict}}}.
    {путь} в brief заменяется clean(str(значение)); отсутствующее необязательное поле → ''.
    Несколько пробелов подряд схлопываются. items берутся из items или get_path(input, items_from).
    near: из near.from (путь к {lat, lon, radius_m?}) или near.lat/lon; radius_m из near или из объекта;
    strict по умолчанию False."""
    raise NotImplementedError


def clean(value: str) -> str:
    """Убрать управляющие символы, обрезать до 1000; см. moderation.clean_substitution."""
    raise NotImplementedError


def active_slots(slots: list[dict], answers: dict) -> list[dict]:
    """Слоты, у которых when нет или выполнен по уже данным ответам. Порядок шаблона."""
    raise NotImplementedError


def haversine_m(lat1, lon1, lat2, lon2) -> int:
    raise NotImplementedError


def derive_evidence(slots: list[dict]) -> str:
    """'L1', если есть location с near.strict == True, иначе 'L0'."""
    raise NotImplementedError


def check_value(slot: dict, value, *, rendered: dict, lenient: bool = False):
    """Проверить одно значение слота в форме result (см. protocol.md#слоты); вернуть нормализованное
    или бросить SlotError.
    location: value {lat, lon, at, live}; дополняет distance_m, within; strict и не lenient и не within →
      SlotError «Вы в 3,2 км от места, нужно не дальше 1,5 км»; slot.live и not value.live → SlotError.
    photo: список артефактов; len в [min, max]. text: len(strip) ≥ min_len. url: ^https?://\\S+$.
    choice: value среди options[].value. checklist: [{item, ok}] — ровно по пунктам rendered.items[slot]."""
    raise NotImplementedError


def check_result(template_content: dict, rendered: dict, result: dict, *, lenient: bool = False) -> dict:
    """Весь результат при submit: все активные необязательные/обязательные слоты, неактивных нет.
    Ошибка → HepError('bad_result', …, {'slot': name})."""
    raise NotImplementedError
