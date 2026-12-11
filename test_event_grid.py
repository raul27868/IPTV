"""Pure agenda v1 behavior: no Tk display or live credentials required."""
import unittest
from event_grid import (
    build_agenda, available_days, filter_agenda, is_old_event, stream_label, event_observation
)


def record(name, ident, added=1796994691):
    return {"name": name, "stream_id": ident, "category_id": "226",
            "added": str(added), "num": int(ident) % 100}


class EventGridTests(unittest.TestCase):
    def setUp(self):
        rows = [
            record("La Liga 01ⓧ: Elche CF vs. Sevilla FC | "
                   "Friday, 11 December 2026 20:00", 2178176, 1796992321),
            record("15:00 ◘ Elche vs. Sevilla ◘ LaLiga ◘◘", 2179130),
            record("15:00 ◘ Elche vs. Sevilla ◘ LaLiga ◘◘ SD", 2179131),
            record("Bundesliga 02ⓧ: Borussia Dortmund vs. FC Augsburg | "
                   "Saturday, 12 December 2026 14:30", 2178128, 1796992321),
            record("Football Event 10ⓧ: Poland, Ekstraklasa | "
                   "RKS Radomiak Radom vs. Wisla Plock | "
                   "Monday, 27 October 2025 18:00", 2178146, 1796992321),
            record("18:21 ◘ Leones de Ponce vs. Indios de Mayagüez ◘ LBPRC ◘",
                   2179137),
            {"name": "invalid", "stream_id": "../bad"},
        ]
        self.events = build_agenda(rows)

    def test_duplicates_collapse_without_losing_streams(self):
        self.assertEqual(len(self.events), 4)
        match = next(e for e in self.events if "Elche" in (e.get("match") or ""))
        self.assertEqual(match["local_time"], "21:00")
        self.assertEqual(len(match["streams"]), 3)

    def test_old_warning_excluded_by_default(self):
        self.assertEqual(available_days(self.events),
                         ["2026-12-11", "2026-12-12"])
        self.assertEqual(available_days(self.events, include_old=True),
                         ["2025-10-27", "2026-12-11", "2026-12-12"])
        old = next(e for e in self.events if e["local_date"] == "2025-10-27")
        self.assertTrue(is_old_event(old))

    def test_daily_country_league_search(self):
        rows = filter_agenda(self.events, day="2026-12-11", query="ElChE",
                             country="Spain", competition="La Liga")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["match"], "Elche CF vs. Sevilla FC")
        self.assertEqual(filter_agenda(self.events, day="2026-12-11",
                                       competition="Bundesliga"), [])
        self.assertEqual(len(filter_agenda(self.events, day="2026-12-12",
                                            country="Germany")), 1)

    def test_madrid_day_crosses_midnight(self):
        night = next(e for e in self.events if "Leones de Ponce" in (e["match"] or ""))
        self.assertEqual(night["date"], "2026-12-11")
        self.assertEqual(night["local_date"], "2026-12-12")
        self.assertEqual(night["local_time"], "00:21")
        self.assertEqual(night["date_confidence"], "probable")

    def test_observations_only_for_probable_schedule(self):
        self.assertEqual(event_observation({"date_confidence": "probable"}),
                         "Hora de emisión probable")
        self.assertEqual(event_observation({"date_confidence": "declarada_por_proveedor"}), "")
        self.assertEqual(event_observation({"date_confidence": "alta"}), "")
        self.assertEqual(event_observation({}), "")

    def test_unknown_quality_must_not_appear_as_hd(self):
        self.assertIn("Calidad no indicada", stream_label({"stream_id": "10", "quality": None}, 1))
        self.assertIn("SD", stream_label({"stream_id": "11", "quality": "SD"}, 2))
        self.assertNotIn("HD", stream_label({"stream_id": "10", "quality": None}, 1))


if __name__ == "__main__":
    unittest.main()
