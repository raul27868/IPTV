"""Regression tests for provider-defined football events; no private streams."""
import unittest
from datetime import date
from events_normalizer import normalize_event, group_events, summarize


def item(name, ident, num=1):
    return {"name": name, "stream_id": ident, "num": num, "category_id": "226"}


class EventNormalizerTests(unittest.TestCase):
    def test_full_date_teams_country_and_competition(self):
        value = normalize_event(item(
            "Football Event 03ⓧ: Saudi Arabia, Saudi Professional League | "
            "Al Kholood vs. Al Hilal Rijad | Friday, 11 December 2026 14:50",
            2178489), reference_date=date(2026, 12, 11))
        self.assertEqual(value["date"], "2026-12-11")
        self.assertEqual(value["time"], "14:50")
        self.assertEqual(value["competition"], "Saudi Professional League")
        self.assertEqual(value["home"], "Al Kholood")
        self.assertEqual(value["away"], "Al Hilal Rijad")
        self.assertEqual(value["warnings"], [])
        self.assertIsNone(value["timezone"])
        self.assertIsNone(value["end_time"])

    def test_league_header_and_next_day(self):
        value = normalize_event(item(
            "Bundesliga 02ⓧ: Borussia Dortmund vs. FC Augsburg | "
            "Saturday, 12 December 2026 14:30", 2178128))
        self.assertEqual(value["competition"], "Bundesliga")
        self.assertEqual(value["date"], "2026-12-12")

    def test_compact_time_has_no_assumed_date_or_timezone(self):
        value = normalize_event(item(
            "09:50 ◘ Al Kholood vs. Al Hilal ◘ Saudi Pro League ◘", 2179110),
            reference_date=date(2026, 12, 11))
        self.assertEqual(value["time"], "09:50")
        self.assertIsNone(value["date"])
        self.assertEqual(value["format"], "time_only")
        self.assertIn("fecha_no_indicada", value["warnings"])

    def test_compact_sd_and_hd_group_without_losing_ids(self):
        regular = item("12:30 ◘ Arminia Bielefeld vs. Kaiserslautern ◘ 2. Bundesliga ◘◘", 2179114)
        sd = item("12:30 ◘ Arminia Bielefeld vs. Kaiserslautern ◘ 2. Bundesliga ◘◘ SD", 2179115)
        grouped = group_events([regular, sd])
        self.assertEqual(len(grouped), 1)
        self.assertEqual([x["stream_id"] for x in grouped[0]["streams"]],
                         ["2179114", "2179115"])
        self.assertEqual(grouped[0]["streams"][1]["quality"], "SD")

    def test_two_identical_dates_group_into_one_event(self):
        name = ("Football Event 01ⓧ: Azerbaijan, Premier League | "
                "Shamakhi FK vs. FK Sumqayıt | Friday, 11 December 2026 10:00")
        events = group_events([item(name, 2178487), item(name, 2178137)])
        self.assertEqual(len(events), 1)
        self.assertEqual(len(events[0]["streams"]), 2)

    def test_conflicting_clock_formats_are_not_merged(self):
        full = item(
            "Football Event 03ⓧ: Saudi Arabia, Saudi Professional League | "
            "Al Kholood vs. Al Hilal Rijad | Friday, 11 December 2026 14:50", 2178489)
        compact = item("09:50 ◘ Al Kholood vs. Al Hilal ◘ Saudi Pro League ◘", 2179110)
        events = group_events([full, compact])
        self.assertEqual(len(events), 2)

    def test_old_date_flagged_and_no_fabricated_end(self):
        old = item("Football Event 10ⓧ: Poland, Ekstraklasa | "
                   "RKS Radomiak Radom vs. Wisla Plock | "
                   "Monday, 27 October 2025 18:00", 2178146)
        value = normalize_event(old, reference_date=date(2026, 12, 11))
        self.assertIn("fecha_anterior_a_referencia", value["warnings"])
        self.assertIsNone(value["end_time"])

    def test_invalid_id_fails_and_unknown_names_are_retained(self):
        with self.assertRaises(ValueError):
            normalize_event(item("Event", "../abc"))
        value = normalize_event(item("Not recognizable format", 345))
        self.assertEqual(value["format"], "unparsed")
        self.assertEqual(value["stream_id"], "345")

    def test_summary(self):
        events = group_events([
            item("12:30 ◘ A vs. B ◘ Competition ◘", 1),
            item("12:30 ◘ A vs. B ◘ Competition ◘ SD", 2)])
        result = summarize([{}, {}], events)
        self.assertEqual(result["eventos_agrupados"], 1)
        self.assertEqual(result["alternativas_extra"], 1)
        self.assertEqual(result["sin_fecha"], 1)


if __name__ == "__main__":
    unittest.main()
