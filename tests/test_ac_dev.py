"""T61: приёмочные тесты №3–4 (docs/implementation-plan.md:164-165): проверка UI с доработкой и ревью с мержем.

Агент — настоящий MCP-клиент по stdio (подпроцесс `python -m hep.mcp_server`), люди — бот на FakeAdapter с тем же
`HEP_DATA` и отдельным соединением к базе. Сеть не используется, часы не заморожены (подпроцесс их не видит).
Каждый тест выставляет окружение `hep_env` (R91). Подписи кнопок и тексты бота — литералами: импорт модулей бота
на уровне теста занял бы настоящие реестры, а харнесс подставляет свои.

Кто есть кто: `@disp` (tg1) — диспетчер, у него все навыки (R95/6), поэтому «нет навыка» и «другому не видно»
проверяются на обычных исполнителях: `@qa` (tg2) и `@other` (tg4); `@andrey` (tg3) — адресат ревью.
"""
import pytest

from hep import haatpay, store
from hep.core import executors
from tests.helpers import McpClient, bot_harness, hep_env, init_db  # noqa: F401

DISP, QA, ANDREY, OTHER = 1, 2, 3, 4

UI_REF = "hep.dev/ui_test@0.0.1"
FEATURE = "Кнопка «Повторить заказ» в истории заказов"
STEPS = ["Открыть /orders", "Нажать «Повторить» у первого заказа", "В корзине появились те же позиции"]
UI_INPUT = {"url": "http://localhost:3000/orders", "feature": FEATURE, "steps": STEPS}

REVIEW_REF = "hep.dev/review_merge@0.0.1"
REVIEW_INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов и миграцию.",
}
MERGE_URL = "https://git.example/shop/commit/abc123"

VAGUE = "что-то не работает, проверьте"                        # 29 символов, ни шага, ни способа воспроизвести
REPRO = "Шаг 2: нажимаю «Повторить», ничего не происходит. Открыть /orders, нажать «Повторить» у первого заказа"
REDO_COMMENT = "какой шаг падает и как воспроизвести?"


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    yield cfg, conn
    conn.close()


@pytest.fixture
def mcp(world):
    client = McpClient(world[0])
    client.start()
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def bot(world, bot_harness):  # noqa: F811
    return bot_harness(world[0])          # отдельное соединение к той же базе, как отдельный процесс бота


def register(bot, chat, username, skills=None):
    """Человек пишет боту /start (так он попадает в базу исполнителей); навыки — как после /grant."""
    bot.send_text(chat, "/start", username=username, name=username.capitalize())
    if skills:
        executors.set_skills(bot.conn, f"tg{chat}", skills)


def ok(mcp, tool, **args):
    data, _, is_error = mcp.call(tool, **args)
    assert not is_error, data
    return data


def err(mcp, tool, **args):
    data, _, is_error = mcp.call(tool, **args)
    assert is_error, data
    return data


def has_button(bot, chat, label):
    return any(label in text for text, _ in bot.buttons(chat))


def starting(bot, chat, prefix):
    return [t for t in bot.texts(chat) if t.startswith(prefix)]


def assert_paid_once(conn, task_id, *, executor, gross, net):
    """По проводкам: у сделки задачи одна оплата и одна выплата, возврата нет; сделка закрыта и обнулена."""
    row = conn.execute("SELECT deal_id, state FROM task WHERE id = ?", (task_id,)).fetchone()
    assert row["state"] == "settled"
    deal = f"deal:{row['deal_id']}"
    txns = [r["txn"] for r in conn.execute("SELECT DISTINCT txn FROM entries WHERE account = ?", (deal,))]
    assert sorted(t.split("_")[0] for t in txns) == ["pay", "po"], txns
    legs = {t.split("_")[0]: {r["account"]: r["amount"] for r in
                              conn.execute("SELECT account, amount FROM entries WHERE txn = ?", (t,))} for t in txns}
    assert legs["pay"] == {"principal:demo": -gross, deal: gross}
    assert legs["po"] == {deal: -gross, executor: net, "fee:haat": gross - net}
    assert haatpay.balance(conn, deal) == 0
    assert haatpay.get_deal(conn, row["deal_id"])["status"] == "closed"


# ---------------------------------------------------------------------------------------------- №3

