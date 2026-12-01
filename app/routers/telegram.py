"""Optional Telegram webhook transport.

Polling is the default for local/simple deployments. If webhook mode is used,
the polling consumer must be stopped first. Telegram allows one active update
consumer for a bot token.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Header, HTTPException, Request, status

from app.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["telegram"])


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    settings = get_settings()
    if settings.telegram_mode != "webhook" or not settings.telegram_bot_token:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook mode is disabled.")
    if settings.telegram_webhook_secret and not (
        x_telegram_bot_api_secret_token
        and x_telegram_bot_api_secret_token == settings.telegram_webhook_secret
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret.")

    try:
        update = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON.") from exc

    from app.bot.handlers import process_update

    await process_update(update)
    return {"ok": True}
