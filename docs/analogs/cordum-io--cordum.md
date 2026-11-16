---
repo: cordum-io/cordum
url: https://github.com/cordum-io/cordum
family: approval
status: active
stars: 510
language: Go
license: NOASSERTION
pushed_at: 2026-11-16
first_seen: 2026-11-16
last_checked: 2026-11-16
---
# cordum-io/cordum

> Карточка аналога. Описание — на дату `last_checked`; что менялось — в «Истории наблюдений». Правила ведения — [README.md](README.md).

**Семейство:** Шлюз одобрения. **Описание автора:** The action firewall for AI agents. Enforce policy and human approval before risky tool calls, shell commands, workflows, and production changes, with auditable evidence.

## Что это и как устроено

- **Модель.** Шлюз между агентом и действием: политика выдаёт ALLOW, DENY или REQUIRE_APPROVAL. Есть хук для Claude Code (`cordumctl edge claude`): в демо чтение `.env` запрещено, Edit и Write требуют одобрения. Одобрение привязано к хэшу действия: повтор пропускается, только если есть решённое одобрение для того же `approval_ref` и `action_hash`.
- **Сильное.** Привязка одобрения к хэшу конкретного действия — защита от подмены после одобрения. Подписанные образы (cosign).
- **Слабое.** Тяжёлый стек: NATS, Redis с TLS, семь сервисов, 4 ГБ памяти. Лицензия BUSL-1.1 — не открытая. Человек только одобряет.
- **Взять.** Привязку одобрения к хэшу: у нас аналог — неизменяемая версия шаблона и снимок условий задачи. Можно явно показывать принципалу хэш условий в карточке «Сдано».

## История наблюдений

| Дата | ★ | Последний push | Что изменилось |
| --- | ---: | --- | --- |
| 2026-11-16 | 510 | 2026-11-16 | Первое наблюдение, обзор [surveys/2026-11-16.md](surveys/2026-11-16.md) |
