"""T64: приёмочные тесты №10–12 (docs/implementation-plan.md:171-173) — отказ, приёмка, спор.

Человек — бот на FakeAdapter, агент — функции ядра (core.human, core.get_task, core.review_task), деньги
и события — настоящая база. Часы заморожены (frozen_clock), сроки двигаются clock.advance/clock.freeze;
подпроцессов нет.

Раскладка по чатам: диспетчер tg1 (@disp, единственный в HEP_DISPATCHERS), принципал tg2 (@boss, он же
principal.telegram мандата), исполнители tg3 (@worker) и tg4 (@worker2) с навыком dev.review.

Предусловия. review_merge (redo_limit 0, награда 20 ħ, чистыми 18) идёт по-настоящему через бота.
Сценарии доработки и спора — на прогулке walk (redo_limit 1, 100 ħ, чистыми 90): её результат (геопозиция,
фото, текст) готовит make_task(state="submitted", ever_submitted=1), затем событие task.submitted доставляется
принципалу — иначе у него нет карточки «📥 Сдано», которую правят решения агента (R76). walk не требует навыков,
поэтому задачи walk создаются через make_task (событий предложения нет), а не core.human.

Правка карточки проверяется только после нажатия настоящей кнопки (press_label, R95(1)) или события:
adapter.history(chat, message_id) и message["buttons"]. Все тесты вызывают hep_env (R91).
"""
from datetime import timedelta

import pytest

from hep import clock, core, haatpay, store, templates
from hep.core import _task, events, executors
from hep.errors import HepError
from tests.helpers import BotHarness, hep_env, init_db, make_task

REVIEW = "hep.dev/review_merge@0.0.1"
WALK = "hep.demo/walk@0.0.1"
AGENT = "test-agent"
DISP, PRINCIPAL, WORKER, WORKER2 = 1, 2, 3, 4
MR_INPUT = {"mr_url": "https://git.example/shop/pull/42", "title": "Повтор заказа из истории",
            "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов и миграцию."}
MERGE_URL = "https://git.example/shop/commit/abc123"
WALK_TITLE = "Прогулка: Порт Батуми, Грузия"
IMPRESSIONS = ("Сегодня в порту тихо, краны стоят, на променаде почти никого, только чайки и пара рыбаков у пирса "
               "и ветер с моря.")
REDO_COMMENT = "Добавьте фото причала"
DISPUTE_REASON = "Фото не с того места"
UNAVAILABLE = "Задание уже недоступно"
RETURNED = "Задание вернулось заказчику с вашим прежним результатом"
CARD_SUBMITTED = "📥 Сдано"


# ---------------------------------------------------------------------------------------------- окружение

def _world(tmp_path, monkeypatch, *, principal_tg):
    """База с init, диспетчером tg1, принципалом tg2 (@boss, зарегистрирован как человек) и исполнителями
    tg3/tg4 с навыком dev.review; окружение выставлено по cfg (R91)."""
    cfg, conn = init_db(tmp_path, principal_tg=principal_tg)
    hep_env(monkeypatch, cfg)
    executors.register_executor(conn, chat_id=PRINCIPAL, username="boss", name="Босс")
    executors.register_executor(conn, chat_id=WORKER, username="worker", name="Рабочий")
    executors.register_executor(conn, chat_id=WORKER2, username="worker2", name="Второй")
    for who in (WORKER, WORKER2):
        executors.set_skills(conn, f"tg{who}", ["dev.review"])
    return cfg, conn


@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    """(cfg, conn) с принципалом: HEP_PRINCIPAL_TG=tg2, мандат демо указывает на tg2."""
    cfg, conn = _world(tmp_path, monkeypatch, principal_tg="tg2")
    yield cfg, conn
    conn.close()


@pytest.fixture
def env_no_principal(tmp_path, monkeypatch, frozen_clock):
    """(cfg, conn) без HEP_PRINCIPAL_TG; @boss зарегистрирован, но принципалом мандата не назван."""
    cfg, conn = _world(tmp_path, monkeypatch, principal_tg=None)
    yield cfg, conn
    conn.close()


