"""T65: приёмочные тесты №15–16 (docs/implementation-plan.md:176-177) — гонки, сбои и разбор апдейтов Telegram.

№15 «Гонки и сбои»: настоящая конкуренция процессов за одну базу SQLite (два подпроцесса, у каждого своё
соединение), перезапуск бота посреди диалога, предложение, истёкшее, пока бота «не было», доставка событий после
перезапуска. №16 «Разбор апдейтов»: фикстуры tests/fixtures/tg_updates.json -> parse_update -> бот.

Правила процессов (R95 (7)): рабочие функции — верхнего уровня модуля (spawn импортирует их как tests.test_ac_races),
сами ловят HepError и возвращают код; в подпроцесс уходят только пути и id, соединение каждый открывает сам; барьер
— multiprocessing.Barrier; часы в тестах с подпроцессами не замораживаются. Всё ожидание ограничено по времени:
зависший подпроцесс роняет тест, а не набор. Перезапуск бота: old.close(), затем BotHarness(cfg, adapter=old.adapter);
два живых харнесса одновременно не держим. Каждый тест, идущий через ядро или бота, вызывает hep_env (R91).
"""
import copy
import hashlib
import json
import multiprocessing
import os
import queue
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from hep import clock, core, haatpay, store
from hep.bot.adapter import FakeAdapter
from hep.bot.telegram import TelegramNetworkError, parse_update
from hep.config import Config
from hep.core import executors
from hep.errors import HepError
from tests.helpers import BotHarness, McpClient, hep_env, init_db, make_draft

REF = "hep.dev/review_merge@0.0.1"
WALK = "hep.demo/walk@0.0.1"
INPUT = {
    "mr_url": "https://git.example/shop/pull/42",
    "title": "Повтор заказа из истории",
    "summary": "Добавлен эндпоинт и кнопка в истории заказов. Смотреть сервис заказов и миграцию.",
}
WALK_INPUT = {"place": {"name": "Порт Батуми, Грузия", "lat": 41.65, "lon": 41.645, "radius_m": 1500}}
CHAT = 1                                    # диспетчер tg1, ник disp
UNAVAILABLE = "Задание уже недоступно"
FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "tg_updates.json").read_text(encoding="utf-8"))

ROUNDS = 20                                 # гонка повторяется 20 раз в одном тесте (карточка T65)
BARRIER_TIMEOUT = 40                        # секунды: подпроцессы стартуют с импортом, это самое долгое ожидание
RESULT_TIMEOUT = 90                         # секунды на весь раунд, включая запуск подпроцессов


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg, conn = init_db(tmp_path)
    hep_env(monkeypatch, cfg)
    yield cfg, conn
    conn.close()


def _executor(conn, chat: int, *, skill: bool = True) -> str:
    """Зарегистрировать исполнителя tg<chat> (ник ex<chat>) с навыком dev.review (предложения review_merge)."""
    executors.register_executor(conn, chat_id=chat, username=f"ex{chat}", name=f"Исполнитель {chat}")
    if skill:
        executors.set_skills(conn, f"tg{chat}", ["dev.review"])
    return f"tg{chat}"


def _row(conn, task_id: str):
    return conn.execute("SELECT * FROM task WHERE id = ?", (task_id,)).fetchone()


def _new_task(conn, cfg, key: str, *, template=REF, input=INPUT, route_to=None) -> str:
    return core.human(conn, agent_id="agent-1", template=template, input=input, route_to=route_to,
                      idempotency_key=key, cfg=cfg)["task_id"]


def _dialog(conn, executor_id: str = "tg1") -> dict:
    return store.doc_get(conn, "dialog", executor_id) or {}


# ------------------------------------------------------------------------------------------ №15: два процесса, одна база

