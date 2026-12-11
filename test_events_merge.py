"""Regression checks for the event grid's second consolidation pass."""
import copy
import unittest

from events_merge import merge_cross_format_events
from events_schedule import prepare_schedule


def record(name, ident, added=1796994691):
    return {"name": name, "stream_id": ident, "category_id": "226",
            "added": str(added), "num": int(ident) % 100}


class CrossFormatMergeTests(unittest.TestCase):
    def test_elche_three_streams_one_match_and_retains_sources(self):
        rows = [
            record("La Liga 01ⓧ: Elche CF vs. Sevilla FC | "
                   "Friday, 11 December 2026 20:00", 2178176, 1796992321),
            record("15:00 ◘ Elche vs. Sevilla ◘ LaLiga ◘◘", 2179130),
            record("15:00 ◘ Elche vs. Sevilla ◘ LaLiga ◘◘ SD", 2179131),
        ]
        prepared = prepare_schedule(rows)
        before = copy.deepcopy(prepared)
        merged = merge_cross_format_events(prepared)
        self.assertEqual(prepared, before)
        self.assertEqual(len(prepared), 2)
        self.assertEqual(len(merged), 1)
        event = merged[0]
        self.assertEqual(event["local_time"], "21:00")
        self.assertEqual(event["local_date"], "2026-12-11")
        self.assertEqual(event["source_formats"], ["dated", "time_only"])
        self.assertTrue(event["cross_format_merged"])
        self.assertEqual(event["original_event_count"], 2)
        self.assertEqual([x["stream_id"] for x in event["streams"]],
                         ["2178176", "2179130", "2179131"])
        self.assertEqual([x["source_timezone"] for x in event["source_variants"]],
                         ["UTC", "America/New_York"])
        self.assertIn("SD", [x["quality"] for x in event["streams"]])
        self.assertEqual(len(event["names_originales"]), 3)

    def test_aliases_from_provider_jeddah_and_almeria(self):
        rows = [
            record("Football Event 11ⓧ: Saudi Arabia, Saudi Professional Leaguee | "
                   "Al Ittihad Jeddah vs. Al Ahli Jeddah | "
                   "Friday, 11 December 2026 17:30", 2178147, 1796992321),
            record("12:30 ◘ Al Ittihad vs. Al-Ahli ◘ Saudi Pro League ◘", 2179113),
            record("Football Event 29ⓧ: Spain, LaLiga 2 | "
                   "UD Almeria vs. Albacete Balompie | "
                   "Friday, 11 December 2026 19:30", 2178165, 1796992321),
            record("14:30 ◘ Almería vs. Albacete ◘ LaLiga SmartBank ◘", 2179121),
        ]
        events = merge_cross_format_events(prepare_schedule(rows))
        self.assertEqual(len(events), 2)
        self.assertTrue(all(x["cross_format_merged"] for x in events))
        self.assertEqual(sum(len(x["streams"]) for x in events), 4)

    def test_same_time_but_other_teams_must_not_merge(self):
        records = [
            record("Football Event 01ⓧ: Spain, LaLiga | Team Alpha vs. Team Beta | "
                   "Friday, 11 December 2026 20:00", 100, 1796992321),
            record("15:00 ◘ Team Gamma vs. Team Delta ◘ LaLiga ◘", 101),
        ]
        self.assertEqual(len(merge_cross_format_events(prepare_schedule(records))), 2)

    def test_stale_event_keeps_warning_and_compact_date_probable(self):
        records = [
            record("Football Event 10ⓧ: Poland, Ekstraklasa | "
                   "RKS Radomiak Radom vs. Wisla Plock | "
                   "Monday, 27 October 2025 18:00", 2178146, 1796992321),
            record("18:21 ◘ Leones de Ponce vs. Indios de Mayagüez ◘ LBPRC ◘",
                   2179137),
        ]
        result = merge_cross_format_events(prepare_schedule(records))
        self.assertEqual(len(result), 2)
        stale = next(x for x in result if x["format"] == "dated")
        self.assertIn("fecha_muy_anterior_a_added", stale["warnings"])
        probable = next(x for x in result if x["format"] == "time_only")
        self.assertEqual(probable["date_confidence"], "probable")
        self.assertFalse(probable["cross_format_merged"])

    def test_ambiguous_pairs_are_left_separate(self):
        dated = {
            "format": "dated", "date_source": "provider_name",
            "category_id": "226", "country": "Spain",
            "home": "Elche CF", "away": "Sevilla FC",
            "local_datetime": "2026-12-11T21:00:00+01:00",
            "streams": [{"stream_id": "100"}], "names_originales": ["source a"],
        }
        compact = {
            "format": "time_only", "date_source": "cruce_con_evento_fechado",
            "category_id": "226", "country": "Spain",
            "home": "Elche", "away": "Sevilla",
            "local_datetime": "2026-12-11T21:00:00+01:00",
            "streams": [{"stream_id": "200"}], "names_originales": ["source b"],
        }
        duplicated = copy.deepcopy(dated)
        duplicated["streams"] = [{"stream_id": "101"}]
        result = merge_cross_format_events([dated, compact, duplicated])
        self.assertEqual(len(result), 3)
        self.assertTrue(all(not x["cross_format_merged"] for x in result))

    def test_different_categories_and_unsupported_source_never_merge(self):
        base = {
            "format": "dated", "date_source": "provider_name",
            "category_id": "226", "country": "Spain",
            "home": "Elche CF", "away": "Sevilla FC",
            "local_datetime": "2026-12-11T21:00:00+01:00",
            "streams": [{"stream_id": "100"}], "names_originales": ["a"],
        }
        alternative = copy.deepcopy(base)
        alternative.update(format="time_only", date_source="inferencia_desde_added",
                           streams=[{"stream_id": "200"}])
        self.assertEqual(len(merge_cross_format_events([base, alternative])), 2)
        alternative["date_source"] = "cruce_con_evento_fechado"
        alternative["category_id"] = "999"
        self.assertEqual(len(merge_cross_format_events([base, alternative])), 2)


if __name__ == "__main__":
    unittest.main()
