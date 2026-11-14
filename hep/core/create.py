"""human(): создать задачу по ссылке на шаблон или по описанию на месте (T14 — скелет, T21 — целиком).

Порядок (docs/protocol.md «Вызов human», docs/agent-interface.md «Порядок проверок»):
1 конверт → 2 мандат → 3 идемпотентность → 4 шаблон (ссылка: `templates.resolve`; описание:
`allow_drafts` мандата, затем `drafts.resolve_inline` + та же проверка годности для новой задачи, R49) и
маска/черновики мандата →
5 input (с `default` из `input_schema`, R71), подстановка, стоп-лист по отрендеренному тексту и названию (R69) → 6 награда (черновик — коридор песочницы),
риск черновика, адресат (`not_eligible`), `parent_task` → 7 бюджет мандата → 8 оплата в сделку →
9 задача `pending` (первая задача непроверенного черновика, не адресованная диспетчеру) или `offered`,
резерв мандата, события. Шаги 2–9 — одна транзакция: при любой ошибке не остаётся ни черновика, ни
сделки, ни задачи, ни резерва, ни события. О шаблонах и исполнителях до проверки мандата ничего не сообщается.
"""
import copy
import re
import uuid

import jsonschema

from hep import clock, drafts, haatpay, moderation, slots, store, templates
from hep.config import load_config
from hep.core import _task, deadlines, events, executors, mandate, timers, views
from hep.errors import HepError

_MAX_STR = 200
_DRAFT_RISKS = ("R0", "R1")   # черновик выше R1 → risk_not_allowed
# адресат: `@username` или `tg<цифры>` (agent-interface.md#route_to); только ASCII, без пробелов (R10)
_ROUTE_TO = re.compile(r"@[A-Za-z0-9_]+|tg[0-9]+")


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
    if route_to is not None and _ROUTE_TO.fullmatch(route_to) is None:
        raise bad("route_to: нужен @username или tg<chat_id>", route_to=route_to)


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


def _fill_defaults(schema, value):
    """Копия `value` со значениями `default` из схемы (R71): рекурсивно по `properties` объектов, только для
    отсутствующих ключей; в объект, которого агент не передал, ничего не добавляется. Переданное агентом
    (в том числе `null`) не перетирается, `value` не меняется."""
    if not isinstance(value, dict) or not isinstance(schema, dict):
        return copy.deepcopy(value)
    out = copy.deepcopy(value)
    props = schema.get("properties")
    if not isinstance(props, dict):
        return out
    for key, sub in props.items():
        if not isinstance(sub, dict):
            continue
        if key in out:
            out[key] = _fill_defaults(sub, out[key])
        elif "default" in sub:
            out[key] = copy.deepcopy(sub["default"])
    return out


def _validate_input(content: dict, input: dict) -> None:
    schema = content.get("input_schema")
    if not schema:
        if input:
            raise HepError("bad_input", "У шаблона нет input_schema: input не передаётся",
                           {"path": "/"})
        return
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(input),
                    key=lambda e: [str(p) for p in e.absolute_path])
    if errors:
        raise _input_error(errors[0])


