---
repo: manibordev/formloop
url: https://github.com/manibordev/formloop
family: ask-human
status: active
stars: 2
language: TypeScript
license: MIT
pushed_at: 2026-07-29
first_seen: 2026-11-16
last_checked: 2026-11-16
---
# manibordev/formloop

> Карточка аналога. Описание — на дату `last_checked`; что менялось — в «Истории наблюдений». Правила ведения — [README.md](README.md).

**Семейство:** «Спросить человека». **Описание автора:** Generate rich UI forms on-the-fly from LLM agents. Let your agent ask humans complex questions visually instead of via chat.

## Что это и как устроено

- **Модель.** `create_form(spec)` возвращает `form_id` и `form_url` и открывает форму в браузере. `wait_for_response(id)` ждёт отправки. Двенадцать типов блоков: `mc`, `multi`, `text`, `textarea`, `yn`, `number`, `scale`, `html-pick` (карточки с HTML-макетами), `rank` (перетаскивание), `scale-preview` (ползунок с живым превью), `html` (только контекст), `group`. Режимы `stack` и `split`. Одноразовая форма удаляется после чтения ответа, постоянная копит ответы. Работает как MCP, CLI и HTTP-сервер; данные в памяти или Upstash Redis.
- **Сильное.** Самый богатый набор типов ввода среди аналогов. Типизированный ответ: `yn` — boolean, `rank` — массив, `number` — число. Показ HTML-макетов прямо в вопросе. Асинхронно: можно ответить с телефона по ссылке.
- **Слабое.** Нет исполнителей, денег, сроков, приёмки. Ссылку человеку агент должен доставить сам. Форма по ссылке без аутентификации. Локальный сервер, а для доступа с телефона нужен публичный адрес.
- **Взять.** Список типов как ориентир для новых слотов: `number`, `multi` (множественный выбор), `scale`, `rank`. Блок «только контекст» (`html`) — у нас его роль играют `brief` и `prompt` слота. Мини-приложение Telegram из кандидатов 0.1 ([protocol.md](../protocol.md#что-дальше)) могло бы показывать такие формы.

## История наблюдений

| Дата | ★ | Последний push | Что изменилось |
| --- | ---: | --- | --- |
| 2026-11-16 | 2 | 2026-07-29 | Первое наблюдение, обзор [surveys/2026-11-16.md](surveys/2026-11-16.md) |
