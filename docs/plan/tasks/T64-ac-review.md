---
id: T64
title: Приёмочные тесты №10–12 — отказ, приёмка, спор
wave: 3
stage: 3
lane: tests
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T22, T43, T44, T45, T46, T27, T48, T71, T72]
files: [tests/test_ac_review.py]
verify: pytest -q tests/test_ac_review.py
---

## Цель

Автотесты критериев №10, №11, №12 дословно по `docs/implementation-plan.md:171-173`, через бот на `FakeAdapter` и ядро.

## Сценарии

- **№10** `test_abort_reason_visible_to_agent`, `test_aborter_not_offered_other_submits`, `test_routed_abort_expires`, `test_redo_then_abort_returns_submitted_no_redo`, `test_redo_timeout_same`.
- **№11** `test_silence_auto_settles_and_stats_separate` (статистика шаблона: `accepted_auto_pct` отдельно от явных), `test_principal_accept_in_telegram_then_agent_nothing_to_review` (после «Принять» карточка «📥 Сдано» правится «✅ Принято вами»; когда решает агент, принципал получает только правку «✅ Принято агентом», нового сообщения нет — R76), `test_no_principal_tg_nothing_sent`.
- **№12** `test_dispute_dispatcher_gets_message` (карточка: название задачи, бриф, комментарии доработок, причина, результат с подписями слотов; кнопки решения без запроса причины), `test_dispute_for_caller_refunded` (исполнитель: «⚖️ Спор по „…“ решён в пользу заказчика: <причина>. Награды не будет — хаатики вернулись заказчику»), `test_dispute_for_executor_paid`, `test_dispute_unresolved_by_deadline_settles_for_executor`.

## Готово, когда

Как в T60.

## Журнал

`docs/plan/journal/T64.md` — пишет исполнитель (карточку не правит).
