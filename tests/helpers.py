"""Общие помощники тестов HEP 0.0 (T13). Сигнатуры стабильны: на них опираются тесты волн 2–3.

- `init_db(tmp_path, **cfg_overrides) -> (cfg, conn)` — база со стартовыми шаблонами, демо-мандатом и
  исполнителем-диспетчером `tg1` (ник `disp`, навык `dev.review` записан прямо в базу, R5).
- `hep_env(monkeypatch, cfg)` — выставить в окружении теста ВСЕ ключи `HEP_*` из `cfg` (пустая строка = не
  задано), чтобы функции ядра без `cfg` (`finish_refund`, `emit`, `get_task`…) не читали чужой `.env`.
- `McpClient` — синхронный клиент настоящего MCP-сервера по stdio (подпроцесс `python -m hep.mcp_server`).
- `make_task(...)`, `make_draft(...)` — конструкторы предусловий (запись напрямую, без ещё не готовых функций ядра).
- `BotHarness` — `Bot` на `FakeAdapter` с короткими методами «написал / нажал / что видит человек».
"""
import asyncio
import base64
import concurrent.futures
import contextlib
import json
import os
import re
import sys
import threading
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from hep import clock, haatpay, setup, slots, store, templates
from hep.bot import app
from hep.bot.adapter import FakeAdapter
from hep.config import REPO_ROOT, Config, load_config
from hep.core import _task, deadlines, executors, mandate

DISPATCHER_CHAT = 1
DISPATCHER_USERNAME = "disp"
DEFAULT_SKILL = "dev.review"

# Все ключи настроек, которые читает hep.config.load_config (каждый задаётся явно: "" = не задано).
HEP_KEYS = ("HEP_TG_TOKEN", "HEP_DISPATCHERS", "HEP_PRINCIPAL_TG", "HEP_MANDATE", "HEP_FEE_PCT",
            "HEP_DRAFT_REWARD", "HEP_GEO_LENIENT", "HEP_TZ", "HEP_DATA", "HEP_AGENT_ID")


def hep_env_values(cfg: Config, **overrides) -> dict:
    """Значения всех HEP_* ключей по cfg. Пустая строка — «не задано»; не-HEP переменные не трогаются."""
    values = {
        "HEP_TG_TOKEN": cfg.tg_token or "",
        "HEP_DISPATCHERS": ",".join(cfg.dispatchers),
        "HEP_PRINCIPAL_TG": cfg.principal_tg or "",
        "HEP_MANDATE": cfg.mandate,
        "HEP_FEE_PCT": str(cfg.fee_pct),
        "HEP_DRAFT_REWARD": f"{cfg.draft_reward_min}-{cfg.draft_reward_max}:{cfg.draft_reward_default}",
        "HEP_GEO_LENIENT": "1" if cfg.geo_lenient else "",
        "HEP_TZ": cfg.tz,
        "HEP_DATA": str(cfg.data_dir),
        "HEP_AGENT_ID": cfg.agent_id or "",
    }
    unknown = set(overrides) - set(HEP_KEYS)
    if unknown:
        raise ValueError(f"неизвестные ключи HEP_*: {sorted(unknown)}")
    values.update(overrides)
    return values


def hep_env(monkeypatch, cfg: Config, **overrides) -> None:
    """monkeypatch.setenv для каждого HEP_* ключа (см. hep_env_values)."""
    for key, value in hep_env_values(cfg, **overrides).items():
        monkeypatch.setenv(key, value)


# ---------------------------------------------------------------------------------------------- база

def init_db(tmp_path, **cfg_overrides):
    """`setup.init` в `tmp_path` + исполнитель-диспетчер tg1 (@disp, навык dev.review). -> (cfg, conn).
    `cfg_overrides` — поля `Config` (например `fee_pct=20`, `dispatchers=("disp", "tg9")`)."""
    fields = {"data_dir": Path(tmp_path), "dispatchers": (DISPATCHER_USERNAME,), "principal_tg": None}
    fields.update(cfg_overrides)
    cfg = Config(**fields)
    conn = store.connect(cfg.db_path)
    setup.init(conn, cfg)
    executors.register_executor(conn, chat_id=DISPATCHER_CHAT, username=DISPATCHER_USERNAME, name="Диспетчер")
    executors.set_skills(conn, f"tg{DISPATCHER_CHAT}", [DEFAULT_SKILL])
    return cfg, conn