def _take_worker(data_dir, dispatchers, cmds, results, barrier, index):
    """Подпроцесс-«исполнитель»: ждёт команду (раунд, исполнитель, задача), на барьере сверяется с напарником и
    одновременно с ним зовёт core.take. HepError не пикл-совместим (R95 (7)) — возвращается только его код."""
    cfg = Config(data_dir=Path(data_dir), dispatchers=tuple(dispatchers), principal_tg=None)
    conn = store.connect(cfg.db_path)                       # своё соединение каждого процесса
    try:
        while True:
            cmd = cmds.get()
            if cmd is None:
                return
            round_id, executor_id, task_id = cmd
            try:
                barrier.wait(timeout=BARRIER_TIMEOUT)
            except threading.BrokenBarrierError:
                results.put((round_id, index, "barrier_broken", os.getpid()))
                continue
            try:
                core.take(conn, executor_id=executor_id, task_id=task_id, cfg=cfg)
                outcome = "ok"
            except HepError as e:
                outcome = e.code
            except Exception as e:                          # noqa: BLE001 — любая другая беда тоже должна дойти до теста
                outcome = f"{type(e).__name__}: {e}"
            results.put((round_id, index, outcome, os.getpid()))
    finally:
        conn.close()


class RacePool:
    """Два постоянных подпроцесса (spawn, как на macOS) для повторяемых гонок за одну базу. Один запуск
    подпроцессов на все раунды: раунд — это барьер плюс одновременный core.take."""

    def __init__(self, cfg):
        self._cfg = cfg
        self._mp = multiprocessing.get_context("spawn")
        self._barrier = self._mp.Barrier(2)
        self._results = self._mp.Queue()
        self._cmds = [self._mp.Queue(), self._mp.Queue()]
        self._procs = []
        self._round = 0

    def __enter__(self) -> "RacePool":
        for index in (0, 1):
            proc = self._mp.Process(
                target=_take_worker, name=f"race-worker-{index}", daemon=True,
                args=(str(self._cfg.data_dir), tuple(self._cfg.dispatchers), self._cmds[index], self._results,
                      self._barrier, index))
            proc.start()
            self._procs.append(proc)
        return self

    def __exit__(self, *exc) -> None:
        for q in self._cmds:
            q.put(None)
        deadline = time.monotonic() + 15
        for proc in self._procs:
            proc.join(max(0.1, deadline - time.monotonic()))
        for proc in self._procs:
            if proc.is_alive():
                proc.terminate()
                proc.join(5)
        for q in (*self._cmds, self._results):
            q.close()
            q.cancel_join_thread()

    def race(self, first: tuple[str, str], second: tuple[str, str]) -> list[str]:
        """Оба (исполнитель, задача) берут одновременно. Результат — исходы [первого, второго]. Подпроцесс упал или
        не ответил за RESULT_TIMEOUT — тест падает, а не зависает."""
        self._round += 1
        for index, (executor_id, task_id) in enumerate((first, second)):
            self._cmds[index].put((self._round, executor_id, task_id))
        outcomes: dict[int, str] = {}
        pids: dict[int, int] = {}
        deadline = time.monotonic() + RESULT_TIMEOUT
        while len(outcomes) < 2:
            try:
                round_id, index, outcome, pid = self._results.get(timeout=1)
            except queue.Empty:
                dead = [p.name for p in self._procs if not p.is_alive()]
                if dead:
                    pytest.fail(f"подпроцесс гонки умер: {dead}, коды {[p.exitcode for p in self._procs]}")
                if time.monotonic() > deadline:
                    pytest.fail(f"подпроцессы не ответили за {RESULT_TIMEOUT} с (раунд {self._round})")
                continue
            assert round_id == self._round, f"ответ чужого раунда: {round_id} вместо {self._round}"
            outcomes[index], pids[index] = outcome, pid
        assert len({pids[0], pids[1], os.getpid()}) == 3, f"гонка не в двух отдельных процессах: {pids}"
        return [outcomes[0], outcomes[1]]