def test_ui_test_flow(world, mcp, bot):
    """№3: без навыка dev.qa предложения нет → /grant → чек-лист ✅❌✅ → fail → скриншоты пропущены → описание без
    шага → redo без комментария отклонён → redo с комментарием → заново → fail с шагом → второй redo упирается в
    лимит → accept → новая задача с parent_task → pass → accept. Каждая задача оплачена ровно один раз."""
    cfg, conn = world
    register(bot, QA, "qa")                                    # обычный исполнитель, навыков нет
    created = ok(mcp, "human", template=UI_REF, input=UI_INPUT, idempotency_key="t61-ui-1")
    task_id = created["task_id"]
    assert created["state"] == "offered"
    bot.step()

    # 1. без навыка dev.qa предложения нет (диспетчеру — есть: у него все навыки)
    assert any(t.startswith("🧭 Проверка: " + FEATURE) for t in bot.texts(DISP))
    assert not any("Проверка" in t for t in bot.texts(QA))
    assert not has_button(bot, QA, "Взять")
    bot.send_text(QA, "/tasks")
    assert bot.last_text(QA) == "Сейчас заданий нет. Пришлю, когда появятся"

    # 2. диспетчер выдаёт навык — предложение появляется
    bot.send_text(DISP, "/grant @qa dev.qa")
    assert "dev.qa" in bot.last_text(DISP) and "@qa" in bot.last_text(DISP)
    bot.send_text(QA, "/tasks")
    offer = bot.last_text(QA)
    assert offer.startswith("🧭 Проверка: " + FEATURE)
    assert "30 ħ" in offer and "27 ħ" in offer                 # награда и «на кошелёк» после комиссии 10%
    assert has_button(bot, QA, "Взять")

    # 3. чек-лист ✅❌✅: «Шаг k.» — только на первом пункте, дальше «Пункт n/N: …»
    bot.press_label(QA, "Взять")
    row = conn.execute("SELECT state, executor_id FROM task WHERE id = ?", (task_id,)).fetchone()
    assert (row["state"], row["executor_id"]) == ("accepted", f"tg{QA}")
    first = bot.last_text(QA)
    assert first.startswith("Шаг 1. Пройдите шаги и отметьте каждый.") and f"Пункт 1/3: {STEPS[0]}" in first
    assert has_button(bot, QA, "✅ Работает") and has_button(bot, QA, "❌ Не работает")
    for n, label in enumerate(("✅ Работает", "❌ Не работает", "✅ Работает")):
        bot.press_label(QA, label)
        if n < 2:
            assert bot.last_text(QA).startswith(f"Пункт {n + 2}/3: {STEPS[n + 1]}")
            assert "Шаг" not in bot.last_text(QA)
    assert bot.last_text(QA).startswith("Шаг 2. Общий вердикт по фиче?")

    # 4. fail → скриншоты «Пропустить» → описание без шага и способа воспроизвести
    bot.press_label(QA, "Нужна доработка")
    assert bot.last_text(QA).startswith("Шаг 3. Приложите скриншоты")
    bot.press_label(QA, "Пропустить")
    assert bot.last_text(QA).startswith("Шаг 4. Что не так и как воспроизвести?")
    bot.send_text(QA, VAGUE)
    summary = bot.last_text(QA)
    assert summary.startswith("Проверьте ответы:")
    assert "2/3 ✅ · ❌ Нажать «Повторить» у первого заказа" in summary
    assert "особенно пр…: —" in summary                         # скриншоты пропущены
    assert VAGUE in summary
    bot.press_label(QA, "Сдать")
    assert bot.last_text(QA).startswith("📤 Сдано!")

    # 5. агент видит результат без имён и путей; redo без комментария — bad_input
    seen = ok(mcp, "get_task", task_id=task_id)
    assert seen["state"] == "submitted" and seen["redo"] == "0/1"
    assert seen["result"] == {
        "verdict": "fail", "notes": VAGUE,
        "steps": [{"item": STEPS[0], "ok": True}, {"item": STEPS[1], "ok": False}, {"item": STEPS[2], "ok": True}]}
    assert err(mcp, "review_task", task_id=task_id, decision="redo")["error"] == "bad_input"
    assert ok(mcp, "get_task", task_id=task_id)["state"] == "submitted"

    # 6. redo с комментарием → человек получает одно сообщение с комментарием и сроком
    redone = ok(mcp, "review_task", task_id=task_id, decision="redo", comment=REDO_COMMENT)
    assert redone["state"] == "accepted"
    bot.step()
    notices = starting(bot, QA, "✏️ Заказчик просит доработать: ")
    assert len(notices) == 1 and notices[0].splitlines()[0] == "✏️ Заказчик просит доработать: " + REDO_COMMENT
    assert "⏰ Сдать до " in notices[0]

    # 7. слоты заново: на каждом «Было: …» и «↩️ Оставить как было» (чек-лист — все пункты разом)
    question = bot.last_text(QA)
    assert question.startswith("Шаг 1. Пройдите шаги и отметьте каждый.")
    assert "Было: 2/3 ✅ · ❌ Нажать «Повторить» у первого заказа" in question
    assert has_button(bot, QA, "↩️ Оставить как было")
    bot.press_label(QA, "Оставить как было")
    question = bot.last_text(QA)
    assert question.startswith("Шаг 2. Общий вердикт по фиче?") and "Было: ❌ Нужна доработка" in question
    assert has_button(bot, QA, "↩️ Оставить как было")
    bot.press_label(QA, "Нужна доработка")
    question = bot.last_text(QA)                               # прежних скриншотов не было — «Было» нет
    assert question.startswith("Шаг 3. Приложите скриншоты") and "Было" not in question
    bot.press_label(QA, "Пропустить")
    question = bot.last_text(QA)
    assert question.startswith("Шаг 4. Что не так и как воспроизвести?")
    assert "Было: " + VAGUE in question and has_button(bot, QA, "↩️ Оставить как было")
    bot.send_text(QA, REPRO)
    assert REPRO[:30] in bot.last_text(QA)
    bot.press_label(QA, "Сдать")

    # 8. второй fail с шагом и воспроизведением; второй redo упирается в лимит
    seen = ok(mcp, "get_task", task_id=task_id)
    assert seen["state"] == "submitted" and seen["redo"] == "1/1"
    assert seen["result"]["verdict"] == "fail" and seen["result"]["notes"] == REPRO
    assert seen["result"]["steps"][1] == {"item": STEPS[1], "ok": False}     # «оставить как было» сохранило пункты
    limit = err(mcp, "review_task", task_id=task_id, decision="redo", comment="ещё раз")
    assert limit["error"] == "redo_limit" and limit["details"] == {"redo_count": 1, "redo_limit": 1}
    assert ok(mcp, "get_task", task_id=task_id)["state"] == "submitted"

    # 9. accept → оплата; новая задача с parent_task
    done = ok(mcp, "review_task", task_id=task_id, decision="accept")
    assert done["state"] == "settled" and (done["payout"]["net"], done["payout"]["fee"]) == (27, 3)
    bot.step()
    assert any("+27 ħ" in t for t in bot.texts(QA))
    child = ok(mcp, "human", template=UI_REF, input=UI_INPUT, parent_task=task_id, idempotency_key="t61-ui-2")
    child_id = child["task_id"]
    assert child_id != task_id and child["parent_task"] == task_id and child["state"] == "offered"
    bot.step()
    assert f"🔁 продолжение задания {task_id}" in bot.last_text(QA)
    bot.press_label(QA, "Взять")
    for label in ("✅ Работает", "✅ Работает", "✅ Работает", "Можно мержить", "Пропустить", "Пропустить"):
        bot.press_label(QA, label)                             # пункты, вердикт, скриншоты, комментарий
    assert bot.last_text(QA).startswith("Проверьте ответы:")
    bot.press_label(QA, "Сдать")

    # 10. pass → accept; обе задачи оплачены по одному разу
    seen = ok(mcp, "get_task", task_id=child_id)
    assert seen["state"] == "submitted" and seen["parent_task"] == task_id
    assert seen["result"]["verdict"] == "pass" and all(row["ok"] for row in seen["result"]["steps"])
    done = ok(mcp, "review_task", task_id=child_id, decision="accept")
    assert done["state"] == "settled" and done["payout"]["net"] == 27
    bot.step()
    for tid in (task_id, child_id):
        assert_paid_once(conn, tid, executor=f"executor:tg{QA}", gross=30, net=27)
    assert haatpay.balance(conn, f"executor:tg{QA}") == 54 and haatpay.balance(conn, "fee:haat") == 6
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"] == {"reserved": 0, "spent": 60}
    assert haatpay.audit(conn)["ok"] is True


