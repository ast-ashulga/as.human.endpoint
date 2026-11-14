---
id: T60
title: Приёмочные тесты №1–2 — прогулка целиком и засев
wave: 3
stage: 3
lane: tests
status: todo
model: sonnet
advisor: false
owner: ""
depends_on: [T21, T22, T40, T41, T46, T51, T26, T27, T48, T71]
files: [tests/test_ac_walk.py]
verify: pytest -q tests/test_ac_walk.py
---

## Цель

Автотесты критериев приёмки №1 и №2 — дословно по `docs/implementation-plan.md:161-162`, на `tests/helpers.py` (T13): ядро в процессе, бот на `FakeAdapter`.

## Сценарии

**№1 `test_walk_full`**: `human(walk, Порт Батуми)` → предложение в чате → «Взять» → геопозиция в 3,2 км отклонена с расстоянием → в радиусе принята → 2 фото («нужно минимум 3») → 3-е фото → «Готово» → текст 50 символов отклонён → текст 120 символов → «Сдать» → `get_task`: в `result` нет имени исполнителя и путей; фото нет, пока не запрошены (`core.task_photos` не вызывается видом) → `review_task accept` → бот «+90 ħ», `fee:haat` 10, сделка `closed`, мандат `spent == 100`, `haatpay.audit().ok`.

**№2 `test_seed_walks_twice`**: `setup.seed_walks` дважды → 3 задачи, 3 сделки.

## Готово, когда

`verify` зелёный. Если тест выявил ошибку в чужом модуле — **не чинить**: оставить тест падающим с `pytest.mark.xfail(strict=True, reason='<id задачи-владельца>: …')`, описать в журнале; оркестратор заведёт исправление.

## Журнал

`docs/plan/journal/T60.md` — пишет исполнитель (карточку не правит).