def test_concurrent_take_two_processes(world):
    """№15 (1): двое одновременно нажимают «Взять» (два процесса, два соединения, барьер) — задачу получает один,
    у второго task_unavailable; задача accepted ровно у одного. 20 раундов подряд, каждый на новой задаче."""
    cfg, conn = world
    winners: set[str] = set()
    with RacePool(cfg) as pool:
        for n in range(ROUNDS):
            a, b = _executor(conn, 100 + 2 * n), _executor(conn, 101 + 2 * n)
            task_id = _new_task(conn, cfg, f"race-{n}")
            outcomes = pool.race((a, task_id), (b, task_id))
            assert sorted(outcomes) == ["ok", "task_unavailable"], f"раунд {n}: {outcomes}"
            winner = (a, b)[outcomes.index("ok")]
            winners.add(winner)
            row = _row(conn, task_id)
            assert row["state"] == "accepted" and row["executor_id"] == winner, f"раунд {n}: {dict(row)}"
            assert [h["state"] for h in json.loads(row["history"])].count("accepted") == 1
            assert row["complete_by"] is not None
            # accepted ровно у одного из двоих
            held = conn.execute("SELECT executor_id FROM task WHERE id = ? AND state = 'accepted'",
                                (task_id,)).fetchall()
            assert [r["executor_id"] for r in held] == [winner]
            assert executors.busy_task(conn, winner) == task_id
            assert executors.busy_task(conn, (b, a)[outcomes.index("ok")]) is None
    assert haatpay.audit(conn)["ok"] is True
    ledger = store.doc_get(conn, "mandate", "mnd_demo")["ledger"]
    assert ledger == {"reserved": 20 * ROUNDS, "spent": 0}    # ничего не потеряно и не задвоено


def test_concurrent_take_same_executor_two_tasks(world):
    """Гонка того же рода: один исполнитель одновременно берёт две разные задачи — проверка «не больше одной в
    работе» идёт в той же транзакции: одна берётся, вторая executor_busy; в работе ровно одна."""
    cfg, conn = world
    with RacePool(cfg) as pool:
        for n in range(ROUNDS):
            ex = _executor(conn, 300 + n)
            t1, t2 = _new_task(conn, cfg, f"busy-{n}-a"), _new_task(conn, cfg, f"busy-{n}-b")
            outcomes = pool.race((ex, t1), (ex, t2))
            assert sorted(outcomes) == ["executor_busy", "ok"], f"раунд {n}: {outcomes}"
            taken = (t1, t2)[outcomes.index("ok")]
            other = (t1, t2)[outcomes.index("executor_busy")]
            assert (_row(conn, taken)["state"], _row(conn, taken)["executor_id"]) == ("accepted", ex)
            assert (_row(conn, other)["state"], _row(conn, other)["executor_id"]) == ("offered", None)
            assert executors.busy_task(conn, ex) == taken
    assert haatpay.audit(conn)["ok"] is True


def test_take_button_loser_gets_unavailable(world):
    """Та же гонка на уровне бота: двое получили предложение, первый нажал «Взять» — второму «Задание уже
    недоступно», кнопки убраны, задача у первого."""
    cfg, conn = world
    _executor(conn, 2)
    task_id = _new_task(conn, cfg, "btn-race")
    with BotHarness(cfg) as h:
        h.step()
        offers = {c: next(m for m in h.adapter.outbox if m["chat_id"] == c and m["buttons"]) for c in (1, 2)}
        h.press(2, f"take:{task_id}", message_id=offers[2]["message_id"])        # первый успел tg2
        assert "Задание у вас в работе" in " ".join(h.texts(2)) and UNAVAILABLE not in h.texts(2)
        assert _row(conn, task_id)["executor_id"] == "tg2"
        h.press(1, f"take:{task_id}", message_id=offers[1]["message_id"])
        assert h.last_text(1) == UNAVAILABLE
        assert (1, offers[1]["message_id"]) in h.adapter.cleared and offers[1]["buttons"] is None
    row = _row(conn, task_id)
    assert (row["state"], row["executor_id"]) == ("accepted", "tg2")


# ------------------------------------------------------------------------------------------ №15: перезапуск бота

def _walk_to_photos(cfg, conn, h, key: str, photos: int) -> str:
    """Задача walk -> предложение -> «Взять» -> геопозиция -> photos фото разными байтами. Возвращает task_id."""
    task_id = _new_task(conn, cfg, key, template=WALK, input=WALK_INPUT, route_to="@disp")
    h.step()
    h.press_label(CHAT, "Взять")
    h.send_location(CHAT, 41.6501, 41.6451)
    for i in range(photos):
        h.send_photo(CHAT, f"{key}-f{i}", f"{key}-photo-{i}".encode() * 8)
    return task_id


IMPRESSIONS = ("Порт сегодня тихий: у причалов два сухогруза, краны работают вполсилы, на променаде редкие "
               "прохожие и пахнет морем.")