@pytest.fixture
def bot(env):
    cfg, _ = env
    with BotHarness(cfg) as harness:
        yield harness


@pytest.fixture
def bot_no_principal(env_no_principal):
    cfg, _ = env_no_principal
    with BotHarness(cfg) as harness:
        yield harness


# ---------------------------------------------------------------------------------------------- помощники

def merge_task(cfg, conn, key="t64", **kw):
    """Задача review_merge через настоящий core.human (предложение придёт исполнителям с dev.review)."""
    return core.human(conn, agent_id=AGENT, template=REVIEW, input=MR_INPUT, idempotency_key=key, cfg=cfg, **kw)


def submit_merge(bot, chat, url=MERGE_URL):
    """Человек в боте: «Взять» → «Смержил» → ссылка → «Сдать»."""
    bot.press_label(chat, "Взять")
    bot.press_label(chat, "Смержил")
    bot.send_text(chat, url)
    bot.press_label(chat, "Сдать")


def merge_submitted(cfg, conn, bot, key="t64", chat=WORKER) -> str:
    """Задача review_merge сдана исполнителем через бота; принципалу доставлена карточка «📥 Сдано»."""
    task_id = merge_task(cfg, conn, key)["task_id"]
    bot.step()
    submit_merge(bot, chat)
    assert state_of(conn, task_id)["state"] == "submitted"
    bot.step()
    return task_id


def photo_files(cfg, n):
    folder = cfg.media_dir / "pics"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        path = folder / f"p{i}.jpg"
        path.write_bytes(b"jpg-%d" % i)                              # разные байты: разные sha256
        out.append({"sha256": f"{i:064d}", "path": str(path), "bytes": 5})
    return out


def walk_result(cfg, photos=4):
    return {"checkin": {"lat": 41.65, "lon": 41.645, "at": "2026-11-13T09:00:00+00:00", "live": False,
                        "distance_m": 64, "within": True},
            "photos": photo_files(cfg, photos), "impressions": IMPRESSIONS}


def announce_submitted(cfg, conn, task):
    """Событие task.submitted (получатели по правилам ядра): как после сдачи через бота."""
    with store.tx(conn):
        events.emit(conn, "task.submitted", task, {}, cfg=cfg)


def walk_submitted(cfg, conn, bot) -> str:
    """Прогулка сдана исполнителем tg3, принципалу доставлена первая карточка «📥 Сдано». Предусловие без
    событий (make_task), затем task.submitted и шаг бота. ever_submitted=1: от него зависят отказ и таймер."""
    task = make_task(conn, template_ref=WALK, state="submitted", executor_id=f"tg{WORKER}", ever_submitted=1,
                     result=walk_result(cfg), cfg=cfg)
    announce_submitted(cfg, conn, task)
    bot.step()
    return task["id"]


def state_of(conn, task_id):
    with store.tx(conn):
        return _task.load(conn, task_id)


def view_of(conn, task_id):
    return core.get_task(conn, agent_id=AGENT, task_id=task_id)


def event_kinds(conn, task_id):
    return [r["kind"] for r in conn.execute("SELECT kind FROM events WHERE task_id = ? ORDER BY id", (task_id,))]


def outbox(bot, chat):
    return [m for m in bot.adapter.outbox if m["chat_id"] == chat]


def messages_with(bot, chat, needle):
    return [m for m in outbox(bot, chat) if needle in (m["text"] or "")]


def labels(message):
    return [label for row in message["buttons"] or [] for label, _ in row]


def card_of(bot, chat, needle):
    """Самое свежее сообщение чата с подстрокой."""
    found = messages_with(bot, chat, needle)
    assert found, f"в чате {chat} нет сообщения с «{needle}»; есть: {bot.texts(chat)}"
    return found[-1]


def agent_accept(conn, cfg, task_id):
    return core.review_task(conn, task_id=task_id, decision="accept", actor_id=AGENT, cfg=cfg)


def wallet(conn, chat):
    return haatpay.balance(conn, f"executor:tg{chat}")


