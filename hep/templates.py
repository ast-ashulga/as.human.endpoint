"""База шаблонов: проверка содержимого, загрузка, ссылки, каталог, статистика. Заглушка T01;
пишут T04 (проверка, загрузка, ссылки), T30 (черновики), T32 (каталог)."""
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

import jsonschema
import yaml

from hep import clock, store
from hep.config import REPO_ROOT
from hep.errors import HepError

SCHEMA_PATH = REPO_ROOT / "spec" / "template.schema.json"
STARTERS_DIR = REPO_ROOT / "spec" / "templates"

MAX_TASK_TTL_S = 48 * 3600
MIN_STARTER_DESCRIPTION = 40
_REF_RE = re.compile(r"^([a-z0-9.]+/[a-z0-9][a-z0-9_-]*)(?:@(\d+\.\d+\.\d+))?$")
_STATUS_FIELDS = ("status", "screened", "visibility", "blocked_reason", "successor")


# --- проверка содержимого ------------------------------------------------------

@lru_cache(maxsize=1)
def _schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def _validator(inline: bool) -> jsonschema.Draft202012Validator:
    root = _schema()
    if inline:
        # Те же $defs, корень — только inline_template: ссылки «#/$defs/…» остаются рабочими.
        root = {"$schema": root["$schema"], "$ref": "#/$defs/inline_template", "$defs": root["$defs"]}
    return jsonschema.Draft202012Validator(root)


def _pointer(path) -> str:
    return "/" + "/".join(str(p) for p in path)


def _fail(message: str, path, schema=None) -> HepError:
    return HepError("bad_template", message, {"path": path if isinstance(path, str) else _pointer(path),
                                              "schema": schema if schema is not None else {}})


def _slot_frag(*keys):
    """Фрагмент схемы слота для details.schema."""
    node = _schema()["$defs"]["slot"]
    for k in keys:
        node = node.get("properties", {}).get(k, node)
    return node


def _schema_error(err) -> HepError:
    path = _pointer(err.absolute_path)
    schema = err.schema if isinstance(err.schema, dict) else {}
    return HepError("bad_template", f"Шаблон не соответствует схеме ({path}): {err.message}",
                    {"path": path, "schema": schema})


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x


def _input_schema_at(input_schema, path: str):
    """Подсхема input_schema по пути «a.b» через properties; None — не удалось определить статически."""
    node = input_schema
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        props = node.get("properties")
        if not isinstance(props, dict) or part not in props:
            return None
        node = props[part]
    return node if isinstance(node, dict) else None


def _check_near(i: int, slot: dict, input_schema) -> None:
    near = slot["near"]
    path = f"/slots/{i}/near"
    frag = _slot_frag("near")
    has_from = "from" in near
    literal = "lat" in near or "lon" in near
    if has_from and literal:
        raise _fail(f"Слот «{slot['name']}»: в near нужно одно из двух — from или lat и lon", path, frag)
    if not has_from and not literal:
        raise _fail(f"Слот «{slot['name']}»: near пуст — укажите from или lat и lon", path, frag)
    if literal:
        lat, lon = near.get("lat"), near.get("lon")
        if not (_is_num(lat) and _is_num(lon)):
            raise _fail(f"Слот «{slot['name']}»: в near нужны и lat, и lon", path, frag)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise _fail(f"Слот «{slot['name']}»: lat от -90 до 90, lon от -180 до 180", path, frag)
    if near.get("strict") is True and "radius_m" not in near:
        if literal:
            raise _fail(f"Слот «{slot['name']}»: для строгой проверки места нужен radius_m", path, frag)
        place = _input_schema_at(input_schema, near["from"]) if isinstance(input_schema, dict) else None
        props = place.get("properties") if place else None
        if isinstance(props, dict) and "radius_m" not in props:
            raise _fail(f"Слот «{slot['name']}»: для строгой проверки места нужен radius_m — "
                        f"в near или в «{near['from']}» из input", path, frag)


