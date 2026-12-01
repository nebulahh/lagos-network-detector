"""A small, curated Lagos gazetteer.

The gazetteer is the primary area resolver. It is deliberately local so the
product still works when Nominatim is slow, rate-limited, or offline. Names and
coordinates are approximate neighbourhood centres, not administrative
boundaries; "area" in this product means "a useful thing to check", not a
survey polygon.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

from app.services.validation import haversine_km


@dataclass(frozen=True)
class Area:
    slug: str
    name: str
    lat: float
    lon: float
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "lat": self.lat, "lon": self.lon, "source": "gazetteer"}


def normalize_name(value: str) -> str:
    """Casefold, strip accents and punctuation, collapse whitespace."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


AREAS: tuple[Area, ...] = (
    Area("ikeja", "Ikeja", 6.6018, 3.3515, ("ikeja gra", "computer village", "ikeja airport", "allen avenue", "opebi", "oregun", "agidingbi", "ikeja along")),
    Area("agege", "Agege", 6.6152, 3.3210, ("agege lagos", "dopemu", "akowonjo")),
    Area("surulere", "Surulere", 6.5000, 3.3500, ("surulere lagos", "aguda")),
    Area("yaba", "Yaba", 6.5095, 3.3711, ("yaba lagos", "lagos mainland", "mainland", "sabo yaba")),
    Area("oshodi", "Oshodi", 6.5550, 3.3370, ("oshodi lagos", "oshodi market")),
    Area("lekki-phase-1", "Lekki Phase 1", 6.4478, 3.4720, ("lekki", "lekki phase one", "lekki 1", "lekki lagos")),
    Area("ajah", "Ajah", 6.4690, 3.5650, ("ajah lagos", "ajah market")),
    Area("alimosho", "Alimosho", 6.6080, 3.2860, ("alimosho lagos", "alimosho local government")),
    Area("apapa", "Apapa", 6.4480, 3.3590, ("apapa lagos", "apapa port", "wharf")),
    Area("lagos-island", "Lagos Island", 6.4541, 3.3947, ("lagos island lagos", "marina", "cms", "balogun", "idowu martins", "island")),
    Area("victoria-island", "Victoria Island", 6.4281, 3.4219, ("victoria island lagos", "vi", "oniru")),
    Area("ikorodu", "Ikorodu", 6.6194, 3.5102, ("ikorodu lagos", "ikorodu town")),
    Area("ikoyi", "Ikoyi", 6.4520, 3.4350, ("ikoyi lagos", "banana island", "parkview")),
    Area("mushin", "Mushin", 6.5270, 3.3480, ("mushin lagos", "idi oro", "idioro")),
    Area("isolo", "Isolo", 6.5350, 3.3200, ("isolo lagos",)),
    Area("festac", "Festac Town", 6.4660, 3.2830, ("festac", "festac town", "festac lagos")),
    Area("amuwo-odofin", "Amuwo-Odofin", 6.4480, 3.3000, ("amuwo odofin", "amuwo", "amuwo odofin lagos")),
    Area("ogba", "Ogba", 6.6150, 3.3400, ("ogba lagos",)),
    Area("ojota", "Ojota", 6.5800, 3.3800, ("ojota lagos", "ojota bus stop")),
    Area("ketu", "Ketu", 6.5900, 3.3880, ("ketu lagos", "ketu mile 12")),
    Area("magodo", "Magodo", 6.6200, 3.3700, ("magodo lagos", "magodo phase 2")),
    Area("gbagada", "Gbagada", 6.5550, 3.3900, ("gbagada lagos", "gbagada phase 1")),
    Area("bariga", "Bariga", 6.5350, 3.4000, ("bariga lagos",)),
    Area("somolu", "Somolu", 6.5400, 3.3700, ("somolu", "shomolu", "somolu lagos")),
    Area("ebute-metta", "Ebute Metta", 6.4850, 3.3850, ("ebute metta", "ebute-metta", "ebute metta lagos")),
    Area("ijora", "Ijora", 6.4700, 3.3700, ("ijora lagos", "ijora badia")),
    Area("ojo", "Ojo", 6.4640, 3.1980, ("ojo lagos", "ojo barracks")),
    Area("ago-palace", "Ago Palace", 6.4950, 3.3000, ("ago palace way", "ago palace")),
    Area("okota", "Okota", 6.5050, 3.3300, ("okota lagos", "okota isolo")),
    Area("ijesha", "Ijesha", 6.5000, 3.3300, ("ijesha titun", "ijesha lagos")),
    Area("lawanson", "Lawanson", 6.5100, 3.3450, ("lawanson surulere",)),
    Area("itire", "Itire", 6.5050, 3.3400, ("itire ikate", "itire lagos")),
    Area("ojuelegba", "Ojuelegba", 6.5050, 3.3600, ("ojuelegba bus stop", "ojuelegba lagos")),
    Area("onipanu", "Onipanu", 6.5280, 3.3650, ("onipanu lagos",)),
    Area("fadeyi", "Fadeyi", 6.5200, 3.3600, ("fadeyi lagos",)),
    Area("iponri", "Iponri", 6.4850, 3.3650, ("iponri lagos",)),
    Area("maryland", "Maryland", 6.5720, 3.3660, ("maryland lagos", "maryland mall")),
    Area("anthony", "Anthony", 6.5600, 3.3900, ("anthony village", "anthony lagos")),
    Area("oworonshoki", "Oworonshoki", 6.5550, 3.4050, ("oworo", "oworonshoki lagos")),
    Area("ogudu", "Ogudu", 6.5850, 3.3850, ("ogudu gra", "ogudu lagos")),
    Area("ifako-ijaiye", "Ifako-Ijaiye", 6.6400, 3.3300, ("ifako ijaiye", "ifako", "ijaiye")),
    Area("abule-egba", "Abule Egba", 6.6200, 3.2900, ("abule-egba", "abule egba lagos")),
    Area("egbeda", "Egbeda", 6.5900, 3.2900, ("egbeda lagos",)),
    Area("idimu", "Idimu", 6.5450, 3.2900, ("idimu lagos",)),
    Area("igando", "Igando", 6.5400, 3.2550, ("igando lagos",)),
    Area("ikotun", "Ikotun", 6.5450, 3.2700, ("ikotun egbe", "ikotun lagos")),
    Area("isheri", "Isheri", 6.6000, 3.3000, ("isheri lagos", "isheri olofin")),
    Area("iju", "Iju", 6.6500, 3.3300, ("iju lagos", "iju ishaga")),
    Area("alagbado", "Alagbado", 6.6650, 3.3000, ("alagbado lagos",)),
    Area("berger", "Berger", 6.6550, 3.3650, ("berger lagos", "berger sule")),
    Area("ojodu", "Ojodu", 6.6400, 3.3650, ("ojodu berger", "ojodu lagos")),
    Area("sangotedo", "Sangotedo", 6.4660, 3.5750, ("sangotedo lagos",)),
    Area("chevron", "Chevron", 6.4450, 3.5050, ("chevron drive", "chevron lagos")),
    Area("ikate", "Ikate", 6.4350, 3.4850, ("ikate elegushi", "ikate lagos")),
    Area("osapa", "Osapa", 6.4420, 3.5000, ("osapa london", "osapa lagos")),
    Area("agungi", "Agungi", 6.4400, 3.5150, ("agungi lagos",)),
    Area("awoyaya", "Awoyaya", 6.4450, 3.6000, ("awoyaya lagos",)),
    Area("badore", "Badore", 6.4700, 3.5350, ("badore lagos",)),
    Area("abraham-adesanya", "Abraham Adesanya", 6.4650, 3.5600, ("abraham adesanya estate",)),
    Area("vgc", "Victoria Garden City", 6.4460, 3.5550, ("vgc", "victoria garden city lagos")),
    Area("satellite-town", "Satellite Town", 6.4450, 3.2950, ("satellite town lagos",)),
    Area("mile-2", "Mile 2", 6.4650, 3.3200, ("mile two", "mile 2 lagos")),
    Area("ajegunle", "Ajegunle", 6.4550, 3.3350, ("ajegunle lagos",)),
    Area("iba", "Iba", 6.4800, 3.2400, ("iba lagos", "iba estate")),
    Area("okokomaiko", "Okokomaiko", 6.4700, 3.1800, ("okokomaiko lagos",)),
    Area("iwaya", "Iwaya", 6.5100, 3.3900, ("iwaya lagos",)),
    Area("onike", "Onike", 6.5150, 3.3850, ("onike yaba",)),
    Area("akoka", "Akoka", 6.5200, 3.3900, ("akoka yaba",)),
    Area("unilag", "University of Lagos", 6.5150, 3.3950, ("unilag", "university of lagos")),
)