def assert_money_intact(conn, *, principal=10000, reserved=0, spent=0):
    assert haatpay.balance(conn, "principal:demo") == principal
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"] == {"reserved": reserved, "spent": spent}
    assert haatpay.audit(conn)["ok"] is True


# =============================================================================================== №10. Отказ

def test_abort_reason_visible_to_agent(env, bot):
    """№10: /abort спрашивает причину; агент видит её в aborts — под псевдонимом, без id исполнителя."""
    cfg, conn = env
    task_id = merge_task(cfg, conn)["task_id"]
    bot.step()
    bot.press_label(WORKER, "Взять")
    assert state_of(conn, task_id)["executor_id"] == f"tg{WORKER}"

    bot.send_text(WORKER, "/abort")
    assert bot.last_text(WORKER) == "Почему отказываетесь?"
    assert "Другое" in [label for label, _ in bot.buttons(WORKER)]
    bot.press_label(WORKER, "Другое")
    assert bot.last_text(WORKER) == "Напишите причину одним сообщением"
    bot.send_text(WORKER, "Не нашёл, где смотреть миграцию")

    assert bot.last_text(WORKER).startswith("Задание вернулось в очередь")
    view = view_of(conn, task_id)
    assert [a["reason"] for a in view["aborts"]] == ["Не нашёл, где смотреть миграцию"]
    assert view["aborts"][0]["alias"] == core.get_executor(conn, f"tg{WORKER}")["alias"]
    assert "tg3" not in str(view["aborts"]) and "worker" not in str(view["aborts"])
    assert view["state"] == "offered" and view["executor"] is None


def test_abort_reason_by_button_is_recorded(env, bot):
    """№10: причина кнопкой записывается так же, как и текстом."""
    cfg, conn = env
    task_id = merge_task(cfg, conn)["task_id"]
    bot.step()
    bot.press_label(WORKER, "Взять")
    bot.send_text(WORKER, "/abort")
    bot.press_label(WORKER, "Не могу попасть на место")
    assert [a["reason"] for a in view_of(conn, task_id)["aborts"]] == ["Не могу попасть на место"]


def test_aborter_not_offered_other_submits(env, bot):
    """№10: отказавшемуся задачу больше не предлагают (ни новое предложение, ни старая кнопка); другой сдаёт."""
    cfg, conn = env
    task_id = merge_task(cfg, conn)["task_id"]
    bot.step()
    assert messages_with(bot, WORKER, "Повтор заказа из истории")
    assert messages_with(bot, WORKER2, "Повтор заказа из истории")
    take_data = bot.press_label(WORKER, "Взять")
    bot.send_text(WORKER, "/abort")
    bot.press_label(WORKER, "Не успеваю")
    assert bot.last_text(WORKER).startswith("Задание вернулось в очередь")
    seen = len(outbox(bot, WORKER))

    bot.step()                                                       # новое предложение уходит остальным
    assert len(outbox(bot, WORKER)) == seen                          # отказавшемуся — ничего
    assert core.available_tasks(conn, f"tg{WORKER}", cfg) == []
    assert [v["task_id"] for v in core.available_tasks(conn, f"tg{WORKER2}", cfg)] == [task_id]
    assert len(messages_with(bot, WORKER2, "Повтор заказа из истории")) == 2      # первое и после отказа
    bot.press(WORKER, take_data)                                     # старая кнопка «Взять»
    assert bot.last_text(WORKER) == UNAVAILABLE
    assert state_of(conn, task_id)["state"] == "offered"

    submit_merge(bot, WORKER2)                                       # другой исполнитель берёт и сдаёт
    task = state_of(conn, task_id)
    assert (task["state"], task["executor_id"]) == ("submitted", f"tg{WORKER2}")
    assert task["result"] == {"decision": "merged", "merge_url": MERGE_URL}
    assert view_of(conn, task_id)["aborts"][0]["reason"] == "Не успеваю"      # причина отказа осталась


