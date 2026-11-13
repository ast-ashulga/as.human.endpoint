"""Ошибки предметной области. Сообщения — по-русски. Замороженный модуль (T01)."""


class HepError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        d = {"error": self.code, "message": self.message}
        if self.details:
            d["details"] = self.details
        return d


# Коды для агента (docs/agent-interface.md#ошибки) — полный список:
AGENT_CODES = {
    "bad_input", "input_rejected", "bad_template", "template_rejected", "template_not_found",
    "template_deprecated", "template_blocked", "risk_not_allowed", "bad_reward", "not_eligible",
    "idempotency_conflict", "no_mandate", "mandate_revoked", "mandate_expired", "agent_mismatch",
    "template_denied", "drafts_denied", "over_limit", "no_budget", "insufficient_funds",
    "task_not_found", "nothing_to_review", "redo_limit", "too_late", "not_implemented",
}

# Внутренние коды (бот, ХаатПэй); агенту не показываются как есть:
INTERNAL_CODES = {
    "task_unavailable",   # задание уже взято/закрыто — «Задание уже недоступно»
    "executor_busy",      # у исполнителя уже есть задание в работе
    "forbidden",          # действие не по роли
    "bad_result",         # результат не прошёл проверку слотов при submit
    "bad_amount", "bad_state",   # ХаатПэй
}