def _check_semantics(content: dict) -> None:
    slots = content["slots"]
    input_schema = content.get("input_schema")
    seen: dict[str, dict] = {}
    for i, slot in enumerate(slots):
        name = slot["name"]
        if name in seen:
            raise _fail(f"Имя слота «{name}» повторяется", f"/slots/{i}/name", _slot_frag("name"))
        if "when" in slot:
            (ref, value), = slot["when"].items()
            target = seen.get(ref)
            if target is None or target["type"] != "choice":
                raise _fail(f"Слот «{name}»: when ссылается на «{ref}» — это должен быть ранее стоящий слот choice",
                            f"/slots/{i}/when", _slot_frag("when"))
            if value not in [o["value"] for o in target.get("options", [])]:
                raise _fail(f"Слот «{name}»: у «{ref}» нет варианта «{value}»", f"/slots/{i}/when",
                            _slot_frag("when"))
        if slot["type"] == "photo" and "min" in slot and "max" in slot and slot["min"] > slot["max"]:
            raise _fail(f"Слот «{name}»: min больше max", f"/slots/{i}", _slot_frag("min"))
        if "near" in slot:
            _check_near(i, slot, input_schema)
        seen[name] = slot
    if input_schema is not None:
        try:
            jsonschema.Draft202012Validator.check_schema(input_schema)
        except jsonschema.SchemaError as e:
            raise _fail(f"input_schema — некорректная JSON Schema: {e.message}", "/input_schema",
                        _schema()["$defs"]["input_schema"]) from None
    sla = content.get("sla")
    if sla is not None:
        total = 0.0
        for key in ("accept_within", "complete_within", "review_within"):
            try:
                total += clock.parse_duration(sla[key]).total_seconds()
            except ValueError:
                raise _fail(f"sla.{key}: некорректная длительность {sla[key]!r}", "/sla",
                            _schema()["$defs"]["sla"]) from None
        if total > MAX_TASK_TTL_S:
            raise _fail("Сумма accept_within + complete_within + review_within не должна превышать 48 часов",
                        "/sla", _schema()["$defs"]["sla"])
    reward = content.get("reward")
    if reward and reward.get("model") == "range" and not (reward["min"] <= reward["default"] <= reward["max"]):
        raise _fail("Награда: нужно min ≤ default ≤ max", "/reward", _schema()["$defs"]["reward"])


def validate_content(content: dict, *, inline: bool = False) -> None:
    """jsonschema (весь документ или $defs/inline_template) + семантика:
    уникальные имена слотов; when ссылается на РАНЕЕ стоящий choice и на его value; items_from/near.from —
    строка; photo: min ≤ max; сумма sla ≤ 48 ч; reward range: min ≤ default ≤ max; near: литерал — lat и lon
    в диапазоне, from и lat/lon не вместе, strict — нужен источник radius_m (где проверяется статически).
    Ошибка → HepError('bad_template', msg, {'path': '/slots/2/when', 'schema': фрагмент})."""
    errors = sorted(_validator(inline).iter_errors(content),
                    key=lambda e: [str(p) for p in e.absolute_path])
    if errors:
        raise _schema_error(errors[0])
    _check_semantics(content)


# --- хэш, оценка ---------------------------------------------------------------

def content_hash(obj: dict) -> str:
    """sha256 от json.dumps(sort_keys, ensure_ascii=False, separators=(',',':'))."""
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def assess_verified(content: dict) -> dict:
    """{risk: safety.risk_class, evidence: evidence.level, skills: requires.skills or [], reward: content.reward}."""
    return {
        "risk": content["safety"]["risk_class"],
        "evidence": content["evidence"]["level"],
        "skills": list((content.get("requires") or {}).get("skills") or []),
        "reward": content["reward"],
    }


# --- запись в базу -------------------------------------------------------------

def _record(row) -> dict:
    return {
        "id": row["id"], "version": row["version"], "ref": f"{row['id']}@{row['version']}",
        "content": store.loads(row["content"]), "content_hash": row["content_hash"],
        "status": row["status"], "screened": bool(row["screened"]), "blocked_reason": row["blocked_reason"],
        "visibility": row["visibility"], "owner": row["owner"], "created_by": row["created_by"],
        "parent": row["parent"], "assessed": store.loads(row["assessed"]), "successor": row["successor"],
    }


_SELECT = ("SELECT v.*, t.owner AS owner, t.created_by AS created_by, t.parent AS parent "
           "FROM template_version v JOIN template t ON t.id = v.id")