def test_aborter_gets_no_cancel_notice(env, bot):
    """R72: отмена невзятой задачи не доходит до отказавшегося; остальным, кому предлагали, — «Предложение отменено»."""
    cfg, conn = env
    task_id = merge_task(cfg, conn)["task_id"]
    bot.step()
    bot.press_label(WORKER, "Взять")
    bot.send_text(WORKER, "/abort")
    bot.press_label(WORKER, "Не успеваю")
    bot.step()
    seen = len(outbox(bot, WORKER))

    core.cancel_task(conn, agent_id=AGENT, task_id=task_id, reason="ждать некогда")
    bot.step()
    assert len(outbox(bot, WORKER)) == seen
    assert messages_with(bot, WORKER2, "Предложение „Повтор заказа из истории“ отменено")


def test_routed_abort_expires(env, bot):
    """№10: отказ адресата (route_to) — сразу expired, деньги вернулись, другим не предлагают, причина в aborts."""
    cfg, conn = env
    task_id = merge_task(cfg, conn, route_to="@worker")["task_id"]
    bot.step()
    assert messages_with(bot, WORKER, "Повтор заказа из истории")
    assert not outbox(bot, WORKER2) and not outbox(bot, DISP)       # адресовано только @worker
    assert_money_intact(conn, principal=10000 - 20, reserved=20)

    bot.press_label(WORKER, "Взять")
    bot.send_text(WORKER, "/abort")
    bot.press_label(WORKER, "Не успеваю")
    assert bot.last_text(WORKER).startswith("Задание закрыто")
    seen = {chat: len(outbox(bot, chat)) for chat in (DISP, PRINCIPAL, WORKER, WORKER2)}

    view = view_of(conn, task_id)
    assert view["state"] == "expired" and view["terminal"] is True
    assert [a["reason"] for a in view["aborts"]] == ["Не успеваю"]
    assert_money_intact(conn)                                        # хаатики вернулись принципалу, резерв снят
    bot.step()
    assert {chat: len(outbox(bot, chat)) for chat in seen} == seen   # ни предложений, ни уведомлений о сроке
    assert core.available_tasks(conn, f"tg{WORKER2}", cfg) == []


def test_redo_then_abort_returns_submitted_no_redo(env, bot):
    """№10: redo, затем отказ → submitted с прежним результатом, redo недоступен (R84, R87, R95(5))."""
    cfg, conn = env
    task_id = walk_submitted(cfg, conn, bot)
    first_card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    before = view_of(conn, task_id)

    core.review_task(conn, task_id=task_id, decision="redo", comment=REDO_COMMENT, actor_id=AGENT, cfg=cfg)
    redo_view = view_of(conn, task_id)
    assert (redo_view["state"], redo_view["redo"], redo_view["review_by"]) == ("accepted", "1/1", None)   # R84
    bot.step()
    assert bot.adapter.history(PRINCIPAL, first_card["message_id"])[-1].endswith("✏️ Возвращено на доработку")
    assert first_card["buttons"] is None
    n_principal = len(outbox(bot, PRINCIPAL))

    bot.send_text(WORKER, "/abort")
    bot.press_label(WORKER, "Не успеваю")
    assert bot.last_text(WORKER) == f"{RETURNED}\nШтрафа нет"

    after = view_of(conn, task_id)
    assert after["state"] == "submitted"
    assert after["result"] == before["result"]                       # прежний результат
    assert after["redo"] == "1/1"
    assert clock.parse_iso(after["review_by"]) == clock.now() + timedelta(hours=12)       # пересчитан при возврате
    assert [a["reason"] for a in after["aborts"]] == ["Не успеваю"]
    assert event_kinds(conn, task_id)[-3:] == ["task.redo", "task.aborted", "task.submitted"]     # R95(5)

    bot.step()                                                       # принципал получает новую карточку «📥 Сдано»
    assert len(outbox(bot, PRINCIPAL)) > n_principal
    new_card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    assert new_card["message_id"] != first_card["message_id"]
    assert any("Принять" in label for label in labels(new_card))
    assert any("Оспорить" in label for label in labels(new_card))
    assert not any("Доработать" in label for label in labels(new_card))     # доработок больше нет
    with pytest.raises(HepError) as err:
        core.review_task(conn, task_id=task_id, decision="redo", comment="ещё раз", actor_id=AGENT, cfg=cfg)
    assert err.value.code == "redo_limit"
    assert state_of(conn, task_id)["state"] == "submitted"


