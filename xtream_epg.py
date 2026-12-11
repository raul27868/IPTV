"""Read-only short EPG for Xtream live streams (sanitized, bounded output)."""
from __future__ import annotations

import base64
from datetime import datetime
import re

from xtream_api_explorer import request_api
from xtream_probe import XtreamError

DEFAULT_LIMIT = 10
MAX_EPG_TEXT = 400


def live_stream_id(media, item):
    """Only live TV has a valid get_short_epg stream_id."""
    if media != "TV" or not isinstance(item, dict):
        return None
    raw = item.get("stream_id")
    value = str(raw) if raw is not None else ""
    if not value.isascii() or not value.isdecimal() or len(value) > 12:
        return None
    return value


def get_short_epg(server, user, password, stream_id, *, limit=DEFAULT_LIMIT,
                  requester=request_api):
    value = str(stream_id)
    if not value.isascii() or not value.isdecimal() or len(value) > 12:
        raise XtreamError("Identificador de canal no válido para EPG.")
    if not isinstance(limit, int) or not 1 <= limit <= 20:
        raise XtreamError("Límite EPG fuera del rango permitido.")
    query = f"action=get_short_epg&stream_id={value}&limit={limit}"
    return requester(server, user, password, query)


def _decode_epg_text(value):
    """Decode common base64 Xtream titles/descriptions without leaking URLs."""
    if not isinstance(value, str):
        return ""
    value = value.strip()[:4096]
    if value and len(value) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", value):
        try:
            candidate = base64.b64decode(value, validate=True).decode("utf-8")
            if candidate and all(c.isprintable() or c in "\n\t" for c in candidate):
                value = candidate
        except (ValueError, UnicodeError, base64.binascii.Error):
            pass
    value = re.sub(r"https?://[^\s]+", "[URL OCULTA]", value)
    return value.replace("\r", " ").replace("\n", " ")[:MAX_EPG_TEXT]


def _time_label(row, prefix):
    raw = row.get(prefix + "_timestamp")
    if raw is not None and str(raw).isascii() and str(raw).isdecimal():
        try:
            return datetime.fromtimestamp(int(raw)).strftime("%d/%m %H:%M")
        except (ValueError, OverflowError, OSError):
            pass
    # Provider dates are kept verbatim only when structured and short.
    value = str(row.get(prefix, ""))
    return value[:32] if re.fullmatch(r"[0-9 :/-]{4,32}", value) else "—"


def format_short_epg(response) -> str:
    """Human-readable EPG: provider may return {epg_listings: [...]}, [] or null."""
    if isinstance(response, dict):
        rows = response.get("epg_listings")
    elif isinstance(response, list):
        rows = response
    else:
        rows = None
    if not isinstance(rows, list) or not rows:
        return "Sin programación EPG disponible para este canal."
    lines = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        start = _time_label(row, "start")
        end = _time_label(row, "end")
        title = _decode_epg_text(row.get("title")) or "(Sin título)"
        description = _decode_epg_text(row.get("description"))
        lines.append(f"{start} — {end}\n{title}")
        if description:
            lines.append(description)
        lines.append("")
    return "\n".join(lines).strip() or "Sin programación EPG disponible para este canal."
