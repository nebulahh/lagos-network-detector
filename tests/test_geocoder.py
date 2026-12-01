from __future__ import annotations

import pytest

from app.config import normalize_carrier
from app.database import get_session_factory
from app.services.geocoder import AreaNotFound, resolve_area_name, reverse_area_name
from app.services.gazetteer import find_area, search_areas


def test_carrier_aliases():
    assert normalize_carrier("9mobile") == "T2"
    assert normalize_carrier("T2") == "T2"
    assert normalize_carrier("glo") == "Glo"
    assert normalize_carrier("MTN Nigeria") == "MTN"
    assert normalize_carrier("unknown") is None


def test_fuzzy_gazetteer_names():
    assert find_area("Ageege").name == "Agege"
    assert find_area("AGEGE").name == "Agege"
    assert find_area("Lekki").name == "Lekki Phase 1"
    assert find_area("lagos island lagos").name == "Lagos Island"
    assert find_area("Lagos Mainland").name == "Yaba"


def test_suggestions_are_local_and_bounded():
    rows = search_areas("ike", limit=5)
    assert rows
    assert len(rows) <= 5


async def test_local_resolution_does_not_need_network(app_client):
    async with get_session_factory()() as session:
        resolved = await resolve_area_name(session, "Ageege")
        assert resolved.name == "Agege"
        assert resolved.source == "gazetteer"

        reverse = await reverse_area_name(session, 6.6018, 3.3515)
        assert reverse.name == "Ikeja"
        assert reverse.source == "gazetteer"


async def test_unknown_area_refuses_external_when_disabled(app_client):
    async with get_session_factory()() as session:
        with pytest.raises(AreaNotFound):
            await resolve_area_name(session, "Nowhereville", allow_external=False)
