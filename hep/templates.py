"""База шаблонов: проверка содержимого, загрузка, ссылки, каталог, статистика. Заглушка T01;
пишут T04 (проверка, загрузка, ссылки), T30 (черновики), T32 (каталог)."""
from hep.config import REPO_ROOT

SCHEMA_PATH = REPO_ROOT / "spec" / "template.schema.json"
STARTERS_DIR = REPO_ROOT / "spec" / "templates"


def validate_content(content: dict, *, inline: bool = False) -> None:
    """jsonschema (весь документ или $defs/inline_template) + семантика:
    уникальные имена слотов; when ссылается на РАНЕЕ стоящий choice и на его value; items_from/near.from —
    строка; photo: min ≤ max; сумма sla ≤ 48 ч; reward range: min ≤ default ≤ max.
    Ошибка → HepError('bad_template', msg, {'path': '/slots/2/when', 'schema': фрагмент})."""
    raise NotImplementedError


def content_hash(obj: dict) -> str:
    """sha256 от json.dumps(sort_keys, ensure_ascii=False, separators=(',',':'))."""
    raise NotImplementedError


def assess_verified(content: dict) -> dict:
    """{risk: safety.risk_class, evidence: evidence.level, skills: requires.skills or [], reward: content.reward}."""
    raise NotImplementedError


def insert_version(conn, content: dict, *, status: str, visibility: str, owner: str, created_by: str | None,
                   assessed: dict, content_hash: str, screened: bool = False) -> dict:
    """Создаёт template при необходимости; возвращает запись версии."""
    raise NotImplementedError


def load_starters(conn, directory=STARTERS_DIR) -> list[str]:
    """Каждый *.yaml: validate_content, description ≥ 40 символов (иначе bad_template), вставка
    verified/public/owner 'platform'. Уже загруженная версия пропускается. Возвращает refs."""
    raise NotImplementedError


def parse_ref(ref: str) -> tuple[str, str | None]:
    """('hep.demo/walk', '0.0.1' | None); неверный формат → template_not_found."""
    raise NotImplementedError


def get_version(conn, id: str, version: str) -> dict | None:
    """Запись версии: {id, version, ref: 'id@version', content, content_hash, status, screened: bool,
    blocked_reason, visibility, owner, created_by, parent, assessed: dict, successor}."""
    raise NotImplementedError


def visible_to(record: dict, principal_id: str) -> bool:
    """public verified/deprecated или owner == principal_id."""
    raise NotImplementedError


def resolve(conn, ref: str, principal_id: str, *, for_new_task: bool = True) -> dict:
    """Точная версия или последняя доступная (verified выше draft, затем по semver).
    Невидимая → template_not_found. for_new_task: deprecated → template_deprecated {successor};
    blocked → template_blocked {reason}."""
    raise NotImplementedError


def set_status(conn, id, version, **fields) -> None:
    """status, screened, visibility, blocked_reason, successor; updated_at."""
    raise NotImplementedError


def catalog(conn, principal_id, *, tags=None, status=None, slot_types=None, own_only=False, limit=50) -> list[dict]:
    """T32."""
    raise NotImplementedError


def describe(conn, ref, principal_id) -> dict:
    """T32."""
    raise NotImplementedError


def stats(conn, id, version) -> dict:
    """T32."""
    raise NotImplementedError


def find_for_mandate(conn, *, agent_id, mandate_id=None, **filters) -> list[dict]:
    """T32; своя tx; мандат проверяется первым."""
    raise NotImplementedError


def get_for_mandate(conn, *, agent_id, ref, mandate_id=None) -> dict:
    """T32; своя tx."""
    raise NotImplementedError
