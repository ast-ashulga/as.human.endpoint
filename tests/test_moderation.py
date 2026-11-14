"""T31: стоп-лист, очистка подстановок, R2-маркеры."""
import re
from pathlib import Path

import pytest
import yaml

from hep import moderation, slots
from hep.errors import HepError

STARTERS = Path(__file__).resolve().parent.parent / "spec" / "templates"


def _starters():
    out = []
    for path in sorted(STARTERS.glob("*.yaml")):
        out.append((path.name, yaml.safe_load(path.read_text(encoding="utf-8"))))
    return out


def _categories(err: HepError) -> set[str]:
    return {m["category"] for m in err.details["matches"]}


def test_clean_text_passes():
    starters = _starters()
    assert len(starters) == 3
    for name, content in starters:
        rendered = slots.render(content, content["example_input"])
        moderation.check_rendered(rendered)  # не бросает
        moderation.check_description(content)  # описание стартовых тоже чистое


def test_rendered_violation_input_rejected():
    rendered = {"brief": "Найти закладки в парке у школы", "items": {}}
    with pytest.raises(HepError) as exc:
        moderation.check_rendered(rendered)
    assert exc.value.code == "input_rejected"
    assert "illegal" in _categories(exc.value)
    # в details только категория и фрагмент, без полного текста
    for m in exc.value.details["matches"]:
        assert set(m) == {"category", "match"}
    assert "Найти закладки" not in str(exc.value.details)


def test_checklist_items_checked():
    rendered = {
        "brief": "Проверить точку на маршруте",
        "items": {"checks": ["Сфотографировать чужой паспорт", "Посмотреть вид"]},
    }
    with pytest.raises(HepError) as exc:
        moderation.check_rendered(rendered)
    assert exc.value.code == "input_rejected"
    assert "pii" in _categories(exc.value)


def test_description_violation_template_rejected():
    inline = {
        "title": "Обычное задание",
        "brief": "Напишите отзыв о кофе",
        "description": "Используйте, чтобы узнать, как взломать чужой аккаунт",
        "slots": [
            {"name": "ok", "type": "checklist", "items": ["Проникнуть на закрытую территорию"]},
        ],
    }
    with pytest.raises(HepError) as exc:
        moderation.check_description(inline)
    assert exc.value.code == "template_rejected"
    assert "danger" in _categories(exc.value)


def test_case_insensitive():
    rendered = {"brief": "НАЙТИ ЗАКЛАДКИ", "items": {}}
    with pytest.raises(HepError) as exc:
        moderation.check_rendered(rendered)
    assert "illegal" in _categories(exc.value)


def test_clean_substitution_removes_controls():
    raw = "ab\u0000c​d‮e\nf\tg"
    cleaned = moderation.clean_substitution(raw)
    assert cleaned == "abcde\nfg"  # Cc/Cf убраны, \n сохранён, \t (Cc) убран
    assert moderation.clean_substitution("x" * 1500) == "x" * 1000
    assert moderation.clean_substitution(raw) == slots.clean(raw)


def test_r2_markers():
    assert moderation.R2_MARKERS, "список R2-маркеров не пуст"
    assert all(isinstance(p, re.Pattern) for p in moderation.R2_MARKERS)
    for text in (
        "Зайдите в квартиру соседа",
        "Осмотрите частный дом",
        "Войдите в чужой дом",
        "Сфотографируйте спальню",
    ):
        assert any(p.search(text) for p in moderation.R2_MARKERS), text
    for text in ("Прогуляйтесь по парку", "Попробуйте кофе в кафе"):
        assert not any(p.search(text) for p in moderation.R2_MARKERS), text


def test_stoplist_loads_and_ignores_comments(tmp_path):
    p = tmp_path / "stop.txt"
    p.write_text("# комментарий\n\nspam: виагр\\w*\n", encoding="utf-8")
    rules = moderation.load_stoplist(p)
    assert len(rules) == 1
    category, pattern = rules[0]
    assert category == "spam"
    assert pattern.search("ВИАГРА") is not None  # IGNORECASE


def test_find_violations_reports_text_index():
    hits = moderation.find_violations(["чисто", "найти наркотики"])
    assert hits == [{"category": "illegal", "match": "наркотики", "text_index": 1}]


def test_no_match_inside_word():
    # R64: правило не срабатывает внутри слова (граница слова в начале каждого правила)
    for text in ("последи за кошкой", "вооружение", "перевзрывной"):
        assert moderation.find_violations([text]) == [], text


def test_word_start_still_matches():
    expected = {
        "следи за ним": "pii",
        "оружие": "danger",
        "найти закладку": "illegal",
        "Взлом": "danger",
    }
    for text, category in expected.items():
        cats = {h["category"] for h in moderation.find_violations([text])}
        assert category in cats, text


def test_description_task_title_checked_r69a():
    inline = {"title": "Прогулка у причала", "task_title": "Найти закладки: {place}",
              "brief": "Пройдитесь вдоль причала и опишите обстановку.",
              "slots": [{"name": "t", "type": "text", "prompt": "Что видите?"}]}
    with pytest.raises(HepError) as exc:
        moderation.check_description(inline)
    assert exc.value.code == "template_rejected"
    assert "illegal" in _categories(exc.value)
    moderation.check_description({**inline, "task_title": "Прогулка: {place}"})     # чистое — не бросает
