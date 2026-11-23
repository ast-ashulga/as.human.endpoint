"""Фасад ядра: реэкспорт публичных функций для агента (MCP, консоль) и бота.
Действия диспетчера сюда не входят: их импортирует только бот из отдельного подмодуля."""
from hep.core.authoring import add_template, fork_template
from hep.core.create import human
from hep.core.executors import get_executor, is_dispatcher, register_executor
from hep.core.lifecycle import abort, available_tasks, cancel_task, hide, my_tasks, submit, take
from hep.core.mandate import get_mandate
from hep.core.review import review_task
from hep.core.timers import sweep
from hep.core.views import executor_view, get_task, list_tasks, task_photos, wallet_view
from hep.templates import find_for_mandate as find_templates
from hep.templates import get_for_mandate as get_template

__all__ = [
    # агент (MCP, консоль)
    "human", "get_task", "list_tasks", "review_task", "cancel_task", "get_mandate",
    "find_templates", "get_template", "add_template", "fork_template", "task_photos",
    # исполнитель (бот)
    "register_executor", "get_executor", "is_dispatcher", "available_tasks", "my_tasks",
    "take", "hide", "abort", "submit", "executor_view", "wallet_view",
    # таймеры
    "sweep",
]
