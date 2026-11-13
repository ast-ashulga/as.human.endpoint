---
id: T80
title: add_template и fork_template по задуманному поведению
wave: 4
stage: 7
lane: templates
status: todo
model: opus
advisor: true
owner: ""
depends_on: [G2]
files: [hep/drafts.py, hep/mcp_tools/templates.py, tests/test_add_fork.py]
verify: pytest -q tests/test_add_fork.py
---

> **Перед стартом** оркестратор сверяет карточку с журналом G2 и решениями ревью: этап 7 мог измениться.

## Цель

Снять `not_implemented` с `add_template` и `fork_template` (`docs/agent-interface.md:251-267`).

## Правила

- `add_template(template, force?, mandate_id?)` — черновик без задачи по тем же правилам, что описание на месте (`drafts.resolve_inline`); при похожих шаблонах (T81) без `force` не создавать, а вернуть кандидатов.
- `fork_template(ref, changes, force?, mandate_id?)`: от своего шаблона — следующая версия того же `id` (patch +1, статус `draft`); от чужого публичного — новый черновик `p.<принципал>/…` с `parent`. Права проверенного родителя (`verified`, навыки, риск выше R1) не наследуются — черновик в песочнице.
- `changes` — частичное описание в форме `inline_template`, накладывается поверх родителя.
- Мандат: `allow_drafts`, маска `templates`.

## Тесты

`test_add_template_creates_draft_without_task`, `test_add_template_returns_similar_without_force`, `test_fork_own_next_version`, `test_fork_foreign_public_new_draft_with_parent`, `test_fork_does_not_inherit_verified_rights`, `test_fork_private_foreign_not_found`.

## Журнал

`docs/plan/journal/T80.md` — пишет исполнитель (карточку не правит).