def insert_version(conn, content: dict, *, status: str, visibility: str, owner: str, created_by: str | None,
                   assessed: dict, content_hash: str, screened: bool = False) -> dict:
    """Создаёт template при необходимости (owner/created_by шаблона задаёт первая версия);
    возвращает запись версии. Вызывается внутри транзакции вызывающего."""
    tid, version = content["id"], content["version"]
    now = clock.iso(clock.now())
    conn.execute("INSERT OR IGNORE INTO template (id, owner, created_by, parent, created_at) VALUES (?, ?, ?, NULL, ?)",
                 (tid, owner, created_by, now))
    conn.execute(
        "INSERT INTO template_version (id, version, content, content_hash, status, screened, blocked_reason, "
        "visibility, assessed, successor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL, ?, ?)",
        (tid, version, store.dumps(content), content_hash, status, 1 if screened else 0, visibility,
         store.dumps(assessed), now, now))
    return get_version(conn, tid, version)


def load_starters(conn, directory=STARTERS_DIR) -> list[str]:
    """Каждый *.yaml: validate_content, description ≥ 40 символов (иначе bad_template), вставка
    verified/public/owner 'platform'. Уже загруженная версия пропускается. Возвращает refs всех
    стартовых шаблонов каталога (в порядке имён файлов). Сначала проверяются все файлы, потом вставка."""
    loaded = []
    for path in sorted(Path(directory).glob("*.yaml")):
        try:
            content = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise _fail(f"{path.name}: не разобрать YAML: {e}", "/") from None
        try:
            validate_content(content)
            desc = content.get("description")
            if not isinstance(desc, str) or len(desc.strip()) < MIN_STARTER_DESCRIPTION:
                raise _fail(f"Стартовый шаблон должен иметь description не короче {MIN_STARTER_DESCRIPTION} символов",
                            "/description", _schema()["properties"]["description"])
        except HepError as e:
            e.message = f"{path.name}: {e.message}"
            e.args = (e.message,)
            raise
        loaded.append(content)
    refs = []
    for content in loaded:
        ref = f"{content['id']}@{content['version']}"
        refs.append(ref)
        if get_version(conn, content["id"], content["version"]) is None:
            insert_version(conn, content, status="verified", visibility="public", owner="platform",
                           created_by=None, assessed=assess_verified(content), content_hash=content_hash(content))
    return refs


# --- ссылки --------------------------------------------------------------------

def parse_ref(ref: str) -> tuple[str, str | None]:
    """('hep.demo/walk', '0.0.1' | None); неверный формат → template_not_found."""
    m = _REF_RE.match(ref) if isinstance(ref, str) else None
    if not m:
        raise HepError("template_not_found", "Шаблон не найден: неверная ссылка", {"ref": ref if isinstance(ref, str) else None})
    return m.group(1), m.group(2)


def get_version(conn, id: str, version: str) -> dict | None:
    """Запись версии: {id, version, ref: 'id@version', content, content_hash, status, screened: bool,
    blocked_reason, visibility, owner, created_by, parent, assessed: dict, successor}."""
    row = conn.execute(_SELECT + " WHERE v.id = ? AND v.version = ?", (id, version)).fetchone()
    return _record(row) if row else None


def visible_to(record: dict, principal_id: str) -> bool:
    """public verified/deprecated или owner == principal_id."""
    if record["visibility"] == "public" and record["status"] in ("verified", "deprecated"):
        return True
    return record["owner"] == principal_id


def _semver(v: str) -> tuple:
    return tuple(map(int, v.split(".")))


_RANK = {"verified": 0, "draft": 1}


def resolve(conn, ref: str, principal_id: str, *, for_new_task: bool = True) -> dict:
    """Точная версия или последняя доступная (verified выше draft, затем по semver).
    Невидимая → template_not_found. for_new_task: deprecated → template_deprecated {successor};
    blocked → template_blocked {reason}."""
    tid, version = parse_ref(ref)
    if version is not None:
        rec = get_version(conn, tid, version)
        if rec is None or not visible_to(rec, principal_id):
            raise HepError("template_not_found", f"Шаблон {ref} не найден", {"ref": ref})
    else:
        rows = conn.execute(_SELECT + " WHERE v.id = ?", (tid,)).fetchall()
        recs = [r for r in map(_record, rows) if visible_to(r, principal_id)]
        if not recs:
            raise HepError("template_not_found", f"Шаблон {ref} не найден", {"ref": ref})
        # лучший статус; внутри — максимальная семантическая версия
        rec = min(recs, key=lambda r: (_RANK.get(r["status"], 2), tuple(-n for n in _semver(r["version"]))))
    if for_new_task:
        if rec["status"] == "deprecated":
            raise HepError("template_deprecated",
                           f"Шаблон {rec['ref']} устарел" + (f", используйте {rec['successor']}" if rec["successor"] else ""),
                           {"successor": rec["successor"]})
        if rec["status"] == "blocked":
            raise HepError("template_blocked", f"Шаблон {rec['ref']} заблокирован: {rec['blocked_reason'] or 'причина не указана'}",
                           {"reason": rec["blocked_reason"]})
    return rec


