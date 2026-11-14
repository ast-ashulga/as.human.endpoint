#!/usr/bin/env python3
"""Доска задач плана HEP 0.0.

Источник правды — frontmatter карточек docs/plan/tasks/*.md. BOARD.md генерируется и руками не правится.

    python3 docs/plan/board.py                 # проверить план и перегенерировать docs/plan/BOARD.md
    python3 docs/plan/board.py --check         # только проверить (код выхода 1 при ошибках)
    python3 docs/plan/board.py --ready         # id задач, готовых к старту, по одной в строке
    python3 docs/plan/board.py --json          # всё состояние в JSON
    python3 docs/plan/board.py --set T05 status=in_progress owner=worker-3

Без зависимостей: только стандартная библиотека.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PLAN = Path(__file__).resolve().parent
ROOT = PLAN.parent.parent
TASKS = PLAN / "tasks"
BOARD = PLAN / "BOARD.md"

STATUSES = ["todo", "in_progress", "review", "done", "blocked"]
MODELS = ["haiku", "sonnet", "opus", "human"]
REQUIRED = ["id", "title", "wave", "stage", "lane", "status", "model", "advisor", "depends_on", "files", "verify"]
ICON = {"todo": "⬜", "ready": "🟦", "in_progress": "🟨", "review": "🟪", "done": "✅", "blocked": "🟥"}
WAVE_NAMES = {
    0: "Волна 0 — каркас и контракты",
    1: "Волна 1 — ходячий скелет (этап 1)",
    2: "Волна 2 — углубление (этапы 2–5) и исправления после прогона",
    3: "Волна 3 — приёмочные тесты и живой прогон (этапы 2–6)",
    4: "Волна 4 — после живого прогона (этап 7)",
}


# ---------- разбор карточек ----------

def parse_value(raw: str):
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        return [x.strip().strip("'\"") for x in inner.split(",") if x.strip()] if inner else []
    if raw in ("true", "false"):
        return raw == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    return raw.strip("'\"")


def read_card(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        raise ValueError(f"{path.name}: нет frontmatter")
    meta = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, val = line.partition(":")
        meta[key.strip()] = parse_value(val)
    meta["_path"] = path
    return meta


def set_fields(path: Path, updates: dict[str, str]) -> None:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    head = m.group(1)
    for key, val in updates.items():
        if re.search(rf"^{re.escape(key)}:", head, re.M):
            head = re.sub(rf"^{re.escape(key)}:.*$", f"{key}: {val}", head, flags=re.M)
        else:
            head += f"\n{key}: {val}"
    path.write_text(f"---\n{head}\n---\n" + text[m.end():], encoding="utf-8")


def load() -> list[dict]:
    return [read_card(p) for p in sorted(TASKS.glob("*.md"))]


# ---------- проверки ----------

def ancestors(tasks: dict[str, dict]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def walk(tid: str, stack: tuple[str, ...]) -> set[str]:
        if tid in memo:
            return memo[tid]
        if tid in stack:
            raise ValueError("цикл зависимостей: " + " → ".join(stack + (tid,)))
        acc: set[str] = set()
        for d in tasks[tid]["depends_on"]:
            if d in tasks:
                acc |= {d} | walk(d, stack + (tid,))
        memo[tid] = acc
        return acc

    for tid in tasks:
        walk(tid, ())
    return memo


def validate(cards: list[dict]) -> tuple[list[str], dict[str, set[str]]]:
    errors: list[str] = []
    tasks: dict[str, dict] = {}
    for c in cards:
        missing = [k for k in REQUIRED if k not in c]
        if missing:
            errors.append(f"{c['_path'].name}: нет полей {missing}")
            continue
        if c["id"] in tasks:
            errors.append(f"{c['id']}: повторяющийся id")
        if not c["_path"].name.startswith(c["id"] + "-"):
            errors.append(f"{c['id']}: имя файла должно начинаться с '{c['id']}-'")
        if c["status"] not in STATUSES:
            errors.append(f"{c['id']}: неизвестный status {c['status']!r}")
        if c["model"] not in MODELS:
            errors.append(f"{c['id']}: неизвестная model {c['model']!r}")
        for d in c["depends_on"]:
            if d not in {x.get("id") for x in cards}:
                errors.append(f"{c['id']}: зависимость {d} не существует")
        tasks[c["id"]] = c
    try:
        anc = ancestors(tasks)
    except ValueError as e:
        return errors + [str(e)], {}
    # Задачи, не упорядоченные зависимостями, могут идти одновременно — у них не должно быть общих файлов.
    ids = sorted(tasks)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if a in anc[b] or b in anc[a]:
                continue
            shared = set(tasks[a]["files"]) & set(tasks[b]["files"])
            if shared:
                errors.append(f"{a} и {b} могут идти параллельно, но делят файлы: {sorted(shared)}")
    for c in tasks.values():
        if c["status"] in ("in_progress", "review", "done"):
            undone = [d for d in c["depends_on"] if tasks.get(d, {}).get("status") != "done"]
            if undone:
                errors.append(f"{c['id']}: статус {c['status']}, но зависимости не готовы: {undone}")
    return errors, anc


def effective(c: dict, tasks: dict[str, dict]) -> str:
    if c["status"] == "todo" and all(tasks[d]["status"] == "done" for d in c["depends_on"] if d in tasks):
        return "ready"
    return c["status"]


# ---------- вывод ----------

def bar(done: int, total: int, width: int = 20) -> str:
    filled = round(width * done / total) if total else 0
    return "█" * filled + "░" * (width - filled) + f" {done}/{total} ({round(100 * done / total) if total else 0}%)"


def render(cards: list[dict], errors: list[str]) -> str:
    tasks = {c["id"]: c for c in cards}
    eff = {tid: effective(c, tasks) for tid, c in tasks.items()}
    done = sum(1 for s in eff.values() if s == "done")
    out = [
        "# Доска задач HEP 0.0",
        "",
        "_Сгенерировано `python3 docs/plan/board.py` из frontmatter карточек `docs/plan/tasks/`. Руками не править._",
        "",
        f"**Всего:** {bar(done, len(cards))}",
        "",
        "Легенда: ⬜ todo · 🟦 готова к старту · 🟨 в работе · 🟪 на ревью · ✅ готово · 🟥 заблокирована",
        "",
    ]
    if errors:
        out += ["## ⚠️ Ошибки плана", ""] + [f"- {e}" for e in errors] + [""]

    out += ["## По волнам", "", "| Волна | Прогресс |", "| --- | --- |"]
    for w in sorted({c["wave"] for c in cards}):
        ws = [c for c in cards if c["wave"] == w]
        out.append(f"| {WAVE_NAMES.get(w, w)} | `{bar(sum(eff[c['id']] == 'done' for c in ws), len(ws))}` |")
    out.append("")

    def table(rows: list[dict], with_status: bool = True) -> list[str]:
        head = "| | id | Задача | Модель | Зависит от | Исполнитель |" if with_status else "| id | Задача | Модель | Зависит от |"
        sep = "| --- | --- | --- | --- | --- | --- |" if with_status else "| --- | --- | --- | --- |"
        lines = [head, sep]
        for c in rows:
            model = c["model"] + (" + advisor" if c["advisor"] else "")
            link = f"[{c['title']}](tasks/{c['_path'].name})"
            deps = ", ".join(c["depends_on"]) or "—"
            if with_status:
                lines.append(f"| {ICON[eff[c['id']]]} | {c['id']} | {link} | {model} | {deps} | {c.get('owner') or '—'} |")
            else:
                lines.append(f"| {c['id']} | {link} | {model} | {deps} |")
        return lines

    for title, key in (("🟦 Готовы к старту", "ready"), ("🟨 В работе", "in_progress"),
                       ("🟪 На ревью", "review"), ("🟥 Заблокированы", "blocked")):
        rows = [c for c in cards if eff[c["id"]] == key]
        out += [f"## {title} ({len(rows)})", ""]
        out += (table(rows) if rows else ["—"]) + [""]

    out += ["## Все задачи", ""]
    for w in sorted({c["wave"] for c in cards}):
        out += [f"### {WAVE_NAMES.get(w, w)}", ""] + table([c for c in cards if c["wave"] == w]) + [""]

    style = {"done": "fill:#c8f7c5", "ready": "fill:#cfe3ff", "in_progress": "fill:#fff3b0",
             "review": "fill:#e6d4ff", "blocked": "fill:#ffc9c9", "todo": "fill:#eeeeee"}
    out += ["## Граф зависимостей", "", "```mermaid", "flowchart LR"]
    for c in cards:
        out.append(f'  {c["id"]}["{c["id"]} {c["title"][:38]}"]')
    for c in cards:
        for d in c["depends_on"]:
            out.append(f"  {d} --> {c['id']}")
    for tid, s in eff.items():
        out.append(f"  style {tid} {style[s]}")
    out += ["```", ""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--ready", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--set", nargs="+", metavar=("ID", "KEY=VALUE"))
    args = ap.parse_args()

    if args.set:
        tid, *pairs = args.set
        paths = list(TASKS.glob(f"{tid}-*.md"))
        if len(paths) != 1:
            print(f"карточка {tid} не найдена", file=sys.stderr)
            return 1
        set_fields(paths[0], dict(p.split("=", 1) for p in pairs))

    cards = load()
    errors, _ = validate(cards)
    tasks = {c["id"]: c for c in cards}

    if args.json:
        print(json.dumps([{k: v for k, v in c.items() if k != "_path"} | {"effective": effective(c, tasks)}
                          for c in cards], ensure_ascii=False, indent=2))
    elif args.ready:
        for c in cards:
            if effective(c, tasks) == "ready":
                print(c["id"])
    elif not args.check:
        BOARD.write_text(render(cards, errors), encoding="utf-8")
        done = sum(1 for c in cards if c["status"] == "done")
        print(f"{BOARD.relative_to(ROOT)}: {done}/{len(cards)} готово, "
              f"к старту: {', '.join(c['id'] for c in cards if effective(c, tasks) == 'ready') or '—'}")
    for e in errors:
        print("ОШИБКА:", e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
