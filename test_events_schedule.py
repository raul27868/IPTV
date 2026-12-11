"""Date, country and timezone enrichment based on provider sample."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from events_schedule import (
    DEFAULT_SETTINGS, country_from_competition, load_settings, save_settings,
    prepare_schedule, validate_settings
)


def record(name, ident, added=1796994691):
    return {"name": name, "stream_id": ident, "category_id": "226",
            "added": str(added), "num": 1}


class ScheduleTests(unittest.TestCase):
    def test_three_added_values_refer_to_same_utc_day(self):
        for value in (1796992321, 1796992532, 1796994691):
            self.assertEqual(datetime.fromtimestamp(
                value, ZoneInfo("UTC")).date().isoformat(), "2026-12-11")

    def test_country_requires_unambiguous_competition(self):
        self.assertEqual(country_from_competition("Saudi Pro League"), "Saudi Arabia")
        self.assertEqual(country_from_competition("LaLiga SmartBank"), "Spain")
        self.assertEqual(country_from_competition("2. Bundesliga"), "Germany")
        self.assertIsNone(country_from_competition("Bundesliga"))
        self.assertIsNone(country_from_competition("Premier League"))

    def test_madrid_time_utc_vs_new_york_and_verified_date(self):
        records = [
            record("La Liga 01ⓧ: Elche CF vs. Sevilla FC | "
                   "Friday, 11 December 2026 20:00", 2178176, 1796992321),
            record("15:00 ◘ Elche vs. Sevilla ◘ LaLiga ◘◘", 2179130),
        ]
        schedule = prepare_schedule(records)
        self.assertEqual(len(schedule), 2)
        for event in schedule:
            self.assertEqual(event["local_date"], "2026-12-11")
            self.assertEqual(event["local_time"], "21:00")
        compact = next(x for x in schedule if x["format"] == "time_only")
        self.assertEqual(compact["date_confidence"], "alta")
        self.assertEqual(compact["date_source"], "cruce_con_evento_fechado")

    def test_date_inferred_from_added_only_is_not_confirmed(self):
        event = prepare_schedule([record(
            "18:21 ◘ Leones de Ponce vs. Indios de Mayagüez ◘ LBPRC ◘",
            2179137)])[0]
        self.assertEqual(event["date"], "2026-12-11")
        self.assertEqual(event["date_confidence"], "probable")
        self.assertEqual(event["local_time"], "00:21")
        self.assertEqual(event["local_date"], "2026-12-12")
        self.assertEqual(event["country"], "Puerto Rico")
        self.assertIn("fecha_inferida_no_confirmada", event["warnings"])

    def test_dated_country_explicit_takes_precedence(self):
        event = prepare_schedule([record(
            "Football Event 01ⓧ: Azerbaijan, Premier League | "
            "Shamakhi FK vs. FK Sumqayıt | Friday, 11 December 2026 10:00",
            2178487)])[0]
        self.assertEqual(event["country"], "Azerbaijan")
        self.assertEqual(event["country_source"], "provider_name")
        self.assertEqual(event["local_time"], "11:00")

    def test_bundesliga_provider_heading_identifies_germany_without_guessing_other(self):
        value = prepare_schedule([record(
            "Bundesliga 01ⓧ: Hamburger SV vs. Schalke 04 | "
            "Friday, 11 December 2026 19:30", 2178127)])[0]
        self.assertEqual(value["country"], "Germany")
        self.assertEqual(value["country_source"], "provider_channel_heading")
        self.assertEqual(value["date_confidence"], "declarada_por_proveedor")

    def test_following_day_from_matching_dated_event(self):
        records = [
            record("Football Event 40ⓧ: Spain, LaLiga | Elche CF vs. Sevilla FC | "
                   "Saturday, 12 December 2026 20:00", 2178176, 1796992321),
            record("15:00 ◘ Elche vs. Sevilla ◘ LaLiga ◘◘", 2179130),
        ]
        compact = next(x for x in prepare_schedule(records) if x["format"] == "time_only")
        self.assertEqual(compact["date"], "2026-12-12")
        self.assertEqual(compact["date_confidence"], "alta")

    def test_country_from_corroborrated_fixture_and_stale_warning(self):
        rows = [
            record("Football Event 15ⓧ: England, The FA Women's Super League | "
                   "Everton FC vs. Arsenal FC | Friday, 11 December 2026 19:00", 2178151),
            record("14:00 ◘ Everton vs Arsenal ◘ Women's Super League ◘", 2179119),
            record("Football Event 10ⓧ: Poland, Ekstraklasa | "
                   "RKS Radomiak Radom vs. Wisla Plock | "
                   "Monday, 27 October 2025 18:00", 2178146),
        ]
        events = prepare_schedule(rows)
        compact = next(x for x in events if x["format"] == "time_only")
        self.assertEqual(compact["country"], "England")
        self.assertEqual(compact["country_source"], "corroborated_fixture")
        stale = next(x for x in events if x["date"] == "2025-10-27")
        self.assertIn("fecha_muy_anterior_a_added", stale["warnings"])
        self.assertEqual(stale["date"], "2025-10-27")

    def test_change_display_timezone_without_changing_original_time(self):
        name = "Football Event 01ⓧ: Spain, LaLiga | A vs. B | Friday, 11 December 2026 20:00"
        madrid = prepare_schedule([record(name, 1)])[0]
        ny = prepare_schedule([record(name, 1)], settings={
            **DEFAULT_SETTINGS, "display_timezone": "America/New_York"})[0]
        self.assertEqual(madrid["time"], ny["time"])
        self.assertEqual(madrid["local_time"], "21:00")
        self.assertEqual(ny["local_time"], "15:00")

    def test_invalid_timezone_rejected_no_credential_settings(self):
        with self.assertRaises(ValueError):
            validate_settings({**DEFAULT_SETTINGS, "display_timezone": "No/Nowhere"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(DEFAULT_SETTINGS, path)
            self.assertEqual(load_settings(path), DEFAULT_SETTINGS)
            self.assertNotIn("password", path.read_text())

    def test_old_event_does_not_turn_into_today(self):
        event = prepare_schedule([record(
            "Football Event 10ⓧ: Poland, Ekstraklasa | "
            "RKS Radomiak Radom vs. Wisla Plock | "
            "Monday, 27 October 2025 18:00", 2178146)])[0]
        self.assertEqual(event["date"], "2025-10-27")


if __name__ == "__main__":
    unittest.main()