# ---------------------------------------------------------------------------------------------- MCP

class McpClient:
    """Синхронная обёртка над настоящим MCP-клиентом по stdio.

    Сервер — подпроцесс `python -m hep.mcp_server` (cwd — корень репозитория), живёт от `start()` до `close()`
    (или `with McpClient(cfg) as client:`). В окружении подпроцесса явно задан КАЖДЫЙ ключ HEP_* (по `cfg`;
    "" = не задано), поэтому `.env` репозитория не влияет; `HEP_DATA` = `cfg.data_dir`, `HEP_AGENT_ID` = `agent_id`
    (по умолчанию claude-code). stderr сервера пишется в `<data_dir>/mcp-server.stderr.log` (свойство `stderr`)."""

    def __init__(self, cfg: Config, *, agent_id: str = "claude-code", env: dict | None = None, timeout: float = 30):
        self.cfg = cfg
        self.agent_id = agent_id
        self.timeout = timeout
        self.stderr_path = Path(cfg.data_dir) / "mcp-server.stderr.log"
        base = {k: v for k, v in os.environ.items() if not k.startswith("HEP_")}
        base.update(hep_env_values(cfg, HEP_AGENT_ID=agent_id, **(env or {})))
        self._params = StdioServerParameters(command=sys.executable, args=["-m", "hep.mcp_server"],
                                             env=base, cwd=str(REPO_ROOT))
        self.init_result = None
        self._loop = None
        self._thread = None
        self._main = None
        self._ready = threading.Event()
        self._stop = None
        self._session = None
        self._errlog = None

    # --- жизненный цикл ---
    def start(self) -> "McpClient":
        """Запустить сервер и выполнить initialize. При любой неудаче (сервер умер до initialize, таймаут)
        подпроцесс, поток и лог закрываются, исключение поднимается дальше."""
        try:
            self.stderr_path.parent.mkdir(parents=True, exist_ok=True)
            self._errlog = open(self.stderr_path, "w", encoding="utf-8")
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-client", daemon=True)
            self._thread.start()
            self._main = asyncio.run_coroutine_threadsafe(self._run(), self._loop)
            left = self.timeout
            while not self._ready.wait(0.1):
                left -= 0.1
                if self._main.done():
                    self._main.result()                 # сервер не стартовал: поднять исходную ошибку
                    raise RuntimeError("MCP-клиент завершился до initialize")
                if left <= 0:
                    raise TimeoutError("MCP-сервер не ответил на initialize")
        except BaseException:
            self.close()
            raise
        return self

    async def _run(self) -> None:
        self._stop = asyncio.Event()
        async with stdio_client(self._params, errlog=self._errlog) as (read, write):
            async with ClientSession(read, write) as session:
                self.init_result = await session.initialize()
                self._session = session
                self._ready.set()
                await self._stop.wait()

    def close(self) -> None:
        """Остановить сервер и клиентский поток. Идемпотентно; не бросает исключений."""
        loop, self._loop = self._loop, None
        if loop is None:
            return
        try:
            if self._main is not None:
                if self._ready.is_set() and self._stop is not None:
                    loop.call_soon_threadsafe(self._stop.set)          # штатно: выйти из stdio_client
                    done, _ = concurrent.futures.wait([self._main], timeout=10)
                else:
                    done = set()
                if not done:
                    self._main.cancel()                                # initialize не завершился: прервать
                    concurrent.futures.wait([self._main], timeout=10)
        except Exception:                                              # noqa: BLE001
            pass
        finally:
            loop.call_soon_threadsafe(loop.stop)
            if self._thread is not None:
                self._thread.join(5)
            if not loop.is_running():
                loop.close()
            if self._errlog is not None:
                self._errlog.close()
                self._errlog = None

    def __enter__(self) -> "McpClient":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    # --- вызовы ---
    def _submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(self.timeout)

    def call(self, name: str, **args) -> tuple[dict, list, bool]:
        """tools/call -> (data, images, is_error). data — JSON из content[0].text (вид задачи или
        {"error", "message", "details"?}); images — [(bytes, mime)] из ImageContent."""
        result = self._submit(self._session.call_tool(name, args))
        texts = [c.text for c in result.content if c.type == "text"]
        if len(texts) != 1:
            raise AssertionError(f"ожидался один текстовый блок в ответе, пришло {len(texts)}: {result.content!r}")
        images = [(base64.b64decode(c.data), c.mime_type) for c in result.content if c.type == "image"]
        return json.loads(texts[0]), images, bool(result.is_error)

    def list_tools(self) -> list:
        return self._submit(self._session.list_tools()).tools

    @property
    def stderr(self) -> str:
        if self._errlog is not None:
            self._errlog.flush()
        try:
            return self.stderr_path.read_text(encoding="utf-8")
        except OSError:
            return ""


