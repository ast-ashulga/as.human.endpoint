"""human — создать задачу от имени консоли. Ref — id шаблона или @путь.yaml (описание на месте)."""
import json
import secrets
from pathlib import Path

import yaml

from hep import store
from hep.config import load_config
from hep.core import human as core_human
from hep.errors import HepError

CONSOLE_AGENT = "console"


def _load_spec(ref: str) -> dict:
    path = Path(ref[1:])
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise HepError("bad_input", "Не удалось прочитать YAML с описанием задачи", {"path": str(path), "reason": str(e)}) from None
    if not isinstance(data, dict):
        raise HepError("bad_input", "YAML с описанием задачи — это объект", {"path": str(path)})
    return data


def _parse_input(raw: str | None):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise HepError("bad_input", "Вход должен быть JSON", {"input": raw[:200]}) from None


def _run(args) -> dict:
    cfg = load_config()
    if args.ref.startswith("@"):
        spec = _load_spec(args.ref)
        if "template" in spec:
            template = spec["template"]
            values = {"input": spec.get("input"), "reward": spec.get("reward"),
                      "route_to": spec.get("route_to"), "idempotency_key": spec.get("idempotency_key")}
        else:
            template, values = spec, {}
    else:
        template, values = args.ref, {}

    if args.input is not None:
        values["input"] = _parse_input(args.input)
    if args.reward is not None:
        values["reward"] = args.reward
    if args.route is not None:
        values["route_to"] = args.route
    if args.parent is not None:
        values["parent_task"] = args.parent
    if args.key is not None:
        values["idempotency_key"] = args.key
    key = values.pop("idempotency_key", None) or f"cli-{secrets.token_hex(4)}"

    conn = store.connect(cfg.db_path)
    try:
        return core_human(conn, agent_id=cfg.agent_id or CONSOLE_AGENT, template=template,
                          input=values.get("input"), reward=values.get("reward"),
                          route_to=values.get("route_to"), parent_task=values.get("parent_task"),
                          idempotency_key=key, cfg=cfg)
    finally:
        conn.close()


def register(subparsers) -> None:
    p = subparsers.add_parser("human", help="Создать задачу для человека")
    p.add_argument("ref", help="id шаблона (например hep.dev/review_merge@0.0.1) или @файл.yaml")
    p.add_argument("input", nargs="?", default=None, help="вход шаблона, JSON-объект")
    p.add_argument("--reward", type=int, default=None, help="награда в ħ")
    p.add_argument("--route", default=None, help="адресат, например @user")
    p.add_argument("--parent", default=None, help="id родительской задачи (tsk_…)")
    p.add_argument("--key", default=None, help="ключ идемпотентности (по умолчанию cli-<8 hex>)")
    p.set_defaults(func=_run)
