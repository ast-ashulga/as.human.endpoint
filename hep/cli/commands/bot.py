"""bot — запустить бота (long polling). Нужен HEP_TG_TOKEN."""
import logging
import sys

from hep.config import load_config


def _run(args) -> int:
    from hep.bot.app import Bot
    from hep.bot.telegram import TelegramAdapter

    cfg = load_config()
    if not cfg.tg_token:
        print("Задайте HEP_TG_TOKEN в .env", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    bot = Bot(TelegramAdapter(cfg.tg_token), cfg)
    bot.startup()
    bot.run_forever()
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser("bot", help="Запустить бота Telegram (нужен HEP_TG_TOKEN)")
    p.set_defaults(func=_run)