# ---------------------------------------------------------------------------------------------- задачи

_STATES_WITH_EXECUTOR = ("accepted", "submitted", "disputed")


def make_task(conn, *, template_ref, state, mandate_id="mnd_demo", executor_id=None, route_to=None, input=None,
              reward=None, ever_submitted=0, redo_count=0, reassign_count=0, excluded=(), result=None,
              extra=None, cfg=None, **overrides) -> dict:
    """Конструктор предусловий: задача сразу в нужном состоянии. Один `store.tx`.

    Настоящее: сделка `haatpay.create_payment` (ключ `pay:<task>`) со списанием с кошелька мандата,
    `mandate.reserve`, сроки через `deadlines` от `clock.now()`, `rendered` через `slots.render`, `terms` как у
    `core.human`. Строка `task` пишется напрямую (`_task.save`), событий и доставок НЕТ. Деньги дальше не
    двигаются (для `settled`/`refunded`/... сделка остаётся открытой: у настоящего пути — `finish_*`).

    - `template_ref` — точная ссылка `id@version` (подойдёт и черновик: статус не проверяется);
    - `state`: pending | offered | accepted | submitted | disputed | settled | refunded | rejected | cancelled |
      expired; для accepted/submitted/disputed нужен `executor_id` (`tg<chat_id>`), иначе `ValueError`;
    - `input` по умолчанию — `example_input` шаблона; `reward` по умолчанию — цена шаблона (fixed: amount;
      range: default); `excluded` — id исполнителей, которым задача не предлагается; `result` — результат сдачи
      (для submitted/disputed; по умолчанию `None`); `extra` — содержимое `task['extra']` (payout, refund,
      rejection…); `ever_submitted`/`redo_count`/`reassign_count` — как в таблице `task`;
    - `cfg` — настройки для комиссии в `terms.net_to_executor` (по умолчанию `load_config()`: после
      `hep_env(monkeypatch, cfg)` это тот же `cfg`; без `hep_env` комиссия возьмётся из окружения/`.env`);
    - `**overrides` — любые другие колонки `task` (`decided_by`, `history`, `agent_id`, `deadline_at`, `complete_by`,
      `review_by`, `accept_by`, `work_by`, `created_at`…): перекрывают то, что вычислил помощник.
    Возвращает словарь задачи (как `_task.load`)."""
    if state not in _task.STATES:
        raise ValueError(f"неизвестное состояние задачи: {state!r}")
    if state in _STATES_WITH_EXECUTOR and not executor_id:
        raise ValueError(f"для state={state!r} нужен executor_id")
    unknown = set(overrides) - set(_task._COLUMNS)
    if unknown:
        raise ValueError(f"make_task: неизвестные колонки task: {sorted(unknown)}")
    tid, _, version = template_ref.partition("@")
    with store.tx(conn):
        record = templates.get_version(conn, tid, version)
        if record is None:
            raise ValueError(f"нет шаблона {template_ref!r}")
        content = record["content"]
        m = store.doc_get(conn, "mandate", mandate_id)
        if m is None:
            raise ValueError(f"нет мандата {mandate_id!r}")
        task_input = dict(content.get("example_input") or {}) if input is None else input
        model = content["reward"]
        price = reward if reward is not None else (model["amount"] if model["model"] == "fixed" else model["default"])
        cfg = cfg if cfg is not None else load_config()
        now = clock.now()
        limits = deadlines.initial(now, content["sla"])
        task_id = store.new_id("tsk")
        deal = haatpay.create_payment(
            conn, payer=m["account"], amount=price, description=f"Задача {task_id}: {content['title']}",
            metadata={"task_id": task_id, "template": record["ref"], "mandate": m["id"]}, idem_key=f"pay:{task_id}")
        assessed = record["assessed"]
        task = {
            "id": task_id, "state": state, "mandate_id": m["id"], "principal_id": m["principal"]["id"],
            "agent_id": "test-agent", "template_ref": record["ref"], "executor_id": executor_id,
            "route_to": route_to, "parent_task": None, "reward": price, "deal_id": deal["id"],
            "idempotency_key": f"mk-{task_id}", "request_hash": templates.content_hash({"task": task_id}),
            "created_at": clock.iso(now), "offered_at": None if state == "pending" else clock.iso(now),
            "deadline_at": limits["deadline_at"], "work_by": limits["work_by"],
            "accept_by": None if state == "pending" else deadlines.accept_by(now, content["sla"], limits["work_by"]),
            "complete_by": (deadlines.complete_by(now, content["sla"], limits["work_by"])
                            if state in ("accepted", "submitted", "disputed") else None),
            "submitted_at": clock.iso(now) if state in ("submitted", "disputed") or ever_submitted else None,
            "review_by": (deadlines.review_by(now, content["sla"], limits["deadline_at"])
                          if state in ("submitted", "disputed") else None),
            "ever_submitted": ever_submitted, "redo_count": redo_count, "reassign_count": reassign_count,
            "input": task_input, "rendered": slots.render(content, task_input), "result": result,
            "excluded": list(excluded), "extra": dict(extra or {}),
            "terms": {"risk": assessed.get("risk"), "evidence": assessed.get("evidence"),
                      "skills": list(assessed.get("skills") or []), "offered_to": route_to,
                      "lenient": cfg.geo_lenient, "net_to_executor": price - haatpay.fee_for(price, cfg.fee_pct)},
            "history": [{"state": state, "at": clock.iso(now), "actor": "test-agent", "note": "make_task"}],
        }
        task.update(overrides)
        _task.save(conn, task)
        mandate.reserve(conn, m["id"], price)
    with store.tx(conn):
        return _task.load(conn, task_id)