ALIAS_INDEX: dict[str, Area] = {}
for _area in AREAS:
    for _label in (_area.name, *_area.aliases):
        ALIAS_INDEX.setdefault(normalize_name(_label), _area)


def _strip_lagos_suffix(query: str) -> str:
    for suffix in (" lagos state", " lagos"):
        if query.endswith(suffix) and len(query) > len(suffix):
            return query[: -len(suffix)].strip()
    return query


def find_area(query: str | None) -> Area | None:
    """Resolve a forgiving area name to a gazetteer entry.

    Order: exact alias → suffix-stripped exact → token containment for aliases
    of 4+ characters → fuzzy match at 0.82. Two-letter aliases are exact-only
    to avoid false matches.
    """
    if not query:
        return None
    normalised = normalize_name(query)
    if not normalised:
        return None

    if normalised in ALIAS_INDEX:
        return ALIAS_INDEX[normalised]

    stripped = _strip_lagos_suffix(normalised)
    if stripped in ALIAS_INDEX:
        return ALIAS_INDEX[stripped]

    padded = f" {stripped} "
    candidates: list[tuple[int, Area]] = []
    for alias, area in ALIAS_INDEX.items():
        if len(alias) < 4:
            continue
        if f" {alias} " in padded:
            candidates.append((len(alias), area))
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    match = difflib.get_close_matches(
        stripped,
        list(ALIAS_INDEX.keys()),
        n=1,
        cutoff=0.82,
    )
    if match:
        return ALIAS_INDEX[match[0]]
    return None


