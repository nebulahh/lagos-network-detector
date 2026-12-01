"""Telegram long-polling lifecycle."""
from __future__ import annotations

import asyncio
import contextlib
import logging

from app.bot.api import TelegramAPI, TelegramError
from app.bot.handlers import process_update
from app.config import get_settings

logger = logging.getLogger(__name__)
_task: asyncio.Task | None = None
_stop: asyncio.Event | None = None


async def _poll_loop(api: TelegramAPI, stop_event: asyncio.Event) -> None:
    offset = 0
    try:
        await api.set_my_commands()
    except TelegramError as exc:
        logger.warning("Could not set Telegram commands: %s", exc)

    while not stop_event.is_set():
        try:
            updates = await api.get_updates(offset, timeout=get_settings().telegram_poll_timeout)
            for update in updates:
                update_id = int(update.get("update_id", 0))
                offset = max(offset, update_id + 1)
                await process_update(update)
        except asyncio.CancelledError:
            raise
        except TelegramError as exc:
            logger.warning("Telegram polling error: %s", exc)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=5)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Telegram polling loop error: %s", exc)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=5)

    await api.close()


def start_polling() -> asyncio.Task | None:
    """Start polling when configured. Returns the task for shutdown."""
    global _task, _stop
    settings = get_settings()
    if settings.telegram_mode != "polling":
        return None
    if not settings.telegram_bot_token:
        logger.info("Telegram polling not started: no token")
        return None
    if _task is not None and not _task.done():
        return _task

    _stop = asyncio.Event()
    api = TelegramAPI()
    _task = asyncio.create_task(_poll_loop(api, _stop), name="telegram-polling")
    logger.info("Telegram polling started")
    return _task


async def stop_polling() -> None:
    global _task, _stop
    if _stop is not None:
        _stop.set()
    if _task is not None:
        _task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await _task
    _task = None
    _stop = None
