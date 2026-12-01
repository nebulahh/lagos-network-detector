"""Telegram update handling.

The bot calls the same reporting and check services as the web app. It keeps
only ephemeral conversation state, keyed by a hash of the chat id; no Telegram
id is stored in SQLite or logs.
"""
from __future__ import annotations

import hashlib
import html
import logging
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from app.bot.api import TelegramAPI, TelegramError
from app.config import CARRIERS, ISSUE_TYPES, get_settings, normalize_carrier
from app.database import get_session_factory
from app.schemas import ReportCreate
from app.services.area_service import check_area
from app.services.geocoder import AreaNotFound, resolve_area_name
from app.services.incidents import incident_to_dict
from app.services.reporting import DuplicateReport, ReportRateLimited, create_report
from app.timeutil import ensure_utc, iso_z, utcnow

logger = logging.getLogger(__name__)


@dataclass
class ChatState:
    flow: str | None = None  # report | check
    carrier: str | None = None
    issue: str | None = None
    step: str | None = None  # await_area | await_location


_STATE: dict[str, ChatState] = {}


def _chat_key(chat_id: int) -> str:
    return hashlib.sha256(f"netwatch-chat:{chat_id}".encode()).hexdigest()[:20]


def _carrier_keyboard(prefix: str) -> dict:
    rows = []
    row: list[dict] = []
    for key, info in CARRIERS.items():
        row.append({"text": info["display"], "callback_data": f"{prefix}:{key}"})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return {"inline_keyboard": rows}


def _issue_keyboard() -> dict:
    rows = []
    row: list[dict] = []
    for key, info in ISSUE_TYPES.items():
        row.append({"text": info["label"], "callback_data": f"rpt:issue:{key}"})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return {"inline_keyboard": rows}


def _location_keyboard() -> dict:
    return {
        "keyboard": [
            [{"text": "Share my location", "request_location": True}],
            [{"text": "Type an area"}],
        ],
        "resize_keyboard": True,
        "one_time_keyboard": True,
    }


def _remove_keyboard() -> dict:
    return {"remove_keyboard": True}


def _time_ago(value: datetime | None) -> str:
    if value is None:
        return "no reports yet"
    aware = ensure_utc(value)
    if aware is None:
        return "unknown"
    seconds = max(0, int((utcnow() - aware).total_seconds()))
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def format_check(result: dict) -> str:
    """Format a check result in the same honest voice as the web UI."""
    carrier = result["carrier_display"]
    area = result["area_name"]
    lines = [f"{carrier}: {area}"]

    if result["has_official_outage"]:
        lines.append("An official NCC outage is active here.")
        incident = result.get("active_incident") or {}
        if incident.get("cause"):
            lines.append(f"Cause: {incident['cause']}")
        lagos = ZoneInfo(get_settings().timezone)
        if incident.get("started_at"):
            started = ensure_utc(incident["started_at"])
            if started:
                lines.append(f"Started: {started.astimezone(lagos).strftime('%d %b, %H:%M WAT')}")
        if incident.get("expected_restoration"):
            eta = ensure_utc(incident["expected_restoration"])
            if eta:
                lines.append(f"Expected restoration: {eta.astimezone(lagos).strftime('%d %b, %H:%M WAT')}")
        else:
            lines.append("No restoration time provided by NCC.")
    elif result["not_enough_data"]:
        lines.append("Not enough data yet.")
    else:
        risk = result["risk_level"]
        if risk == "high":
            lines.append(f"{carrier} may not work here.")
        elif risk == "medium":
            lines.append(f"{carrier} may struggle here.")
        else:
            lines.append(f"No strong signal problem reported for {carrier} here.")

    if not result["has_official_outage"] and not result["not_enough_data"]:
        if result["classification"] == "structural":
            lines.append("Pattern: a structural weak spot. Reports recur across several weeks.")
        elif result["classification"] == "mostly_working":
            lines.append("Recent reports say service was working normally.")
        else:
            lines.append("Pattern: a temporary disruption (reports clustered recently).")

    count = result["report_count"]
    lines.append(f"{count} report{'s' if count != 1 else ''} · latest {_time_ago(result.get('latest_report_at'))}")
    lines.append(
        f"Working normally: {result['working_report_count']}. "
        f"Problem reports: {result['problem_report_count']}."
    )
    lines.append(f"Confidence: {result['confidence']}")
    if result.get("tower_context_note"):
        lines.append(result["tower_context_note"])
    if not result["has_official_outage"]:
        lines.append("No official NCC outage listed for this area.")

    web = get_settings().public_base_url.rstrip("/")
    carrier_key = result.get("carrier") or result.get("carrier_display") or ""
    lines.append(
        f"Details: {web}/coverage.html?area={quote(area)}&carrier={quote(carrier_key)}"
    )
    return "\n".join(lines)


