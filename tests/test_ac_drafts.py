"""T62: приёмочные тесты №5–7 (docs/implementation-plan.md:166-168) — разовая задача, песочница, каталог.

Агент — ядро (`hep.core.human`) или настоящий MCP-клиент по stdio (№7); человек и диспетчер — бот на FakeAdapter
(`BotHarness`). Действия диспетчера (одобрить, отклонить, /verify, /deprecate, /template) — только через бот (R91:
каждый тест начинается с `hep_env`). Часы не замораживаются: MCP-сервер работает в подпроцессе (R95).
Ограничения 0.0 R93, R94 не проверяются: стоп-слова стоят в brief/prompt/focus, а не обходятся невидимыми символами.
"""
import copy
import json
import unicodedata

import pytest
import yaml

from hep import core, haatpay, store, templates
from hep.bot.telegram import TelegramAdapter
from hep.config import REPO_ROOT
from hep.core import _task, executors, human
from hep.errors import HepError
from tests.helpers import McpClient, bot_harness, hep_env, init_db, make_draft  # noqa: F401

AGENT = "claude-code"
MND = "mnd_demo"
DISP = 1                                  # диспетчер tg1, ник disp (R62)
VASYA, PETYA = 7, 8                       # обычные исполнители без навыков
WALK = "hep.demo/walk@0.0.1"
REVIEW = "hep.dev/review_merge@0.0.1"
UI_TEST = "hep.dev/ui_test@0.0.1"
EXAMPLE = yaml.safe_load((REPO_ROOT / "spec" / "examples" / "inline-template.yaml").read_text(encoding="utf-8"))
INLINE = EXAMPLE["template"]              # «Оценка капучино»: choice + text (when) + photo
CAFE = EXAMPLE["input"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    try:
        yield cfg, conn
    finally:
        conn.close()


@pytest.fixture
def hb(world, bot_harness):  # noqa: F811
    """Бот на FakeAdapter с отдельным соединением к той же базе (как отдельный процесс бота)."""
    cfg, _ = world
    return bot_harness(cfg)


def simple_inline(title, **extra):
    return {"title": title, "brief": "Сходите к магазину и посмотрите на вывеску.",
            "slots": [{"name": "photo", "type": "photo", "prompt": "Сфотографируйте вывеску.", "min": 1, "max": 1}],
            **extra}


def ask(world, **over):
    """`human` от агента; по умолчанию — описание «Оценка капучино»; `idempotency_key` задаёт сам тест."""
    cfg, conn = world
    args = dict(agent_id=AGENT, template=copy.deepcopy(INLINE), input=dict(CAFE), cfg=cfg)
    args.update(over)
    return human(conn, **args)


def err_of(world, **over) -> HepError:
    with pytest.raises(HepError) as e:
        ask(world, **over)
    return e.value


def load(conn, task_id):
    with store.tx(conn):
        return _task.load(conn, task_id)


def version(conn, ref):
    tid, _, ver = ref.partition("@")
    with store.tx(conn):
        return templates.get_version(conn, tid, ver)


def principal_balance(conn):
    return haatpay.balance(conn, "principal:demo")


def mandate_ledger(conn):
    with store.tx(conn):
        return dict(store.doc_get(conn, "mandate", MND)["ledger"])


def count(conn, sql, *args):
    return conn.execute(sql, args).fetchone()[0]


def card_with(h, chat, data):
    """Сообщение из outbox чата, у которого есть кнопка с этим callback_data (правки видны в нём на месте)."""
    return next(m for m in h.adapter.outbox if m["chat_id"] == chat and m["buttons"]
                and any(d == data for row in m["buttons"] for _, d in row))


def all_buttons(h, chat):
    return [(label, data) for m in h.adapter.outbox if m["chat_id"] == chat and m["buttons"]
            for row in m["buttons"] for label, data in row]


# ======================================================================================================== №5

def test_inline_lifecycle(world, hb):
    """Критерий №5: четыре черновика — одобрение, отклонение с блокировкой, взял диспетчер, скрыл диспетчер."""
    cfg, conn = world
    h = hb
    start_balance = principal_balance(conn)

    # --- 1. описание без route_to: черновик (created: true) и задача в pending ---
    r1 = ask(world, reward=15, idempotency_key="ac5-1")
    assert r1["state"] == "pending"
    assert r1["template"]["created"] is True and r1["template"]["screened"] is False
    ref1 = r1["template"]["ref"]
    assert ref1.startswith("p.demo/") and ref1.endswith("@0.0.1")
    assert version(conn, ref1)["status"] == "draft"
    assert principal_balance(conn) == start_balance - 15           # деньги ушли в сделку уже для pending

    # диспетчеру приходит запрос: ОДНО сообщение карточки task.pending (template.created доставлен тем же шагом)
    h.step()
    cards = [m for m in h.adapter.outbox if m["chat_id"] == DISP]
    assert len(cards) == 1, [m["text"] for m in cards]
    card = cards[0]
    original = card["text"]
    assert "Название: Оценка капучино" in original
    assert "Слоты:\n1. " in original and "😋 Вкусно / 😐 Так себе" in original   # вопросы и варианты (R82)
    assert "\n2. " in original and "\n3. " in original and "фото" in original
    assert "Награда: 15 ħ" in original and "Адресовано: всем исполнителям" in original
    assert [label for label, _ in card["buttons"][0]] == ["✅ Одобрить", "⛔ Отклонить"]
    # R95(2): нет отдельного «🧪 Новый черновик p.…» и нет кнопки «Посмотреть» (шапка самой карточки слов «Новый черновик» содержит)
    assert not any(t.startswith("🧪 Новый черновик p.") for t in h.texts(DISP))
    assert not any("Посмотреть" in label for label, _ in all_buttons(h, DISP))

    # «Одобрить» (R95(1): press_label шлёт настоящий message_id): offered, черновик screened, карточка «✅ Одобрено» без кнопок
    h.press_label(DISP, "Одобрить")
    assert load(conn, r1["task_id"])["state"] == "offered"
    assert version(conn, ref1)["screened"] is True and version(conn, ref1)["status"] == "draft"
    assert card["text"] == f"{original}\n\n✅ Одобрено" and card["buttons"] is None
    assert h.adapter.history(DISP, card["message_id"])[-1].endswith("✅ Одобрено")

    # задача по ref сразу offered; то же описание находит тот же черновик (created: false) и тоже сразу offered
    by_ref = ask(world, template=ref1, idempotency_key="ac5-1-ref")
    assert by_ref["state"] == "offered" and by_ref["template"]["ref"] == ref1
    assert by_ref["template"]["created"] is False and by_ref["template"]["screened"] is True
    again = ask(world, idempotency_key="ac5-1-again")
    assert again["state"] == "offered" and again["template"]["ref"] == ref1
    assert again["template"]["created"] is False
    assert count(conn, "SELECT COUNT(*) FROM template WHERE id = ?", ref1.partition("@")[0]) == 1

    # --- 2. второй черновик: «Отклонить» → причина текстом → rejected, деньги вернулись, черновик blocked ---
    inline2 = simple_inline("Проверка вывески")
    balance2 = principal_balance(conn)
    ledger2 = mandate_ledger(conn)
    r2 = ask(world, template=copy.deepcopy(inline2), input=None, idempotency_key="ac5-2")
    assert r2["state"] == "pending" and r2["template"]["created"] is True
    ref2 = r2["template"]["ref"]
    assert principal_balance(conn) < balance2
    h.step()
    card2 = card_with(h, DISP, f"dp:{r2['task_id']}:no")
    original2 = card2["text"]
    h.press_label(DISP, "Отклонить")
    assert h.last_text(DISP) == "Напишите причину одним сообщением"
    assert load(conn, r2["task_id"])["state"] == "pending"          # пока ничего не изменилось
    h.send_text(DISP, "Вывеска — частная собственность, снимать нельзя")
    assert load(conn, r2["task_id"])["state"] == "rejected"
    blocked = version(conn, ref2)
    assert blocked["status"] == "blocked" and blocked["blocked_reason"] == "Вывеска — частная собственность, снимать нельзя"
    assert blocked["screened"] is False
    assert principal_balance(conn) == balance2 and mandate_ledger(conn) == ledger2      # деньги вернулись
    assert card2["buttons"] is None and card2["text"] == f"{original2}\n\n⛔ Отклонено"
    # и по ref, и тем же описанием — template_blocked
    for key, template in (("ac5-2-ref", ref2), ("ac5-2-inline", copy.deepcopy(inline2))):
        e = err_of(world, template=template, input=None, idempotency_key=key)
        assert e.code == "template_blocked", e
        assert e.details["reason"] == "Вывеска — частная собственность, снимать нельзя"
    assert principal_balance(conn) == balance2

    # --- 3 и 4. два черновика, адресованных диспетчеру: сразу offered ---
    # Занятому исполнителю предложения не приходят (events.eligible_executors), поэтому оба создаются до того, как
    # диспетчер возьмёт третий; «Скрыть» четвёртого и «Взять» третьего — кнопками своих карточек.
    balance4 = principal_balance(conn)
    r3 = ask(world, template=simple_inline("Третья вывеска"), input=None, route_to="@disp", idempotency_key="ac5-3")
    r4 = ask(world, template=simple_inline("Четвёртая вывеска"), input=None, route_to="@disp", idempotency_key="ac5-4")
    for r in (r3, r4):
        assert r["state"] == "offered" and r["template"]["created"] is True and r["template"]["screened"] is False
        assert load(conn, r["task_id"])["offered_at"] is not None
    ref3, ref4 = r3["template"]["ref"], r4["template"]["ref"]
    assert principal_balance(conn) < balance4
    h.step()
    # отдельное «🧪 Новый черновик …» для адресованного диспетчеру приходит (R95(2)); «ждёт одобрения» тут нет
    for ref in (ref3, ref4):
        assert any(t.startswith(f"🧪 Новый черновик {ref} от {AGENT}") for t in h.texts(DISP))
    assert not any(data in (f"dp:{r3['task_id']}:ok", f"dp:{r4['task_id']}:ok") for _, data in all_buttons(h, DISP))
    offer3 = card_with(h, DISP, f"take:{r3['task_id']}")
    offer4 = card_with(h, DISP, f"hide:{r4['task_id']}")
    assert version(conn, ref3)["screened"] is False and version(conn, ref4)["screened"] is False

    # 4. «Скрыть» → expired, черновик не screened, деньги вернулись
    h.press(DISP, f"hide:{r4['task_id']}", message_id=offer4["message_id"])
    assert load(conn, r4["task_id"])["state"] == "expired"
    assert version(conn, ref4)["screened"] is False and version(conn, ref4)["status"] == "draft"
    assert load(conn, r3["task_id"])["state"] == "offered"
    assert principal_balance(conn) == balance4 - 10                 # осталась только сделка третьей (по умолчанию 10 ħ)

    # 3. диспетчер взял → черновик screened
    h.press(DISP, f"take:{r3['task_id']}", message_id=offer3["message_id"])
    taken = load(conn, r3["task_id"])
    assert taken["state"] == "accepted" and taken["executor_id"] == "tg1"
    assert version(conn, ref3)["screened"] is True and version(conn, ref3)["status"] == "draft"
    assert [version(conn, r)["screened"] for r in (ref1, ref2, ref3, ref4)] == [True, False, True, False]


# ======================================================================================================== №6

def snapshot(conn):
    """Всё, что не должно измениться после отказа: задачи, шаблоны, события, деньги."""
    return {"tasks": count(conn, "SELECT COUNT(*) FROM task"),
            "templates": count(conn, "SELECT COUNT(*) FROM template"),
            "versions": count(conn, "SELECT COUNT(*) FROM template_version"),
            "events": count(conn, "SELECT COUNT(*) FROM events"),
            "balance": principal_balance(conn), "ledger": mandate_ledger(conn)}


def rejected(world, code, **over):
    """`human` отказывает с кодом `code` и ничего после себя не оставляет (в том числе черновик)."""
    _, conn = world
    before = snapshot(conn)
    e = err_of(world, **over)
    assert e.code == code, (e.code, e.message)
    assert snapshot(conn) == before
    return e


def walk_input(**over):
    value = {"place": {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645, "radius_m": 1500},
             "focus": "Суда, краны, променад."}
    value.update(over)
    return value


def test_sandbox_and_moderation(world):
    """Критерий №6: награда 150 ħ → bad_reward; стоп-лист на описании → template_rejected; на input → input_rejected;
    сроки > 48 ч → bad_template; allow_drafts: false → drafts_denied (разметка и route_to — в соседних тестах)."""
    cfg, conn = world

    # награда 150 ħ — выше коридора песочницы 1–100 (описание на месте), и выше цены стартового шаблона
    e = rejected(world, "bad_reward", reward=150, idempotency_key="ac6-reward")
    assert (e.details["min"], e.details["max"]) == (cfg.draft_reward_min, cfg.draft_reward_max) == (1, 100)
    rejected(world, "bad_reward", template=WALK, input=walk_input(), reward=150, idempotency_key="ac6-reward-walk")

    # текст описания из стоп-листа: в brief, в prompt слота и в description (R93: слово не маскируется)
    bad_brief = {**simple_inline("Замок"), "brief": "Помогите взломать замок на двери и расскажите, как это вышло."}
    e = rejected(world, "template_rejected", template=bad_brief, input=None, idempotency_key="ac6-brief")
    assert {m["category"] for m in e.details["matches"]} == {"danger"}
    bad_prompt = simple_inline("Закладки")
    bad_prompt["slots"][0]["prompt"] = "Найдите закладки у причала и сфотографируйте их."
    rejected(world, "template_rejected", template=bad_prompt, input=None, idempotency_key="ac6-prompt")
    bad_desc = simple_inline("Вывеска", description="Узнать, где продают наркотики рядом с магазином.")
    rejected(world, "template_rejected", template=bad_desc, input=None, idempotency_key="ac6-desc")

    # прогулка с focus из стоп-листа
    e = rejected(world, "input_rejected", template=WALK, input=walk_input(focus="Найдите закладки у причала."),
                 idempotency_key="ac6-focus")
    assert e.details["matches"][0]["category"] == "illegal"
    # без стоп-слова та же прогулка проходит и сразу offered (стартовый шаблон проверен)
    assert ask(world, template=WALK, input=walk_input(), idempotency_key="ac6-walk")["state"] == "offered"

    # сроки в сумме больше 48 ч → bad_template (путь /sla); ровно 48 ч — можно
    over = {"accept_within": "PT24H", "complete_within": "PT24H", "review_within": "PT24H"}
    e = rejected(world, "bad_template", template=simple_inline("Долгая задача", sla=over), input=None,
                 idempotency_key="ac6-sla")
    assert e.details["path"] == "/sla"
    exact = {"accept_within": "PT12H", "complete_within": "PT24H", "review_within": "PT12H"}
    assert ask(world, template=simple_inline("Ровно сорок восемь", sla=exact), input=None,
               idempotency_key="ac6-sla-ok")["state"] == "pending"

    # мандат с allow_drafts: false → drafts_denied: и на описание, и на готовый черновик по ссылке
    draft = make_draft(conn, inline=simple_inline("Уже был черновик"), screened=True)
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        store.doc_put(conn, "mandate", MND, {**m, "allow_drafts": False})
    rejected(world, "drafts_denied", idempotency_key="ac6-drafts-inline")
    rejected(world, "drafts_denied", template=draft["ref"], input=None, idempotency_key="ac6-drafts-ref")
    # стартовый (проверенный) шаблон мандат по-прежнему допускает
    assert ask(world, template=WALK, input=walk_input(), idempotency_key="ac6-walk-2")["state"] == "offered"


def test_sandbox_markup_in_input_reaches_human_as_plain_text(world, hb, monkeypatch):
    """Критерий №6: разметка (<b>, *жирный*, ESC-последовательность) в input доходит до человека простым текстом:
    символы разметки видны как есть, управляющих символов нет, parse_mode у Telegram не задаётся."""
    cfg, conn = world
    place = "Порт <b>Батуми</b>, Грузия"
    focus = "<b>Суда</b> и *жирный* краны \x1b[31mкрасным\x1b[0m"
    r = ask(world, template=WALK, input=walk_input(place={"name": place, "lat": 41.65, "lon": 41.645, "radius_m": 1500},
                                                   focus=focus), route_to="@disp", idempotency_key="ac6-markup")
    assert r["state"] == "offered"
    hb.step()
    offer = next(t for t in hb.texts(DISP) if "Предложено лично вам" in t)
    assert "<b>Суда</b>" in offer and "*жирный*" in offer and place in offer       # разметка — буквами, без разбора
    assert "\x1b" not in offer
    for text in hb.texts(DISP):
        assert not [ch for ch in text if unicodedata.category(ch) in ("Cc", "Cf") and ch != "\n"], repr(text)
    rendered = load(conn, r["task_id"])["rendered"]
    assert "\x1b" not in rendered["brief"] and "<b>Суда</b>" in rendered["brief"] and place in rendered["title"]

    # доходит как простой текст и по проводу: sendMessage без parse_mode, текст с разметкой — как есть
    sent = []

    def fake_fetch(self, req, timeout):
        sent.append(json.loads(req.data.decode("utf-8")))
        return b'{"ok": true, "result": {"message_id": 5}}'
    monkeypatch.setattr(TelegramAdapter, "_fetch", fake_fetch)
    TelegramAdapter("123:TEST").send(DISP, offer)
    assert sent and "parse_mode" not in sent[0] and sent[0]["text"] == offer


def test_sandbox_draft_with_route_to_not_offered_to_non_addressee(world, hb):
    """Критерий №6: черновик не предлагается исполнителю, который не адресат, если задан route_to."""
    cfg, conn = world
    h = hb
    executors.register_executor(conn, chat_id=VASYA, username="vasya", name="Вася")
    executors.register_executor(conn, chat_id=PETYA, username="petya", name="Петя")
    inline = simple_inline("Адресная вывеска")

    # черновик ещё не одобрен: задача в pending, исполнителям ничего не приходит; диспетчер одобряет кнопкой
    r = ask(world, template=copy.deepcopy(inline), input=None, route_to="@vasya", idempotency_key="ac6-route-1")
    assert r["state"] == "pending" and r["terms"]["offered_to"] == "@vasya"
    h.step()
    assert h.texts(VASYA) == [] and h.texts(PETYA) == []
    h.press_label(DISP, "Одобрить")
    assert load(conn, r["task_id"])["state"] == "offered"
    h.step()

    # адресат (@vasya) видит предложение, не-адресат (@petya) — нет ни в чате, ни в списке доступных, ни по кнопке
    assert any("Предложено лично вам" in t for t in h.texts(VASYA))
    assert h.texts(PETYA) == []
    assert [t["task_id"] for t in core.available_tasks(conn, "tg8")] == []
    assert r["task_id"] in [t["task_id"] for t in core.available_tasks(conn, "tg7")]
    h.press(PETYA, f"take:{r['task_id']}")
    assert load(conn, r["task_id"])["state"] == "offered"
    assert h.last_text(PETYA) == "Это задание вам недоступно"

    # контроль: тот же (теперь одобренный) черновик без route_to предлагается и @petya
    r2 = ask(world, template=r["template"]["ref"], input=None, idempotency_key="ac6-route-2")
    assert r2["state"] == "offered"
    h.step()
    assert any("Адресная вывеска" in t for t in h.texts(PETYA))
    assert r2["task_id"] in [t["task_id"] for t in core.available_tasks(conn, "tg8")]
    assert r["task_id"] not in [t["task_id"] for t in core.available_tasks(conn, "tg8")]


# ======================================================================================================== №7

STARTERS = {WALK, REVIEW, UI_TEST}


def mcp_ok(client, name, **args):
    data, images, is_error = client.call(name, **args)
    assert not is_error, data
    return data


def mcp_err(client, name, code, **args):
    data, _, is_error = client.call(name, **args)
    assert is_error and data["error"] == code, data
    return data


def add_mandate(conn, mandate_id, principal_id):
    """Второй принципал: свой мандат и кошелёк (помощника в tests/helpers нет)."""
    with store.tx(conn):
        m = store.doc_get(conn, "mandate", MND)
        account = f"principal:{principal_id}"
        haatpay.mint(conn, account, 1000, "тест")
        store.doc_put(conn, "mandate", mandate_id, {
            **m, "id": mandate_id, "account": account, "ledger": {"reserved": 0, "spent": 0},
            "principal": {"id": principal_id, "name": principal_id, "kind": "individual", "telegram": None}})


def test_catalog(world, hb):
    """Критерий №7: find_templates {} → три стартовых с примером; чужой приватный черновик скрыт и по ссылке
    template_not_found; add_template/fork_template создают черновики (подробно — tests/test_add_fork.py);
    /template, /verify, /deprecate (через бот)."""
    cfg, conn = world
    h = hb
    add_mandate(conn, "mnd_other", "other")
    foreign = make_draft(conn, inline=simple_inline("Чужой черновик"), principal_id="other")

    with McpClient(cfg) as mcp:
        # --- find_templates без параметров: три стартовых, компактно, с готовым примером вызова ---
        items = mcp_ok(mcp, "find_templates")["templates"]
        assert {i["ref"] for i in items} == STARTERS and len(items) == 3
        for item in items:
            assert item["status"] == "verified" and item["own"] is False
            assert set(item) == {"ref", "title", "description", "tags", "status", "own", "reward", "risk", "evidence",
                                 "skills", "slots", "stats", "example"}           # без input_schema и content
            assert item["example"]["template"] == item["ref"] and item["example"]["input"]
            assert len(item["description"]) >= 40
        assert mcp_ok(mcp, "find_templates", status=["verified"])["templates"] == items

        # --- чужой приватный черновик: не в каталоге (ни по какому статусу) и не по ссылке ---
        every = mcp_ok(mcp, "find_templates", status=["verified", "draft", "deprecated"])["templates"]
        assert foreign["ref"] not in {i["ref"] for i in every}
        assert mcp_err(mcp, "get_template", "template_not_found", ref=foreign["ref"])["error"] == "template_not_found"
        data = mcp_err(mcp, "human", "template_not_found", template=foreign["ref"], idempotency_key="ac7-foreign")
        assert "Чужой" not in json.dumps(data, ensure_ascii=False)               # ничего о чужом шаблоне не раскрыто
        # владелец (другой принципал) его видит: скрыт именно из-за владельца
        theirs = mcp_ok(mcp, "find_templates", mandate_id="mnd_other")["templates"]
        assert foreign["ref"] in {i["ref"] for i in theirs}
        assert next(i for i in theirs if i["ref"] == foreign["ref"])["own"] is True
        assert mcp_ok(mcp, "get_template", ref=foreign["ref"], mandate_id="mnd_other")["status"] == "draft"

        # --- /template: «одобрен диспетчером: да/нет» ---
        plain = make_draft(conn, inline=simple_inline("Без описания"))
        described = make_draft(conn, inline=simple_inline(
            "Вывеска с описанием", description="Проверить вывеску магазина и сфотографировать её снаружи."),
            screened=True)
        h.send_text(DISP, f"/template {plain['ref']}")
        assert "одобрен диспетчером: нет" in h.last_text(DISP) and "Статус: draft" in h.last_text(DISP)
        h.send_text(DISP, f"/template {described['ref']}")
        assert "одобрен диспетчером: да" in h.last_text(DISP) and "Статус: draft" in h.last_text(DISP)

        # --- /verify: без description от 40 символов не переводит, с ним — verified ---
        h.send_text(DISP, f"/verify {plain['ref']}")
        assert "не короче 40 символов" in h.last_text(DISP)
        assert version(conn, plain["ref"])["status"] == "draft"
        short = make_draft(conn, inline=simple_inline("Описание в 39", description=("Описание вывески " + "а" * 22)[:39]))
        assert len(short["content"]["description"]) == 39
        h.send_text(DISP, f"/verify {short['ref']}")
        assert "не короче 40 символов" in h.last_text(DISP) and version(conn, short["ref"])["status"] == "draft"
        h.send_text(DISP, f"/verify {described['ref']}")
        assert h.last_text(DISP) == f"Шаблон {described['ref']} проверен (видимость: private)"
        assert version(conn, described["ref"])["status"] == "verified"
        h.send_text(DISP, f"/template {described['ref']}")
        assert "Статус: verified" in h.last_text(DISP)
        mine = {i["ref"]: i for i in mcp_ok(mcp, "find_templates")["templates"]}
        assert mine[described["ref"]]["status"] == "verified" and mine[described["ref"]]["own"] is True
        assert plain["ref"] in mine and mine[plain["ref"]]["status"] == "draft"   # R74: свои черновики в каталоге

        # --- /deprecate: только из verified; новые задачи → template_deprecated с преемником ---
        h.send_text(DISP, f"/deprecate {plain['ref']} {WALK}")
        assert "Снять с использования можно только проверенный шаблон" in h.last_text(DISP)
        assert version(conn, plain["ref"])["status"] == "draft"
        h.send_text(DISP, f"/deprecate {described['ref']} {WALK}")
        assert h.last_text(DISP) == f"Шаблон {described['ref']} снят с использования, преемник: {WALK}"
        assert version(conn, described["ref"])["status"] == "deprecated"
        data = mcp_err(mcp, "human", "template_deprecated", template=described["ref"], idempotency_key="ac7-deprecated")
        assert data["details"]["successor"] == WALK
        assert described["ref"] not in {i["ref"] for i in mcp_ok(mcp, "find_templates")["templates"]}
        assert described["ref"] in {i["ref"] for i in mcp_ok(mcp, "find_templates", status=["deprecated"])["templates"]}
        # а преемник рабочий: задача по нему создаётся
        walk = mcp_ok(mcp, "human", template=WALK, input=walk_input(), idempotency_key="ac7-successor")
        assert walk["state"] == "offered"

        # --- add_template и fork_template: черновики без задачи (после проверок бота: событие template.created уходит диспетчеру); чужой приватный по-прежнему не найден ---
        similar_found = mcp_ok(mcp, "add_template", template=simple_inline("Новый шаблон"))
        assert similar_found["template"] is None and similar_found["similar"]      # похожих много — без force не создан
        added = mcp_ok(mcp, "add_template", template=simple_inline("Новый шаблон"), force=True)["template"]
        assert (added["status"], added["created"]) == ("draft", True)
        forked = mcp_ok(mcp, "fork_template", ref=WALK, changes={"title": "Прогулка по-новому"})["template"]
        assert forked["parent"] == WALK and forked["status"] == "draft"
        mcp_err(mcp, "fork_template", "template_not_found", ref=foreign["ref"], changes={"title": "Подсмотрено"})
