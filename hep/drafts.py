"""Описание на месте → черновик: хэш, дубль, имя, оценка, песочница (T30)."""
import re

from hep import moderation, slots as slots_mod, store, templates
from hep.config import Config
from hep.errors import HepError

SLUG_MAX = 40
DEFAULT_SLA = {"accept_within": "PT12H", "complete_within": "PT24H", "review_within": "PT12H"}

# Транслитерация (карточка T30). «ъ» и «ь» отбрасываются (в слаге нет мягкого/твёрдого знака).
_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
}
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slug(title: str) -> str:
    """Транслитерация (таблица в карточке T30), [a-z0-9-], до 40 символов; пусто → 'task'."""
    s = "".join(_TRANSLIT.get(ch, ch) for ch in (title or "").lower())
    s = _NON_SLUG.sub("-", s).strip("-")[:SLUG_MAX].strip("-")
    return s or "task"


def _reward(cfg: Config) -> dict:
    return {"currency": "HAT", "model": "range", "min": cfg.draft_reward_min,
            "max": cfg.draft_reward_max, "default": cfg.draft_reward_default}


def expand(inline: dict, principal_id: str, id: str, cfg: Config) -> dict:
    """{hep:'0.0', id, version:'0.0.1', title, task_title?, brief, slots, input_schema?, example_input?, description?, tags?,
    reward:{currency:'HAT', model:'range', min, max, default из cfg}, sla: inline.sla или {PT12H, PT24H, PT12H},
    evidence:{level}, safety:{risk_class:'R1', executor_may_abort:true, prohibited:[]}, redo_limit: 1}.
    `inline` не изменяется (хэш считается от него)."""
    content = {
        "hep": "0.0", "id": id, "version": "0.0.1", "title": inline["title"], "brief": inline["brief"],
        "slots": inline["slots"],
        **{k: inline[k] for k in ("task_title", "input_schema", "example_input", "description", "tags")
           if k in inline},
        "reward": _reward(cfg),
        "sla": inline.get("sla") or dict(DEFAULT_SLA),
        "evidence": {"level": slots_mod.derive_evidence(inline["slots"])},
        "safety": {"risk_class": "R1", "executor_may_abort": True, "prohibited": []},
        "redo_limit": 1,
    }
    return store.loads(store.dumps(content))   # глубокая копия: запись не делит объекты с описанием агента


def _r2_texts(inline: dict) -> list[str]:
    texts = [str(inline.get(k) or "") for k in ("title", "task_title", "brief")]
    texts.extend(str(s.get("prompt") or "") for s in inline.get("slots") or [] if isinstance(s, dict))
    return texts


def _find_duplicate(conn, principal_id: str, content_hash: str) -> dict | None:
    row = conn.execute(
        "SELECT v.id, v.version FROM template_version v JOIN template t ON t.id = v.id "
        "WHERE t.owner = ? AND v.content_hash = ? ORDER BY v.created_at, v.id, v.version LIMIT 1",
        (principal_id, content_hash)).fetchone()
    return templates.get_version(conn, row["id"], row["version"]) if row else None


def resolve_inline(conn, *, principal_id: str, agent_id: str, inline: dict, cfg: Config) -> tuple[dict, bool]:
    """Описание на месте → (запись версии, created).
    1) templates.validate_content(inline, inline=True); 2) moderation.check_description(inline);
    3) hash = templates.content_hash(inline); существующая версия этого принципала с тем же хэшем:
       blocked → template_blocked {reason}; иначе вернуть (её, False);
    4) R2_MARKERS → risk_not_allowed; 5) id = f'p.{principal_id}/{slug(title)}' с суффиксом -2, -3 при занятости;
    6) content = expand(inline) — полный шаблон; insert_version(status='draft', visibility='private',
       owner=principal_id, created_by=agent_id, assessed={risk:'R1', evidence: slots.derive_evidence,
       skills: [], reward: sandbox}, content_hash=hash).
    Событие template.created шлёт вызывающий (core.create). Всё — в одной транзакции (вложенная — без новой)."""
    templates.validate_content(inline, inline=True)
    moderation.check_description(inline)
    content_hash = templates.content_hash(inline)
    with store.tx(conn):
        existing = _find_duplicate(conn, principal_id, content_hash)
        if existing is not None:
            if existing["status"] == "blocked":
                raise HepError("template_blocked", "Черновик заблокирован диспетчером.",
                               {"reason": existing["blocked_reason"]})
            return existing, False
        texts = _r2_texts(inline)
        if any(p.search(t) for p in moderation.R2_MARKERS for t in texts):
            raise HepError("risk_not_allowed",
                           "Задание затрагивает частное помещение: черновики выше R1 не допускаются.")
        base = f"p.{principal_id}/{slug(inline['title'])}"
        tid, n = base, 1
        while conn.execute("SELECT 1 FROM template WHERE id = ?", (tid,)).fetchone():
            n += 1
            tid = f"{base}-{n}"
        content = expand(inline, principal_id, tid, cfg)
        templates.validate_content(content)   # итог — полный шаблон (ловит и неверный principal_id)
        assessed = {"risk": "R1", "evidence": content["evidence"]["level"], "skills": [],
                    "reward": content["reward"]}
        record = templates.insert_version(
            conn, content, status="draft", visibility="private", owner=principal_id, created_by=agent_id,
            assessed=assessed, content_hash=content_hash)
        return record, True
