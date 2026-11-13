"""Описание на месте → черновик: хэш, дубль, имя, оценка, песочница. Заглушка T01; пишет T30."""
from hep.config import Config


def resolve_inline(conn, *, principal_id: str, agent_id: str, inline: dict, cfg: Config) -> tuple[dict, bool]:
    """Описание на месте → (запись версии, created).
    1) templates.validate_content(inline, inline=True); 2) moderation.check_description(inline);
    3) hash = templates.content_hash(inline); существующая версия этого принципала с тем же хэшем:
       blocked → template_blocked {reason}; иначе вернуть (её, False);
    4) R2_MARKERS → risk_not_allowed; 5) id = f'p.{principal_id}/{slug(title)}' с суффиксом -2, -3 при занятости;
    6) content = expand(inline) — полный шаблон; insert_version(status='draft', visibility='private',
       owner=principal_id, created_by=agent_id, assessed={risk:'R1', evidence: slots.derive_evidence,
       skills: [], reward: sandbox}, content_hash=hash).
    Событие template.created шлёт вызывающий (core.create)."""
    raise NotImplementedError


def slug(title: str) -> str:
    """Транслитерация (таблица в карточке T30), [a-z0-9-], до 40 символов."""
    raise NotImplementedError


def expand(inline: dict, principal_id: str, id: str, cfg: Config) -> dict:
    """{hep:'0.0', id, version:'0.0.1', title, brief, slots, input_schema?, example_input?, description?, tags?,
    reward:{currency:'HAT', model:'range', min, max, default из cfg}, sla: inline.sla или {PT12H, PT24H, PT12H},
    evidence:{level}, safety:{risk_class:'R1', executor_may_abort:true, prohibited:[]}, redo_limit: 1}."""
    raise NotImplementedError
