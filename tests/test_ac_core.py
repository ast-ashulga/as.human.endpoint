"""T63: приёмочные тесты критериев №8, №9, №13 (docs/implementation-plan.md:169-170, :174).

№8 — идемпотентность и порядок проверок; №9 — отмена и сроки (деньги возвращены); №13 — ошибки мандата.
Сценарии идут через публичное ядро (`hep.core`) и бота на `FakeAdapter`, сроки — на замороженных часах
(`clock.advance`). Каждый тест вызывает `hep_env` (R91). Тайминги прогулки от создания t0: `accept_by` +24 ч,
`complete_by` +12 ч от взятия, `work_by` +36 ч, `deadline_at` +48 ч. Код продукта не меняется.
"""
from datetime import timedelta

import pytest

from hep import clock, core, haatpay, store, templates
from hep.core import _task, executors
from hep.errors import HepError
from tests.helpers import bot_harness, hep_env, init_db, make_draft  # noqa: F401  (bot_harness — фикстура)

AGENT = "claude-code"
MND = "mnd_demo"
PRINCIPAL = "principal:demo"
START_BALANCE = 10000
WALK = "hep.demo/walk@0.0.1"
REVIEW = "hep.dev/review_merge@0.0.1"
WALK_INPUT = {"place": {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645, "radius_m": 1500},
              "focus": "Суда, краны, променад."}
WALK_TITLE = "Прогулка: Порт Батуми, Грузия"
WALK_SLA = {"accept_within": "PT24H", "complete_within": "PT12H", "review_within": "PT12H"}
SHORT_SLA = {"accept_within": "PT2H", "complete_within": "PT1H", "review_within": "PT1H"}
NOTE = {"note": "Вижу улицу и людей."}
H = timedelta(hours=1)


# ---------------------------------------------------------------------------------------------- база

@pytest.fixture
def env(tmp_path, monkeypatch, frozen_clock):
    """База с демо-мандатом (10 000 ħ), исполнители tg2–tg4 без навыков, окружение теста — из cfg (R91)."""
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    for chat in (2, 3, 4):
        executors.register_executor(conn, chat_id=chat, username=f"u{chat}", name=f"Исполнитель {chat}")
    try:
        yield cfg, conn
    finally:
        conn.close()


def human(cfg, conn, template=WALK, input=None, mandate_id=MND, **kw):
    """Создать задачу; по умолчанию — прогулка с вводом WALK_INPUT, у остальных шаблонов-черновиков ввода нет."""
    if input is None:
        input = WALK_INPUT if template == WALK else {}
    return core.human(conn, agent_id=AGENT, template=template, input=input, mandate_id=mandate_id, cfg=cfg, **kw)


def view(conn, tid, mandate_id=MND):
    return core.get_task(conn, agent_id=AGENT, task_id=tid, mandate_id=mandate_id)


def load(conn, tid):
    with store.tx(conn):
        return _task.load(conn, tid)


def balance(conn, account=PRINCIPAL):
    return haatpay.balance(conn, account)


def ledger(conn, mandate_id=MND):
    return store.doc_get(conn, "mandate", mandate_id)["ledger"]


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def events_of(conn, tid, kind):
    rows = conn.execute("SELECT id, data FROM events WHERE task_id = ? AND kind = ? ORDER BY id", (tid, kind))
    return [{"id": r["id"], "data": store.loads(r["data"])} for r in rows]


def code_of(excinfo):
    return excinfo.value.code


def text_draft(conn, sla=WALK_SLA):
    """Проверенный (screened) приватный черновик с одним текстовым слотом: настоящая сдача без фото и геопозиции.
    Награда по коридору песочницы — 10 ħ; без навыков, предлагается всем."""
    return make_draft(conn, screened=True, inline={
        "title": "Короткая проверка", "brief": "Посмотрите вокруг и напишите пару слов.",
        "slots": [{"name": "note", "type": "text", "prompt": "Что вы видите?", "min_len": 5}],
        "sla": sla})["ref"]