def test_redo_timeout_same(env, bot):
    """№10: то же при просрочке доработки: submitted с прежним результатом, redo_limit, новая карточка принципалу."""
    cfg, conn = env
    task_id = walk_submitted(cfg, conn, bot)
    before = view_of(conn, task_id)
    first_card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)

    core.review_task(conn, task_id=task_id, decision="redo", comment=REDO_COMMENT, actor_id=AGENT, cfg=cfg)
    bot.step()
    assert clock.parse_iso(view_of(conn, task_id)["complete_by"]) == clock.now() + timedelta(hours=12)
    n_principal = len(outbox(bot, PRINCIPAL))

    clock.advance(timedelta(hours=12, minutes=1))                    # исполнитель не сдал доработку к complete_by
    bot.step()

    after = view_of(conn, task_id)
    assert after["state"] == "submitted"
    assert after["result"] == before["result"]
    assert after["redo"] == "1/1"
    assert clock.parse_iso(after["review_by"]) == clock.now() + timedelta(hours=12)       # ещё не наступил
    assert [a["reason"] for a in after["aborts"]] == ["срок вышел"]
    assert event_kinds(conn, task_id)[-3:] == ["task.redo", "task.submitted", "task.timeout"]     # R95(5)
    assert messages_with(bot, WORKER, f"⛔ „{WALK_TITLE}“ — срок вышел\n{RETURNED}")

    assert len(outbox(bot, PRINCIPAL)) > n_principal
    new_card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    assert new_card["message_id"] != first_card["message_id"]
    assert not any("Доработать" in label for label in labels(new_card))
    with pytest.raises(HepError) as err:
        core.review_task(conn, task_id=task_id, decision="redo", comment="ещё раз", actor_id=AGENT, cfg=cfg)
    assert err.value.code == "redo_limit"


# =============================================================================================== №11. Приёмка

def test_silence_auto_settles_and_stats_separate(env, bot):
    """№11: молчание до review_by → settled, decided_by: auto; в статистике шаблона — отдельно от явных."""
    cfg, conn = env
    explicit = merge_submitted(cfg, conn, bot, "explicit")
    agent_accept(conn, cfg, explicit)                                # явная приёмка агентом
    silent = merge_submitted(cfg, conn, bot, "silent")
    assert clock.parse_iso(view_of(conn, silent)["review_by"]) == clock.now() + timedelta(hours=12)

    clock.advance(timedelta(hours=11, minutes=59))
    assert view_of(conn, silent)["state"] == "submitted"             # до срока агент ещё может решить
    clock.advance(timedelta(minutes=2))                              # перешли review_by
    bot.step()

    view = view_of(conn, silent)
    assert (view["state"], view["decided_by"]) == ("settled", "auto")
    assert view["payout"]["net"] == 18
    assert state_of(conn, explicit)["decided_by"] == "agent"
    assert any("+18 ħ" in t for t in bot.texts(WORKER))
    assert wallet(conn, WORKER) == 36
    assert_money_intact(conn, principal=10000 - 40, spent=40)

    stats = templates.stats(conn, "hep.dev/review_merge", "0.0.1")
    assert stats["tasks"] == 2
    assert stats["accepted_explicit_pct"] == 50 and stats["accepted_auto_pct"] == 50
    assert stats["disputed_pct"] == 0

    bot.send_text(DISP, "/template hep.dev/review_merge@0.0.1")      # диспетчеру они же видны отдельно
    card = bot.last_text(DISP)
    assert "приняты явно: 50%" in card and "автоматически: 50%" in card


