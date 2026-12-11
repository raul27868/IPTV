"""Normalize provider-defined event channels into a future programme grid.

The provider embeds schedule hints in channel names. We keep those hints
separate from confirmed local time: NO implicit timezone conversion.
No EPG service, network calls or playback-URL storage in this module.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
import re
import unicodedata

from events_espn import parse_espn_name

_DAYS = "Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
_DATE = re.compile(
    rf"(?P<weekday>{_DAYS}),\s+(?P<day>\d{{1,2}})\s+"
    r"(?P<month>[A-Za-z]+)\s+(?P<year>\d{4})\s+(?P<hour>\d{2}:\d{2})$"
)
_DETAILED = re.compile(r"^(?P<heading>.+?)ⓧ:\s*(?P<body>.+)$")
_COMPACT = re.compile(
    r"^(?P<hour>\d{2}:\d{2})\s*◘\s*(?P<teams>.+?)\s*◘\s*"
    r"(?P<league>.+?)\s*◘+\s*(?P<quality>SD)?\s*$"
)
_TEAMS = re.compile(r"\s+vs\.?\s+", flags=re.I)


def _clock(value: str) -> str | None:
    try:
        datetime.strptime(value, "%H:%M")
    except ValueError:
        return None
    return value


def _parse_detailed(name: str) -> dict | None:
    m = _DETAILED.match(name)
    if not m:
        return None
    body = m["body"]
    if " | " not in body:
        return None
    before, date_label = body.rsplit(" | ", 1)
    dm = _DATE.fullmatch(date_label)
    if dm is None or _clock(dm["hour"]) is None:
        return None
    try:
        parsed = datetime.strptime(
            f'{dm["day"]} {dm["month"]} {dm["year"]} {dm["hour"]}',
            "%d %B %Y %H:%M")
    except ValueError:
        return None
    # A provider may give a stale or inconsistent date. Keep it but flag it.
    weekday_consistent = parsed.strftime("%A") == dm["weekday"]
    if " | " in before:
        geography_league, teams = before.rsplit(" | ", 1)
        if ", " in geography_league:
            country, league = geography_league.split(", ", 1)
        else:
            country, league = None, geography_league
    else:
        teams = before
        country = None
        league = re.sub(r"\s+\d+$", "", m["heading"]).strip()
    return {
        "format": "dated", "date": parsed.date().isoformat(),
        "time": dm["hour"], "date_source": "provider_name",
        "weekday_consistent": weekday_consistent, "country": country,
        "league": league, "teams": teams, "quality": None,
    }


def _parse_compact(name: str) -> dict | None:
    m = _COMPACT.fullmatch(name)
    if m is None or _clock(m["hour"]) is None:
        return None
    return {
        "format": "time_only", "date": None, "time": m["hour"],
        "date_source": "missing", "weekday_consistent": None,
        "country": None, "league": m["league"].strip(),
        "teams": m["teams"].strip(), "quality": m["quality"],
    }


def normalize_event(record: dict, *, reference_date: date | None = None) -> dict:
    """One record per provider stream_id, even for duplicate event names."""
    if not isinstance(record, dict):
        raise ValueError("El evento debe ser un objeto JSON.")
    name = record.get("name")
    stream_id = record.get("stream_id")
    if not isinstance(name, str) or not str(stream_id).isascii() or not str(stream_id).isdecimal():
        raise ValueError("Faltan nombre o stream_id válido.")
    name = name.strip()
    parsed = (_parse_detailed(name) or _parse_compact(name)
              or parse_espn_name(name, added=record.get("added")))
    if parsed is None:
        parsed = {
            "format": "unparsed", "date": None, "time": None,
            "date_source": "missing", "weekday_consistent": None,
            "country": None, "league": None, "teams": None, "quality": None,
        }
    teams = parsed["teams"]
    sides = _TEAMS.split(teams, maxsplit=1) if teams else []
    home, away = (sides if len(sides) == 2 else [None, None])
    warnings = []
    if parsed["format"] == "time_only":
        warnings.append("fecha_no_indicada")
    if parsed["format"] == "espn_est":
        if parsed["date"] is None:
            warnings.append("ano_no_deducible_desde_added")
        else:
            warnings.append("ano_inferido_desde_added")
    if parsed["format"] == "unparsed":
        warnings.append("nombre_no_interpretable")
    if parsed["weekday_consistent"] is False:
        warnings.append("dia_semana_incoherente")
    if parsed["date"] and reference_date is not None:
        if date.fromisoformat(parsed["date"]) < reference_date:
            warnings.append("fecha_anterior_a_referencia")
    return {
        "stream_id": str(stream_id), "num": record.get("num"),
        "category_id": str(record.get("category_id") or ""),
        "name_original": name,
        "format": parsed["format"],
        "country": parsed["country"], "competition": parsed["league"],
        "home": home, "away": away, "match": teams,
        "date": parsed["date"], "time": parsed["time"],
        "timezone": None, "time_status": "sin_zona_horaria",
        "date_source": parsed["date_source"],
        "quality": parsed["quality"], "end_time": None,
        "sport": parsed.get("sport") or ("Fútbol" if parsed["format"] in ("dated", "time_only") else None),
        "event_type": parsed.get("event_type") or ("partido" if len(sides) == 2 else None),
        "language": parsed.get("language"), "platform": parsed.get("platform"),
        "explicit_zone": parsed.get("explicit_zone"),
        "warnings": warnings,
    }


def _fold(text: str | None) -> str:
    value = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in value if not unicodedata.combining(c))
                    .casefold().split())


def group_events(records: list[dict], *, reference_date: date | None = None) -> list[dict]:
    """Collapse exact same game/time variants, retaining all stream IDs.

    Dated and time-only formats never merge automatically: relative timezone
    and date are unknown for compact records. Similar team aliases are not
    inferred without user-approved mapping.
    """
    grouped: dict[tuple, dict] = {}
    for record in records:
        entry = normalize_event(record, reference_date=reference_date)
        if entry["format"] == "unparsed":
            key = ("unparsed", entry["stream_id"])
        else:
            key = (entry["format"], entry["date"], entry["time"],
                   _fold(entry["competition"]), _fold(entry["match"]),
                   _fold(entry["sport"]), _fold(entry["event_type"]))
        if key not in grouped:
            grouped[key] = {
                k: v for k, v in entry.items() if k not in ("stream_id", "num", "name_original", "quality", "language")
            }
            grouped[key]["streams"] = []
            grouped[key]["names_originales"] = []
        event = grouped[key]
        event["streams"].append({
            "stream_id": entry["stream_id"], "num": entry["num"],
            "quality": entry["quality"], "language": entry["language"],
        })
        event["names_originales"].append(entry["name_original"])
    for event in grouped.values():
        event["streams"].sort(key=lambda s: int(s["stream_id"]))
        event["warnings"] = list(dict.fromkeys(event["warnings"]))
    return sorted(grouped.values(), key=lambda e: (
        e["date"] is None, e["date"] or "9999-12-31", e["time"] or "99:99",
        _fold(e["competition"]), _fold(e["match"])))


def summarize(records: list[dict], events: list[dict]) -> dict:
    formats = defaultdict(int)
    for e in events:
        formats[e["format"]] += 1
    return {
        "registros": len(records), "eventos_agrupados": len(events),
        "alternativas_extra": len(records) - len(events),
        "por_formato": dict(formats),
        "sin_fecha": sum(e["date"] is None for e in events),
        "sin_zona_horaria": len(events),
        "eventos_antes_de_referencia": sum(
            "fecha_anterior_a_referencia" in e["warnings"] for e in events),
    }
