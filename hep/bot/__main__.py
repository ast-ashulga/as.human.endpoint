"""python -m hep.bot (то же, что python -m hep.cli bot)."""
import logging
import sys

from hep.bot.app import Bot
from hep.bot.telegram import TelegramAdapter
from hep.config import load_config


def main() -> int:
    cfg = load_config()
    if not cfg.tg_token:
        print("Задайте HEP_TG_TOKEN в .env", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    bot = Bot(TelegramAdapter(cfg.tg_token), cfg)
    bot.startup()
    bot.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
