"""human(): создать задачу по проверенному шаблону (T14 — скелет; полный вызов с описанием на месте — T21).

Порядок (docs/protocol.md «Вызов human», docs/agent-interface.md «Порядок проверок»):
конверт → мандат → идемпотентность → шаблон (+ маска мандата) → input и подстановка → награда →
адресат (`not_eligible`) и `parent_task` → бюджет мандата → оплата в сделку → задача `offered` →
резерв мандата → событие `task.offered`. Всё после конверта — одна транзакция: при любой ошибке не
остаётся ни сделки, ни задачи, ни резерва. О шаблонах и исполнителях до проверки мандата ничего не
сообщается. Стоп-лист по отрендеренному тексту (`moderation.check_rendered`) добавляет T21/T31.
"""
import uuid

import jsonschema

from hep import clock, haatpay, slots, store, templates
from hep.config import load_config
from hep.core import _task, deadlines, events, executors, mandate, timers, views
from hep.errors import HepError

_MAX_STR = 200


def _envelope(template, input, reward, route_to, parent_task, idempotency_key) -> None:
    """Шаг 1: типы аргументов. Ничего не говорит о мандате, шаблонах и исполнителях."""
    def bad(message, **details):
        return HepError("bad_input", message, details)

    if not (isinstance(template, dict) or (isinstance(template, str) and template.strip())):
        raise bad("template: нужна ссылка на шаблон (строка) или описание (объект)")
    if input is not None and not isinstance(input, dict):
        raise bad("input должен быть объектом")
    if reward is not None and (type(reward) is not int):
        raise bad("reward должен быть целым числом хаатиков")
    for name, value in (("route_to", route_to), ("parent_task", parent_task),
                        ("idempotency_key", idempotency_key)):
        if value is not None and not (isinstance(value, str) and value.strip() and len(value) <= _MAX_STR):
            raise bad(f"{name} должен быть непустой строкой не длиннее {_MAX_STR} символов")


def _input_error(err) -> HepError:
    """bad_input с путём к полю и фрагментом схемы, чтобы агент исправился за один шаг."""
    path = list(err.absolute_path)
    fragment = err.schema
    props = err.schema.get("properties") or {} if isinstance(err.schema, dict) else {}
    if err.validator == "required":
        missing = [k for k in err.validator_value if k not in err.instance]
        path.append(missing[0])
        message = f"Не передано обязательное поле «{missing[0]}»"
        fragment = props.get(missing[0], fragment)
    elif err.validator == "additionalProperties":
        extra = sorted(k for k in err.instance if k not in props)
        path.append(extra[0])
        message = f"Лишнее поле «{extra[0]}»: такого в input нет"
    else:
        message = f"Поле «{'/'.join(map(str, path)) or 'input'}»: {err.message}"
    return HepError("bad_input", message, {"path": "/" + "/".join(str(p) for p in path), "schema": fragment})


def _validate_input(content: dict, input: dict) -> None:
    schema = content.get("input_schema")
    if not schema:
        return
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(input),
                    key=lambda e: [str(p) for p in e.absolute_path])
    if errors:
        raise _input_error(errors[0])


def _reward(content: dict, reward) -> int:
    model = content["reward"]
    if model["model"] == "fixed":
        if reward is not None and reward != model["amount"]:
            raise HepError("bad_reward", f"У шаблона фиксированная награда {model['amount']} ħ",
                           {"price": model["amount"]})
        return model["amount"]
    value = model["default"] if reward is None else reward
    if not model["min"] <= value <= model["max"]:
        raise HepError("bad_reward", f"Награда вне коридора {model['min']}–{model['max']} ħ",
                       {"min": model["min"], "max": model["max"]})
    return value


def _response(conn, task: dict, record: dict, notices: list[str], created: bool = False) -> dict:
    view = views.agent_view(conn, task)
    view["template"] = {"ref": record["ref"], "status": record["status"], "screened": record["screened"],
                        "created": created}
    view["terms"] = views.terms_view(task)
    view["notices"] = notices
    return view