def test_principal_accept_in_telegram_then_agent_nothing_to_review(env, bot):
    """№11: «Принять» в Telegram → settled, decided_by: principal, карточка «✅ Принято вами»; агент → nothing_to_review."""
    cfg, conn = env
    task_id = merge_submitted(cfg, conn, bot)
    card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    assert any("Принять" in label for label in labels(card))
    n_principal = len(outbox(bot, PRINCIPAL))

    bot.press_label(PRINCIPAL, "Принять")                            # настоящее сообщение: карточка правится (R95(1))
    task = state_of(conn, task_id)
    assert (task["state"], task["decided_by"]) == ("settled", "principal")
    assert bot.adapter.history(PRINCIPAL, card["message_id"])[-1].endswith("✅ Принято вами")
    assert card["buttons"] is None
    assert bot.last_text(PRINCIPAL) == "✅ Принято, исполнитель получит 18 ħ"

    with pytest.raises(HepError) as err:
        agent_accept(conn, cfg, task_id)
    assert err.value.code == "nothing_to_review"
    assert err.value.details == {"state": "settled", "decided_by": "principal"}
    bot.step()
    assert any("принято! +18 ħ" in t for t in bot.texts(WORKER))
    assert len(outbox(bot, PRINCIPAL)) == n_principal + 1            # только его же ответ на кнопку
    assert wallet(conn, WORKER) == 18
    assert_money_intact(conn, principal=10000 - 20, spent=20)


def test_agent_accept_only_edits_principal_card(env, bot):
    """№11 (R76): когда решает агент, принципал получает только правку карточки «✅ Принято агентом», нового сообщения нет."""
    cfg, conn = env
    task_id = merge_submitted(cfg, conn, bot)
    card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    n_principal = len(outbox(bot, PRINCIPAL))

    agent_accept(conn, cfg, task_id)
    bot.step()
    assert bot.adapter.history(PRINCIPAL, card["message_id"])[-1].endswith("✅ Принято агентом")
    assert card["buttons"] is None
    assert len(outbox(bot, PRINCIPAL)) == n_principal                # нового сообщения нет
    assert state_of(conn, task_id)["decided_by"] == "agent"
    assert any("принято! +18 ħ" in t for t in bot.texts(WORKER))     # исполнителю — как обычно

    bot.press(PRINCIPAL, f"pr:{task_id}:acc", message_id=card["message_id"])         # запоздалое нажатие
    assert bot.last_text(PRINCIPAL) == "Агент уже принял решение: принято"
    assert state_of(conn, task_id)["decided_by"] == "agent"


def test_no_principal_tg_nothing_sent(env_no_principal, bot_no_principal):
    """№11: без HEP_PRINCIPAL_TG принципалу ничего не приходит — ни «Сдано», ни правок, ни при автоприёмке."""
    cfg, conn = env_no_principal
    bot = bot_no_principal
    assert store.doc_get(conn, "mandate", "mnd_demo")["principal"]["telegram"] is None

    first = merge_submitted(cfg, conn, bot, "by-agent")
    agent_accept(conn, cfg, first)
    second = merge_submitted(cfg, conn, bot, "by-silence")
    clock.advance(timedelta(hours=12, minutes=1))
    bot.step()

    assert state_of(conn, first)["decided_by"] == "agent"
    assert state_of(conn, second)["decided_by"] == "auto"
    assert outbox(bot, PRINCIPAL) == []                              # @boss зарегистрирован, но ничего не получил
    assert not any(CARD_SUBMITTED in text for chat in (DISP, WORKER, WORKER2) for text in bot.texts(chat))
    delivered = conn.execute("SELECT 1 FROM event_delivery d JOIN events e ON e.id = d.event_id "
                             "WHERE e.kind = 'task.submitted'").fetchall()
    assert delivered == []                                           # события для принципала даже не заведены
    with pytest.raises(HepError) as err:                             # и решать за принципала в боте некому
        core.review_task(conn, task_id=second, decision="accept", actor="principal", actor_id=f"tg{PRINCIPAL}",
                         cfg=cfg)
    assert err.value.code in ("forbidden", "nothing_to_review")


# =============================================================================================== №12. Спор

