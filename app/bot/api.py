"""Thin Telegram Bot API client over httpx."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class TelegramError(Exception):
    pass


class TelegramAPI:
    def __init__(self, token: str | None = None, client: httpx.AsyncClient | None = None):
        self.settings = get_settings()
        self.token = token if token is not None else self.settings.telegram_bot_token
        self.base = f"https://api.telegram.org/bot{self.token}"
        self.client = client or httpx.AsyncClient(timeout=35.0)
        self._owns_client = client is None

    async def call(self, method: str, **params: Any) -> Any:
        if not self.token:
            raise TelegramError("Telegram bot token is not configured.")
        try:
            response = await self.client.post(f"{self.base}/{method}", json=params)
            payload = response.json()
        except Exception as exc:  # noqa: BLE001
            raise TelegramError(f"Telegram request failed: {exc}") from exc
        if not payload.get("ok"):
            description = payload.get("description", "unknown Telegram error")
            raise TelegramError(description)
        return payload.get("result")

    async def send_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> Any:
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        return await self.call("sendMessage", **params)

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> Any:
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        return await self.call("editMessageText", **params)

    async def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> Any:
        params: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            params["text"] = text
        return await self.call("answerCallbackQuery", **params)

    async def get_updates(self, offset: int, timeout: int = 25) -> list[dict[str, Any]]:
        result = await self.call(
            "getUpdates",
            offset=offset,
            timeout=timeout,
            allowed_updates=["message", "callback_query"],
        )
        return result or []

    async def set_my_commands(self) -> None:
        await self.call(
            "setMyCommands",
            commands=[
                {"command": "check", "description": "Check a carrier in an area"},
                {"command": "report", "description": "Report a network problem"},
                {"command": "help", "description": "How this works"},
            ],
        )

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()
