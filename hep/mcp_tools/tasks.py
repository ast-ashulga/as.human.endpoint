"""Инструменты MCP: get_task, list_tasks, review_task, cancel_task (T08, T50).
get_task: wait_seconds (серверное ожидание смены `state` или `updated_at`) и include_photos (фото результата
картинками, R37)."""
import logging
import time
from pathlib import Path

from hep import core
from hep.core import _task
from hep.mcp_tools import Tool, ToolCtx, ToolResult
from hep.mcp_tools.common import bool_arg, check_args, int_arg, ok, str_arg

log = logging.getLogger("hep.mcp_tools.tasks")

_MANDATE = {"type": "string", "description": "Мандат, под которым создана задача; по умолчанию — мандат сервера."}
_TASK_ID = {"type": "string", "description": "Идентификатор задачи tsk_…"}


WAIT_MAX = 55          # agent-interface.md: wait_seconds 0–55 (укладывается в таймауты клиентов)
POLL_INTERVAL = 1.0    # опрос состояния раз в секунду
LIST_DEFAULT = 20      # R27/R42: агенту limit 1..100 (ядро принимает до 200 для консоли)
LIST_MAX = 100
PHOTO_MIME = "image/jpeg"


def _marker(conn, task_id: str) -> tuple:
    """(state, updated_at) строки задачи: по смене любого из двух ожидание заканчивается. Одиночный SELECT
    без транзакции (isolation_level=None) — писателей не блокирует."""
    row = conn.execute("SELECT state, updated_at FROM task WHERE id = ?", (task_id,)).fetchone()
    return (row["state"], row["updated_at"]) if row else (None, None)


def _photos(conn, task_id: str, media_dir: Path) -> list[tuple[bytes, str]]:
    images = []
    root = Path(media_dir).resolve()
    for path in core.task_photos(conn, task_id):
        try:
            resolved = Path(path).resolve()
            if not resolved.is_relative_to(root):      # путь из базы вне каталога медиа не читаем
                log.warning("фото %s вне %s: пропущено", path, root)
                continue
            images.append((resolved.read_bytes(), PHOTO_MIME))
        except OSError as e:                 # файл удалён/недоступен: остальные фото всё равно отдаём
            log.warning("фото %s не прочитано: %s", path, e)
    return images


def _get_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "mandate_id", "wait_seconds", "include_photos"}, required=("task_id",))
    task_id = str_arg(args, "task_id")
    wait = int_arg(args, "wait_seconds", default=0, lo=0, hi=WAIT_MAX)
    include_photos = bool_arg(args, "include_photos")
    mandate_id = str_arg(args, "mandate_id")

    def view() -> dict:              # core.get_task сам открывает и закрывает короткую транзакцию
        return core.get_task(conn, agent_id=ctx.agent_id, task_id=task_id, mandate_id=mandate_id)

    # маркер ДО первого просмотра: изменение между просмотром и чтением маркера не потеряется
    # (если ленивые таймеры первого просмотра сами сменили задачу — это тоже изменение)
    started = _marker(conn, task_id) if wait > 0 else None
    current = view()                 # владение и мандат проверены до любого ожидания (R45)
    if wait > 0 and current["state"] not in _task.TERMINAL:
        if _marker(conn, task_id) != started:
            current = view()         # изменилось между маркером и просмотром: ответ свежим видом, без ожидания
            wait = 0
        deadline = time.monotonic() + wait
        while wait > 0:                  # между опросами транзакция не держится
            left = deadline - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(POLL_INTERVAL, left))
            current = view()         # заодно применяет ленивые таймеры
            if current["state"] in _task.TERMINAL or _marker(conn, task_id) != started:
                break
    images = _photos(conn, task_id, ctx.cfg.media_dir) if include_photos and "result" in current else []
    return ok(current, images)


def _list_tasks(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"state", "template", "limit", "mandate_id"})
    limit = int_arg(args, "limit", default=LIST_DEFAULT, lo=1, hi=LIST_MAX)
    items = core.list_tasks(conn, agent_id=ctx.agent_id, mandate_id=str_arg(args, "mandate_id"),
                            state=args.get("state"), template=args.get("template"), limit=limit)
    return ok({"tasks": items})