def set_status(conn, id, version, **fields) -> None:
    """status, screened, visibility, blocked_reason, successor; updated_at."""
    unknown = set(fields) - set(_STATUS_FIELDS)
    if unknown:
        raise ValueError(f"set_status: недопустимые поля {sorted(unknown)}")
    if "screened" in fields:
        fields["screened"] = 1 if fields["screened"] else 0
    fields["updated_at"] = clock.iso(clock.now())
    sets = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(f"UPDATE template_version SET {sets} WHERE id = ? AND version = ?",
                       [*fields.values(), id, version])
    if cur.rowcount == 0:
        raise HepError("template_not_found", f"Шаблон {id}@{version} не найден", {"ref": f"{id}@{version}"})


# --- каталог, статистика (T32) ---------------------------------------------------

DEFAULT_CATALOG_STATUS = ("verified", "draft")
DEFAULT_LIMIT = 50
MAX_LIMIT = 100
_EXPLICIT = ("agent", "principal", "dispatcher")
_CATALOG_STATS = ("tasks", "accepted_explicit_pct", "accepted_auto_pct", "disputed_pct")


def _pct(n: int, total: int) -> int:
    """Целый процент, округление half-up; без задач — 0."""
    return int(100 * n / total + 0.5) if total else 0


def _as_list(x) -> list:
    return [x] if isinstance(x, str) else list(x)


def _take_minutes(task_row, history: list) -> float | None:
    """Минуты от предложения до первого «accepted» в history; не брали — None."""
    taken = next((h.get("at") for h in history if h.get("state") == "accepted"), None)
    offered = task_row["offered_at"] or next((h.get("at") for h in history if h.get("state") == "offered"), None) \
        or task_row["created_at"]
    if not taken or not offered:
        return None
    try:
        return (clock.parse_iso(taken) - clock.parse_iso(offered)).total_seconds() / 60
    except (ValueError, TypeError):
        return None


def stats(conn, id, version) -> dict:
    """По версии: tasks (всего задач), accepted_explicit_pct (settled, decided_by ∈ agent/principal/dispatcher),
    accepted_auto_pct (settled, decided_by == 'auto'), disputed_pct (побывали в disputed по history) — проценты
    целые от всех задач, при 0 задач 0; median_take_minutes (None, пока никто не брал), avg_reward."""
    rows = conn.execute("SELECT state, decided_by, reward, history, offered_at, created_at FROM task "
                        "WHERE template_ref = ?", (f"{id}@{version}",)).fetchall()
    total = len(rows)
    explicit = auto = disputed = 0
    takes, rewards = [], []
    for row in rows:
        history = store.loads(row["history"]) or []
        if row["state"] == "settled":
            explicit += row["decided_by"] in _EXPLICIT
            auto += row["decided_by"] == "auto"
        disputed += any(h.get("state") == "disputed" for h in history)
        rewards.append(row["reward"])
        minutes = _take_minutes(row, history)
        if minutes is not None:
            takes.append(minutes)
    takes.sort()
    median = None
    if takes:
        mid = len(takes) // 2
        median = takes[mid] if len(takes) % 2 else (takes[mid - 1] + takes[mid]) / 2
        median = round(median, 1)
        median = int(median) if median == int(median) else median
    avg = round(sum(rewards) / total, 2) if total else 0
    return {"tasks": total, "accepted_explicit_pct": _pct(explicit, total), "accepted_auto_pct": _pct(auto, total),
            "disputed_pct": _pct(disputed, total), "median_take_minutes": median,
            "avg_reward": int(avg) if avg == int(avg) else avg}


def _listable(conn, principal_id: str, statuses) -> dict[str, list[dict]]:
    """Видимые принципалу версии нужных статусов (blocked — никогда), сгруппированные по id шаблона."""
    wanted = {s for s in statuses if s != "blocked"}
    by_id: dict[str, list[dict]] = {}
    for rec in map(_record, conn.execute(_SELECT).fetchall()):
        if rec["status"] in wanted and visible_to(rec, principal_id):
            by_id.setdefault(rec["id"], []).append(rec)
    return by_id