def disputed_walk(cfg, conn, bot) -> str:
    """Прогулка в споре с доработкой в истории: сдана → redo (комментарий) → отказ исполнителя (возврат в
    submitted с прежним результатом) → dispute агента. Все события доставлены."""
    task_id = walk_submitted(cfg, conn, bot)
    core.review_task(conn, task_id=task_id, decision="redo", comment=REDO_COMMENT, actor_id=AGENT, cfg=cfg)
    bot.step()
    core.abort(conn, executor_id=f"tg{WORKER}", task_id=task_id, reason="не получается", cfg=cfg)
    bot.step()
    core.review_task(conn, task_id=task_id, decision="dispute", comment=DISPUTE_REASON, actor_id=AGENT, cfg=cfg)
    bot.step()
    assert state_of(conn, task_id)["state"] == "disputed"
    return task_id


def test_dispute_dispatcher_gets_message(env, bot):
    """№12: спор → диспетчер получает карточку (название, бриф, доработки, причина, результат по слотам, две кнопки)."""
    cfg, conn = env
    task_id = disputed_walk(cfg, conn, bot)

    card = card_of(bot, DISP, "⚖️ Спор по")
    text = card["text"]
    assert text.startswith(f"⚖️ Спор по «{WALK_TITLE}» ({task_id})")
    assert "Задание: Прогуляйтесь: Порт Батуми, Грузия." in text                       # бриф
    assert f"Доработка: {REDO_COMMENT}" in text
    assert f"Причина: {DISPUTE_REASON}" in text
    assert "Результат:" in text
    assert "Вы на месте? — 📍 64 м от места" in text                                   # подписи слотов
    assert "Сделайте от 3 до 10 фото места. — 📷 4 фото" in text
    assert "📝 «Сегодня в порту тихо" in text
    assert "/pics/" not in text and ".jpg" not in text                                # путей к файлам нет
    assert "Спор нужно решить до" in text and "в пользу исполнителя" in text
    assert card["buttons"] == [[("В пользу исполнителя", f"dr:{task_id}:executor"),
                                ("В пользу заказчика", f"dr:{task_id}:caller")]]
    albums = [m for m in outbox(bot, DISP) if m["kind"] == "photos"]
    assert len(albums) == 1 and len(albums[0]["photos"]) == 4                         # фото результата — альбомом

    executor_text = messages_with(bot, WORKER, "оспорил")[-1]["text"]                  # исполнителю — уведомление
    assert executor_text == f"⚖️ Заказчик оспорил „{WALK_TITLE}“: {DISPUTE_REASON}. Решит диспетчер"
    principal_card = bot.adapter.history(PRINCIPAL, card_of(bot, PRINCIPAL, CARD_SUBMITTED)["message_id"])[-1]
    assert principal_card.endswith("⚖️ Открыт спор")

    # решение — одна кнопка: причину диспетчер не вводит, ожидания текста нет
    assert not messages_with(bot, DISP, "Напишите причину")
    assert (store.doc_get(conn, "dialog", f"tg{DISP}") or {}).get("await") is None
    assert state_of(conn, task_id)["state"] == "disputed"
    assert wallet(conn, WORKER) == 0


def test_dispute_for_caller_refunded(env, bot):
    """№12: в пользу заказчика → refunded, хаатики у принципала, у исполнителя 0; исполнителю — объяснение."""
    cfg, conn = env
    task_id = disputed_walk(cfg, conn, bot)
    card = card_of(bot, DISP, "⚖️ Спор по")
    principal_card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    n_principal = len(outbox(bot, PRINCIPAL))
    assert_money_intact(conn, principal=10000 - 100, reserved=100)

    bot.press_label(DISP, "В пользу заказчика")                      # одна кнопка, сразу решение
    task = state_of(conn, task_id)
    assert (task["state"], task["decided_by"]) == ("refunded", "dispatcher")
    assert bot.last_text(DISP) == "Спор решён в пользу заказчика"
    assert bot.adapter.history(DISP, card["message_id"])[-1].endswith("⚖️ Спор решён в пользу заказчика")
    assert card["buttons"] is None

    bot.step()
    assert wallet(conn, WORKER) == 0
    assert_money_intact(conn)                                        # 10000 у принципала, резерв снят, аудит сходится
    assert messages_with(bot, WORKER, "⚖️ Спор по")[-1]["text"] == (
        f"⚖️ Спор по „{WALK_TITLE}“ решён в пользу заказчика: {DISPUTE_REASON}. "
        "Награды не будет — хаатики вернулись заказчику")
    assert not any("принято" in t for t in bot.texts(WORKER))        # выплаты не было
    assert "Спор закрыт" not in bot.texts(DISP)                      # решивший диспетчер подтверждение уже получил (R56)
    assert bot.adapter.history(PRINCIPAL, principal_card["message_id"])[-1].endswith("⚖️ Спор решён в пользу заказчика")
    assert len(outbox(bot, PRINCIPAL)) == n_principal                # принципалу — только правка карточки
    view = view_of(conn, task_id)
    assert view["state"] == "refunded" and view["decided_by"] == "dispatcher" and view["payout"] is None
    assert view["history"][-1]["actor"] == "dispatcher"


