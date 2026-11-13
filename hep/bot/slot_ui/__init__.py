"""Слот в боте: по модулю на тип слота (text, url, choice, checklist, photo, location).
Каждый модуль экспортирует TYPE, ask(ctx, task, slot, idx, state), handle(ctx, task, slot, idx, state, ev) ->
('stay'|'done'|'skip', значение), summary(slot, value) -> str (contracts.md §9). Модули добавляют T11, T40-T42."""