def _best(recs: list[dict]) -> dict:
    """Правило resolve: verified выше draft, затем максимальный semver."""
    return min(recs, key=lambda r: (_RANK.get(r["status"], 2), tuple(-n for n in _semver(r["version"]))))


def _catalog_item(conn, rec: dict, principal_id: str, st: dict) -> dict:
    content, assessed = rec["content"], rec["assessed"]
    reward = {k: v for k, v in (assessed.get("reward") or content["reward"]).items() if k != "currency"}
    example = {"template": rec["ref"]}
    if content.get("example_input") is not None:
        example["input"] = content["example_input"]
    return {
        "ref": rec["ref"], "title": content["title"], "description": content.get("description", ""),
        "tags": list(content.get("tags") or []), "status": rec["status"], "own": rec["owner"] == principal_id,
        "reward": reward, "risk": assessed.get("risk"), "evidence": assessed.get("evidence"),
        "skills": list(assessed.get("skills") or []), "slots": [s["type"] for s in content["slots"]],
        "stats": {k: st[k] for k in _CATALOG_STATS}, "example": example,
    }


def catalog(conn, principal_id, *, tags=None, status=None, slot_types=None, own_only=False, limit=50) -> list[dict]:
    """Компактный каталог: публичные verified/deprecated и любые версии своего принципала; blocked — никогда.
    Фильтры: tags и slot_types — все указанные; status (по умолчанию verified+draft); own_only; limit (50, ≤ 100).
    Одна строка на шаблон — лучшая видимая версия среди подошедших по статусу (правило resolve).
    Порядок: verified выше draft, затем число задач по убыванию, затем id."""
    statuses = DEFAULT_CATALOG_STATUS if status is None else _as_list(status)
    want_tags = set(_as_list(tags)) if tags else set()
    want_types = set(_as_list(slot_types)) if slot_types else set()
    limit = DEFAULT_LIMIT if limit is None else max(1, min(int(limit), MAX_LIMIT))
    rows = []
    for tid, recs in _listable(conn, principal_id, statuses).items():
        if own_only:
            recs = [r for r in recs if r["owner"] == principal_id]
        recs = [r for r in recs
                if want_tags <= set(r["content"].get("tags") or [])
                and want_types <= {s["type"] for s in r["content"]["slots"]}]
        if recs:
            rec = _best(recs)
            rows.append((rec, stats(conn, rec["id"], rec["version"])))
    rows.sort(key=lambda p: (_RANK.get(p[0]["status"], 2), -p[1]["tasks"], p[0]["id"]))
    return [_catalog_item(conn, rec, principal_id, st) for rec, st in rows[:limit]]


def describe(conn, ref, principal_id) -> dict:
    """Полное содержимое + запись (status, screened, blocked_reason, visibility, own, parent, successor, assessed,
    stats) + versions [{version, status}] (только видимые принципалу, по возрастанию semver).
    Без версии в ref — лучшая видимая; невидимый → template_not_found."""
    rec = resolve(conn, ref, principal_id, for_new_task=False)
    versions = sorted((r for r in map(_record, conn.execute(_SELECT + " WHERE v.id = ?", (rec["id"],)).fetchall())
                       if visible_to(r, principal_id)), key=lambda r: _semver(r["version"]))
    return {
        "ref": rec["ref"], "content": rec["content"], "status": rec["status"], "screened": rec["screened"],
        "blocked_reason": rec["blocked_reason"], "visibility": rec["visibility"],
        "own": rec["owner"] == principal_id, "parent": rec["parent"], "successor": rec["successor"],
        "assessed": rec["assessed"], "stats": stats(conn, rec["id"], rec["version"]),
        "versions": [{"version": r["version"], "status": r["status"]} for r in versions],
    }


def find_for_mandate(conn, *, agent_id, mandate_id=None, **filters) -> list[dict]:
    """Каталог для принципала мандата; мандат проверяется первым (до любых сведений о шаблонах)."""
    from hep.core import mandate
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id)
        return catalog(conn, m["principal"]["id"], **filters)


def get_for_mandate(conn, *, agent_id, ref, mandate_id=None) -> dict:
    """Шаблон целиком для принципала мандата; мандат проверяется первым."""
    from hep.core import mandate
    with store.tx(conn):
        m = mandate.load_checked(conn, mandate_id, agent_id)
        return describe(conn, ref, m["principal"]["id"])
