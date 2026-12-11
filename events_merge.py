"""Conservative cross-format consolidation for Xtream events.

Input is the event-level output of events_schedule.prepare_schedule().
No network calls, playback URLs, inferred durations, or fuzzy time shifts.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from copy import deepcopy
import re
import unicodedata

from events_schedule import _same_match


def _instant(event: dict) -> datetime | None:
    raw = event.get("local_datetime")
    if not isinstance(raw, str):
        return None
    try:
        value = datetime.fromisoformat(raw)
        return value if value.tzinfo is not None else None
    except ValueError:
        return None


def _team_alias(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    # Explicit, source-specific aliases, not broad token removal.
    return {
        "al ittihad jeddah": "al ittihad",
        "al ahli jeddah": "al ahli",
        "ud almeria": "almeria",
        "albacete balompie": "albacete",
    }.get(normalized, normalized)


def _teams_agree(dated: dict, compact: dict) -> bool:
    if _same_match(dated, compact):
        return True
    return all(dated.get(k) and compact.get(k) and
               _team_alias(dated[k]) == _team_alias(compact[k])
               for k in ("home", "away"))


def _compatible(dated: dict, compact: dict) -> bool:
    if dated.get("format") != "dated" or compact.get("format") != "time_only":
        return False
    if compact.get("date_source") != "cruce_con_evento_fechado":
        return False
    first, second = _instant(dated), _instant(compact)
    if first is None or second is None or first != second:
        return False
    if dated.get("category_id") != compact.get("category_id"):
        return False
    if dated.get("country") and compact.get("country"):
        if dated["country"].casefold() != compact["country"].casefold():
            return False
    return _teams_agree(dated, compact)


def _single(event: dict) -> dict:
    result = deepcopy(event)
    result["source_formats"] = [event["format"]]
    result["cross_format_merged"] = False
    result["original_event_count"] = 1
    return result


def merge_cross_format_events(events: list[dict]) -> list[dict]:
    """Merge uniquely matching dated/compact pairs, preserving all streams.

    A dated record becomes the canonical event. Both input formats and their
    distinct timestamps, labels and stream identifiers remain accessible.
    Ambiguous candidates stay separate. The input objects are not modified.
    """
    dated = [i for i, e in enumerate(events) if e.get("format") == "dated"]
    compact = [i for i, e in enumerate(events) if e.get("format") == "time_only"]
    left = defaultdict(list)
    right = defaultdict(list)
    for i in dated:
        for j in compact:
            if _compatible(events[i], events[j]):
                left[i].append(j)
                right[j].append(i)
    pairs = {i: matches[0] for i, matches in left.items()
             if len(matches) == 1 and len(right[matches[0]]) == 1}
    paired_compact = set(pairs.values())

    output = []
    for i, event in enumerate(events):
        if i in paired_compact:
            continue
        result = _single(event)
        if i in pairs:
            alt = events[pairs[i]]
            original = deepcopy(event)
            streams = deepcopy(event.get("streams", [])) + deepcopy(alt.get("streams", []))
            seen = set()
            unique_streams = []
            for stream in streams:
                sid = stream.get("stream_id")
                if sid not in seen:
                    unique_streams.append(stream)
                    seen.add(sid)
            result["streams"] = sorted(unique_streams, key=lambda x: int(x["stream_id"]))
            result["names_originales"] = (
                list(event.get("names_originales", [])) +
                list(alt.get("names_originales", [])))
            result["warnings"] = list(dict.fromkeys(
                list(event.get("warnings", [])) + list(alt.get("warnings", []))))
            result["source_variants"] = [
                {"format": source.get("format"),
                 "date_source": source.get("date_source"),
                 "date_confidence": source.get("date_confidence"),
                 "country_source": source.get("country_source"),
                 "source_datetime": source.get("source_datetime"),
                 "source_timezone": source.get("source_timezone"),
                 "name_original": list(source.get("names_originales", [])),
                 "stream_ids": [s["stream_id"] for s in source.get("streams", [])]}
                for source in (original, alt)]
            result["source_formats"] = ["dated", "time_only"]
            result["cross_format_merged"] = True
            result["original_event_count"] = 2
        output.append(result)
    return sorted(output, key=lambda e: (
        e.get("local_datetime") is None,
        e.get("local_datetime") or "9999",
        (e.get("competition") or "").casefold(),
        (e.get("match") or "").casefold(),
    ))
