"""Стоп-лист и очистка подстановок. Стоп-лист — T31 (этап 2), очистка — как slots.clean."""
import re
from pathlib import Path

from .errors import HepError
from .slots import clean as _clean

STOPLIST_PATH = Path(__file__).resolve().parent / "stoplist.txt"

R2_MARKERS: list[re.Pattern] = [   # частное помещение → risk_not_allowed для черновика (T30 drafts)
    re.compile(p, re.IGNORECASE)
    for p in (
        r"квартир\w*",
        r"частн\w*\s+(дом|помещ)\w*",
        r"(в|у)\s+(чуж\w*|его|её|их)\s+дом\w*",
        r"спальн\w*",
    )
]

_cache: dict[str, list[tuple[str, re.Pattern]]] = {}


def load_stoplist(path=None) -> list[tuple[str, re.Pattern]]:
    """hep/stoplist.txt: 'категория: регулярка' построчно, # комментарии. Результат кэшируется по пути."""
    key = str(Path(path) if path is not None else STOPLIST_PATH)
    if key in _cache:
        return _cache[key]
    rules: list[tuple[str, re.Pattern]] = []
    text = Path(key).read_text(encoding="utf-8")
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        category, sep, regex = line.partition(":")
        category, regex = category.strip(), regex.strip()
        if not sep or not category or not regex:
            raise ValueError(f"{key}:{lineno}: ожидается 'категория: регулярка'")
        rules.append((category, re.compile(regex, re.IGNORECASE)))
    _cache[key] = rules
    return rules


def find_violations(texts: list[str]) -> list[dict]:
    """[{category, match, text_index}]: по одному совпадению на правило и текст."""
    rules = load_stoplist()
    hits: list[dict] = []
    for index, text in enumerate(texts):
        if not text:
            continue
        for category, pattern in rules:
            m = pattern.search(text)
            if m:
                hits.append({"category": category, "match": m.group(0), "text_index": index})
    return hits


def clean_substitution(value: str) -> str:
    """То же, что slots.clean: убрать Cc/Cf (кроме \\n), обрезать до 1000."""
    return _clean(value)


def _rendered_texts(rendered: dict) -> list[str]:
    texts = [str(rendered.get("brief") or "")]
    items = rendered.get("items") or {}
    for values in items.values():
        texts.extend(str(v) for v in values)
    return texts


def _strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


def _matches_detail(hits: list[dict]) -> list[dict]:
    return [{"category": h["category"], "match": h["match"]} for h in hits]


def check_rendered(rendered: dict) -> None:
    """brief + все items; нарушения → HepError('input_rejected', …, {matches})."""
    hits = find_violations(_rendered_texts(rendered))
    if hits:
        cats = sorted({h["category"] for h in hits})
        raise HepError(
            "input_rejected",
            "Задание не прошло модерацию: " + ", ".join(cats) + ".",
            {"matches": _matches_detail(hits)},
        )


def check_description(inline: dict) -> None:
    """title, task_title (R69a), brief, description и строки слотов (prompt, labels, items, options) →
    HepError('template_rejected')."""
    texts = [str(inline.get(k) or "") for k in ("title", "task_title", "brief", "description")]
    texts.extend(_strings(inline.get("slots") or []))
    hits = find_violations(texts)
    if hits:
        cats = sorted({h["category"] for h in hits})
        raise HepError(
            "template_rejected",
            "Описание шаблона не прошло модерацию: " + ", ".join(cats) + ".",
            {"matches": _matches_detail(hits)},
        )
