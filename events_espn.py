"""Conservative parser for Xtream ESPN+ event labels.

Examples:
  2:50 PM EST Elche CF vs. Sevilla FC (Matchday #16) 12/11 [ESPN+]
  9:00 AM EST Grant Thornton Invitational ... 12/11 [ESPN+]
'EST' means an explicit UTC-05:00 offset, not a configurable timezone.
The MM/DD label lacks a year; its nearest year to 'added' is a hypothesis.
"""
from __future__ import annotations

from datetime import datetime, date, timezone
import re
import unicodedata

ESPN_LABEL = re.compile(
    r"^(?P<hour>1[0-2]|0?[1-9]):(?P<minute>[0-5]\d)\s+"
    r"(?P<period>AM|PM)\s+(?P<zone>EST|EDT)\s+"
    r"(?P<title>.+?)\s+(?P<month>0?[1-9]|1[0-2])/"
    r"(?P<day>0?[1-9]|[12]\d|3[01])\s+"
    r"\[(?P<platform>[^\[\]]{1,35})\]\s*$", re.I
)
_VS = re.compile(r"\s+vs\.?\s+", re.I)
_ROUND = re.compile(r"\s+\((?:Matchday|Fecha)\s*#?\d+\)\s*$", re.I)
_RANK = re.compile(r"^#\d+\s+")
_SPANISH = re.compile(r"^En Espa(?:ñ|n)ol\s*[-–]\s*", re.I)


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).casefold()


# Explicit evidence in the sample: recognizable teams and named tournaments.
# College and secondary-school 'A vs B' games are NOT automatically basketball.
_HOCKEY_TEAMS = {
    "new york islanders", "carolina hurricanes", "calgary flames",
    "philadelphia flyers", "los angeles kings", "san jose sharks",
}
_FOOTBALL_TEAMS = {
    "perth glory", "melbourne city fc", "fortuna dusseldorf",
    "viktoria koln", "almeria", "albacete", "elche cf", "sevilla fc",
    "auckland fc", "sydney fc",
}


def classify_espn(title: str) -> tuple[str | None, str]:
    """Sport and type based solely on clear clues, never on a generic 'vs.'."""
    t = _fold(title)
    if "world darts championship" in t:
        return "Dardos", "torneo"
    if "grant thornton invitational" in t:
        return "Golf", "torneo"
    if "press conference" in t:
        return None, "rueda_de_prensa"
    if any(v in t for v in ("the pat mcafee show", "the rich eisen show",
                              "the golics", "espn fc", "preview")):
        return ("Fútbol" if "espn fc" in t else None), "programa"
    if "band of the year" in t:
        return None, "otro"
    match = _VS.split(t, maxsplit=1)
    if len(match) == 2:
        left, right = match
        if any(team in left for team in _HOCKEY_TEAMS) and any(
                team in right for team in _HOCKEY_TEAMS):
            return "Hockey sobre hielo", "partido"
        if any(team in left for team in _FOOTBALL_TEAMS) and any(
                team in right for team in _FOOTBALL_TEAMS):
            return "Fútbol", "partido"
        return None, "partido"
    return None, "otro"


def _closest_year(month: int, day: int, added: object) -> tuple[str | None, bool]:
    """Use only the closest valid year to timestamp, at most 60 days away."""
    raw = str(added or "")
    if not raw.isascii() or not raw.isdecimal():
        return None, False
    try:
        seconds = int(raw)
        if not 946684800 <= seconds <= 4102444800:
            return None, False
        anchor = datetime.fromtimestamp(seconds, timezone.utc).date()
    except (ValueError, OverflowError, OSError):
        return None, False
    choices = []
    for year in (anchor.year - 1, anchor.year, anchor.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        choices.append((abs((candidate - anchor).days), candidate))
    if not choices:
        return None, False
    distance, winner = min(choices)
    return (winner.isoformat(), True) if distance <= 60 else (None, False)


def parse_espn_name(name: str, *, added: object = None) -> dict | None:
    m = ESPN_LABEL.fullmatch(name.strip())
    if not m:
        return None
    hour = int(m["hour"]) % 12 + (12 if m["period"].upper() == "PM" else 0)
    minute = int(m["minute"])
    month, day = int(m["month"]), int(m["day"])
    # Invalid month/day combinations must not be interpreted.
    if not any(_valid_date(year, month, day) for year in (2024, 2025, 2026)):
        return None
    date_value, estimated_year = _closest_year(month, day, added)
    title = m["title"].strip()
    language = "es" if _SPANISH.match(title) else None
    clean = _SPANISH.sub("", title)
    clean = _ROUND.sub("", clean).strip()
    # Rankings are metadata, not part of participant identity.
    parts = _VS.split(clean, maxsplit=1)
    if len(parts) == 2:
        home, away = (_RANK.sub("", p).strip() for p in parts)
        clean = f"{home} vs. {away}"
    sport, event_type = classify_espn(clean)
    return {
        "format": "espn_est", "date": date_value,
        "time": f"{hour:02d}:{minute:02d}",
        "date_source": "mes_dia_ano_inferido_desde_added" if estimated_year else "missing",
        "weekday_consistent": None, "country": None, "league": None,
        "teams": clean, "quality": None,
        "sport": sport, "event_type": event_type,
        "language": language, "platform": m["platform"],
        "explicit_zone": m["zone"].upper(),
    }


def _valid_date(year, month, day):
    try:
        date(year, month, day)
        return True
    except ValueError:
        return False