def test_restart_mid_dialog_same_slot(world):
    """№15 (2): бот остановлен после второго слота (новый объект Bot, новое соединение) — следующее сообщение
    попадает в третий слот, ничего из первых двух не потеряно."""
    cfg, conn = world
    old = BotHarness(cfg)
    try:
        task_id = _walk_to_photos(cfg, conn, old, "restart-1", photos=3)
        old.press_label(CHAT, "Готово")                                  # второй слот закрыт
        assert _dialog(conn)["index"] == 2 and _dialog(conn)["phase"] == "slots"
        assert old.last_text(CHAT).startswith("Шаг 3."), old.last_text(CHAT)
        adapter = old.adapter
    finally:
        old.close()                                                      # «Ctrl+C»
    assert _row(conn, task_id)["state"] == "accepted"
    new = BotHarness(cfg, adapter=adapter)                               # «запуск заново»: новое соединение
    try:
        assert new.conn is not old.conn
        assert len(IMPRESSIONS) >= 100
        new.send_text(CHAT, IMPRESSIONS)
        dlg = _dialog(conn)
        assert dlg["phase"] == "summary", dlg                            # текст ушёл в третий (последний) слот
        assert dlg["answers"]["impressions"] == IMPRESSIONS
        assert set(dlg["answers"]) == {"checkin", "photos", "impressions"}
        assert len(dlg["answers"]["photos"]) == 3 and dlg["answers"]["checkin"]["within"] is True
        new.press_label(CHAT, "Сдать")
    finally:
        new.close()
    row = _row(conn, task_id)
    result = json.loads(row["result"])
    assert row["state"] == "submitted"
    assert result["impressions"] == IMPRESSIONS and len(result["photos"]) == 3
    assert result["checkin"]["live"] is False and result["checkin"]["within"] is True
    assert len({p["sha256"] for p in result["photos"]}) == 3


def test_restart_mid_photo_slot_keeps_progress(world):
    """Перезапуск посреди слота-фото: уже принятые фото не теряются, третье продолжает счётчик, текст — в третий слот."""
    cfg, conn = world
    old = BotHarness(cfg)
    try:
        task_id = _walk_to_photos(cfg, conn, old, "restart-2", photos=2)
        assert _dialog(conn)["index"] == 1 and len(_dialog(conn)["scratch"]["photos"]["photos"]) == 2
        adapter = old.adapter
    finally:
        old.close()
    new = BotHarness(cfg, adapter=adapter)
    try:
        new.send_photo(CHAT, "restart-2-f2", b"restart-2-third-photo" * 8)
        dlg = _dialog(conn)
        assert dlg["index"] == 1 and len(dlg["scratch"]["photos"]["photos"]) == 3
        assert "Фото 3/10" in new.last_text(CHAT) or any("Фото 3/10" in t for t in new.texts(CHAT))
        new.press_label(CHAT, "Готово")
        assert _dialog(conn)["index"] == 2
        new.send_text(CHAT, IMPRESSIONS)
        assert _dialog(conn)["phase"] == "summary"
        new.press_label(CHAT, "Сдать")
    finally:
        new.close()
    assert _row(conn, task_id)["state"] == "submitted"


# ------------------------------------------------------------------------------------------ №15: простой бота

