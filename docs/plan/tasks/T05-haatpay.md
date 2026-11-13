---
id: T05
title: ХаатПэй — сделки, двойная запись, выплата, возврат, аудит
wave: 1
stage: 2
lane: money
status: done
model: sonnet
advisor: true
owner: sonnet-impl
depends_on: [T02]
files: [hep/haatpay.py, tests/test_haatpay.py]
verify: pytest -q tests/test_haatpay.py
---

## Цель

_Примечание: во frontmatter `stage: 2`, а задача стоит в волне 1 — так и задумано: сразу полный журнал проводок этапа 2, запланированный заранее, чтобы скелет не делал «упрощённую книгу» и не переделывал её. `stage` не менять. Правила R14: функции не открывают свою транзакцию (вне `store.tx` — `RuntimeError`); ключи идемпотентности — по виду операции (`pay:`/`payout:`/`refund:<task_id>`)._

Сразу полноценный ХаатПэй этапа 2 (двойная запись, сделки, идемпотентность, аудит, события `pay.*`) за сигнатурами `contracts.md` §7. Это закрывает «упрощённую книгу» скелета без переделки: баланс = сумма ног. Чеки НПД и пополнение по QR — этап 7 (T82, T83).

## Прочитать

- `docs/plan/contracts.md` §7.
- `docs/haatpay.md` целиком (133 строки): объекты `deal`/`payout` (`:43-80`), счета (`:82-96`), деньги одной задачи (`:98-108`), операции (`:110-123`).

## Правила

- Все суммы — целые; `amount < 1` или не `int` → `HepError('bad_amount')`.
- Проводка = несколько строк `entries` с одним `txn`, сумма ног 0.
- Комиссия `fee_for(gross, pct) = gross * pct // 100` (вниз, в пользу исполнителя): с 15 ħ — 1 ħ, с 5 ħ — 0 (`docs/haatpay.md:91`).
- `create_payment`: при `balance(payer) < amount` → `insufficient_funds`; иначе `payer −amount`, `deal:<id> +amount`; документы `deal` (`status: opened`) и `payment` (`succeeded`), `payment_method: {type: 'haat_wallet', account: payer}`.
- `create_payout`: `deal −gross`, `payee +net`, `fee:haat +fee` (нога с 0 не пишется); `payout.status = 'succeeded'`, `receipt: null`; `deal.status = 'closed'`.
- `create_refund`: `deal −balance`, плательщик `+balance`; `refund.status = 'succeeded'`; сделка закрыта.
- Идемпотентность: повтор с тем же `idem_key` возвращает тот же объект и не пишет проводок (хранить `doc(kind='idem', id=idem_key)` → `{kind, object_id}`).
- Выплата или возврат по закрытой сделке с новым `idem_key` → `bad_state`.
- События: `pay.deal.opened`, `pay.payout.succeeded`, `pay.refund.succeeded`, `pay.deal.closed`, `pay.mint.succeeded` — через `store.event_insert(..., recipients=[])`.
- У всех объектов `test: true`, суммы `{"value": int, "currency": "HAT"}`.
- `audit`: сумма всех `entries.amount` == 0; ни один счёт, кроме `emission`, не в минусе; у `closed` сделок баланс 0, у `opened` — равен оплате.

## Тесты (`tests/test_haatpay.py`) — это критерий приёмки №14

- `test_mint_and_balance`.
- `test_payment_opens_deal` — `principal:demo` 10 000 → оплата 100 → 9 900, `deal:… = 100`, `deal.status == 'opened'`.
- `test_payment_insufficient_funds`, `test_bad_amount_zero_and_float`.
- `test_payout_100_fee_10` — исполнитель +90, `fee:haat` +10, сделка закрыта, баланс сделки 0.
- `test_fee_rounding` — 15 → fee 1 / net 14; 5 → fee 0 / net 5.
- `test_refund_returns_all`.
- `test_idempotent_payment_and_payout` — повтор с тем же ключом → тот же id, проводок не прибавилось.
- `test_payout_after_refund_bad_state`.
- `test_audit_ok_and_detects_corruption` — после сценария `ok: True`; ручная вставка непарной ноги → `ok: False`.
- `test_pay_events_have_no_recipients`.

## Готово, когда

`verify` зелёный; ни одна функция не открывает транзакцию сама.

## Нельзя

- `float` в деньгах; частичное списание; чеки НПД (этап 7).

## Журнал

`docs/plan/journal/T05.md` — пишет исполнитель (карточку не правит).
