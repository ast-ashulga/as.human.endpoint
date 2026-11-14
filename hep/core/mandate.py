"""Проверки мандата, ledger, get_mandate (docs/protocol.md#мандат).

T06 (R4): `load_checked`, `check_template`, `check_budget`, `reserve`, `settle`, `release`.
T20: `load_owned` (проверка для чтения и закрытия, R23) и `get_mandate`.

Порядок проверок: мандат существует → не отозван → не истёк → агент совпадает → шаблон
разрешён → черновики разрешены → награда ≤ per_task → резерв + потрачено + награда ≤ total.
Кошелёк (insufficient_funds) проверяет ХаатПэй следующим шагом, ошибки у них разные.

Ledger (`mandate.ledger`): `reserved` — сумма в открытых сделках, `spent` — выплачено.
Инвариант: reserve(n) при создании сделки, затем РОВНО одно из settle(n) (выплата) или
release(n) (возврат); `reserved` не уходит в минус. reserve/settle/release меняют документ
и потому вызываются только внутри транзакции (`store.tx`) вместе с движением денег.
"""
from fnmatch import fnmatchcase

from hep import clock, haatpay, store
from hep.errors import HepError


def _resolve_id(mandate_id, cfg):
    """mandate_id=None — мандат из настройки HEP_MANDATE (`cfg.mandate`; без `cfg` читается окружение)."""
    if mandate_id is None:
        if cfg is None:
            from hep.config import load_config

            cfg = load_config()
        return cfg.mandate
    return mandate_id


def _load_doc(conn, mandate_id) -> dict:
    """Документ мандата или `no_mandate` (нестроковый id — такого мандата нет)."""
    m = store.doc_get(conn, "mandate", mandate_id) if isinstance(mandate_id, str) else None
    if m is None:
        raise HepError("no_mandate", "Мандат не найден")
    return m


def _check_agent(m: dict, agent_id) -> None:
    """Агент обязателен; нет поля agent — не «любой», а чужой (даже при agent == '*' нужен непустой agent_id)."""
    if not agent_id or not isinstance(agent_id, str) or m.get("agent") not in ("*", agent_id):
        raise HepError("agent_mismatch", "Мандат выдан другому агенту")


def load_checked(conn, mandate_id, agent_id, *, cfg=None) -> dict:
    """Загрузить мандат и проверить его по порядку: `no_mandate` → `mandate_revoked` →
    `mandate_expired` → `agent_mismatch`. `mandate_id=None` — мандат из настройки HEP_MANDATE
    (`cfg.mandate`; без `cfg` читается окружение). Пока мандат не проверен, о шаблонах и
    исполнителях ничего не сообщается: сообщения не раскрывают лишнего. Возвращает документ мандата."""
    mandate_id = _resolve_id(mandate_id, cfg)
    m = _load_doc(conn, mandate_id)
    if m.get("status") != "active":
        raise HepError("mandate_revoked", "Мандат отозван")
    valid_until = m.get("valid_until")
    if valid_until is not None:
        try:
            expired = clock.now() > clock.parse_iso(valid_until)   # «до» — включительно
        except (ValueError, TypeError, AttributeError):
            expired = True                                         # непонятный срок — не бессрочный
        if expired:
            raise HepError("mandate_expired", "Срок мандата истёк")
    _check_agent(m, agent_id)
    return m


def load_owned(conn, mandate_id, agent_id, *, cfg=None) -> dict:
    """Мандат для чтения и закрытия (R23): только `no_mandate` → `agent_mismatch`; статус и срок не
    проверяются, поэтому отозванный или истёкший мандат не мешает прочитать, отменить, принять или
    оспорить уже открытую задачу. Пустой/нестроковый `agent_id` и мандат без поля `agent` — `agent_mismatch`
    (как у `load_checked`). Ничего не пишет. Создание задачи (`human`) и `get_mandate` идут через `load_checked`."""
    m = _load_doc(conn, _resolve_id(mandate_id, cfg))
    _check_agent(m, agent_id)
    return m


def check_template(mandate: dict, template_id: str, is_draft: bool) -> None:
    """Маска `templates` (fnmatch, регистр важен; нет масок — ничего не разрешено) → `template_denied`;
    черновик при `allow_drafts` не True → `drafts_denied` (флаг по умолчанию выключен)."""
    masks = mandate.get("templates") or []
    if not any(fnmatchcase(template_id, mask) for mask in masks):
        raise HepError("template_denied", "Этот шаблон мандатом не разрешён")
    if is_draft and mandate.get("allow_drafts") is not True:
        raise HepError("drafts_denied", "Мандат не разрешает черновики")


