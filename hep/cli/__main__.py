"""python -m hep.cli: argparse, реестр команд из hep/cli/commands/*.py.

Соглашение для команд: функция, на которую указывает args.func, возвращает либо int (код выхода,
сама печатает что нужно), либо объект — тогда он печатается JSON-ом, код выхода 0.
HepError → JSON ошибки в stderr, код выхода 1. Команд диспетчера здесь нет и не будет."""
import argparse
import importlib
import json
import pkgutil
import sys

from hep.cli import commands
from hep.errors import HepError


def _print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m hep.cli", description="Консоль HEP 0.0")
    sub = parser.add_subparsers(dest="command", metavar="команда")
    sub.required = True
    for info in sorted(pkgutil.iter_modules(commands.__path__), key=lambda m: m.name):
        importlib.import_module(f"{commands.__name__}.{info.name}").register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = args.func(args)
    except HepError as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    if isinstance(result, int):
        return result
    _print_json(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