@pytest.mark.parametrize("press_first", [False, True], ids=["step_then_press", "press_in_first_step"])
def test_stale_offer_after_downtime(world, frozen_clock, press_first):
    """№15 (3): предложение доставлено -> бот «выключен» -> задача истекла по часам -> бот «включён» -> «Взять» ->
    «Задание уже недоступно», кнопки убраны. Два порядка: первый шаг нового бота только доставляет закрытие, а
    нажатие следует за ним; либо нажатие, ждавшее в очереди Telegram, обрабатывается в самом первом шаге."""
    cfg, conn = world
    task_id = _new_task(conn, cfg, "stale-1", route_to="@disp")
    old = BotHarness(cfg)
    try:
        old.step()
        offer = next(m for m in old.adapter.outbox if m["chat_id"] == CHAT and m["buttons"])
        mid, data = offer["message_id"], offer["buttons"][0][0][1]
        assert data == f"take:{task_id}"
        adapter = old.adapter
    finally:
        old.close()                                                      # бот выключен
    sent_before = len(adapter.outbox)
    accept_by = clock.parse_iso(_row(conn, task_id)["accept_by"])
    clock.freeze(accept_by + timedelta(minutes=1))                       # время идёт без бота
    assert _row(conn, task_id)["state"] == "offered"                     # таймеры ленивые: пока никто не смотрел
    assert len(adapter.outbox) == sent_before
    new = BotHarness(cfg, adapter=adapter)                               # бот включён
    try:
        if not press_first:
            new.step()                                                   # sweep: expired, закрытие доставлено до нажатия
            assert _row(conn, task_id)["state"] == "expired"
            assert any("закрыто: срок вышел" in t for t in new.texts(CHAT))
            assert offer["buttons"] is None                              # карточка предложения правится
        new.press(CHAT, data, message_id=mid)                            # человек жмёт «Взять» на старой карточке
        assert any("Задание уже недоступно" in t for t in new.texts(CHAT)), new.texts(CHAT)
        assert new.texts(CHAT).count(UNAVAILABLE) == 1
        assert (CHAT, mid) in adapter.cleared and offer["buttons"] is None
        new.step()
    finally:
        new.close()
    row = _row(conn, task_id)
    assert (row["state"], row["executor_id"]) == ("expired", None)
    assert any("⏰ Срок вышел" in text for text in adapter.history(CHAT, mid)[1:])   # правка той же карточки
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"] == {"reserved": 0, "spent": 0}
    assert haatpay.balance(conn, "principal:demo") == 10000 and haatpay.audit(conn)["ok"] is True


class FlakyAdapter(FakeAdapter):
    """FakeAdapter, у которого отправка в выбранные чаты падает сетевой ошибкой (Telegram временно недоступен)."""

    def __init__(self):
        super().__init__()
        self.down: set[int] = set()

    def send(self, chat_id, text, buttons=None):
        if chat_id in self.down:
            raise TelegramNetworkError("сетевая ошибка: URLError")
        return super().send(chat_id, text, buttons)


def _deliveries(conn, task_id: str) -> dict[str, bool]:
    rows = conn.execute("SELECT d.recipient, d.delivered_at FROM event_delivery d JOIN events e ON e.id = d.event_id "
                        "WHERE e.kind = 'task.offered' AND e.task_id = ? ORDER BY d.recipient", (task_id,))
    return {r["recipient"]: r["delivered_at"] is not None for r in rows}


def test_no_double_delivery_after_restart(world):
    """№15 (4): событие с двумя получателями доставлено одному (второму Telegram не ответил), бот перезапущен —
    второй получает ровно одно сообщение, первый — ни одного нового."""
    cfg, conn = world
    _executor(conn, 2)
    task_id = _new_task(conn, cfg, "dup-1")                              # предложение уходит и tg1, и tg2
    adapter = FlakyAdapter()
    adapter.down = {2}
    old = BotHarness(cfg, adapter=adapter)
    try:
        old.step()
    finally:
        old.close()
    assert _deliveries(conn, task_id) == {"tg1": True, "tg2": False}     # доставлено частично
    assert len(adapter.texts(1)) == 1 and adapter.texts(2) == []
    adapter.down = set()                                                 # Telegram снова доступен
    new = BotHarness(cfg, adapter=adapter)
    try:
        new.step()
        assert _deliveries(conn, task_id) == {"tg1": True, "tg2": True}
        assert len(adapter.texts(1)) == 1                                # первому — повторов нет
        assert len(adapter.texts(2)) == 1 and "Взять" in adapter.buttons(2)[0][0]
        for _ in range(3):                                               # и дальше тишина
            new.step()
    finally:
        new.close()
    assert (len(adapter.texts(1)), len(adapter.texts(2))) == (1, 1)
    assert store.pending_deliveries(conn) == []
    again = BotHarness(cfg, adapter=adapter)                             # ещё один перезапуск ничего не дослал
    try:
        again.step()
    finally:
        again.close()
    assert (len(adapter.texts(1)), len(adapter.texts(2))) == (1, 1)


# ------------------------------------------------------------------------------------------ №15: WAL и несколько писателей

