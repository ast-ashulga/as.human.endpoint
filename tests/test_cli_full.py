"""T51: полный набор команд консоли — seed-walks, templates/template, review/cancel, wallet/mandate/audit.
Запуск через python -m hep.cli в подпроцессе; окружение без влияния .env (как в test_cli_skeleton)."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from hep.config import REPO_ROOT, Config

FORBIDDEN_WORDS = ["approve", "verify", "block", "grant", "resolve", "topup"]
HEP_KEYS = ["HEP_AGENT_ID", "HEP_DISPATCHERS", "HEP_DRAFT_REWARD", "HEP_FEE_PCT", "HEP_GEO_LENIENT",
            "HEP_PRINCIPAL_TG", "HEP_TG_TOKEN", "HEP_TZ"]
WALK = "hep.demo/walk@0.0.1"
REVIEW_MERGE = "hep.dev/review_merge@0.0.1"
PAYLOAD = json.dumps({"mr_url": "https://gitlab.example/mr/9", "title": "Повтор заказа",
                      "summary": "Добавлен эндпоинт reorder и кнопка в истории заказов."})


def _env(data_dir: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEP_")}
    env.update({k: "" for k in HEP_KEYS})
    env["HEP_DATA"] = str(data_dir)
    env["HEP_MANDATE"] = "mnd_demo"
    return env


def _run(data_dir: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "hep.cli", *args],
        env=_env(data_dir), cwd=REPO_ROOT, capture_output=True, text=True, timeout=120,
    )


def _ok(r: subprocess.CompletedProcess):
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _err(r: subprocess.CompletedProcess) -> dict:
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    return json.loads(r.stderr)


def _data_dir(tmp_path) -> Path:
    d = tmp_path / "data"
    _ok(_run(d, "init"))
    return d


def test_seed_walks_twice_three_tasks(tmp_path):
    d = _data_dir(tmp_path)
    first = _ok(_run(d, "seed-walks"))
    assert len(first) == 3
    assert all(t["state"] == "offered" for t in first)
    assert {t["template"]["ref"] for t in first} == {WALK}
    ids = sorted(t["task_id"] for t in first)

    second = _ok(_run(d, "seed-walks"))
    assert sorted(t["task_id"] for t in second) == ids

    listed = _ok(_run(d, "tasks"))
    walks = [row for row in listed if row["task_id"] in ids]
    assert len(walks) == 3
    assert len(listed) == 3

    # три оплаты по 100 ħ: баланс демо-принципала 10 000 → 9 700, повтор денег не списывает
    assert _ok(_run(d, "wallet", "principal:demo"))["balance"] == 9700


def test_seed_walks_route(tmp_path):
    d = _data_dir(tmp_path)
    out = _ok(_run(d, "seed-walks", "--route", "@user"))
    assert len(out) == 3
    assert all(t["terms"]["offered_to"] == "@user" for t in out)


def test_templates_and_template(tmp_path):
    d = _data_dir(tmp_path)
    catalog = _ok(_run(d, "templates"))
    refs = [row["ref"] for row in catalog]
    assert REVIEW_MERGE in refs
    assert WALK in refs

    verified = _ok(_run(d, "templates", "--status", "verified"))
    assert {row["status"] for row in verified} == {"verified"}
    assert WALK in [row["ref"] for row in verified]

    one = _ok(_run(d, "template", REVIEW_MERGE))
    assert one["ref"] == REVIEW_MERGE
    assert one["status"] == "verified"

    missing = _err(_run(d, "template", "hep.nope/x"))
    assert missing["error"] == "template_not_found"


def test_review_and_cancel_errors_are_json(tmp_path):
    d = _data_dir(tmp_path)
    err = _err(_run(d, "review", "tsk_0000000000", "accept"))
    assert err["error"] == "task_not_found"

    err = _err(_run(d, "review", "tsk_0000000000", "redo", "сделайте", "иначе"))
    assert err["error"] == "task_not_found"

    err = _err(_run(d, "cancel", "tsk_0000000000", "не", "нужна"))
    assert err["error"] == "task_not_found"


def test_cancel_task_then_review_is_error(tmp_path):
    d = _data_dir(tmp_path)
    created = _ok(_run(d, "human", REVIEW_MERGE, PAYLOAD, "--key", "cancel-key-0001"))
    task_id = created["task_id"]

    cancelled = _ok(_run(d, "cancel", task_id, "передумал"))
    assert cancelled["state"] == "cancelled"

    # уже закрытую задачу нельзя принять: ошибка в JSON, код 1
    err = _err(_run(d, "review", task_id, "accept"))
    assert "error" in err


def test_console_agent_sees_human_task_for_review_and_cancel(tmp_path):
    """R51: human, review и cancel идут от одного агента `console`, поэтому задача видна всем трём."""
    d = _data_dir(tmp_path)
    task_id = _ok(_run(d, "human", REVIEW_MERGE, PAYLOAD, "--key", "r51-same-agent"))["task_id"]
    # задача ещё не сдана: review отвечает nothing_to_review, а не task_not_found / agent_mismatch
    assert _err(_run(d, "review", task_id, "accept"))["error"] == "nothing_to_review"
    assert _ok(_run(d, "cancel", task_id, "проверка"))["state"] == "cancelled"


def test_review_accept_of_submitted_task_from_console(tmp_path):
    from hep.cli.commands.human import CONSOLE_AGENT
    from tests.helpers import init_db, make_task

    cfg, conn = init_db(tmp_path)
    try:
        task = make_task(conn, template_ref=REVIEW_MERGE, state="submitted", executor_id="tg1", cfg=cfg)
    finally:
        conn.close()
    assert CONSOLE_AGENT == "console"
    d = Path(cfg.data_dir)
    out = _ok(_run(d, "review", task["id"], "accept"))
    assert out["state"] == "settled"


def test_wallet_mandate_audit(tmp_path):
    d = _data_dir(tmp_path)

    wallet = _ok(_run(d, "wallet", "principal:demo"))
    assert wallet["balance"] == 10000
    assert wallet["history"], "история счёта не пуста после init"

    mandate = _ok(_run(d, "mandate"))
    assert mandate["id"] == "mnd_demo"
    assert _ok(_run(d, "mandate", "mnd_demo"))["id"] == "mnd_demo"

    audit = _ok(_run(d, "audit"))
    assert audit["ok"] is True


def test_audit_failure_exits_1(tmp_path):
    d = _data_dir(tmp_path)
    conn = sqlite3.connect(Config(data_dir=d).db_path)
    try:
        # одна нога без пары: сумма книги перестаёт быть нулём
        conn.execute("INSERT INTO entries (txn, account, amount, memo, created_at) VALUES (?, ?, ?, ?, ?)",
                     ("bad_txn", "principal:demo", 5, "порча", "2026-01-01T00:00:00+00:00"))
        conn.commit()
    finally:
        conn.close()
    r = _run(d, "audit")
    assert r.returncode == 1
    assert json.loads(r.stdout)["ok"] is False


def test_help_has_no_dispatcher_commands():
    top = subprocess.run(
        [sys.executable, "-m", "hep.cli", "--help"],
        env=_env(REPO_ROOT / "data"), cwd=REPO_ROOT, capture_output=True, text=True, timeout=120,
    )
    assert top.returncode == 0, top.stderr
    texts = [top.stdout]
    commands = ["seed-walks", "templates", "template", "review", "cancel", "wallet", "mandate", "audit",
                "init", "bot", "human", "task", "tasks"]
    for cmd in commands:
        r = subprocess.run(
            [sys.executable, "-m", "hep.cli", cmd, "--help"],
            env=_env(REPO_ROOT / "data"), cwd=REPO_ROOT, capture_output=True, text=True, timeout=120,
        )
        assert r.returncode == 0, (cmd, r.stderr)
        texts.append(r.stdout)
    low = "\n".join(texts).lower()
    for word in FORBIDDEN_WORDS:
        assert word not in low, f"в --help не должно быть команды диспетчера: {word}"
    for cmd in commands:
        assert cmd in low
