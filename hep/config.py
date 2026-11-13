"""Настройки из окружения и .env. Все флаги по умолчанию выключены. Замороженный модуль (T01)."""
import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent          # .../hep
REPO_ROOT = PACKAGE_DIR.parent


@dataclass(frozen=True)
class Config:
    tg_token: str | None = None
    dispatchers: tuple[str, ...] = ()        # нормализованы: '@user' → 'user' (lower), 'tg123'/'123' → 'tg123'
    principal_tg: str | None = None
    mandate: str = "mnd_demo"
    fee_pct: int = 10
    draft_reward_min: int = 1
    draft_reward_max: int = 100
    draft_reward_default: int = 10
    geo_lenient: bool = False                # флаг: по умолчанию выключен
    tz: str = "Europe/Moscow"
    data_dir: Path = REPO_ROOT / "data"
    agent_id: str | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "hep.sqlite3"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"


def _read_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def _normalize_dispatcher(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("@"):
        return raw[1:].lower()
    if raw.isdigit():
        return "tg" + raw
    if raw.lower().startswith("tg") and raw[2:].isdigit():
        return "tg" + raw[2:]
    return raw.lower()


def _parse_reward(raw: str) -> tuple[int, int, int]:
    try:
        corridor, _, default = raw.strip().partition(":")
        lo, _, hi = corridor.partition("-")
        result = int(lo), int(hi), int(default)
    except ValueError:
        raise ValueError(f"HEP_DRAFT_REWARD: ожидается 'min-max:default', получено {raw!r}") from None
    return result


def load_config(env: dict[str, str] | None = None, dotenv: Path | None = REPO_ROOT / ".env") -> Config:
    """Читает .env (KEY=VALUE, # комментарии; не перекрывает уже заданные переменные), затем env.
    HEP_DATA: относительный путь считается от REPO_ROOT, а не от cwd.
    HEP_DRAFT_REWARD: 'min-max:default', по умолчанию '1-100:10'.
    HEP_GEO_LENIENT: только '1' включает; всё остальное — выключено."""
    values: dict[str, str] = _read_dotenv(dotenv) if dotenv is not None else {}
    values.update(os.environ if env is None else env)   # заданное в окружении сильнее .env

    def get(key: str) -> str | None:
        v = values.get(key)
        return v.strip() if v is not None and v.strip() != "" else None

    lo, hi, default = _parse_reward(get("HEP_DRAFT_REWARD") or "1-100:10")
    data = Path(get("HEP_DATA") or "data")
    if not data.is_absolute():
        data = REPO_ROOT / data
    dispatchers = tuple(
        d for d in (_normalize_dispatcher(x) for x in (get("HEP_DISPATCHERS") or "").split(",")) if d
    )
    return Config(
        tg_token=get("HEP_TG_TOKEN"),
        dispatchers=dispatchers,
        principal_tg=get("HEP_PRINCIPAL_TG"),
        mandate=get("HEP_MANDATE") or "mnd_demo",
        fee_pct=int(get("HEP_FEE_PCT") or 10),
        draft_reward_min=lo,
        draft_reward_max=hi,
        draft_reward_default=default,
        geo_lenient=get("HEP_GEO_LENIENT") == "1",
        tz=get("HEP_TZ") or "Europe/Moscow",
        data_dir=data,
        agent_id=get("HEP_AGENT_ID"),
    )
