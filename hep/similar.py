"""Поиск похожих шаблонов для add_template (T81): простое сравнение без индекса (решение №20а).

Сходство — взвешенная сумма трёх коэффициентов Жаккара: типы слотов, теги, слова названия и задания
(нижний регистр, без стоп-слов, обрезка до 5 букв: «прогулка» и «прогуляться» совпадают).
"""
import re

from hep import templates

W_SLOTS, W_TAGS, W_WORDS = 0.3, 0.3, 0.4     # веса частей оценки, сумма 1
THRESHOLD = 0.35                              # ниже — не похоже
MAX_RESULTS = 5
STEM = 5
_STATUSES = ("verified", "draft")             # устаревшие не советуем, заблокированные не видны никому
_WORD = re.compile(r"[a-zа-яё0-9]+")
_STOP = frozenset((
    "и в во не на с со по к у о об от до за из для что как это или а но то же бы ли при про без под над "
    "the a an of to in on for and or is at by with"
).split())


# Служебные слова заданий («сделайте», «сообщите результат»): есть почти в каждом описании, о сходстве не говорят.
_FILLER_STEMS = frozenset(("сдела", "сообщ", "резул", "опиши", "опиш", "нужно", "надо", "пожал", "прост", "послу"))


def words(*texts: str) -> set[str]:
    found = (w for t in texts for w in _WORD.findall((t or "").lower()) if w not in _STOP and len(w) > 1)
    return {w[:STEM] for w in found if w[:STEM] not in _FILLER_STEMS}


def _jaccard(a: set, b: set) -> tuple[float, set]:
    common = a & b
    return (len(common) / len(a | b) if common else 0.0), common


def _profile(content: dict) -> tuple[set, set, set]:
    return ({s["type"] for s in content["slots"]}, set(content.get("tags") or []),
            words(content.get("title", ""), content.get("task_title", ""), content.get("brief", "")))


def similar(conn, principal_id: str, inline: dict) -> list[dict]:
    """[{ref, score, why}] по убыванию score (затем ref): видимые принципалу шаблоны, кроме blocked и deprecated;
    у каждого id — лучшая версия (verified выше draft, затем semver). Только score >= THRESHOLD, не больше MAX_RESULTS."""
    mine = _profile(inline)
    found = []
    for recs in templates._listable(conn, principal_id, _STATUSES).values():
        rec = templates._best(recs)
        parts = [_jaccard(a, b) for a, b in zip(mine, _profile(rec["content"]))]
        score = round(W_SLOTS * parts[0][0] + W_TAGS * parts[1][0] + W_WORDS * parts[2][0], 2)
        if score < THRESHOLD:
            continue
        labels = ("типы слотов", "теги", "слова")
        why = "; ".join(f"{name}: {', '.join(sorted(common))}"
                        for name, (_, common) in zip(labels, parts) if common)
        found.append({"ref": rec["ref"], "score": score, "why": "совпали " + why})
    found.sort(key=lambda c: (-c["score"], c["ref"]))
    return found[:MAX_RESULTS]