def _review_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "decision", "comment", "mandate_id"}, required=("task_id", "decision"))
    return ok(core.review_task(conn, task_id=str_arg(args, "task_id"), decision=str_arg(args, "decision"),
                               comment=str_arg(args, "comment"), actor="agent", actor_id=ctx.agent_id,
                               mandate_id=str_arg(args, "mandate_id"), cfg=ctx.cfg))


def _cancel_task(conn, args: dict, ctx: ToolCtx) -> ToolResult:
    check_args(args, {"task_id", "reason", "mandate_id"}, required=("task_id", "reason"))
    return ok(core.cancel_task(conn, agent_id=ctx.agent_id, task_id=str_arg(args, "task_id"),
                               reason=str_arg(args, "reason"), mandate_id=str_arg(args, "mandate_id")))


TOOLS: list[Tool] = [
    Tool(
        name="get_task",
        description=("Human Endpoint: задача, созданная вызовом human — состояние и результат. "
                     "Показывает состояние, условия, результат исполнителя (с submitted) и подсказку next. "
                     "wait_seconds (0–55) — держать запрос, пока задача не изменится (состояние или время "
                     "обновления) или не выйдет время. include_photos: true — приложить фото результата "
                     "картинками (до 12); включайте один раз, когда задача в submitted."),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "wait_seconds": {"type": "integer", "minimum": 0, "maximum": WAIT_MAX, "default": 0,
                                 "description": "0–55: держать запрос, пока задача не изменится "
                                                "(или не выйдет время); 0 — ответить сразу."},
                "include_photos": {"type": "boolean", "default": False,
                                   "description": "Приложить фото результата картинками (до 12), когда задача в submitted или дальше."},
                "mandate_id": _MANDATE,
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        handler=_get_task,
    ),
    Tool(
        name="list_tasks",
        description=("Human Endpoint: задачи, созданные вызовом human — список по мандату, новые сверху, в "
                     "кратком виде (task_id, template.ref, state, reward, parent_task, сроки, псевдоним "
                     "исполнителя). Нужен, когда потерян task_id. Ответ: {tasks: [...]}."),
        input_schema={
            "type": "object",
            "properties": {
                "state": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}],
                          "description": "Состояние или список состояний (offered, accepted, submitted, …)."},
                "template": {"type": "string", "description": "id шаблона, например hep.dev/review_merge."},
                "limit": {"type": "integer", "minimum": 1, "maximum": LIST_MAX, "default": LIST_DEFAULT,
                          "description": "Сколько задач вернуть (1–100, по умолчанию 20)."},
                "mandate_id": _MANDATE,
            },
            "additionalProperties": False,
        },
        handler=_list_tasks,
    ),
    Tool(
        name="review_task",
        description=("Human Endpoint: задача, созданная вызовом human — приёмка сданного результата "
                     "(только в состоянии submitted). accept — выплата исполнителю; redo — вернуть на доработку "
                     "(нужен comment); dispute — спор, решает диспетчер (нужен comment)."),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "decision": {"type": "string", "enum": ["accept", "redo", "dispute"]},
                "comment": {"type": "string", "description": "Обязателен для redo и dispute."},
                "mandate_id": _MANDATE,
            },
            "required": ["task_id", "decision"],
            "additionalProperties": False,
        },
        handler=_review_task,
    ),
    Tool(
        name="cancel_task",
        description=("Human Endpoint: задача, созданная вызовом human — отмена. Возможна из pending, offered "
                     "и accepted, пока результат ни разу не сдавался; после первой сдачи — too_late. "
                     "Деньги возвращаются принципалу."),
        input_schema={
            "type": "object",
            "properties": {
                "task_id": _TASK_ID,
                "reason": {"type": "string", "description": "Причина отмены."},
                "mandate_id": _MANDATE,
            },
            "required": ["task_id", "reason"],
            "additionalProperties": False,
        },
        handler=_cancel_task,
    ),
]