def test_ui_test_redo_photo_slot_keep_or_reshoot(world, mcp, bot):
    """R75: на фото-слоте доработки — «Было: N фото», «✅ Готово» и «🗑 Переснять»; переснятое заменяет прежнее."""
    cfg, conn = world
    register(bot, QA, "qa", ["dev.qa"])
    task_id = ok(mcp, "human", template=UI_REF, input=UI_INPUT, idempotency_key="t61-ui-photo")["task_id"]
    bot.step()
    bot.send_text(QA, "/tasks")
    bot.press_label(QA, "Взять")
    for label in ("✅ Работает", "✅ Работает", "✅ Работает", "Можно мержить"):
        bot.press_label(QA, label)
    assert bot.last_text(QA).startswith("Шаг 3. Приложите скриншоты")
    bot.send_photo(QA, "shot-1", b"shot-one")
    bot.send_photo(QA, "shot-2", b"shot-two")
    assert has_button(bot, QA, "Готово")
    bot.press_label(QA, "Готово")
    bot.press_label(QA, "Пропустить")                          # комментарий для агента
    bot.press_label(QA, "Сдать")
    first = ok(mcp, "get_task", task_id=task_id, include_photos=True)
    assert first["state"] == "submitted" and len(first["result"]["screenshots"]) == 2
    ok(mcp, "review_task", task_id=task_id, decision="redo", comment="Скриншоты не те, переснимите")
    bot.step()

    bot.press_label(QA, "Оставить как было")                   # пункты
    bot.press_label(QA, "Оставить как было")                   # вердикт
    question = bot.last_text(QA)
    assert question.startswith("Шаг 3. Приложите скриншоты") and "Было: 2 фото" in question and "Фото 2/10" in question
    assert has_button(bot, QA, "✅ Готово") and has_button(bot, QA, "🗑 Переснять")
    counter = bot.adapter.last(QA)["message_id"]
    bot.press_label(QA, "Переснять")
    assert "Фото 2" not in bot.adapter.history(QA, counter)[-1]       # набор обнулён, счётчик поправлен на месте
    bot.send_photo(QA, "shot-3", b"shot-three")
    assert "Фото 1/10" in bot.adapter.history(QA, counter)[-1]
    bot.press_label(QA, "Готово")
    bot.press_label(QA, "Пропустить")
    assert "1 фото" in bot.last_text(QA)
    bot.press_label(QA, "Сдать")

    second, images, is_error = mcp.call("get_task", task_id=task_id, include_photos=True)
    assert not is_error and second["state"] == "submitted"
    assert len(second["result"]["screenshots"]) == 1 and "path" not in second["result"]["screenshots"][0]
    assert [data for data, _ in images] == [b"shot-three"]


