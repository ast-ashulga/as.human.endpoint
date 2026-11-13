---
id: T82
title: Пополнение кошелька по QR с подтверждением в боте
wave: 4
stage: 7
lane: money
status: todo
model: sonnet
advisor: false
owner: ""
depends_on: [G2]
files: [hep/haatpay_topup.py, hep/bot/topup.py, hep/cli/commands/topup_request.py, tests/test_topup.py]
verify: pytest -q tests/test_topup.py
---

> **Перед стартом** оркестратор сверяет карточку с журналом G2: этап 7 мог измениться.

## Цель

`create_topup`/`confirm_topup` (`docs/haatpay.md:37`, `:118`): принципал (или агент через консоль) создаёт счёт с `confirmation: {type: 'qr', url: 'haatpay://qr/<id>'}` и `payment.status: pending`; **диспетчер в боте** подтверждает `/topup <id>` → `emission → principal` и `succeeded`, событие `pay.mint.succeeded`.

## Правила

- Подтверждение — только бот (`role='dispatcher'`), граница доверия. В консоли — только создание счёта (`topup-request <сумма>`).
- Модуль бота `hep/bot/topup.py` добавить в `HANDLER_MODULES` (правка `app.py` — через оркестратора, одна строка).
- Идемпотентность по `idem_key`, целые суммы.

## Тесты

`test_topup_pending_then_confirmed`, `test_confirm_only_by_dispatcher`, `test_cli_cannot_confirm`, `test_audit_ok_after_topup`.

## Журнал

`docs/plan/journal/T82.md` — пишет исполнитель (карточку не правит).