def test_wal_concurrent_writers(world):
    """Два MCP-сервера (два подпроцесса) создают задачи, пока бот в цикле step (поток со своим соединением):
    «database is locked» нигде нет, ни одна задача и ни одно предложение не потеряны и не задвоены."""
    cfg, conn = world
    per_client = 15
    errors: list[BaseException] = []
    stop = threading.Event()
    created: dict[str, list[str]] = {"a": [], "b": []}

    def bot_loop(harness):
        try:
            while not stop.is_set():
                harness.step()
                time.sleep(0)
        except BaseException as e:                                       # noqa: BLE001
            errors.append(e)

    def writer(name: str, client: McpClient):
        try:
            for i in range(per_client):
                data, _, is_error = client.call("human", template=REF, input=INPUT, route_to="@disp",
                                                idempotency_key=f"wal-{name}-{i}")
                assert not is_error, data
                created[name].append(data["task_id"])
        except BaseException as e:                                       # noqa: BLE001
            errors.append(e)

    with McpClient(cfg, agent_id="agent-a", timeout=60) as ca, McpClient(cfg, agent_id="agent-b", timeout=60) as cb, \
            BotHarness(cfg) as h:
        bot_thread = threading.Thread(target=bot_loop, args=(h,), name="bot-loop", daemon=True)
        writers = [threading.Thread(target=writer, args=(n, c), name=f"writer-{n}", daemon=True)
                   for n, c in (("a", ca), ("b", cb))]
        bot_thread.start()
        try:
            for t in writers:
                t.start()
            for t in writers:
                t.join(120)
            assert not any(t.is_alive() for t in writers), "писатель завис"
        finally:
            stop.set()
            bot_thread.join(30)
        assert not bot_thread.is_alive(), "цикл бота завис"
        assert errors == [], errors
        for _ in range(3):                                               # добрать то, что не успел цикл
            h.step()
        stderr = ca.stderr + cb.stderr
        offers = [m for m in h.adapter.outbox if m["chat_id"] == CHAT and m["buttons"]]
    assert "database is locked" not in stderr and "Traceback" not in stderr, stderr
    task_ids = created["a"] + created["b"]
    assert len(task_ids) == len(set(task_ids)) == 2 * per_client
    assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 2 * per_client
    assert all(_row(conn, t)["state"] == "offered" for t in task_ids)
    offered = [m["buttons"][0][0][1] for m in offers]
    assert sorted(offered) == sorted(f"take:{t}" for t in task_ids)      # по одному предложению на задачу, без повторов
    assert store.pending_deliveries(conn) == []
    assert store.doc_get(conn, "mandate", "mnd_demo")["ledger"] == {"reserved": 20 * 2 * per_client, "spent": 0}
    assert haatpay.audit(conn)["ok"] is True


# ------------------------------------------------------------------------------------------ №16: разбор апдейтов

def _button_update(data: str, message_id: int) -> dict:
    """Нажатие кнопки по фикстуре button: чужие данные и настоящий message_id карточки."""
    update = copy.deepcopy(FIXTURES["button"])
    update["callback_query"]["data"] = data
    update["callback_query"]["message"]["message_id"] = message_id
    return update