def put_mandate(conn, mandate_id, *, funds=1000, **over):
    """Мандат с малыми лимитами и своим кошельком `principal:<id>` (R95(8): помощника нет): документ и `mint` в одной
    транзакции. По умолчанию черновики запрещены, шаблоны — любые, агент — любой."""
    account = over.pop("account", f"principal:{mandate_id}")
    doc = {"id": mandate_id, "principal": {"id": "demo", "name": "Демо", "kind": "individual", "telegram": None},
           "account": account, "agent": "*", "templates": ["*"], "allow_drafts": False,
           "limits": {"per_task": 500, "total": 5000}, "valid_until": "2027-12-31T23:59:59+00:00",
           "status": "active", "ledger": {"reserved": 0, "spent": 0}}
    doc.update(over)
    with store.tx(conn):
        store.doc_put(conn, "mandate", mandate_id, doc)
        if funds:
            haatpay.mint(conn, account, funds, f"тест: кошелёк {mandate_id}")
    return doc


def assert_refunded(conn, tid, reward, *, before=START_BALANCE):
    """Деньги возвращены (критерий №9): принципал на прежнем балансе, резерв и потрачено по нулям, сделка закрыта
    ровно двумя проводками (+награда −награда), исполнителям и комиссии ничего, книга сходится."""
    task = load(conn, tid)
    assert task["state"] in ("cancelled", "expired")
    assert balance(conn) == before
    assert ledger(conn) == {"reserved": 0, "spent": 0}
    deal = haatpay.get_deal(conn, task["deal_id"])
    assert deal["status"] == "closed" and deal["balance"]["value"] == 0
    legs = [r["amount"] for r in conn.execute(
        "SELECT amount FROM entries WHERE account = ? ORDER BY id", (f"deal:{task['deal_id']}",))]
    assert legs == [reward, -reward]
    assert task["extra"]["refund"]["amount"] == reward
    assert balance(conn, haatpay.FEE_ACCOUNT) == 0
    assert all(balance(conn, f"executor:tg{chat}") == 0 for chat in (1, 2, 3, 4))
    audit = haatpay.audit(conn)
    assert audit["ok"], audit


def assert_reserved(conn, reward, *, before=START_BALANCE):
    """Пока задача открыта, награда лежит в сделке: списана с кошелька и числится в резерве мандата."""
    assert balance(conn) == before - reward
    assert ledger(conn) == {"reserved": reward, "spent": 0}


# ------------------------------------------------------------------------------ сценарии закрытия (№9)
# Каждый возвращает (task_id, награда) закрытой задачи; общие для отдельных тестов и test_money_returned.

def scenario_cancelled(cfg, conn):
    tid = human(cfg, conn)["task_id"]
    assert_reserved(conn, 100)
    core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    out = core.cancel_task(conn, agent_id=AGENT, task_id=tid, reason="Задача больше не нужна", mandate_id=MND)
    assert out["state"] == "cancelled"
    return tid, 100


def scenario_accept_by_expired(cfg, conn):
    tid = human(cfg, conn)["task_id"]
    assert_reserved(conn, 100)
    clock.advance(24 * H)
    assert view(conn, tid)["state"] == "expired"
    return tid, 100


def scenario_reassignments_exhausted(cfg, conn):
    tid = human(cfg, conn, template=text_draft(conn, SHORT_SLA))["task_id"]
    assert_reserved(conn, 10)
    for chat in (2, 3, 4):                       # три взятия по одному часу: два переназначения и истечение
        core.take(conn, executor_id=f"tg{chat}", task_id=tid, cfg=cfg)
        clock.advance(H)
        view(conn, tid)
    return tid, 10


def scenario_work_by_without_submit(cfg, conn):
    tid = human(cfg, conn)["task_id"]
    assert_reserved(conn, 100)
    core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    clock.advance(12 * H)                        # complete_by: первое переназначение, accept_by = work_by
    assert view(conn, tid)["state"] == "offered"
    clock.advance(18 * H)                        # t0+30 ч
    core.take(conn, executor_id="tg3", task_id=tid, cfg=cfg)     # complete_by = min(30+12, 36) = work_by
    assert load(conn, tid)["complete_by"] == load(conn, tid)["work_by"]
    clock.advance(6 * H)                         # t0+36 ч = work_by
    assert view(conn, tid)["state"] == "expired"
    return tid, 100


