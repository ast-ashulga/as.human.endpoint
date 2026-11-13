---
id: T83
title: Чеки НПД (демо) при выплате
wave: 4
stage: 7
lane: money
status: todo
model: haiku
advisor: false
owner: ""
depends_on: [G2]
files: [hep/receipts.py, tests/test_receipts.py]
verify: pytest -q tests/test_receipts.py
---

> **Перед стартом** оркестратор сверяет карточку с журналом G2: этап 7 мог измениться.

## Цель

Чек регистрируется вместе с выплатой (`docs/haatpay.md:61-80`): `receipt: {id: 'npd' + 10 hex, url: 'haatpay://npd/receipts/<id>'}`.

## Правила (`docs/haatpay.md:78`)

- Продавец — исполнитель, ИНН-заглушка `000000000000`; покупатель — принципал; услуга — название задачи и `task_id`; сумма — `gross`.
- Ставка 6% для `legal_entity`, 4% для `individual` — только записывается, налог не считается.
- Пометка в каждом чеке: «ЗАГЛУШКА: чек не передаётся в ФНС». `test: true`.
- `register_receipt(conn, payout, task, mandate) -> dict` хранится в `doc(kind='receipt')`; вызов из `haatpay.create_payout` и строка «Чек НПД (демо): <url>» в сообщении `task.settled` — правки чужих файлов, их делает оркестратор по журналу этой задачи.

## Тесты

`test_receipt_fields_and_rate`, `test_receipt_stub_mark`, `test_receipt_idempotent_per_payout`.

## Журнал

`docs/plan/journal/T83.md` — пишет исполнитель (карточку не правит).
