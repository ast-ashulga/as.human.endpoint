"""T07: консоль-скелет — init, human, task, tasks, bot. Запуск через python -m hep.cli в подпроцессе."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hep.config import REPO_ROOT

FORBIDDEN_WORDS = ["approve", "verify", "block", "grant", "resolve", "topup"]


HEP_KEYS = ["HEP_AGENT_ID", "HEP_DISPATCHERS", "HEP_DRAFT_REWARD", "HEP_FEE_PCT", "HEP_GEO_LENIENT",
            "HEP_PRINCIPAL_TG", "HEP_TG_TOKEN", "HEP_TZ"]


def _env(data_dir: Path, **extra) -> dict:
    """Окружение подпроцесса без влияния .env: load_config дополняет только незаданные ключи,
    поэтому каждый HEP_* задан явно (пустая строка = не задано)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEP_")}
    env.update({k: "" for k in HEP_KEYS})
    env["HEP_DATA"] = str(data_dir)
    env["HEP_MANDATE"] = "mnd_demo"
    env.update(extra)
    return env


def _run(data_dir: Path, *args: str, **extra) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "hep.cli", *args],
        env=_env(data_dir, **extra),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    r = _run(d, "init")
    assert r.returncode == 0, r.stderr
    return d


def test_init_idempotent(tmp_path):
    d = tmp_path / "fresh"
    first = _run(d, "init")
    assert first.returncode == 0, first.stderr
    out = json.loads(first.stdout)
    assert out["created"] is True
    assert out["mandate"] == "mnd_demo"
    assert out["balance"] == 10000
    assert "hep.dev/review_merge@0.0.1" in out["templates"]

    second = _run(d, "init")
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout) == {"created": False}


def test_human_task_tasks(data_dir):
    template = "hep.dev/review_merge@0.0.1"
    payload = json.dumps({"mr_url": "https://gitlab.example/mr/1", "title": "Повтор заказа", "summary": "Добавлен эндпоинт reorder и кнопка в истории заказов."})
    r = _run(data_dir, "human", template, payload, "--route", "@disp", "--key", "cli-test0001")
    assert r.returncode == 0, r.stderr
    created = json.loads(r.stdout)
    task_id = created["task_id"]
    assert created["state"] == "offered"

    t = _run(data_dir, "task", task_id)
    assert t.returncode == 0, t.stderr
    assert json.loads(t.stdout)["task_id"] == task_id

    lst = _run(data_dir, "tasks")
    assert lst.returncode == 0, lst.stderr
    assert task_id in [row["task_id"] for row in json.loads(lst.stdout)]


def test_human_from_yaml_file(data_dir, tmp_path):
    spec = tmp_path / "job.yaml"
    spec.write_text(
        "template: hep.dev/review_merge@0.0.1\n"
        "input:\n  mr_url: https://gitlab.example/mr/2\n  title: Повтор заказа\n"
        "  summary: Добавлен эндпоинт reorder и кнопка в истории заказов.\n"
        "reward: 20\nidempotency_key: yaml-key-0001\n",
        encoding="utf-8",
    )
    r = _run(data_dir, "human", f"@{spec}")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["state"] == "offered"
    assert out["reward"] == 20


def test_human_default_key_is_generated(data_dir):
    payload = json.dumps({"mr_url": "https://gitlab.example/mr/3", "title": "Повтор заказа", "summary": "Добавлен эндпоинт reorder и кнопка в истории заказов."})
    r1 = _run(data_dir, "human", "hep.dev/review_merge@0.0.1", payload)
    r2 = _run(data_dir, "human", "hep.dev/review_merge@0.0.1", payload)
    assert r1.returncode == 0, r1.stderr
    assert r2.returncode == 0, r2.stderr
    assert json.loads(r1.stdout)["task_id"] != json.loads(r2.stdout)["task_id"]


def test_tasks_hides_terminal_unless_all(data_dir):
    lst = _run(data_dir, "tasks", "--all")
    assert lst.returncode == 0, lst.stderr
    assert isinstance(json.loads(lst.stdout), list)


def test_task_not_found_exit_code(data_dir):
    r = _run(data_dir, "task", "tsk_0000000000")
    assert r.returncode == 1
    assert "task_not_found" in r.stderr


def test_error_exit_code(data_dir):
    r = _run(data_dir, "human", "hep.nope/x")
    assert r.returncode == 1
    assert "template_not_found" in r.stderr


def test_bot_without_token_exits_2(data_dir):
    r = _run(data_dir, "bot")
    assert r.returncode == 2
    assert "Задайте HEP_TG_TOKEN в .env" in r.stderr


def test_no_dispatcher_commands():
    r = subprocess.run(
        [sys.executable, "-m", "hep.cli", "--help"],
        env=_env(REPO_ROOT / "data"),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stderr
    low = r.stdout.lower()
    for word in FORBIDDEN_WORDS:
        assert word not in low, f"в --help не должно быть команды диспетчера: {word}"
    for cmd in ("init", "bot", "human", "task", "tasks"):
        assert cmd in low


def test_bot_command_prints_banner_without_token(tmp_path, monkeypatch, capsys):
    """T49/R83: `hep.cli bot` печатает баннер в stdout (имя бота из getMe, база, «Готов, жду сообщений»), токена нет."""
    from hep.bot import app
    from hep.bot.adapter import FakeAdapter
    from hep.cli.commands import bot as bot_cmd
    from hep.config import Config

    secret = "123456:SECRET-token-value"
    cfg = Config(tg_token=secret, data_dir=tmp_path, dispatchers=("disp",))
    fake = FakeAdapter()
    fake.me = {"id": 5, "username": "banner_bot", "first_name": "B"}
    monkeypatch.setattr(bot_cmd, "load_config", lambda: cfg)
    monkeypatch.setattr("hep.bot.telegram.TelegramAdapter", lambda token: fake)
    ran = []
    monkeypatch.setattr(app.Bot, "run_forever", lambda self: ran.append(True))
    assert bot_cmd._run(None) == 0
    captured = capsys.readouterr()
    assert ran == [True]
    assert "@banner_bot" in captured.out and "Готов, жду сообщений" in captured.out
    assert str(cfg.db_path) in captured.out
    assert secret not in captured.out and secret not in captured.err
    assert [c for c, _ in fake.commands] == ["tasks", "my", "wallet", "help"]