SCENARIOS = {"cancelled": scenario_cancelled, "accept_by": scenario_accept_by_expired,
             "reassignments_exhausted": scenario_reassignments_exhausted,
             "work_by_without_submit": scenario_work_by_without_submit}


# ================================================================================ №8: идемпотентность

def test_idempotency_same_and_conflict(env):
    cfg, conn = env
    first = human(cfg, conn, idempotency_key="walk-batumi")
    assert first["state"] == "offered"
    again = human(cfg, conn, idempotency_key="walk-batumi")
    assert again["task_id"] == first["task_id"]                         # тот же ключ и то же содержимое
    assert again["notices"][0].startswith("Повтор запроса")
    assert count(conn, "task") == 1 and len(store.doc_list(conn, "deal")) == 1
    assert_reserved(conn, 100)                                          # оплата не повторялась

    other_input = {**WALK_INPUT, "focus": "Совсем другое задание."}
    with pytest.raises(HepError) as e:                                  # тот же ключ, другое содержимое
        human(cfg, conn, input=other_input, idempotency_key="walk-batumi")
    assert code_of(e) == "idempotency_conflict" and e.value.details == {"task_id": first["task_id"]}
    with pytest.raises(HepError) as e:                                  # другая награда — тоже другое содержимое
        human(cfg, conn, reward=100, idempotency_key="walk-batumi")
    assert code_of(e) == "idempotency_conflict"
    assert count(conn, "task") == 1 and len(store.doc_list(conn, "deal")) == 1
    assert_reserved(conn, 100)
    assert haatpay.audit(conn)["ok"]


def test_check_order_revoked_before_template(env):
    """Мандат проверяется раньше шаблона: отозванный мандат с чужой приватной ссылкой — mandate_revoked."""
    cfg, conn = env
    foreign = make_draft(conn, principal_id="other", screened=True, inline={
        "title": "Чужая проверка", "brief": "Посмотрите вокруг.",
        "slots": [{"name": "note", "type": "text", "prompt": "Что видите?", "min_len": 5}]})["ref"]
    with pytest.raises(HepError) as e:                                  # контроль: мандат в порядке
        human(cfg, conn, template=foreign, input={})
    assert code_of(e) == "template_not_found"
    put_mandate(conn, "mnd_rev", status="revoked")
    with pytest.raises(HepError) as e:
        human(cfg, conn, template=foreign, input={}, mandate_id="mnd_rev")
    assert code_of(e) == "mandate_revoked"
    assert count(conn, "task") == 0 and len(store.doc_list(conn, "deal")) == 0


def test_check_order_revoked_before_not_eligible(env):
    """Отозванный мандат с route_to без навыка — mandate_revoked, а не not_eligible."""
    cfg, conn = env
    review_input = templates.get_version(conn, "hep.dev/review_merge", "0.0.1")["content"]["example_input"]
    with pytest.raises(HepError) as e:                                  # контроль: у @u2 нет навыка dev.review
        human(cfg, conn, template=REVIEW, input=review_input, route_to="@u2")
    assert code_of(e) == "not_eligible"
    put_mandate(conn, "mnd_rev", status="revoked")
    with pytest.raises(HepError) as e:
        human(cfg, conn, template=REVIEW, input=review_input, route_to="@u2", mandate_id="mnd_rev")
    assert code_of(e) == "mandate_revoked"
    assert count(conn, "task") == 0 and len(store.doc_list(conn, "deal")) == 0


# ================================================================================ №9: отмена

def test_cancel_accepted_notifies_executor(env, bot_harness):
    cfg, conn = env
    h = bot_harness(cfg)
    task = human(cfg, conn)
    tid = task["task_id"]
    h.step()                                                            # предложение дошло до исполнителей
    h.press_label(2, "Взять")
    assert load(conn, tid)["state"] == "accepted" and load(conn, tid)["executor_id"] == "tg2"
    out = core.cancel_task(conn, agent_id=AGENT, task_id=tid, reason="Задача больше не нужна", mandate_id=MND)
    assert out["state"] == "cancelled" and out["terminal"] is True
    h.step()
    assert h.last_text(2) == f"⛔ „{WALK_TITLE}“ — отменено агентом: Задача больше не нужна"
    assert_refunded(conn, tid, 100)