def _reward(content: dict, reward, *, is_draft: bool, cfg) -> int:
    if is_draft:                     # коридор песочницы из настроек, а не из содержимого черновика
        model = {"model": "range", "min": cfg.draft_reward_min, "max": cfg.draft_reward_max,
                 "default": cfg.draft_reward_default}
    else:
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
    """Создать задачу для человека: `template` — ссылка (строка) или описание на месте (объект, создаёт или
    переиспользует приватный черновик). Своя транзакция. Ответ: вид задачи для агента + `template`
    {ref, status, screened, created} + `terms` + `notices` + `next`."""
    _envelope(template, input, reward, route_to, parent_task, idempotency_key)
    input = {} if input is None else input
    try:
        request_hash = templates.content_hash({"template": template, "input": input, "reward": reward,
                                               "route_to": route_to, "parent_task": parent_task})
    except (TypeError, ValueError):
        raise HepError("bad_input", "template и input должны состоять из значений JSON") from None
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

        principal_id = (m.get("principal") or {}).get("id")                          # шаг 4
        if not principal_id:
            raise HepError("bad_state", "В мандате не указан принципал")
        created = False
        if isinstance(template, dict):
            # описание на месте — всегда черновик: без права на черновики разбирать его незачем (drafts_denied
            # раньше bad_template / template_rejected); маска и черновик по ссылке — check_template ниже
            if m.get("allow_drafts") is not True:
                raise HepError("drafts_denied", "Мандат не разрешает черновики")
            record, created = drafts.resolve_inline(conn, principal_id=principal_id, agent_id=agent_id,
                                                    inline=template, cfg=cfg)
            if not created:          # дубль: та же годность для новой задачи, что и по ссылке (R49)
                record = templates.resolve(conn, record["ref"], principal_id, for_new_task=True)
        else:
            record = templates.resolve(conn, template, principal_id, for_new_task=True)
        is_draft = record["status"] == "draft"
        mandate.check_template(m, record["id"], is_draft)
        content = record["content"]
        assessed = record["assessed"]

        input = _fill_defaults(content.get("input_schema"), input)                   # шаг 5 (R71)
        _validate_input(content, input)
        rendered = slots.render(content, input)
        moderation.check_rendered(rendered)
        moderation.check_rendered({"brief": rendered["title"]})                      # название задачи (R69)

        price = _reward(content, reward, is_draft=is_draft, cfg=cfg)                 # шаг 6
        if is_draft and assessed.get("risk") not in _DRAFT_RISKS:
            raise HepError("risk_not_allowed", "Черновики выше R1 не допускаются", {"risk": assessed.get("risk")})
        skills = list(assessed.get("skills") or [])
        to_dispatcher = False
        pinned = None
        notices: list[str] = []
        if route_to is not None:
            # тот же признак, что у вида для бота (views._draft_to_dispatcher), R58; во что закрепить — R62
            pinned = executors.dispatcher_route(conn, route_to, cfg)
            to_dispatcher = pinned is not None
            target = executors.find_by_handle(conn, route_to)
            if target is None:
                notices.append("Исполнитель не зарегистрирован: предложение придёт после /start.")
            elif not executors.has_skills(target, skills, cfg):
                raise HepError("not_eligible", "У адресата нет навыков, нужных для этого шаблона",
                               {"skills": skills})
        if parent_task is not None:
            _task.load_for_mandate(conn, parent_task, m["id"])
        mandate.check_budget(m, price)                                               # шаг 7

        task_id = store.new_id("tsk")                                                # шаг 8
        now = clock.now()
        sla = content["sla"]
        limits = deadlines.initial(now, sla)
        deal = haatpay.create_payment(
            conn, payer=m["account"], amount=price, description=f"Задача {task_id}: {content['title']}",
            metadata={"task_id": task_id, "template": record["ref"], "mandate": m["id"]},
            idem_key=f"pay:{task_id}",
        )
        pending = is_draft and not record["screened"] and not to_dispatcher           # шаг 9
        offered_to = route_to          # агенту — ровно то, что он передал (R62a: tg<id> агент не видит)
        if is_draft and not record["screened"] and to_dispatcher:
            # короткий путь мимо pending — только для этого человека: внутренний адрес (take, получатели)
            # закрепляется за его tg<id> (R62); terms.offered_to остаётся аргументом агента (R62a)
            route_to = pinned
        state = "pending" if pending else "offered"
        lenient = assessed.get("evidence") == "L1" and cfg.geo_lenient is True       # R25
        task = {
            "id": task_id, "state": state, "mandate_id": m["id"], "principal_id": principal_id,
            "agent_id": agent_id, "template_ref": record["ref"], "executor_id": None, "route_to": route_to,
            "parent_task": parent_task, "reward": price, "deal_id": deal["id"], "idempotency_key": key,
            "request_hash": request_hash, "created_at": clock.iso(now),
            "offered_at": None if pending else clock.iso(now),
            "deadline_at": limits["deadline_at"], "work_by": limits["work_by"],
            "accept_by": None if pending else deadlines.accept_by(now, sla, limits["work_by"]),
            "input": input, "rendered": rendered,
            "terms": {
                "risk": assessed.get("risk"), "evidence": "L0" if lenient else assessed.get("evidence"),
                "skills": skills, "offered_to": offered_to, "lenient": lenient,
                "net_to_executor": price - haatpay.fee_for(price, cfg.fee_pct),
            },
            "history": [{"state": state, "at": clock.iso(now), "actor": agent_id,
                         "note": f"сделка {price} ħ"}],
        }
        _task.save(conn, task)
        mandate.reserve(conn, m["id"], price, cfg=cfg)
        events.emit(conn, f"task.{state}", task, {}, cfg=cfg)
        if created:
            events.emit(conn, "template.created", None, {"ref": record["ref"], "agent_id": agent_id}, cfg=cfg)
        if is_draft and not record["screened"] and to_dispatcher:
            notices.insert(0, "Задача адресована диспетчеру: взяв её, он одобрит черновик.")
        if created:
            notices.append(f'Для следующих задач этого вида передавайте template: "{record["ref"]}".')
        return _response(conn, task, record, notices, created=created)
