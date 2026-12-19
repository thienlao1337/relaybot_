"""Outer middleware for button presses: two Telegram edge cases every menu runs into.

1. A button under a message Telegram no longer gives the bot (very old or deleted)
   arrives with an `InaccessibleMessage`, which has no `edit_text`. The user gets a
   short alert instead of a crashed handler and a button that spins forever.
2. Pressing the same button twice edits the message to the text it already has;
   Telegram answers "message is not modified". That is not an error worth logging,
   but the press still has to be answered or the button keeps spinning.
"""

from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message, TelegramObject

import db
from i18n import t


class CallbackGuard(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, CallbackQuery):
            return await handler(event, data)

        if not isinstance(event.message, Message):
            lang = await db.get_lang(event.from_user.id)
            await event.answer(t("menu_expired", lang), show_alert=True)
            return None

        try:
            return await handler(event, data)
        except TelegramBadRequest as exc:
            if "message is not modified" not in exc.message:
                raise
            with suppress(TelegramBadRequest):
                await event.answer()
            return None