def test_cancel_after_submit_and_during_redo_too_late(env):
    cfg, conn = env
    tid = human(cfg, conn, template=text_draft(conn))["task_id"]
    core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    core.submit(conn, executor_id="tg2", task_id=tid, result=NOTE, cfg=cfg)
    with pytest.raises(HepError) as e:                                  # после сдачи
        core.cancel_task(conn, agent_id=AGENT, task_id=tid, reason="передумал", mandate_id=MND)
    assert code_of(e) == "too_late" and e.value.details == {"state": "submitted"}
    out = core.review_task(conn, task_id=tid, decision="redo", comment="Допишите подробнее.", actor_id=AGENT,
                           mandate_id=MND, cfg=cfg)
    assert out["state"] == "accepted"
    with pytest.raises(HepError) as e:                                  # во время доработки
        core.cancel_task(conn, agent_id=AGENT, task_id=tid, reason="передумал", mandate_id=MND)
    assert code_of(e) == "too_late" and e.value.details == {"state": "accepted"}
    task = load(conn, tid)
    assert task["state"] == "accepted" and task["ever_submitted"] == 1 and task["executor_id"] == "tg2"
    assert_reserved(conn, 10)                                           # деньги остались в сделке
    assert haatpay.get_deal(conn, task["deal_id"])["status"] == "opened"


# ================================================================================ №9: сроки

@pytest.mark.parametrize("how", ["lazy", "sweep"])
def test_accept_by_expired(env, how):
    cfg, conn = env
    tid = human(cfg, conn)["task_id"]
    accept_by = clock.parse_iso(view(conn, tid)["accept_by"])
    assert accept_by == clock.now() + 24 * H
    clock.advance(24 * H - timedelta(seconds=1))
    assert view(conn, tid)["state"] == "offered"                        # ещё не вышел
    clock.advance(timedelta(seconds=1))
    if how == "sweep":
        assert core.sweep(conn, cfg) == 1                               # цикл бота без обращения к задаче
    out = view(conn, tid)
    assert out["state"] == "expired" and out["terminal"] is True
    assert load(conn, tid)["history"][-1]["note"] == "никто не взял в срок"
    with pytest.raises(HepError) as e:
        core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    assert code_of(e) == "task_unavailable"
    assert_refunded(conn, tid, 100)


def test_complete_by_reassigns(env, bot_harness):
    cfg, conn = env
    h = bot_harness(cfg)
    tid = human(cfg, conn)["task_id"]
    core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    taken = load(conn, tid)
    assert taken["complete_by"] == clock.iso(clock.now() + 12 * H)
    clock.advance(12 * H - timedelta(seconds=1))
    assert view(conn, tid)["state"] == "accepted"
    clock.advance(timedelta(seconds=1))
    out = view(conn, tid)
    assert out["state"] == "offered" and out["executor"] is None        # переназначение, не отмена
    assert [a["reason"] for a in out["aborts"]] == ["срок вышел"]
    assert clock.parse_iso(out["accept_by"]) > clock.now()              # новый срок на взятие
    assert load(conn, tid)["reassign_count"] == 1
    assert tid not in [t["task_id"] for t in core.available_tasks(conn, "tg2", cfg)]   # прежнему не предлагают
    assert tid in [t["task_id"] for t in core.available_tasks(conn, "tg3", cfg)]
    h.step()
    assert f"⛔ „{WALK_TITLE}“ — срок вышел\nЗадание вернулось в очередь" in h.texts(2)
    core.take(conn, executor_id="tg3", task_id=tid, cfg=cfg)            # другой исполнитель берёт
    assert view(conn, tid)["state"] == "accepted"
    assert_reserved(conn, 100)


