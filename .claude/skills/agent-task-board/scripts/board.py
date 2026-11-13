#!/usr/bin/env python3
"""Task board generator and plan validator (stdlib only).

Source of truth: the frontmatter of the task cards in <plan-dir>/tasks/*.md.
BOARD.md is generated from them and must never be edited by hand.

Copy this file into the plan directory (e.g. docs/plan/board.py); by default the
plan directory is the folder that contains the script.

    python3 board.py                       # validate + regenerate BOARD.md
    python3 board.py --check               # validate only (exit 1 on errors)
    python3 board.py --ready               # ids of tasks ready to start, one per line
    python3 board.py --ready --no-human    # same, without human-gate cards
    python3 board.py --json                # full state as JSON
    python3 board.py --set T05 status=in_progress owner=sonnet-impl
    python3 board.py --set T05 status=done --force   # bypass guards (rare; say why in the ledger)
    python3 board.py --dir path/to/plan ...          # plan dir other than the script's folder

Optional <plan-dir>/board.json:
    {"title": "Task board", "waves": {"0": "Wave 0 - scaffold"}, "models": ["haiku", "sonnet", "opus", "human"]}

Card frontmatter (flat `key: value`, lists inline as [a, b], trailing ` # comment` allowed):
    id, title, wave, lane, status, model, advisor, owner, depends_on, files, verify
Extra keys (stage, ...) are kept and ignored. Files in tasks/ starting with "_" are templates and are skipped.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

STATUSES = ["todo", "in_progress", "review", "done", "blocked"]
ACTIVE = ("in_progress", "review", "done")  # states that require finished dependencies
REQUIRED = ["id", "title", "wave", "lane", "status", "model", "advisor", "depends_on", "files", "verify"]
ICON = {"todo": "⬜", "ready": "🟦", "in_progress": "🟨", "review": "🟪", "done": "✅", "blocked": "🟥"}
STYLE = {"done": "fill:#c8f7c5", "ready": "fill:#cfe3ff", "in_progress": "fill:#fff3b0",
         "review": "fill:#e6d4ff", "blocked": "fill:#ffc9c9", "todo": "fill:#eeeeee"}
# Allowed status moves. todo -> done is deliberately absent (skipping work); done -> in_progress reopens a task.
LEGAL = {
    "todo": {"in_progress", "blocked"},
    "in_progress": {"review", "done", "blocked", "todo"},
    "review": {"done", "in_progress", "blocked"},
    "blocked": {"in_progress", "todo"},
    "done": {"in_progress"},
}
DEFAULT_MODELS = ["haiku", "sonnet", "opus", "human"]


# ---------- cards ----------

def parse_value(raw: str):
    raw = raw.strip()
    # Strip a trailing "# comment": after a closing ] or quote, or after a plain value (whitespace before #).
    m = re.match(r"^(\[[^\]]*\])\s*(#.*)?$", raw) or re.match(r"""^((["']).*?\2)\s*(#.*)?$""", raw)
    raw = m.group(1) if m else re.sub(r"\s+#.*$", "", raw)
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        return [x.strip().strip("'\"") for x in inner.split(",") if x.strip()] if inner else []
    if raw in ("true", "false"):
        return raw == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":  # only matching surrounding quotes
        return raw[1:-1]
    return raw


def read_card(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        raise ValueError(f"{path.name}: no frontmatter")
    meta: dict = {}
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
            head = re.sub(rf"^{re.escape(key)}:.*$", lambda _m, k=key, v=val: f"{k}: {v}", head, flags=re.M)
        else:
            head += f"\n{key}: {val}"
    path.write_text(f"---\n{head}\n---\n" + text[m.end():], encoding="utf-8")


def load(tasks_dir: Path) -> list[dict]:
    return [read_card(p) for p in sorted(tasks_dir.glob("*.md")) if not p.name.startswith("_")]


# ---------- validation ----------

def ancestors(tasks: dict[str, dict]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def walk(tid: str, stack: tuple[str, ...]) -> set[str]:
        if tid in memo:
            return memo[tid]
        if tid in stack:
            raise ValueError("dependency cycle: " + " -> ".join(stack + (tid,)))
        acc: set[str] = set()
        for d in tasks[tid]["depends_on"]:
            if d in tasks:
                acc |= {d} | walk(d, stack + (tid,))
        memo[tid] = acc
        return acc

    for tid in tasks:
        walk(tid, ())
    return memo


def paths_overlap(a: str, b: str) -> bool:
    if a == b:
        return True
    for x, y in ((a, b), (b, a)):  # a directory entry ("pkg/") covers everything below it
        if x.endswith("/") and y.startswith(x):
            return True
    return False


def validate(cards: list[dict], models: list[str]) -> tuple[list[str], dict[str, set[str]]]:
    errors: list[str] = []
    tasks: dict[str, dict] = {}
    all_ids = {c.get("id") for c in cards}
    for c in cards:
        name = c["_path"].name
        missing = [k for k in REQUIRED if k not in c]
        if missing:
            errors.append(f"{name}: missing fields {missing}")
            continue
        if c["id"] in tasks:
            errors.append(f"{c['id']}: duplicate id")
        if not name.startswith(str(c["id"]) + "-"):
            errors.append(f"{c['id']}: file name must start with '{c['id']}-' (got {name})")
        if c["status"] not in STATUSES:
            errors.append(f"{c['id']}: unknown status {c['status']!r}")
        if c["model"] not in models:
            errors.append(f"{c['id']}: unknown model {c['model']!r} (allowed: {models})")
        for key in ("depends_on", "files"):
            if not isinstance(c[key], list):
                errors.append(f"{c['id']}: {key} must be a list like [a, b]")
        for d in c["depends_on"] if isinstance(c["depends_on"], list) else []:
            if d not in all_ids:
                errors.append(f"{c['id']}: dependency {d} does not exist")
        if c["status"] in ("in_progress", "review") and not c.get("owner"):
            errors.append(f"{c['id']}: status {c['status']} but no owner")
        tasks[c["id"]] = c
    if errors and any("must be a list" in e for e in errors):
        return errors, {}
    try:
        anc = ancestors(tasks)
    except ValueError as e:
        return errors + [str(e)], {}
    # Tasks not ordered by dependencies may run at the same time, so they must not share files.
    ids = sorted(tasks)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if a in anc[b] or b in anc[a]:
                continue
            shared = sorted({x for x in tasks[a]["files"] for y in tasks[b]["files"] if paths_overlap(x, y)})
            if shared:
                errors.append(f"{a} and {b} may run in parallel but share files: {shared}")
    for c in tasks.values():
        if c["status"] in ACTIVE:
            undone = [d for d in c["depends_on"] if tasks.get(d, {}).get("status") != "done"]
            if undone:
                errors.append(f"{c['id']}: status {c['status']} but dependencies are not done: {undone}")
    return errors, anc


def effective(c: dict, tasks: dict[str, dict]) -> str:
    if c["status"] == "todo" and all(tasks[d]["status"] == "done" for d in c["depends_on"] if d in tasks):
        return "ready"
    return c["status"]


# ---------- rendering ----------

def bar(done: int, total: int, width: int = 20) -> str:
    filled = round(width * done / total) if total else 0
    pct = round(100 * done / total) if total else 0
    return "█" * filled + "░" * (width - filled) + f" {done}/{total} ({pct}%)"


def render(cards: list[dict], errors: list[str], cfg: dict) -> str:
    tasks = {c["id"]: c for c in cards}
    eff = {tid: effective(c, tasks) for tid, c in tasks.items()}
    waves_cfg = cfg.get("waves", {})
    wname = lambda w: waves_cfg.get(str(w), f"Wave {w}")
    done = sum(1 for s in eff.values() if s == "done")
    out = [
        f"# {cfg.get('title', 'Task board')}",
        "",
        "_Generated by `python3 board.py` from the frontmatter of `tasks/*.md`. Do not edit by hand._",
        "",
        f"**Total:** {bar(done, len(cards))}",
        "",
        "Legend: ⬜ todo · 🟦 ready · 🟨 in progress · 🟪 in review · ✅ done · 🟥 blocked",
        "",
    ]
    if errors:
        out += ["## ⚠️ Plan errors", ""] + [f"- {e}" for e in errors] + [""]

    waves = sorted({c["wave"] for c in cards}, key=str)
    out += ["## By wave", "", "| Wave | Progress |", "| --- | --- |"]
    for w in waves:
        ws = [c for c in cards if c["wave"] == w]
        out.append(f"| {wname(w)} | `{bar(sum(eff[c['id']] == 'done' for c in ws), len(ws))}` |")
    out.append("")

    def table(rows: list[dict]) -> list[str]:
        lines = ["| | id | Task | Model | Depends on | Owner |", "| --- | --- | --- | --- | --- | --- |"]
        for c in rows:
            model = c["model"] + (" + advisor" if c["advisor"] else "")
            link = f"[{c['title']}](tasks/{c['_path'].name})"
            deps = ", ".join(c["depends_on"]) or "—"
            lines.append(f"| {ICON[eff[c['id']]]} | {c['id']} | {link} | {model} | {deps} | {c.get('owner') or '—'} |")
        return lines

    for title, key in (("🟦 Ready to start", "ready"), ("🟨 In progress", "in_progress"),
                       ("🟪 In review", "review"), ("🟥 Blocked", "blocked")):
        rows = [c for c in cards if eff[c["id"]] == key]
        out += [f"## {title} ({len(rows)})", ""] + (table(rows) if rows else ["—"]) + [""]

    out += ["## All tasks", ""]
    for w in waves:
        out += [f"### {wname(w)}", ""] + table([c for c in cards if c["wave"] == w]) + [""]

    out += ["## Dependency graph", "", "```mermaid", "flowchart LR"]
    for c in cards:
        label = f"{c['id']} {c['title'][:38]}".replace('"', "'")
        out.append(f'  {c["id"]}["{label}"]')
    for c in cards:
        for d in c["depends_on"]:
            out.append(f"  {d} --> {c['id']}")
    for tid, s in eff.items():
        out.append(f"  style {tid} {STYLE[s]}")
    out += ["```", ""]
    return "\n".join(out)


# ---------- main ----------

def main() -> int:
    ap = argparse.ArgumentParser(description="Task board generator and validator")
    ap.add_argument("--dir", help="plan directory (default: folder of this script)")
    ap.add_argument("--check", action="store_true", help="validate only")
    ap.add_argument("--ready", action="store_true", help="print ids of tasks ready to start")
    ap.add_argument("--no-human", action="store_true", help="with --ready: skip model=human cards")
    ap.add_argument("--json", action="store_true", help="print full state as JSON")
    ap.add_argument("--set", nargs="+", metavar=("ID", "KEY=VALUE"), help="update card frontmatter, then regenerate")
    ap.add_argument("--force", action="store_true", help="with --set: bypass transition and dependency guards")
    args = ap.parse_args()

    plan = Path(args.dir).resolve() if args.dir else Path(__file__).resolve().parent
    tasks_dir, board_path = plan / "tasks", plan / "BOARD.md"
    cfg_path = plan / "board.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    models = cfg.get("models", DEFAULT_MODELS)

    if not tasks_dir.is_dir():
        print(f"ERROR: {tasks_dir} not found", file=sys.stderr)
        return 1

    if args.set:
        tid, *pairs = args.set
        paths = [p for p in tasks_dir.glob(f"{tid}-*.md")]
        if len(paths) != 1:
            print(f"ERROR: card {tid} not found (or ambiguous)", file=sys.stderr)
            return 1
        try:
            updates = dict(p.split("=", 1) for p in pairs)
        except ValueError:
            print("ERROR: --set expects KEY=VALUE pairs", file=sys.stderr)
            return 1
        cards_now = {c["id"]: c for c in load(tasks_dir)}
        card = cards_now[tid]
        if not args.force and "status" in updates:
            new, old = updates["status"], card["status"]
            if new not in STATUSES:
                print(f"ERROR: unknown status {new!r}; allowed: {STATUSES}", file=sys.stderr)
                return 1
            if new != old and new not in LEGAL[old]:
                print(f"ERROR: {tid}: illegal move {old} -> {new} (allowed from {old}: {sorted(LEGAL[old])}); "
                      "use --force only with a reason in the ledger", file=sys.stderr)
                return 1
            if new in ACTIVE:
                undone = [d for d in card["depends_on"] if cards_now.get(d, {}).get("status") != "done"]
                if undone:
                    print(f"ERROR: {tid}: cannot be {new}, dependencies not done: {undone}", file=sys.stderr)
                    return 1
            owner = updates.get("owner", card.get("owner"))
            if new in ("in_progress", "review") and not owner:
                print(f"ERROR: {tid}: set owner=<name> when moving to {new}", file=sys.stderr)
                return 1
        set_fields(paths[0], updates)

    cards = load(tasks_dir)
    errors, _ = validate(cards, models)
    tasks = {c["id"]: c for c in cards}

    if args.json:
        print(json.dumps([{k: v for k, v in c.items() if k != "_path"} | {"effective": effective(c, tasks)}
                          for c in cards], ensure_ascii=False, indent=2))
    elif args.ready:
        for c in cards:
            if effective(c, tasks) == "ready" and not (args.no_human and c["model"] == "human"):
                print(c["id"])
    elif not args.check:
        board_path.write_text(render(cards, errors, cfg), encoding="utf-8")
        done = sum(1 for c in cards if c["status"] == "done")
        ready = ", ".join(c["id"] for c in cards if effective(c, tasks) == "ready") or "—"
        print(f"{board_path.name}: {done}/{len(cards)} done; ready: {ready}")
    for e in errors:  # errors are always printed: a hidden validation error is how plans rot silently
        print("ERROR:", e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