def search_areas(query: str | None, limit: int = 12) -> list[Area]:
    """Return suggestions for autocomplete. Pure and local."""
    if not query or not query.strip():
        return list(AREAS[:limit])

    normalised = normalize_name(query)
    if not normalised:
        return list(AREAS[:limit])

    scored: dict[str, tuple[float, Area]] = {}
    for alias, area in ALIAS_INDEX.items():
        if len(alias) < 2:
            continue
        ratio = difflib.SequenceMatcher(None, normalised, alias).ratio()
        if alias.startswith(normalised) or normalised in alias:
            ratio = max(ratio, 0.95)
        elif normalised in alias.split():
            ratio = max(ratio, 0.88)
        if ratio >= 0.55:
            previous = scored.get(area.slug)
            if previous is None or ratio > previous[0]:
                scored[area.slug] = (ratio, area)

    ordered = sorted(scored.values(), key=lambda item: item[0], reverse=True)
    return [area for _, area in ordered[:limit]]


def nearest_area(lat: float, lon: float, max_km: float = 4.0) -> tuple[Area, float] | None:
    """Return the closest gazetteer area, if within max_km."""
    best: tuple[Area, float] | None = None
    for area in AREAS:
        distance = haversine_km(lat, lon, area.lat, area.lon)
        if best is None or distance < best[1]:
            best = (area, distance)
    if best and best[1] <= max_km:
        return best
    return None


def area_by_slug(slug: str) -> Area | None:
    for area in AREAS:
        if area.slug == slug:
            return area
    return None