def test_two_reassignments_expired(env):
    cfg, conn = env
    tid = human(cfg, conn, template=text_draft(conn, SHORT_SLA))["task_id"]
    for n, chat in enumerate((2, 3), start=1):                          # два переназначения
        core.take(conn, executor_id=f"tg{chat}", task_id=tid, cfg=cfg)
        clock.advance(H)
        assert view(conn, tid)["state"] == "offered"
        assert load(conn, tid)["reassign_count"] == n
    core.take(conn, executor_id="tg4", task_id=tid, cfg=cfg)
    clock.advance(H)
    out = view(conn, tid)
    assert out["state"] == "expired"
    task = load(conn, tid)
    assert task["reassign_count"] == 2 and len(task["aborts"]) == 3
    assert [a["reason"] for a in out["aborts"]] == ["срок вышел"] * 3
    assert task["history"][-1]["note"] == "исчерпаны переназначения"    # не work_by: до него ещё далеко
    assert clock.now() < clock.parse_iso(task["work_by"])
    assert_refunded(conn, tid, 10)


def test_work_by_without_submit_expired(env, bot_harness):
    cfg, conn = env
    h = bot_harness(cfg)
    tid, _ = scenario_work_by_without_submit(cfg, conn)
    task = load(conn, tid)
    assert task["state"] == "expired" and task["ever_submitted"] == 0
    assert clock.now() == clock.parse_iso(task["work_by"])
    assert task["history"][-1]["note"] == "срок выполнения вышел"
    states = [h_["state"] for h_ in task["history"]]
    assert states == ["offered", "accepted", "offered", "accepted", "expired"]   # без промежуточного offered в конце
    timeout = events_of(conn, tid, "task.timeout")[-1]
    assert timeout["data"] == {"outcome": "closed"}
    assert events_of(conn, tid, "task.offered")[-1]["id"] < timeout["id"]        # нового предложения нет
    h.step()
    assert f"⛔ „{WALK_TITLE}“ — срок вышел\nЗадание закрыто" in h.texts(3)
    assert_refunded(conn, tid, 100)


def test_review_by_not_after_deadline(env):
    """Поздняя настоящая сдача (за секунду до complete_by = t0+35 ч): review_by не позже deadline_at."""
    cfg, conn = env
    tid = human(cfg, conn, template=text_draft(conn))["task_id"]
    clock.advance(23 * H)
    core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)            # complete_by = t0+35 ч
    clock.advance(12 * H - timedelta(seconds=1))
    out = core.submit(conn, executor_id="tg2", task_id=tid, result=NOTE, cfg=cfg)
    task = load(conn, tid)
    assert clock.parse_iso(out["review_by"]) == clock.now() + 12 * H
    assert clock.parse_iso(task["review_by"]) <= clock.parse_iso(task["deadline_at"])
    assert view(conn, tid)["state"] == "submitted"


def test_review_by_clamped_to_deadline_when_returned_late(env):
    """Срок, который реально упирается в deadline_at: доработка не сдана, задачу никто не трогал до t0+40 ч, возврат
    в submitted по таймеру считает review_by от «сейчас» (+12 ч выходит за deadline_at) — берётся deadline_at."""
    cfg, conn = env
    tid = human(cfg, conn, template=text_draft(conn))["task_id"]
    core.take(conn, executor_id="tg2", task_id=tid, cfg=cfg)
    clock.advance(H)
    core.submit(conn, executor_id="tg2", task_id=tid, result=NOTE, cfg=cfg)
    clock.advance(H)
    core.review_task(conn, task_id=tid, decision="redo", comment="Допишите подробнее.", actor_id=AGENT,
                     mandate_id=MND, cfg=cfg)
    clock.advance(38 * H)                                               # t0+40 ч, после work_by, до deadline_at
    out = view(conn, tid)
    assert out["state"] == "submitted"                                  # вернулась с прежним результатом
    task = load(conn, tid)
    assert clock.now() + 12 * H > clock.parse_iso(task["deadline_at"])
    assert task["review_by"] == task["deadline_at"]
    assert out["review_by"] == out["deadline_at"]


