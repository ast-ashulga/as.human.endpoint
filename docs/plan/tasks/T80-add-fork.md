---
id: T80
title: add_template и fork_template по задуманному поведению
wave: 4
stage: 7
lane: templates
status: done
model: opus
advisor: true
owner: claude
depends_on: [T81, T62, T66]
files: [hep/drafts.py, hep/core/authoring.py, hep/core/__init__.py, hep/mcp_tools/templates.py, tests/test_add_fork.py, tests/test_mcp_tools.py, tests/test_ac_mcp.py, tests/test_ac_drafts.py]
verify: pytest -q tests/test_add_fork.py
---

> **Запущено по прямому указанию владельца до закрытия G2** (в чек-листе G2 пройден только #0.0, 2026-11-15); зависимость от G2 снята ради доски. Предпосылка «после живого прогона обоих примеров» не выполнена: владелец принял это решение сам.

## Цель

Снять `not_implemented` с `add_template` и `fork_template` (`docs/agent-interface.md`, разделы «`add_template`» и «`fork_template`»).

## Правила

- `add_template(template, force?, mandate_id?)` — черновик без задачи по тем же правилам, что описание на месте (`drafts.resolve_inline`); при похожих шаблонах (T81) без `force` не создавать, а вернуть кандидатов.
- `fork_template(ref, changes, force?, mandate_id?)`: от своего шаблона — следующая версия того же `id` (patch +1, статус `draft`); от чужого публичного — новый черновик `p.<принципал>/…` с `parent`. Права проверенного родителя (`verified`, навыки, риск выше R1) не наследуются — черновик в песочнице; запреты `safety.prohibited` — ограничение, а не право — сохраняются.
- `changes` — частичное описание в форме `inline_template`, накладывается поверх родителя.
- Мандат: `allow_drafts`, маска `templates`.

## Тесты

`test_add_template_creates_draft_without_task`, `test_add_template_returns_similar_without_force`, `test_fork_own_next_version`, `test_fork_foreign_public_new_draft_with_parent`, `test_fork_does_not_inherit_verified_rights`, `test_fork_private_foreign_not_found`.

## Журнал

`docs/plan/journal/T80.md` — пишет исполнитель (карточку не правит).