def check_budget(mandate: dict, reward: int) -> None:
    """`reward > per_task` → `over_limit`; `reserved + spent + reward > total` → `no_budget`.
    Не заданный лимит не ограничивает."""
    limits = mandate.get("limits") or {}
    ledger = mandate.get("ledger") or {}
    per_task = limits.get("per_task")
    if per_task is not None and reward > per_task:
        raise HepError("over_limit", "Награда выше лимита мандата на одну задачу", {"per_task": per_task})
    total = limits.get("total")
    used = ledger.get("reserved", 0) + ledger.get("spent", 0)
    if total is not None and used + reward > total:
        raise HepError(
            "no_budget", "Бюджет мандата исчерпан", {"total": total, "used": used, "reward": reward}
        )


def _amount(amount) -> int:
    if type(amount) is not int or amount < 1:
        raise HepError("bad_amount", "Сумма должна быть целым числом хаатиков не меньше 1", {"amount": repr(amount)})
    return amount


def _load_for_update(conn, mandate_id, cfg) -> tuple[str, dict]:
    if not conn.in_transaction:
        raise RuntimeError("mandate: операция с ledger вызвана вне транзакции (store.tx)")
    mandate_id = _resolve_id(mandate_id, cfg)
    m = _load_doc(conn, mandate_id)
    ledger = m.setdefault("ledger", {})
    ledger.setdefault("reserved", 0)
    ledger.setdefault("spent", 0)
    return mandate_id, m


def reserve(conn, mandate_id: str | None, amount: int, *, cfg=None) -> dict:
    """reserved += amount (сделка открыта); `mandate_id=None` — мандат из HEP_MANDATE. Лимиты проверяет `check_budget` до оплаты. Возвращает мандат."""
    amount = _amount(amount)
    mandate_id, m = _load_for_update(conn, mandate_id, cfg)
    m["ledger"]["reserved"] += amount
    store.doc_put(conn, "mandate", mandate_id, m)
    return m


def settle(conn, mandate_id: str | None, amount: int, *, cfg=None) -> dict:
    """Выплата: reserved −= amount, spent += amount. Резерва меньше суммы → `bad_state`
    (ledger не двигается: нарушенный инвариант не прячем, а откатываем вызывающую транзакцию).
    Статус и срок мандата не проверяются: уже открытые сделки закрываются всегда."""
    amount = _amount(amount)
    mandate_id, m = _load_for_update(conn, mandate_id, cfg)
    if m["ledger"]["reserved"] < amount:
        raise HepError("bad_state", "В резерве мандата меньше выплачиваемой суммы",
                       {"reserved": m["ledger"]["reserved"], "amount": amount})
    m["ledger"]["reserved"] -= amount
    m["ledger"]["spent"] += amount
    store.doc_put(conn, "mandate", mandate_id, m)
    return m


def release(conn, mandate_id: str | None, amount: int, *, cfg=None) -> dict:
    """Возврат: reserved −= amount (в spent не попадает). Резерва меньше суммы → `bad_state`."""
    amount = _amount(amount)
    mandate_id, m = _load_for_update(conn, mandate_id, cfg)
    if m["ledger"]["reserved"] < amount:
        raise HepError("bad_state", "В резерве мандата меньше возвращаемой суммы",
                       {"reserved": m["ledger"]["reserved"], "amount": amount})
    m["ledger"]["reserved"] -= amount
    store.doc_put(conn, "mandate", mandate_id, m)
    return m


def get_mandate(conn, *, agent_id, mandate_id=None) -> dict:
    """Полномочия агента (`docs/agent-interface.md#get_mandate`). Своя транзакция; мандат проверяется
    теми же четырьмя шагами, что и в `human` (`load_checked`). Ничего не пишет.

    `available_now` — сколько можно потратить на одну задачу прямо сейчас:
    `max(0, min(per_task, total − reserved − spent, balance))`; не заданный лимит в `min` не входит.
    `telegram_connected` — у принципала указан `telegram` и ему соответствует зарегистрированный в боте
    человек (туда уходят сданные результаты; `events.principal_recipient`)."""
    from hep.core import events      # поздний импорт: без цикла, если events начнёт импортировать mandate

    with store.tx(conn):
        m = load_checked(conn, mandate_id, agent_id)
        principal = m.get("principal") or {}
        limits = dict(m.get("limits") or {})
        ledger = m.get("ledger") or {}
        reserved, spent = ledger.get("reserved", 0), ledger.get("spent", 0)
        balance = haatpay.balance(conn, m.get("account"))
        caps = [balance]
        if limits.get("per_task") is not None:
            caps.append(limits["per_task"])
        if limits.get("total") is not None:
            caps.append(limits["total"] - reserved - spent)
        return {
            "id": m["id"], "status": m.get("status"), "valid_until": m.get("valid_until"),
            "principal": {"name": principal.get("name"), "kind": principal.get("kind")},
            "account": m.get("account"), "balance": balance,
            "templates": list(m.get("templates") or []), "allow_drafts": m.get("allow_drafts") is True,
            "limits": limits, "reserved": reserved, "spent": spent,
            "telegram_connected": events.principal_recipient(conn, m) is not None,
            "available_now": max(0, min(caps)),
        }
