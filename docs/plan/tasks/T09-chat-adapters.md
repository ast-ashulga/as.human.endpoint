---
id: T09
title: Адаптеры чата — Telegram (urllib, long polling) и фейк
wave: 1
stage: 1
lane: bot
status: in_progress
model: sonnet
advisor: false
owner: sonnet-impl
depends_on: [T01]
files: [hep/bot/adapter.py, hep/bot/telegram.py, tests/test_adapter.py, tests/fixtures/tg_updates.json]
verify: pytest -q tests/test_adapter.py
---

## Цель

Реализовать `FakeAdapter` и `TelegramAdapter` за протоколом `ChatAdapter` (`contracts.md` §9). Бот ничего не знает о Telegram, кроме этого файла.

## Прочитать

- `docs/plan/contracts.md` §9 «Чат».
- `docs/telegram-bot.md:185-203` (ограничения диалога, адаптер), `:72-73` (геопозиция, фото).
- Telegram Bot API: `getUpdates`, `sendMessage` (`reply_markup.inline_keyboard`, `ReplyKeyboardMarkup` с `request_location`, `ReplyKeyboardRemove`), `editMessageReplyMarkup`, `answerCallbackQuery`, `sendMediaGroup`, `getFile` + `https://api.telegram.org/file/bot<token>/<file_path>`.

## Сделать

1. `FakeAdapter` (по контракту): `push_text/push_button/push_location/push_photo(chat_id, …)` кладут события во входящую очередь; `poll` отдаёт и очищает её; `send` и прочие пишут в `outbox` и возвращают растущий `message_id`; `files[file_id] = bytes` для `download`; `last(chat_id)`, `buttons(chat_id)`, `texts(chat_id)`.
2. `TelegramAdapter(token, timeout=25)`: `_call(method, **params)` через `urllib.request` (POST JSON; `multipart/form-data` для `sendMediaGroup` с байтами); `ok: false` → исключение с описанием; сетевые ошибки — повтор с паузой в `poll`.
3. `poll`: `getUpdates(offset, timeout, allowed_updates=['message','edited_message','callback_query'])`; `offset = last_update_id + 1`. Разбор — чистая функция `parse_update(update) -> Incoming | None`:
   - `message.text` → `InText`; `callback_query` → `InButton(data, message_id, callback_id)`;
   - `message.location` → `InLocation(live = 'live_period' in location)`; `edited_message.location` (обновление трансляции) → `InLocation(live=True)`;
   - `message.photo` → `InPhoto` с `file_id` **самого крупного размера, у которого max(width,height) ≤ 1600**, а если таких нет — самого маленького; `source='telegram_photo'`;
   - `message.document` с `mime_type` `image/*` → `InPhoto(source='telegram_document')`;
   - остальное (стикер, видео, голос) → `InUnsupported(kind)`.
   `chat_id`, `username`, `name` (`first_name` + `last_name`) — из `from`/`chat`.
4. `send` — без `parse_mode`; `buttons` → `inline_keyboard`. `request_location` — reply-клавиатура с одной кнопкой «📍 Отправить геопозицию», `resize_keyboard`, `one_time_keyboard`. `remove_keyboard`. `clear_buttons` → `editMessageReplyMarkup` с пустой разметкой (ошибку «message is not modified» игнорировать).
5. `tests/fixtures/tg_updates.json` — реалистичные апдейты: текст, кнопка, фото с 4 размерами (до 2560 px), документ-картинка, обычная точка, живая трансляция (`live_period`), обновление трансляции (`edited_message`), стикер.

## Тесты (`tests/test_adapter.py`) — часть критерия приёмки №16

- `test_parse_text`, `test_parse_button`.
- `test_parse_photo_picks_largest_le_1600`.
- `test_parse_document_image`.
- `test_parse_location_static_vs_live` и `test_parse_live_update_edited_message`.
- `test_parse_sticker_unsupported`.
- `test_fake_adapter_roundtrip`.
- `test_send_payload_has_no_parse_mode` — подменить `_call` и проверить параметры.

## Нельзя

Сторонние HTTP-библиотеки; вебхуки; `parse_mode`.

## Журнал

`docs/plan/journal/T09.md` — пишет исполнитель (карточку не правит).