# ---------------------------------------------------------------------------------------------- №4

def start_review(bot, conn):
    """@andrey и @other — оба с навыком dev.review (обычные исполнители, не диспетчеры)."""
    register(bot, ANDREY, "andrey", ["dev.review"])
    register(bot, OTHER, "other", ["dev.review"])


def test_review_merge_routed(world, mcp, bot):
    """№4: адресовано @andrey (с dev.review), другому исполнителю с dev.review не видно → merged → «не ссылка»
    отклонена → ссылка принята → в result только decision и merge_url."""
    cfg, conn = world
    start_review(bot, conn)
    created = ok(mcp, "human", template=REVIEW_REF, input=REVIEW_INPUT, route_to="@andrey", idempotency_key="t61-rv-1")
    task_id = created["task_id"]
    assert created["state"] == "offered" and created["terms"]["offered_to"] == "@andrey"
    bot.step()

    # адресату — предложение «лично вам»; другому с тем же навыком и диспетчеру — ничего
    offer = bot.last_text(ANDREY)
    assert offer.startswith("🧭 Повтор заказа из истории") and "📌 Предложено лично вам" in offer
    assert has_button(bot, ANDREY, "Взять")
    for chat in (OTHER, DISP):
        assert not any("Повтор заказа" in t for t in bot.texts(chat))
    bot.send_text(OTHER, "/tasks")
    assert bot.last_text(OTHER) == "Сейчас заданий нет. Пришлю, когда появятся"
    bot.press(OTHER, f"take:{task_id}")                       # нажал бы по чужой кнопке — задание не его
    assert bot.last_text(OTHER) == "Это задание вам недоступно"
    row = conn.execute("SELECT state, executor_id FROM task WHERE id = ?", (task_id,)).fetchone()
    assert (row["state"], row["executor_id"]) == ("offered", None)

    # адресат берёт: решение «Смержил» → не ссылка отклонена → ссылка принята
    bot.press_label(ANDREY, "Взять")
    row = conn.execute("SELECT state, executor_id FROM task WHERE id = ?", (task_id,)).fetchone()
    assert (row["state"], row["executor_id"]) == ("accepted", f"tg{ANDREY}")
    assert bot.last_text(ANDREY).startswith("Шаг 1. Ваше решение по MR?")
    bot.press_label(ANDREY, "Смержил")
    assert bot.last_text(ANDREY).startswith("Шаг 2. Пришлите ссылку")
    bot.send_text(ANDREY, "не ссылка")
    assert bot.last_text(ANDREY) == "Нужна ссылка, начинающаяся с http:// или https://"
    assert not any(t.startswith("Проверьте ответы:") for t in bot.texts(ANDREY))
    bot.send_text(ANDREY, MERGE_URL)
    assert bot.last_text(ANDREY).startswith("Проверьте ответы:") and MERGE_URL in bot.last_text(ANDREY)
    bot.press_label(ANDREY, "Сдать")

    # агент: в результате только decision и merge_url
    seen = ok(mcp, "get_task", task_id=task_id)
    assert seen["state"] == "submitted"
    assert seen["result"] == {"decision": "merged", "merge_url": MERGE_URL}
    done = ok(mcp, "review_task", task_id=task_id, decision="accept")
    assert done["state"] == "settled" and (done["payout"]["net"], done["payout"]["fee"]) == (18, 2)
    bot.step()
    assert any("+18 ħ" in t for t in bot.texts(ANDREY))
    assert_paid_once(conn, task_id, executor=f"executor:tg{ANDREY}", gross=20, net=18)
    assert haatpay.audit(conn)["ok"] is True