_SLUG = re.compile(r"[^a-z0-9]+")


def make_draft(conn, *, inline, principal_id="demo", screened=False, status="draft", blocked_reason=None) -> dict:
    """Черновик в базе без `drafts.py`: `inline` (title, brief, slots[, task_title, input_schema, example_input, tags, sla,
    description]) раскрывается в полный шаблон как `drafts.expand` (reward range 1–100:10, risk R1, redo_limit 1),
    пишется `templates.insert_version(status=…, visibility='private', owner=principal_id, created_by='test-agent')`.
    `content_hash` — хэш самого `inline` (как у настоящего черновика: по нему находится точный дубль).
    id шаблона — `p.<principal_id>/<slug>`, при занятости суффикс -2, -3. `status='blocked'` + `blocked_reason`
    для заблокированного. Возвращает запись версии (`ref`, `content`, `status`, `screened`…)."""
    templates.validate_content(inline, inline=True)
    slug = _SLUG.sub("-", inline["title"].lower()).strip("-")[:40] or "draft"
    with store.tx(conn):
        tid, n = f"p.{principal_id}/{slug}", 1
        while conn.execute("SELECT 1 FROM template WHERE id = ?", (tid,)).fetchone():
            n += 1
            tid = f"p.{principal_id}/{slug}-{n}"
        content = {
            "hep": "0.0", "id": tid, "version": "0.0.1", "title": inline["title"], "brief": inline["brief"],
            "slots": inline["slots"],
            **{k: inline[k] for k in ("task_title", "input_schema", "example_input", "description", "tags")
               if k in inline},
            "reward": {"currency": "HAT", "model": "range", "min": 1, "max": 100, "default": 10},
            "sla": inline.get("sla") or {"accept_within": "PT12H", "complete_within": "PT24H", "review_within": "PT12H"},
            "evidence": {"level": slots.derive_evidence(inline["slots"])},
            "safety": {"risk_class": "R1", "executor_may_abort": True, "prohibited": []},
            "redo_limit": 1,
        }
        assessed = {"risk": "R1", "evidence": content["evidence"]["level"], "skills": [], "reward": content["reward"]}
        record = templates.insert_version(
            conn, content, status="draft", visibility="private", owner=principal_id, created_by="test-agent",
            assessed=assessed, content_hash=templates.content_hash(inline), screened=screened)
        if status != "draft" or blocked_reason is not None:
            fields = {"status": status}
            if blocked_reason is not None:
                fields["blocked_reason"] = blocked_reason
            templates.set_status(conn, tid, content["version"], **fields)
        return templates.get_version(conn, tid, content["version"])


