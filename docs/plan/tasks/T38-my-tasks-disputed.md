---
id: T38
title: После прогона — ядро: my_tasks отдаёт задачи в споре
wave: 2
stage: 4
lane: core
status: in_progress
model: haiku
advisor: false
owner: haiku-impl
depends_on: [T37, T36]
files: [hep/core/lifecycle.py, tests/test_lifecycle.py]
verify: pytest -q tests/test_lifecycle.py
---

## Цель

R78: `/my` показывает задачи исполнителя в состоянии «спор — решит диспетчер». Сейчас `core.my_tasks` (`hep/core/lifecycle.py:70-71`) отдаёт только `accepted` и `submitted`, поэтому ветка «спор» в боте (T53) на живых данных недостижима.

## Сделать

1. `my_tasks` отдаёт задачи исполнителя в состояниях `accepted`, `submitted`, `disputed` (в обоих местах: SQL-условие и фильтр списка). Порядок — как сейчас.
2. Ничего больше не менять: кнопки и тексты бота — не здесь.

## Тесты

В `tests/test_lifecycle.py`: задача в `disputed` есть в `my_tasks` своего исполнителя и отсутствует у другого; `settled`/`refunded` — отсутствуют.

## Нельзя

Менять другие функции и файлы.

## Журнал

`docs/plan/journal/T38.md`.