def test_parse_updates_photo_location_button(world):
    """№16: фикстуры tg_updates.json -> parse_update -> бот. Фото — размер до 1600 px; живая трансляция принимается
    в слоте live: true, обычная точка в нём отклонена, а обновления трансляции молча игнорируются; нажатие кнопки
    доходит до своего обработчика."""
    cfg, conn = world
    inline = {"title": "Живая точка и фото", "brief": "Включите трансляцию и снимите вход.",
              "slots": [{"name": "spot", "type": "location", "prompt": "Транслируйте геопозицию.", "live": True},
                        {"name": "shots", "type": "photo", "prompt": "Снимите вход.", "min": 1, "max": 3}]}
    draft = make_draft(conn, inline=inline, status="verified", screened=True)
    chat = 555001                                                        # чат Ольги во всех фикстурах

    # апдейты разбираются как есть
    photo = parse_update(FIXTURES["photo"])
    assert photo.file_id == "AgACphoto_l"                                # 1280x960, а не 2560x1920
    sizes = FIXTURES["photo"]["message"]["photo"]
    assert max(max(s["width"], s["height"]) for s in sizes if s["file_id"] == photo.file_id) <= 1600
    static = parse_update(FIXTURES["location_static"])
    live = parse_update(FIXTURES["location_live"])
    update = parse_update(FIXTURES["location_live_update"])
    assert (static.live, live.live, update.live) == (False, True, True)
    assert parse_update(FIXTURES["group_message"]) is None and parse_update(FIXTURES["channel_post"]) is None

    bytes_l, bytes_xl = b"large-1280x960" * 64, b"huge-2560x1920" * 64
    downloads: list[str] = []
    adapter = FakeAdapter()
    adapter.files.update({"AgACphoto_l": bytes_l, "AgACphoto_xl": bytes_xl})
    original_download = adapter.download
    adapter.download = lambda file_id: (downloads.append(file_id), original_download(file_id))[1]

    def feed(raw: dict, h) -> None:
        event = parse_update(raw)
        assert event is not None
        adapter.inbox.append(event)
        h.step()

    with BotHarness(cfg, adapter=adapter) as h:
        feed(FIXTURES["text"], h)                                        # Ольга пишет боту: регистрируется
        task_id = core.human(conn, agent_id="agent-1", template=draft["ref"], input={}, idempotency_key="upd-1",
                             cfg=cfg)["task_id"]
        h.step()
        offer = next(m for m in adapter.outbox if m["chat_id"] == chat and m["buttons"])
        assert offer["buttons"][0][0][1] == f"take:{task_id}"

        # кнопка из фикстуры: уходит в обработчик «Взять», диалог начинается
        raw_button = _button_update(f"take:{task_id}", offer["message_id"])
        assert parse_update(raw_button).data == f"take:{task_id}"
        feed(raw_button, h)
        assert (_row(conn, task_id)["state"], _row(conn, task_id)["executor_id"]) == ("accepted", f"tg{chat}")
        assert (chat, offer["message_id"]) in adapter.cleared
        assert ("4382901234567890123", None) in adapter.answers          # callback_id из фикстуры получил ответ
        assert "Шаг 1." in adapter.last(chat)["text"] and adapter.last(chat)["kind"] == "request_location"

        # обычная точка в слоте live: true отклонена, слот остался на месте
        feed(FIXTURES["location_static"], h)
        assert adapter.last(chat)["text"] == "Нужна живая трансляция геопозиции, а не точка"
        assert _dialog(conn, f"tg{chat}")["index"] == 0 and not _dialog(conn, f"tg{chat}")["answers"]

        # живая трансляция принята, значение с live: true, диалог перешёл к фото
        feed(FIXTURES["location_live"], h)
        dlg = _dialog(conn, f"tg{chat}")
        assert dlg["index"] == 1 and dlg["answers"]["spot"]["live"] is True
        assert dlg["answers"]["spot"]["lat"] == 55.751244
        assert adapter.last(chat)["text"].startswith("Шаг 2.")

        # обновление трансляции (edited_message) приходит дальше, пока человек снимает фото: бот молчит
        spoken = len(adapter.outbox)
        feed(FIXTURES["location_live_update"], h)
        assert len(adapter.outbox) == spoken and _dialog(conn, f"tg{chat}")["index"] == 1

        # фото: скачан размер ≤ 1600 px, не 2560 px
        feed(FIXTURES["photo"], h)
        assert downloads == ["AgACphoto_l"]
        stored = _dialog(conn, f"tg{chat}")["scratch"]["shots"]["photos"]
        assert [p["sha256"] for p in stored] == [hashlib.sha256(bytes_l).hexdigest()]
        assert "Фото 1/3" in adapter.last(chat)["text"]

        # кнопки диалога: «Готово», затем «Сдать» — тоже через апдейты Telegram
        counter = adapter.last(chat)
        feed(_button_update(counter["buttons"][0][0][1], counter["message_id"]), h)
        assert _dialog(conn, f"tg{chat}")["phase"] == "summary"
        summary = adapter.last(chat)
        feed(_button_update(summary["buttons"][0][0][1], summary["message_id"]), h)
    row = _row(conn, task_id)
    result = json.loads(row["result"])
    assert row["state"] == "submitted"
    assert result["spot"]["live"] is True and [p["sha256"] for p in result["shots"]] == [hashlib.sha256(bytes_l).hexdigest()]
    assert bytes_xl not in [Path(p["path"]).read_bytes() for p in result["shots"]]