# ---------------------------------------------------------------------------------------------- бот

_REGISTRIES = ("COMMANDS", "CALLBACKS", "AWAITING", "RENDERERS")


class BotHarness:
    """`Bot(FakeAdapter(), cfg)` со своим соединением к той же базе (как отдельный процесс бота).

    Методы `send_text`, `press`, `press_label`, `send_location`, `send_photo` кладут входящее в `FakeAdapter` и
    делают `step(poll_timeout=0)`; `username` по умолчанию берётся у зарегистрированного исполнителя `tg<chat>`
    (иначе `Bot.step` затёр бы ник диспетчера — T10). `step()` — пустой шаг (доставка событий, таймеры).

    Изоляция реестров: на время жизни харнесса реестры `hep.bot.app` (команды, кнопки, ожидания, рендереры)
    заменены свежими, модули-обработчики импортированы заново (другие тесты подменяют реестры и теряют
    регистрации). `close()` возвращает всё как было — ВСЕГДА вызывайте `close()` (или `with BotHarness(...)`),
    иначе следующие тесты увидят чужие реестры."""

    def __init__(self, cfg: Config, conn=None, adapter=None):
        import hep.bot as bot_pkg
        self._bot_pkg = bot_pkg
        self._closed = False
        self._saved_registries = {n: getattr(app, n) for n in _REGISTRIES}
        self._saved_modules = {n: sys.modules.get(n) for n in app.HANDLER_MODULES}
        self._saved_attrs = {n.rsplit(".", 1)[1]: getattr(bot_pkg, n.rsplit(".", 1)[1], None)
                             for n in app.HANDLER_MODULES}
        self._owns_conn = conn is None            # закрываем только соединение, созданное харнессом
        self.cfg = cfg
        self.adapter = adapter if adapter is not None else FakeAdapter()
        self.bot = None
        self.conn = conn
        try:
            for name in _REGISTRIES:
                setattr(app, name, {})
            for name in app.HANDLER_MODULES:
                sys.modules.pop(name, None)
                if hasattr(bot_pkg, name.rsplit(".", 1)[1]):
                    delattr(bot_pkg, name.rsplit(".", 1)[1])
            self.bot = app.Bot(self.adapter, cfg, conn)
            self.conn = self.bot.conn
        except BaseException:
            self.close()                          # конструктор не вернулся: __exit__ не будет, восстанавливаем сами
            raise

    def __enter__(self) -> "BotHarness":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- вход ---
    def _username(self, chat: int, username):
        if username is not None:
            return username
        doc = executors.get_executor(self.conn, f"tg{chat}")
        return doc.get("username") if doc else None

    def step(self, poll_timeout: int = 0) -> None:
        self.bot.step(poll_timeout)

    def send_text(self, chat: int, text: str, *, username=None, name=None) -> None:
        self.adapter.push_text(chat, text, username=self._username(chat, username), name=name)
        self.step()

    def press(self, chat: int, data: str, *, message_id: int = 0, username=None, name=None) -> None:
        self.adapter.push_button(chat, data, message_id=message_id, username=self._username(chat, username), name=name)
        self.step()

    def press_label(self, chat: int, label: str, *, username=None) -> str:
        """Нажать кнопку, подпись которой содержит `label` (в самом свежем сообщении, где она есть).
        Возвращает `callback_data` нажатой кнопки; нет такой кнопки — AssertionError со списком подписей."""
        for message in reversed([m for m in self.adapter.outbox if m["chat_id"] == chat and m["buttons"]]):
            for row in message["buttons"]:
                for text, data in row:
                    if label in text:
                        self.press(chat, data, message_id=message["message_id"], username=username)
                        return data
        raise AssertionError(f"у чата {chat} нет кнопки «{label}»; есть: {[b[0] for b in self.buttons(chat)]}")

    def send_location(self, chat: int, lat: float, lon: float, *, live: bool = False, accuracy_m=None, date: int = 0,
                      username=None) -> None:
        self.adapter.push_location(chat, lat, lon, live=live, accuracy_m=accuracy_m, date=date,
                                   username=self._username(chat, username))
        self.step()

    def send_photo(self, chat: int, file_id: str, content: bytes | None = None, *, unique_id=None, caption=None,
                   date: int = 0, source: str = "telegram_photo", username=None) -> None:
        self.adapter.push_photo(chat, file_id, content, unique_id=unique_id, caption=caption, date=date,
                                source=source, username=self._username(chat, username))
        self.step()

    # --- что видит человек ---
    def last_text(self, chat: int) -> str | None:
        message = self.adapter.last(chat)
        return message["text"] if message else None

    def texts(self, chat: int) -> list[str]:
        return self.adapter.texts(chat)

    def buttons(self, chat: int) -> list[tuple[str, str]]:
        """Плоский список кнопок (подпись, callback_data) последнего сообщения с кнопками."""
        return self.adapter.buttons(chat)

    def close(self) -> None:
        """Вернуть реестры и модули-обработчики в прежнее состояние; закрыть соединение, если его создал
        харнесс (переданное снаружи не трогаем). Идемпотентно."""
        if self._closed:
            return
        self._closed = True
        try:
            if self._owns_conn and self.conn is not None:
                self.conn.close()
        finally:
            for name, registry in self._saved_registries.items():
                setattr(app, name, registry)
            for name, module in self._saved_modules.items():
                short = name.rsplit(".", 1)[1]
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
                if self._saved_attrs[short] is None:
                    if hasattr(self._bot_pkg, short):
                        delattr(self._bot_pkg, short)
                else:
                    setattr(self._bot_pkg, short, self._saved_attrs[short])


@contextlib.contextmanager
def bot_harness_ctx(cfg: Config, conn=None, adapter=None):
    """`with bot_harness_ctx(cfg) as bot: …` — то же, что `with BotHarness(cfg) as bot`; закрытие гарантировано."""
    harness = BotHarness(cfg, conn, adapter)
    try:
        yield harness
    finally:
        harness.close()


@pytest.fixture
def bot_harness():
    """Фикстура-фабрика: `bot = bot_harness(cfg)` (можно несколько). Все созданные харнессы закрываются в обратном
    порядке при завершении теста, даже если тест упал. Подключение в тестовом модуле:
    `from tests.helpers import bot_harness  # noqa: F401` (импортированная фикстура видна модулю)."""
    made: list[BotHarness] = []

    def make(cfg: Config, conn=None, adapter=None) -> BotHarness:
        harness = BotHarness(cfg, conn, adapter)
        made.append(harness)
        return harness

    try:
        yield make
    finally:
        for harness in reversed(made):
            harness.close()
