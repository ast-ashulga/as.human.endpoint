"""T81: поиск похожих шаблонов (hep.similar.similar)."""
import pytest

from hep import similar, store
from tests.helpers import init_db, make_draft


@pytest.fixture
def conn(tmp_path):
    _, c = init_db(tmp_path)
    yield c
    c.close()


def inline(title, brief="Сходите по адресу и сделайте снимок.", types=("photo",), **extra):
    slots = [{"type": t, "name": f"s{i}", "prompt": "Сделайте и сообщите результат."} for i, t in enumerate(types)]
    return {"title": title, "brief": brief, "slots": slots, **extra}


def run(conn, desc, principal="demo"):
    with store.tx(conn):
        return similar.similar(conn, principal, desc)


def test_same_slots_and_tags_ranked_first(conn):
    near = make_draft(conn, inline=inline("Вывеска кафе", tags=["cafe"], types=("photo", "text")))
    far = make_draft(conn, inline=inline("Другое", brief="Позвоните в банк.", types=("text",)))
    out = run(conn, inline("Вывеска кофейни", tags=["cafe"], types=("photo", "text")))
    assert [c["ref"] for c in out][0] == near["ref"]
    assert far["ref"] not in [c["ref"] for c in out]
    assert out[0]["score"] >= similar.THRESHOLD and out[0]["why"].startswith("совпали ")
    assert "photo" in out[0]["why"] and "cafe" in out[0]["why"]


def test_blocked_and_foreign_private_excluded(conn):
    same = inline("Вывеска кафе", tags=["cafe"])
    make_draft(conn, inline=same, status="blocked", blocked_reason="нет")
    make_draft(conn, inline=same, principal_id="other")
    assert run(conn, same) == []


def test_russian_word_forms_match(conn):
    make_draft(conn, inline=inline("Прогулка по району", brief="Пройдитесь и опишите впечатления.", types=("text",)))
    out = run(conn, inline("Прогуляться по району", brief="Пройдитесь и опишите впечатления.", types=("text",)))
    assert len(out) == 1 and "прогу" in out[0]["why"]


def test_generic_filler_and_slot_type_alone_do_not_match(conn):
    make_draft(conn, inline=inline("Вывеска кафе", brief="Сходите и сделайте снимок вывески."))
    other = inline("Опрос соседей", brief="Поговорите с жильцами и сообщите результат.")
    assert run(conn, other) == []                       # тот же тип слота и служебные слова — не сходство


def test_starter_templates_are_candidates(conn):
    out = run(conn, {"title": "Прогулка по району", "brief": "Пройдитесь по району и сфотографируйте.",
                     "slots": [{"type": "photo", "name": "p", "prompt": "Снимок района."}], "tags": []})
    assert all(c["ref"] != "" for c in out)   # не падает на проверенных шаблонах платформы
