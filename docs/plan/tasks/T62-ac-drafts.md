---
id: T62
title: Приёмочные тесты №5–7 — разовая задача, песочница, каталог
wave: 3
stage: 4
lane: tests
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T21, T30, T32, T33, T45, T50, T27, T48, T71, T72]
files: [tests/test_ac_drafts.py]
verify: pytest -q tests/test_ac_drafts.py
---

## Цель

Автотесты критериев №5, №6, №7 дословно по `docs/implementation-plan.md:166-168`. Действия диспетчера — только через бот (`BotHarness`), не прямым вызовом `dispatch`.

## Сценарии

- **№5 `test_inline_lifecycle`** — четыре черновика по тексту критерия: одобрение (карточка `task.pending` — одним сообщением: «Название: …» и слоты вопросами «1. <подпись слота> — варианты…», без отдельного «Новый черновик»; после «Одобрить» карточка правится «✅ Одобрено», кнопок нет); отклонение с блокировкой и возвратом; адресованный диспетчеру и взятый им → `screened`; адресованный диспетчеру и скрытый им → `expired`, черновик не `screened`.
- **№6 `test_sandbox_and_moderation`** — 150 ħ → `bad_reward`; описание из стоп-листа → `template_rejected`; walk с `focus` из стоп-листа → `input_rejected`; разметка (`<b>`, `*жирный*`, `\x1b[31m`) в `input` доходит до человека простым текстом без управляющих символов; сроки > 48 ч → `bad_template`; мандат с `allow_drafts: false` → `drafts_denied`; черновик с `route_to` не предлагается не-адресату.
- **№7 `test_catalog`** — через MCP-клиент (`tests/helpers.McpClient`): `find_templates {}` → три стартовых с `example`; чужой приватный черновик не в каталоге и по ссылке `template_not_found`; `add_template`/`fork_template` → `not_implemented`; `/template` показывает «одобрен диспетчером: да/нет»; `/verify` → `verified`; черновик без описания ≥ 40 символов не переводится; `/deprecate` → `template_deprecated` с преемником.

## Готово, когда

Как в T60.

## Журнал

`docs/plan/journal/T62.md` — пишет исполнитель (карточку не правит).
