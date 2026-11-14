---
id: T61
title: Приёмочные тесты №3–4 — проверка UI и ревью с мержем
wave: 3
stage: 3
lane: tests
status: todo
model: sonnet
advisor: false
owner: ""
depends_on: [T21, T24, T42, T45, T46, T26, T40, T27, T48, T71]
files: [tests/test_ac_dev.py]
verify: pytest -q tests/test_ac_dev.py
---

## Цель

Автотесты критериев №3 и №4 дословно по `docs/implementation-plan.md:163-164`.

## Сценарии

**№3 `test_ui_test_flow`**: исполнитель `@qa` без навыка → предложения `ui_test` нет → диспетчер `/grant @qa dev.qa` → предложение → чек-лист ✅❌✅ → `fail` → скриншоты «Пропустить» → описание «что-то не работает, проверьте» (≥ 20 символов, но без шага) → `submitted` → `redo` без комментария → `bad_input` → `redo` «какой шаг падает и как воспроизвести?» → человек проходит заново → `fail` с шагом и воспроизведением → второй `redo` → `redo_limit` → `accept` → новая задача с `parent_task` → `pass` → `accept`. Каждая задача оплачена ровно один раз (по проводкам).

**№4 `test_review_merge_routed`** и **`test_review_merge_changes_then_new_task`**: адресовано `@andrey` (с `dev.review`), другому исполнителю с `dev.review` не видно → `merged` → «не ссылка» отклонена → ссылка принята → в `result` только `decision` и `merge_url`. Отдельно: `changes` → `accept` → новая задача с `parent_task`, у исполнителя пометка «🔁 продолжение задания».

## Готово, когда

Как в T60 (ошибки чужих модулей — `xfail(strict=True)` с id владельца).

## Журнал

`docs/plan/journal/T61.md` — пишет исполнитель (карточку не правит).
