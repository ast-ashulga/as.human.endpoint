"""Регистрация исполнителя, навыки, псевдоним, роли. Заглушка T01; пишет T06."""


def register_executor(conn, *, chat_id, username, name) -> dict:
    """Повтор регистрации обновляет username/name."""
    raise NotImplementedError


def get_executor(conn, executor_id) -> dict | None:
    raise NotImplementedError


def find_by_handle(conn, handle: str) -> dict | None:
    """'@user' (без учёта регистра) или 'tg123'."""
    raise NotImplementedError


def is_dispatcher(executor: dict, cfg) -> bool:
    raise NotImplementedError


def handle_is_dispatcher(handle: str, cfg) -> bool:
    """Для route_to, даже если адресат не зарегистрирован."""
    raise NotImplementedError


def has_skills(executor: dict, skills: list[str], cfg) -> bool:
    """Диспетчер — все навыки."""
    raise NotImplementedError


def set_skills(conn, executor_id, skills: list[str]) -> dict:
    """Добавляет к имеющимся."""
    raise NotImplementedError


def list_executors(conn) -> list[dict]:
    raise NotImplementedError


def busy_task(conn, executor_id) -> str | None:
    """Id задачи в accepted."""
    raise NotImplementedError