def test_redo_after_work_by_too_late(env):
    cfg, conn = env
    ref = text_draft(conn)                                              # redo_limit 1, redo_count 0
    before_wb, at_wb = (human(cfg, conn, template=ref)["task_id"] for _ in range(2))
    clock.advance(23 * H)
    core.take(conn, executor_id="tg2", task_id=before_wb, cfg=cfg)
    core.take(conn, executor_id="tg3", task_id=at_wb, cfg=cfg)          # complete_by = t0+35 ч
    clock.advance(11 * H)
    for chat, tid in ((2, before_wb), (3, at_wb)):
        core.submit(conn, executor_id=f"tg{chat}", task_id=tid, result=NOTE, cfg=cfg)   # review_by = t0+46 ч
    work_by = clock.parse_iso(load(conn, at_wb)["work_by"])
    clock.advance(work_by - clock.now() - timedelta(seconds=1))
    out = core.review_task(conn, task_id=before_wb, decision="redo", comment="Допишите.", actor_id=AGENT,
                           mandate_id=MND, cfg=cfg)                     # контроль: за секунду до work_by можно
    assert out["state"] == "accepted"
    clock.advance(timedelta(seconds=1))                                 # now == work_by
    with pytest.raises(HepError) as e:
        core.review_task(conn, task_id=at_wb, decision="redo", comment="Допишите.", actor_id=AGENT,
                         mandate_id=MND, cfg=cfg)
    assert code_of(e) == "too_late" and e.value.details == {"work_by": clock.iso(work_by)}
    task = load(conn, at_wb)
    assert task["state"] == "submitted" and task["redo_count"] == 0     # состояние не изменилось
    accepted = core.review_task(conn, task_id=at_wb, decision="accept", actor_id=AGENT, mandate_id=MND, cfg=cfg)
    assert accepted["state"] == "settled"                               # принять после work_by по-прежнему можно


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_money_returned(env, scenario):
    cfg, conn = env
    tid, reward = SCENARIOS[scenario](cfg, conn)
    assert_refunded(conn, tid, reward)
    out = view(conn, tid)                                               # и после повторного обращения ничего не меняется
    assert out["terminal"] is True and out["payout"] is None
    assert_refunded(conn, tid, reward)


# ================================================================================ №13: мандат

MANDATE_CASES = [
    # (код, поля мандата, сколько задач создать до проверяемой, кошелёк пополнен)
    ("template_denied", {"templates": ["hep.dev/*"]}, 0, True),
    ("over_limit", {"limits": {"per_task": 50, "total": 5000}}, 0, True),
    ("no_budget", {"limits": {"per_task": 500, "total": 150}}, 1, True),
    ("mandate_revoked", {"status": "revoked"}, 0, True),
    ("insufficient_funds", {}, 0, False),
]


@pytest.mark.parametrize("error, over, warm, funded", MANDATE_CASES, ids=[c[0] for c in MANDATE_CASES])
def test_mandate_errors(env, error, over, warm, funded):
    cfg, conn = env
    put_mandate(conn, "mnd_t", funds=1000 if funded else 0, **over)
    for n in range(warm):                                               # предыдущие задачи занимают бюджет
        human(cfg, conn, mandate_id="mnd_t", idempotency_key=f"warm-{n}")
    snapshot = (count(conn, "task"), len(store.doc_list(conn, "deal")), count(conn, "entries"),
                count(conn, "events"), ledger(conn, "mnd_t"))
    with pytest.raises(HepError) as e:
        human(cfg, conn, mandate_id="mnd_t", idempotency_key="the-call")
    assert code_of(e) == error
    if error == "over_limit":
        assert e.value.details == {"per_task": 50}
    if error == "no_budget":
        assert e.value.details == {"total": 150, "used": 100, "reward": 100}
    if error == "insufficient_funds":
        assert e.value.details["account"] == "principal:mnd_t"
        assert (e.value.details["need"], e.value.details["have"]) == (100, 0)
    assert (count(conn, "task"), len(store.doc_list(conn, "deal")), count(conn, "entries"),
            count(conn, "events"), ledger(conn, "mnd_t")) == snapshot          # ничего не записано
    assert haatpay.audit(conn)["ok"]
    if error == "insufficient_funds":                                   # контроль: причина — именно пустой кошелёк
        with store.tx(conn):
            haatpay.mint(conn, "principal:mnd_t", 100, "тест: пополнение")
        assert human(cfg, conn, mandate_id="mnd_t", idempotency_key="the-call")["state"] == "offered"
