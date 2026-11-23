"""add_template и fork_template: черновик шаблона без задачи (этап 7, T80).

Порядок как у human с описанием на месте: конверт → мандат (`load_checked`) → `allow_drafts` → шаблон
(`drafts.add_inline` / `drafts.fork_inline`) → маска `templates` мандата на id черновика. Всё — одна транзакция:
при любой ошибке не остаётся ни черновика, ни события. О шаблонах до проверки мандата ничего не сообщается.
Подтверждать черновик здесь нельзя: это делает диспетчер в боте (первая задача по черновику ждёт одобрения).
"""
from hep import drafts, store, templates
from hep.config import load_config
from hep.core import events, mandate
from hep.errors import HepError


def _envelope(**fields) -> None:
    for name, kind in (("template", dict), ("changes", dict), ("ref", str)):
        if name in fields and not isinstance(fields[name], kind):
            raise HepError("bad_input", f"{name}: нужен {'объект' if kind is dict else 'строка-ссылка'}",
                           {name: type(fields[name]).__name__})
    if fields.get("changes") == {}:
        raise HepError("bad_input", "changes: укажите, что изменить")


def _principal(m: dict) -> str:
    principal_id = (m.get("principal") or {}).get("id")
    if not principal_id:
        raise HepError("bad_state", "В мандате не указан принципал")
    if m.get("allow_drafts") is not True:
        raise HepError("drafts_denied", "Мандат не разрешает черновики")
    return principal_id


def _view(record: dict, created: bool) -> dict:
    view = {"ref": record["ref"], "status": record["status"], "screened": record["screened"], "created": created}
    if record["parent"]:
        view["parent"] = record["parent"]
    return view


def _notices(record: dict, created: bool) -> list[str]:
    if not created:
        return [f'Такой шаблон у вас уже есть: передавайте template: "{record["ref"]}".']
    return [f'Черновик создан. Передавайте template: "{record["ref"]}" в human; '
            "первая задача по черновику ждёт одобрения диспетчера."]


def add_template(conn, *, agent_id, template, force=False, mandate_id=None, cfg=None) -> dict:
    """Добавить черновик по описанию на месте (форма inline_template), без задачи. Ответ:
    {template: {ref, status, screened, created} | None, similar: [{ref, score, why}], notices}.
    Похожие шаблоны найдены и force не указан — черновик не создаётся, template None, кандидаты в similar."""
    _envelope(template=template)
    cfg = cfg or load_config()
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id, cfg=cfg)
        principal_id = _principal(m)
        record, created, candidates = drafts.add_inline(
            conn, principal_id=principal_id, agent_id=agent_id, inline=template, cfg=cfg, force=force is True)
        if record is None:
            return {"template": None, "similar": candidates, "notices": [
                "Похожие шаблоны найдены, новый не создан. Возьмите подходящий (template: ref в human) "
                "или повторите вызов с force: true."]}
        mandate.check_template(m, record["id"], True)
        if created:
            events.emit(conn, "template.created", None, {"ref": record["ref"], "agent_id": agent_id}, cfg=cfg)
        return {"template": _view(record, created), "similar": [], "notices": _notices(record, created)}


def fork_template(conn, *, agent_id, ref, changes, force=False, mandate_id=None, cfg=None) -> dict:
    """Форк: от своего шаблона — следующая версия того же id, от чужого публичного — новый черновик с parent.
    Чужой приватный и неизвестный — `template_not_found`; заблокированный — `template_blocked`.
    Ответ: {template: {ref, status, screened, created, parent?}, similar: [], notices}. `force` принимается
    для единообразия с add_template: форк — явное намерение, похожие не ищутся."""
    _envelope(ref=ref, changes=changes)
    cfg = cfg or load_config()
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id, cfg=cfg)
        principal_id = _principal(m)
        parent = templates.resolve(conn, ref, principal_id, for_new_task=False)
        record, created = drafts.fork_inline(conn, principal_id=principal_id, agent_id=agent_id, parent=parent,
                                             changes=changes, cfg=cfg)
        mandate.check_template(m, record["id"], True)
        if created:
            events.emit(conn, "template.created", None, {"ref": record["ref"], "agent_id": agent_id}, cfg=cfg)
        return {"template": _view(record, created), "similar": [], "notices": _notices(record, created)}
