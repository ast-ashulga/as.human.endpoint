"""Движок диалога по слотам. Заглушка T01; пишет T11. SLOT_UI = {type: модуль slot_ui}."""

SLOT_UI: dict = {}


def start(ctx, task_id) -> None:
    raise NotImplementedError


def on_input(ctx) -> None:
    """Проверяет значение ещё раз через slots.check_value перед записью в answers."""
    raise NotImplementedError


def resume(ctx) -> None:
    raise NotImplementedError
