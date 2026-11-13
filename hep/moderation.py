"""Стоп-лист и очистка подстановок. Заглушка T01; пишет T31."""
import re

R2_MARKERS: list[re.Pattern] = []   # частное помещение → risk_not_allowed для черновика (T31)


def load_stoplist(path=None) -> list[tuple[str, re.Pattern]]:
    """hep/stoplist.txt: 'категория: регулярка' построчно, # комментарии."""
    raise NotImplementedError


def find_violations(texts: list[str]) -> list[dict]:
    """[{category, match, text_index}]."""
    raise NotImplementedError


def clean_substitution(value: str) -> str:
    """То же, что slots.clean."""
    raise NotImplementedError


def check_rendered(rendered: dict) -> None:
    """brief + все items; нарушения → HepError('input_rejected', …, {matches})."""
    raise NotImplementedError


def check_description(inline: dict) -> None:
    """title, brief, description, prompts, labels, items → HepError('template_rejected')."""
    raise NotImplementedError
