"""Enrich Xtream event channel names with cautious dates, countries and local times.

Timezones are user-configurable. The defaults (dated UTC, compact New York)
are provisional deductions from observed five-hour offsets, NOT provider facts.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, date, time, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import json
import os
import re
import unicodedata

from events_normalizer import normalize_event, group_events

SETTINGS_PATH = Path.home() / ".config" / "iptv-video" / "events-settings.json"
DEFAULT_SETTINGS = {
    "display_timezone": "Europe/Madrid",
    "dated_source_timezone": "UTC",
    "compact_source_timezone": "America/New_York",
}
SUGGESTED_TIMEZONES = (
    "Europe/Madrid", "UTC", "America/New_York", "Europe/London",
    "America/Los_Angeles", "America/Mexico_City", "America/Bogota",
    "America/Argentina/Buenos_Aires", "Asia/Riyadh",
)
# Only unambiguous league names are assigned a country from this table.
# Explicit country in the provider name always takes precedence.
COMPETITION_COUNTRY = {
    "saudi pro league": "Saudi Arabia",
    "saudi professional league": "Saudi Arabia",
    "super lig": "Türkiye",
    "turkiye 1 lig": "Türkiye",
    "2 bundesliga": "Germany",
    "germany 2nd bundesliga": "Germany",
    "3 liga": "Germany",
    "la liga": "Spain",
    "laliga": "Spain",
    "laliga smartbank": "Spain",
    "laliga 2": "Spain",
    "segunda division": "Spain",
    "liga mx femenil": "Mexico",
    "womens super league": "England",
    "the fa womens super league": "England",
    "ligue 1": "France",
    "ligue 2": "France",
    "serie a": None,  # Ambiguous worldwide without additional evidence.
    "ekstraklasa": "Poland",
    "i liga": "Poland",
    "eeste divisie": "Netherlands",
    "eerste divisie": "Netherlands",
    "primeira liga": "Portugal",
    "lidom": "Dominican Republic",
    "lbprc": "Puerto Rico",
    "championship": None,
    "bundesliga": None,
    "premier league": None,
}


def _fold(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text)).strip()


def country_from_competition(competition: str | None) -> str | None:
    return COMPETITION_COUNTRY.get(_fold(competition))


def validate_settings(settings: dict) -> dict:
    if not isinstance(settings, dict):
        raise ValueError("Configuración de horarios no válida.")
    result = {}
    for key, default in DEFAULT_SETTINGS.items():
        name = settings.get(key, default)
        if not isinstance(name, str) or len(name) > 80:
            raise ValueError("Nombre de zona horaria no válido.")
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Zona horaria no reconocida: " + name) from None
        result[key] = name
    return result


def load_settings(path=SETTINGS_PATH) -> dict:
    try:
        return validate_settings(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return dict(DEFAULT_SETTINGS)


def save_settings(settings, path=SETTINGS_PATH) -> dict:
    values = validate_settings(settings)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    try:
        fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(values, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return values


def _team_key(text):
    folded = _fold(text)
    words = [x for x in folded.split() if x not in {
        "fc", "cf", "fk", "sc", "sv", "rks", "1", "de", "club",
    }]
    return " ".join(words)


def _similar(left, right) -> bool:
    a, b = _team_key(left), _team_key(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) >= 5 and (a in b or b in a):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.79


def _same_match(a: dict, b: dict) -> bool:
    return (bool(a.get("home") and a.get("away") and b.get("home") and b.get("away"))
            and _similar(a["home"], b["home"])
            and _similar(a["away"], b["away"]))


def _added_anchor(raw: dict, source_timezone: ZoneInfo) -> date | None:
    value = str(raw.get("added", ""))
    if not value.isascii() or not value.isdecimal():
        return None
    try:
        timestamp = int(value)
        # Reject unreasonably old or future epoch values.
        if not 946684800 <= timestamp <= 4102444800:
            return None
        return datetime.fromtimestamp(timestamp, timezone.utc).astimezone(
            source_timezone).date()
    except (OverflowError, OSError, ValueError):
        return None


def _attach_clock(entry: dict, local_date: date, tz_name: str, display_tz: ZoneInfo):
    hh, mm = map(int, entry["time"].split(":"))
    source = datetime.combine(local_date, time(hh, mm), ZoneInfo(tz_name))
    local = source.astimezone(display_tz)
    entry["source_timezone"] = tz_name
    entry["timezone"] = tz_name
    entry["time_status"] = "convertido_con_zona_de_origen_configurada"
    entry["source_datetime"] = source.isoformat()
    entry["local_datetime"] = local.isoformat()
    entry["local_date"] = local.date().isoformat()
    entry["local_time"] = local.strftime("%H:%M")
    entry["display_timezone"] = display_tz.key


def _attach_explicit_us_clock(entry: dict, display_tz: ZoneInfo):
    """EST/EDT in the source is a fixed offset, not the user's guessed IANA zone."""
    zone = entry.get("explicit_zone")
    hours = {"EST": -5, "EDT": -4}.get(zone)
    if hours is None or not entry.get("date") or not entry.get("time"):
        return
    hh, mm = map(int, entry["time"].split(":"))
    source = datetime.combine(
        date.fromisoformat(entry["date"]), time(hh, mm),
        timezone(timedelta(hours=hours), name=zone))
    local = source.astimezone(display_tz)
    entry["source_timezone"] = zone
    entry["timezone"] = zone
    entry["time_status"] = "zona_explicita_en_nombre"
    entry["timezone_confidence"] = "explicita_proveedor"
    entry["source_datetime"] = source.isoformat()
    entry["local_datetime"] = local.isoformat()
    entry["local_date"] = local.date().isoformat()
    entry["local_time"] = local.strftime("%H:%M")
    entry["display_timezone"] = display_tz.key