def human(conn, *, agent_id, template, input=None, reward=None, route_to=None, parent_task=None,
          mandate_id=None, idempotency_key=None, cfg=None) -> dict:
    """Создать задачу для человека по ссылке на проверенный шаблон. Своя транзакция.
    Ответ: вид задачи для агента + `terms` + `notices` + `next`."""
    _envelope(template, input, reward, route_to, parent_task, idempotency_key)
    input = {} if input is None else input
    try:
        request_hash = templates.content_hash({"template": template, "input": input, "reward": reward,
                                               "route_to": route_to, "parent_task": parent_task})
    except (TypeError, ValueError):
        raise HepError("bad_input", "input должен состоять из значений JSON") from None
    cfg = cfg or load_config()
    key = idempotency_key if idempotency_key is not None else uuid.uuid4().hex     # R3

    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id, cfg=cfg)               # шаг 2

        row = conn.execute("SELECT id, request_hash FROM task WHERE mandate_id = ? AND idempotency_key = ?",
                           (m["id"], key)).fetchone()                                # шаг 3
        if row is not None:
            if row["request_hash"] != request_hash:
                raise HepError("idempotency_conflict",
                               "Этот idempotency_key уже использован для другого запроса",
                               {"task_id": row["id"]})
            timers.apply_due(conn, row["id"])
            existing = _task.load(conn, row["id"])
            return _response(conn, existing, views.template_of(conn, existing),
                             ["Повтор запроса: возвращена уже созданная задача, оплата не повторялась."])

        if isinstance(template, dict):                                               # шаг 4
            raise HepError("bad_template", "Описание на месте появится в T21")
        principal_id = (m.get("principal") or {}).get("id")
        if not principal_id:
            raise HepError("bad_state", "В мандате не указан принципал")
        record = templates.resolve(conn, template, principal_id)
        mandate.check_template(m, record["id"], record["status"] == "draft")
        if record["status"] != "verified":
            raise HepError("not_implemented", "Черновики появятся в T23")
        content = record["content"]

        _validate_input(content, input)                                              # шаг 5
        rendered = slots.render(content, input)
        price = _reward(content, reward)                                             # шаг 6
        notices: list[str] = []
        if route_to is not None:
            target = executors.find_by_handle(conn, route_to)
            if target is None:
                notices.append("Исполнитель не зарегистрирован: предложение придёт после /start.")
            elif not executors.has_skills(target, list(record["assessed"].get("skills") or []), cfg):
                raise HepError("not_eligible", "У адресата нет навыков, нужных для этого шаблона",
                               {"skills": list(record["assessed"].get("skills") or [])})
        if parent_task is not None:
            _task.load_for_mandate(conn, parent_task, m["id"])
        mandate.check_budget(m, price)                                               # шаг 7

        task_id = store.new_id("tsk")                                                # шаги 8–9
        now = clock.now()
        sla = content["sla"]
        limits = deadlines.initial(now, sla)
        deal = haatpay.create_payment(
            conn, payer=m["account"], amount=price, description=f"Задача {task_id}: {content['title']}",
            metadata={"task_id": task_id, "template": record["ref"], "mandate": m["id"]},
            idem_key=f"pay:{task_id}",
        )
        assessed = record["assessed"]
        task = {
            "id": task_id, "state": "offered", "mandate_id": m["id"], "principal_id": principal_id,
            "agent_id": agent_id, "template_ref": record["ref"], "executor_id": None, "route_to": route_to,
            "parent_task": parent_task, "reward": price, "deal_id": deal["id"], "idempotency_key": key,
            "request_hash": request_hash, "created_at": clock.iso(now), "offered_at": clock.iso(now),
            "deadline_at": limits["deadline_at"], "work_by": limits["work_by"],
            "accept_by": deadlines.accept_by(now, sla, limits["work_by"]),
            "input": input, "rendered": rendered,
            "terms": {
                "risk": assessed.get("risk"), "evidence": assessed.get("evidence"),
                "skills": list(assessed.get("skills") or []), "offered_to": route_to,
                "lenient": cfg.geo_lenient, "net_to_executor": price - haatpay.fee_for(price, cfg.fee_pct),
            },
            "history": [{"state": "offered", "at": clock.iso(now), "actor": agent_id,
                         "note": f"сделка {price} ħ"}],
        }
        _task.save(conn, task)
        mandate.reserve(conn, m["id"], price, cfg=cfg)
        events.emit(conn, "task.offered", task, {}, cfg=cfg)
        return _response(conn, task, record, notices)