def test_dispute_for_executor_paid(env, bot):
    """№12: в пользу исполнителя → settled, выплата 90 ħ (комиссия 10)."""
    cfg, conn = env
    task_id = disputed_walk(cfg, conn, bot)
    card = card_of(bot, DISP, "⚖️ Спор по")
    principal_card = card_of(bot, PRINCIPAL, CARD_SUBMITTED)
    n_principal = len(outbox(bot, PRINCIPAL))

    bot.press_label(DISP, "В пользу исполнителя")
    task = state_of(conn, task_id)
    assert (task["state"], task["decided_by"]) == ("settled", "dispatcher")
    assert bot.last_text(DISP) == "Спор решён в пользу исполнителя"
    assert bot.adapter.history(DISP, card["message_id"])[-1].endswith("⚖️ Спор решён в пользу исполнителя")
    assert card["buttons"] is None

    bot.step()
    assert wallet(conn, WORKER) == 90
    assert haatpay.balance(conn, haatpay.FEE_ACCOUNT) == 10
    assert_money_intact(conn, principal=10000 - 100, spent=100)
    assert messages_with(bot, WORKER, "✅")[-1]["text"] == f"✅ „{WALK_TITLE}“ принято! +90 ħ на кошелёк."
    assert bot.adapter.history(PRINCIPAL, principal_card["message_id"])[-1].endswith(
        "⚖️ Спор решён в пользу исполнителя")
    assert len(outbox(bot, PRINCIPAL)) == n_principal
    view = view_of(conn, task_id)
    assert view["state"] == "settled" and view["payout"]["net"] == 90 and view["decided_by"] == "dispatcher"


def test_dispute_unresolved_by_deadline_settles_for_executor(env, bot):
    """№12: спор не решён к deadline_at → settled в пользу исполнителя (по замороженным часам)."""
    cfg, conn = env
    task_id = disputed_walk(cfg, conn, bot)
    card = card_of(bot, DISP, "⚖️ Спор по")
    deadline = clock.parse_iso(state_of(conn, task_id)["deadline_at"])

    clock.freeze(deadline - timedelta(minutes=1))                    # за минуту до срока спор ещё жив
    bot.step()
    assert state_of(conn, task_id)["state"] == "disputed"
    assert wallet(conn, WORKER) == 0

    clock.freeze(deadline + timedelta(minutes=1))
    bot.step()
    task = state_of(conn, task_id)
    assert (task["state"], task["decided_by"]) == ("settled", "auto")
    assert task["history"][-1]["note"] == "спор не решён к сроку"
    assert wallet(conn, WORKER) == 90
    assert_money_intact(conn, principal=10000 - 100, spent=100)
    assert messages_with(bot, WORKER, "✅")[-1]["text"] == f"✅ „{WALK_TITLE}“ принято! +90 ħ на кошелёк."
    assert view_of(conn, task_id)["payout"]["net"] == 90

    bot.press(DISP, f"dr:{task_id}:caller", message_id=card["message_id"])         # запоздалое решение диспетчера
    assert bot.last_text(DISP) == "Спор уже решён или задание недоступно"
    assert state_of(conn, task_id)["state"] == "settled"             # деньги не двигаются второй раз
    assert wallet(conn, WORKER) == 90
    assert_money_intact(conn, principal=10000 - 100, spent=100)