def prepare_schedule(records: list[dict], *, settings=None) -> list[dict]:
    """Prepare event-level rows. High confidence requires a corroborating match.

    For compact names, 'added' anchors the probable local calendar date only;
    it is never sufficient proof of the event date. Where a dated name matches
    both teams and the exact instant in the second timezone, date confidence
    is upgraded to 'alta'. Preserve the original 'name' and stream IDs.
    """
    settings = validate_settings(settings or DEFAULT_SETTINGS)
    display = ZoneInfo(settings["display_timezone"])
    dated_zone = settings["dated_source_timezone"]
    compact_zone = settings["compact_source_timezone"]
    raw_by_id = {str(r.get("stream_id")): r for r in records}
    items = group_events(records)
    exact = []
    for event in items:
        for stream in event["streams"]:
            original = raw_by_id.get(stream["stream_id"], {})
            added = str(original.get("added", ""))
            stream["added"] = added if added.isascii() and added.isdecimal() and len(added) <= 12 else None
        event["country_source"] = (
            "provider_name" if event["country"] else
            "competition_dictionary" if country_from_competition(event["competition"]) else
            "unknown"
        )
        event["country"] = event["country"] or country_from_competition(event["competition"])
        # The provider uses 'Bundesliga NNⓧ' specifically for German
        # fixtures in this channel naming convention. Do not assign Germany
        # to a bare 'Bundesliga' league from other providers.
        if (event["country"] is None and event["competition"] == "Bundesliga"
                and any(name.startswith("Bundesliga ") and "ⓧ:" in name
                        for name in event["names_originales"])):
            event["country"] = "Germany"
            event["country_source"] = "provider_channel_heading"
        event["date_confidence"] = (
            "declarada_por_proveedor" if event["format"] == "dated" else
            "probable" if event["format"] == "espn_est" and event.get("date") else
            "sin_determinar"
        )
        event["timezone_confidence"] = "hipotesis_configurable"
        event["date_source"] = (
            "provider_name" if event["format"] == "dated" else
            event.get("date_source", "missing") if event["format"] == "espn_est" else
            "missing"
        )
        event["local_datetime"] = None
        event["local_date"] = None
        event["local_time"] = None
        event["source_datetime"] = None
        event["source_timezone"] = None
        event["display_timezone"] = settings["display_timezone"]
        if event["format"] == "espn_est":
            _attach_explicit_us_clock(event, display)
        if event["format"] == "dated" and event["date"] and event["time"]:
            _attach_clock(event, date.fromisoformat(event["date"]), dated_zone, display)
            exact.append(event)
            # 'added' is creation metadata, not match time, but a very old
            # date in a freshly added event deserves explicit review.
            added_dates = {
                day for stream in event["streams"]
                if (day := _added_anchor(
                    raw_by_id.get(stream["stream_id"], {}), ZoneInfo(dated_zone)))
            }
            if (added_dates and all(
                    (added - date.fromisoformat(event["date"])).days > 7
                    for added in added_dates)):
                if "fecha_muy_anterior_a_added" not in event["warnings"]:
                    event["warnings"].append("fecha_muy_anterior_a_added")

    for event in items:
        if event["format"] != "time_only" or event["time"] is None:
            continue
        compact_tz = ZoneInfo(compact_zone)
        anchor_dates = {
            d for stream in event["streams"]
            if (d := _added_anchor(raw_by_id.get(stream["stream_id"], {}), compact_tz))
        }
        if len(anchor_dates) == 1:
            candidate_date = next(iter(anchor_dates))
            event["date"] = candidate_date.isoformat()
            event["date_source"] = "inferencia_desde_added"
            event["date_confidence"] = "probable"
            event["warnings"] = [
                w for w in event["warnings"] if w != "fecha_no_indicada"
            ] + ["fecha_inferida_no_confirmada"]
            _attach_clock(event, candidate_date, compact_zone, display)

        # Check up to three days after the anchor (and the preceding day for
        # midnight differences) against explicitly dated fixtures.
        if len(anchor_dates) == 1:
            anchor = next(iter(anchor_dates))
            candidates = []
            for match in exact:
                if not _same_match(event, match):
                    continue
                converted = datetime.fromisoformat(match["source_datetime"]).astimezone(
                    compact_tz)
                # Compare time-of-day within 10 minutes.
                if abs((converted.hour * 60 + converted.minute) -
                       (int(event["time"][:2]) * 60 + int(event["time"][3:]))) > 10:
                    continue
                if -1 <= (converted.date() - anchor).days <= 2:
                    candidates.append((converted.date(), match))
            if len({candidate_date for candidate_date, _ in candidates}) == 1:
                confirmed = candidates[0][0]
                event["date"] = confirmed.isoformat()
                event["date_source"] = "cruce_con_evento_fechado"
                event["date_confidence"] = "alta"
                event["warnings"] = [
                    w for w in event["warnings"] if w != "fecha_inferida_no_confirmada"
                ]
                _attach_clock(event, confirmed, compact_zone, display)
                # Reuse country from a corroborated, explicitly dated fixture
                # only when every match with a country agrees.
                countries = {candidate["country"] for _, candidate in candidates
                             if candidate.get("country")}
                if event["country"] is None and len(countries) == 1:
                    event["country"] = countries.pop()
                    event["country_source"] = "corroborated_fixture"

    return sorted(items, key=lambda e: (
        e["local_datetime"] is None,
        e["local_datetime"] or "9999",
        _fold(e["competition"]), _fold(e["match"])))
