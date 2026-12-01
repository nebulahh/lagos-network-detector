from __future__ import annotations

from datetime import timedelta

from app.bot.handlers import format_check, handle_update
from app.timeutil import utcnow


class FakeAPI:
    def __init__(self):
        self.messages = []
        self.edits = []
        self.answers = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    async def answer_callback_query(self, callback_query_id, text=None):
        self.answers.append(callback_query_id)


def base_result(**overrides):
    result = {
        "carrier": "MTN",
        "carrier_display": "MTN",
        "area_name": "Ikeja",
        "has_official_outage": False,
        "not_enough_data": False,
        "risk_level": "medium",
        "classification": "structural",
        "report_count": 6,
        "latest_report_at": utcnow() - timedelta(hours=2),
        "confidence": "low",
        "tower_context_note": None,
        "active_incident": None,
    }
    result.update(overrides)
    return result


def test_format_check_medium_structural():
    text = format_check(base_result())
    assert "MTN — Ikeja" in text
    assert "may struggle" in text
    assert "long-standing weak spot" in text
    assert "6 reports" in text
    assert "Confidence: low" in text
    assert "No official NCC outage" in text


def test_format_check_not_enough():
    text = format_check(
        base_result(
            not_enough_data=True,
            risk_level="unknown",
            classification="unknown",
            report_count=1,
            confidence="insufficient",
        )
    )
    assert "Not enough data yet." in text
    assert "1 report" in text


def test_format_check_official():
    text = format_check(
        base_result(
            has_official_outage=True,
            risk_level="high",
            classification="temporary",
            active_incident={
                "cause": "Fibre cut",
                "started_at": utcnow() - timedelta(hours=3),
                "expected_restoration": utcnow() + timedelta(hours=4),
            },
        )
    )
    assert "official ncc outage" in text.lower()
    assert "Fibre cut" in text
    assert "Expected restoration" in text


async def test_help_without_network():
    api = FakeAPI()
    await handle_update(
        {"message": {"chat": {"id": 10}, "from": {"id": 20}, "text": "/help"}},
        api=api,
    )
    assert len(api.messages) == 1
    assert "/check" in api.messages[0]["text"]
    assert "/report" in api.messages[0]["text"]


async def test_check_callback_selects_carrier():
    api = FakeAPI()
    await handle_update(
        {
            "callback_query": {
                "id": "cb1",
                "data": "chk:T2",
                "from": {"id": 20},
                "message": {"message_id": 5, "chat": {"id": 10}},
            }
        },
        api=api,
    )
    assert api.answers == ["cb1"]
    assert "T2" in api.edits[0]["text"]
    assert "area" in api.edits[0]["text"].lower()


async def test_report_keyboard_hint_does_not_become_an_area():
    api = FakeAPI()
    chat = {"id": 991, "type": "private"}
    sender = {"id": 992}
    await handle_update(
        {"message": {"chat": chat, "from": sender, "text": "/report"}}, api=api
    )
    await handle_update(
        {
            "callback_query": {
                "id": "cb2",
                "data": "rpt:carrier:MTN",
                "from": sender,
                "message": {"message_id": 7, "chat": chat},
            }
        },
        api=api,
    )
    await handle_update(
        {
            "callback_query": {
                "id": "cb3",
                "data": "rpt:issue:no_data",
                "from": sender,
                "message": {"message_id": 8, "chat": chat},
            }
        },
        api=api,
    )
    await handle_update(
        {"message": {"chat": chat, "from": sender, "text": "Type an area"}}, api=api
    )
    assert "Send the area name" in api.messages[-1]["text"]