def _help_text() -> str:
    return (
        "NetWatch Lagos helps you check whether a carrier is likely to work in an area "
        "before you travel, using reports from people who were there.\n\n"
        "/check: check a carrier in an area\n"
        "/report: report normal service, no signal, no data, both, slow or weak service\n"
        "/cancel: stop the current report\n\n"
        "No account. No name or phone number. We store only an approximate location "
        "and a temporary hash for rate limiting."
    )


async def _send_check(api: TelegramAPI, chat_id: int, carrier: str, area: str) -> None:
    factory = get_session_factory()
    async with factory() as session:
        try:
            result = await check_area(session, carrier=carrier, area_name=area)
        except AreaNotFound:
            await api.send_message(chat_id, f"I couldn't find “{area}” in Lagos. Try a nearby area.")
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Telegram check failed: %s", exc)
            await api.send_message(chat_id, "I couldn't check that area just now. Please try again.")
            return
    await api.send_message(chat_id, format_check(result), reply_markup=_remove_keyboard())


async def _create_from_area(
    api: TelegramAPI,
    chat_id: int,
    user_id: int,
    state: ChatState,
    area_name: str,
) -> None:
    if not state.carrier or not state.issue:
        await api.send_message(chat_id, "That report timed out. Start again with /report.")
        return
    factory = get_session_factory()
    async with factory() as session:
        try:
            resolved = await resolve_area_name(session, area_name)
        except AreaNotFound:
            await api.send_message(
                chat_id,
                f"I couldn't find “{area_name}” in Lagos. Try a nearby area or share your location.",
            )
            return
        try:
            payload = ReportCreate(
                carrier=state.carrier,
                issue_type=state.issue,
                lat=resolved.lat,
                lon=resolved.lon,
                area_name=resolved.name,
            )
            report = await create_report(
                session,
                payload,
                source_channel="telegram",
                reporter_identifier=f"tg:{user_id}",
            )
            await session.commit()
        except ReportRateLimited:
            await api.send_message(chat_id, "You've sent several reports this hour. Please try again later.")
            return
        except DuplicateReport:
            await api.send_message(chat_id, "That report was already received this hour. Thank you!")
            return
        except ValidationError as exc:
            await api.send_message(chat_id, "I couldn't save that report. Please check the details and try again.")
            logger.info("Telegram report validation failed: %s", exc)
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Telegram report failed: %s", exc)
            await api.send_message(chat_id, "I couldn't save that report just now. Please try again.")
            return

    _STATE.pop(_chat_key(chat_id), None)
    await api.send_message(
        chat_id,
        f"Report received for {report.area_name or 'your area'} ({CARRIERS[report.carrier]['display']}). "
        "Thank you. Your report helps other people in Lagos.",
        reply_markup=_remove_keyboard(),
    )


async def _create_from_location(
    api: TelegramAPI,
    chat_id: int,
    user_id: int,
    state: ChatState,
    lat: float,
    lon: float,
) -> None:
    if not state.carrier or not state.issue:
        await api.send_message(chat_id, "That report timed out. Start again with /report.")
        return
    factory = get_session_factory()
    async with factory() as session:
        try:
            payload = ReportCreate(
                carrier=state.carrier,
                issue_type=state.issue,
                lat=lat,
                lon=lon,
            )
            report = await create_report(
                session,
                payload,
                source_channel="telegram",
                reporter_identifier=f"tg:{user_id}",
            )
            await session.commit()
        except ReportRateLimited:
            await api.send_message(chat_id, "You've sent several reports this hour. Please try again later.")
            return
        except DuplicateReport:
            await api.send_message(chat_id, "That report was already received this hour. Thank you!")
            return
        except ValidationError as exc:
            await api.send_message(chat_id, "That location is outside Lagos. Please share a Lagos location or type an area.")
            logger.info("Telegram location validation failed: %s", exc)
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Telegram location report failed: %s", exc)
            await api.send_message(chat_id, "I couldn't save that report just now. Please try again.")
            return

    _STATE.pop(_chat_key(chat_id), None)
    await api.send_message(
        chat_id,
        f"Report received for {report.area_name or 'your area'} ({CARRIERS[report.carrier]['display']}). "
        "Thank you. Your report helps other people in Lagos.",
        reply_markup=_remove_keyboard(),
    )