def test_review_merge_changes_then_new_task(world, mcp, bot):
    """№4 отдельно: changes → accept → новая задача с parent_task; у исполнителя пометка «🔁 продолжение задания»."""
    cfg, conn = world
    start_review(bot, conn)
    task_id = ok(mcp, "human", template=REVIEW_REF, input=REVIEW_INPUT, route_to="@andrey",
                 idempotency_key="t61-rv-2")["task_id"]
    bot.step()
    bot.press_label(ANDREY, "Взять")
    bot.press_label(ANDREY, "Нужны правки")
    assert bot.last_text(ANDREY).startswith("Шаг 2. Что поправить?")
    comments = "Нужен тест на пустую корзину, миграцию сделать обратимой"
    bot.send_text(ANDREY, "мало")                              # короче 20 символов
    assert not any(t.startswith("Проверьте ответы:") for t in bot.texts(ANDREY))
    bot.send_text(ANDREY, comments)
    assert bot.last_text(ANDREY).startswith("Проверьте ответы:")
    bot.press_label(ANDREY, "Сдать")

    seen = ok(mcp, "get_task", task_id=task_id)
    assert seen["state"] == "submitted"
    assert seen["result"] == {"decision": "changes", "comments": comments}
    assert err(mcp, "review_task", task_id=task_id, decision="redo", comment="ещё раз")["error"] == "redo_limit"
    assert ok(mcp, "review_task", task_id=task_id, decision="accept")["state"] == "settled"
    bot.step()

    child = ok(mcp, "human", template=REVIEW_REF, input=REVIEW_INPUT, route_to="@andrey", parent_task=task_id,
               idempotency_key="t61-rv-3")
    assert child["task_id"] != task_id and child["parent_task"] == task_id and child["state"] == "offered"
    bot.step()
    offer = bot.last_text(ANDREY)
    assert offer.startswith("🧭 Повтор заказа из истории") and f"🔁 продолжение задания {task_id}" in offer
    assert "📌 Предложено лично вам" in offer and has_button(bot, ANDREY, "Взять")
    assert not any("продолжение задания" in t for t in bot.texts(OTHER))
    assert_paid_once(conn, task_id, executor=f"executor:tg{ANDREY}", gross=20, net=18)
    assert haatpay.audit(conn)["ok"] is True
