#!/usr/bin/env python3
"""Аналоги HEP: индекс в README.md и сверка карточек с GitHub.

  python3 docs/analogs/refresh.py              пересобрать индекс в README.md из карточек
  python3 docs/analogs/refresh.py --check      проверить, что индекс актуален (без записи)
  python3 docs/analogs/refresh.py --github     сверить карточки с GitHub (нужен gh), только показать
  python3 docs/analogs/refresh.py --github --write
                                               то же и записать: stars, pushed_at, last_checked
                                               и строку в «Историю наблюдений», если что-то изменилось

Скрипт меняет только числа и даты. Что изменилось по существу (новые функции,
смена модели, закрытие), дописывает в карточку человек или агент.
"""
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
README = HERE / "README.md"
BEGIN, END = "<!-- index:begin -->", "<!-- index:end -->"
FAMILY = {"ask-human": "Спросить человека", "hire-human": "Нанять человека",
          "approval": "Шлюз одобрения", "protocol": "Протокол"}
FIELDS = ("repo", "url", "family", "status", "stars", "language", "license",
          "pushed_at", "first_seen", "last_checked")


def cards():
    for p in sorted(HERE.glob("*.md")):
        if p.name in ("README.md", "_template.md"):
            continue
        text = p.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n", text, re.S)
        if not m:
            sys.exit(f"{p.name}: нет frontmatter")
        fm = dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)
        missing = [f for f in FIELDS if f not in fm]
        if missing:
            sys.exit(f"{p.name}: нет полей {missing}")
        yield p, text, fm


def index_table():
    rows = ["| Аналог | Семейство | Состояние | ★ | Последний push | Проверено |",
            "| --- | --- | --- | ---: | --- | --- |"]
    items = sorted(cards(), key=lambda c: (c[2]["family"], -int(c[2]["stars"])))
    for p, _, fm in items:
        rows.append(f"| [{fm['repo']}]({p.name}) | {FAMILY.get(fm['family'], fm['family'])} | "
                    f"{fm['status']} | {fm['stars']} | {fm['pushed_at']} | {fm['last_checked']} |")
    return "\n".join(rows)


def render_readme():
    text = README.read_text(encoding="utf-8")
    a, b = text.index(BEGIN) + len(BEGIN), text.index(END)
    return text[:a] + "\n" + index_table() + "\n" + text[b:]


def github(write):
    today = dt.date.today().isoformat()
    changed = 0
    for p, text, fm in cards():
        out = subprocess.run(["gh", "api", f"repos/{fm['repo']}"], capture_output=True, text=True)
        if out.returncode:
            print(f"{fm['repo']}: недоступен ({out.stdout.strip() or out.stderr.strip()})")
            continue
        g = json.loads(out.stdout)
        now = {"stars": str(g["stargazers_count"]), "pushed_at": g["pushed_at"][:10]}
        notes = []
        if now["stars"] != fm["stars"]:
            notes.append(f"★ {fm['stars']} → {now['stars']}")
        if now["pushed_at"] != fm["pushed_at"]:
            notes.append(f"новые коммиты (push {now['pushed_at']})")
        if g.get("archived"):
            notes.append("репозиторий в архиве")
        print(f"{fm['repo']}: " + ("; ".join(notes) if notes else "без изменений"))
        if not write:
            continue
        for k, v in {**now, "last_checked": today}.items():
            text = re.sub(rf"^{k}: .*$", f"{k}: {v}", text, count=1, flags=re.M)
        if notes:
            changed += 1
            text = text.rstrip("\n") + f"\n| {today} | {now['stars']} | {now['pushed_at']} | {'; '.join(notes)} |\n"
        p.write_text(text, encoding="utf-8")
    if write:
        README.write_text(render_readme(), encoding="utf-8")
        print(f"записано; карточек с изменениями: {changed}")


def main():
    args = sys.argv[1:]
    if "--github" in args:
        github("--write" in args)
    elif "--check" in args:
        if README.read_text(encoding="utf-8") != render_readme():
            sys.exit("индекс в README.md устарел: запустите python3 docs/analogs/refresh.py")
        print("ok")
    else:
        README.write_text(render_readme(), encoding="utf-8")
        print("README.md: индекс обновлён")


if __name__ == "__main__":
    main()