async def handle_update(update: dict, api: TelegramAPI | None = None) -> None:
    """Handle one Telegram update. Safe to call from polling or webhook."""
    api = api or TelegramAPI()
    settings = get_settings()

    if "callback_query" in update:
        callback = update["callback_query"]
        callback_id = callback.get("id", "")
        data = callback.get("data", "")
        message = callback.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        user_id = (callback.get("from") or {}).get("id")
        await api.answer_callback_query(callback_id)
        if not chat_id or not user_id:
            return
        key = _chat_key(chat_id)
        parts = data.split(":")
        if len(parts) == 2 and parts[0] == "chk":
            carrier = normalize_carrier(parts[1])
            if carrier:
                _STATE[key] = ChatState(flow="check", carrier=carrier, step="await_area")
                await api.edit_message_text(
                    chat_id,
                    message.get("message_id", 0),
                    f"Checking {CARRIERS[carrier]['display']}. Type the Lagos area name.",
                )
            return
        if len(parts) == 3 and parts[0] == "rpt" and parts[1] == "carrier":
            carrier = normalize_carrier(parts[2])
            if carrier:
                _STATE[key] = ChatState(flow="report", carrier=carrier, step="choose_issue")
                await api.edit_message_text(
                    chat_id,
                    message.get("message_id", 0),
                    f"{CARRIERS[carrier]['display']} selected. How was the service?",
                    reply_markup=_issue_keyboard(),
                )
            return
        if len(parts) == 3 and parts[0] == "rpt" and parts[1] == "issue":
            state = _STATE.get(key)
            if state and state.carrier and parts[2] in ISSUE_TYPES:
                state.issue = parts[2]
                state.step = "await_location"
                await api.edit_message_text(
                    chat_id,
                    message.get("message_id", 0),
                    "Where were you? Share your current location, or type an area.",
                )
                await api.send_message(chat_id, "Location:", reply_markup=_location_keyboard())
            return
        return

    message = update.get("message") or update.get("edited_message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    user_id = (message.get("from") or {}).get("id")
    text = (message.get("text") or "").strip()
    if not chat_id or not user_id:
        return
    key = _chat_key(chat_id)
    state = _STATE.get(key)

    if message.get("location"):
        location = message["location"]
        if state and state.flow == "report":
            await _create_from_location(
                api, chat_id, user_id, state, float(location["latitude"]), float(location["longitude"])
            )
        return

    if not text:
        return

    command = text.split(maxsplit=1)[0].lower()
    argument = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""

    if command in ("/start", "/help"):
        await api.send_message(
            chat_id,
            "NetWatch Lagos: check your carrier before you travel.\n\n" + _help_text(),
            reply_markup=_remove_keyboard(),
        )
        return

    if command == "/cancel":
        _STATE.pop(key, None)
        await api.send_message(chat_id, "Cancelled.", reply_markup=_remove_keyboard())
        return

    if command == "/check":
        if argument:
            parts = argument.split(maxsplit=1)
            carrier = normalize_carrier(parts[0])
            if carrier and len(parts) > 1:
                _STATE.pop(key, None)
                await _send_check(api, chat_id, carrier, parts[1])
                return
            if not carrier:
                await api.send_message(chat_id, "Choose a carrier: MTN, Airtel, Glo or T2.")
                return
            _STATE[key] = ChatState(flow="check", carrier=carrier, step="await_area")
            await api.send_message(chat_id, f"Type the Lagos area to check for {CARRIERS[carrier]['display']}.")
            return
        _STATE[key] = ChatState(flow="check", step="choose_carrier")
        await api.send_message(chat_id, "Which carrier?", reply_markup=_carrier_keyboard("chk"))
        return

    if command == "/report":
        _STATE[key] = ChatState(flow="report", step="choose_carrier")
        await api.send_message(chat_id, "Which carrier are you reporting?", reply_markup=_carrier_keyboard("rpt"))
        return

    if command.startswith("/"):
        await api.send_message(chat_id, "I don't know that command. Try /check, /report or /help.")
        return

    # Free text answers for an in-progress flow.
    if state and state.flow == "check" and state.carrier and state.step == "await_area":
        _STATE.pop(key, None)
        await _send_check(api, chat_id, state.carrier, text)
        return

    if state and state.flow == "report" and state.step == "await_location":
        if text.casefold() in {"type an area", "type area"}:
            await api.send_message(
                chat_id,
                "Send the area name as a text message. For example, Ikeja.",
                reply_markup=_remove_keyboard(),
            )
            return
        await _create_from_area(api, chat_id, user_id, state, text)
        return

    await api.send_message(
        chat_id,
        "Use /check to check an area or /report to report a problem. /help explains more.",
    )


async def process_update(update: dict) -> None:
    """Webhook entry point; isolates Telegram failures from the API."""
    try:
        await handle_update(update)
    except TelegramError as exc:
        logger.warning("Telegram API error: %s", exc)
    except Exception:  # noqa: BLE001
        logger.exception("Unhandled Telegram update failure")
