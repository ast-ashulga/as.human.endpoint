---
id: T02
title: Хранилище SQLite — DDL, транзакции, doc, события
wave: 1
stage: 1
lane: store
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T01]
files: [hep/store.py, tests/test_store.py]
verify: pytest -q tests/test_store.py
---

## Цель

Реализовать `hep/store.py` по `contracts.md` §4: одна база на три процесса, WAL, `BEGIN IMMEDIATE` на операцию, документы, события с доставкой по получателям.

## Прочитать

- `docs/plan/contracts.md` §2 (транзакции), §4 (DDL дословно и API).
- `docs/implementation-plan.md:58-80` (хранилище).

## Сделать

1. `connect(path=None)`: создать каталог; `sqlite3.connect(path, isolation_level=None, check_same_thread=False)`; `row_factory = sqlite3.Row`; `PRAGMA busy_timeout=5000`; выполнить DDL (`executescript`); при отсутствии `meta['alias_salt']` записать `secrets.token_hex(8)`.
2. `tx(conn)`: счётчик глубины на объекте соединения (например, словарь `id(conn) → depth` или атрибут-обёртка). Глубина 0 → `BEGIN IMMEDIATE`, выход без исключения → `COMMIT`, с исключением → `ROLLBACK` и проброс.
3. `new_id`, `dumps`/`loads` (`ensure_ascii=False, sort_keys=True`; `loads(None) → None`).
4. `meta_get/meta_set`, `doc_get/doc_put/doc_list` (upsert через `INSERT … ON CONFLICT(kind,id) DO UPDATE`).
5. `event_insert` — одна строка в `events`, по строке `event_delivery` на каждого уникального получателя; `created_at = clock.iso(clock.now())`.
6. `pending_deliveries(limit)` — JOIN `events`, `delivered_at IS NULL`, по `event_id`, `data` разобрана. `mark_delivered`.

## Тесты (`tests/test_store.py`)

- `test_connect_creates_schema_and_wal` — все 8 таблиц есть, `journal_mode == 'wal'`.
- `test_tx_rollback_on_error` — запись внутри `tx` с исключением не сохраняется.
- `test_nested_tx_single_transaction` — вложенный `tx` не падает и откатывается вместе с внешним.
- `test_unique_idempotency` — две вставки `task` с одной парой `(mandate_id, idempotency_key)` → `sqlite3.IntegrityError`.
- `test_doc_roundtrip_unicode` — кириллица сохраняется как есть.
- `test_event_fanout_and_delivery` — событие на 3 получателя → 3 строки в `pending_deliveries`; `mark_delivered` одного → осталось 2; повторный `event_insert` с дублем получателя не падает.
- `test_two_connections_see_same_db` — запись через одно соединение видна другому.

## Готово, когда

`verify` зелёный; DDL совпадает с контрактом символ в символ по именам таблиц, колонок и индексов.

## Нельзя

- Менять DDL. Не хватает колонки — `status: blocked` и вопрос в журнал.
- Открывать транзакции где-либо, кроме `tx`.

## Журнал

`docs/plan/journal/T02.md` — пишет исполнитель (карточку не правит).
