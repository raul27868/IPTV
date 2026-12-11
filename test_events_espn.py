"""Regression tests for the ESPN EST sports event category (sample 330)."""
import unittest
from events_espn import parse_espn_name
from events_normalizer import normalize_event
from events_schedule import prepare_schedule, DEFAULT_SETTINGS
from event_grid import build_agenda, filter_agenda, available_days, stream_label


def record(name, ident, added="1796992321"):
    return {"name": name, "stream_id": ident, "category_id": "330",
            "num": int(ident) % 100, "added": added}


class EspnTests(unittest.TestCase):
    def test_explicit_est_independent_of_configured_compact_zone(self):
        item = record("2:50 PM EST Elche CF vs. Sevilla FC (Matchday #16) "
                      "12/11 [ESPN+]", 2178085)
        ev = prepare_schedule([item], settings={
            **DEFAULT_SETTINGS, "compact_source_timezone": "Asia/Riyadh"})[0]
        self.assertEqual(ev["format"], "espn_est")
        self.assertEqual(ev["time"], "14:50")
        self.assertEqual(ev["date"], "2026-12-11")
        self.assertEqual(ev["source_timezone"], "EST")
        self.assertEqual(ev["timezone_confidence"], "explicita_proveedor")
        self.assertEqual(ev["local_time"], "20:50")
        self.assertEqual(ev["local_date"], "2026-12-11")
        self.assertEqual(ev["date_confidence"], "probable")
        self.assertIn("ano_inferido_desde_added", ev["warnings"])
        self.assertEqual(ev["sport"], "Fútbol")
        self.assertEqual(ev["event_type"], "partido")
        self.assertEqual(ev["platform"], "ESPN+")

    def test_cross_midnight_from_est(self):
        game = record("9:30 PM EST Los Angeles Kings vs. San Jose Sharks 12/11 [ESPN+]", 2178120)
        ev = prepare_schedule([game])[0]
        self.assertEqual((ev["local_date"], ev["local_time"]), ("2026-12-12", "03:30"))
        self.assertEqual(ev["sport"], "Hockey sobre hielo")

    def test_duplicate_hockey_signals_consolidated(self):
        name = "6:30 PM EST New York Islanders vs. Carolina Hurricanes 12/11 [ESPN+]"
        rows = [record(name, 2178092), record(name, 2178094)]
        evs = build_agenda(rows)
        self.assertEqual(len(evs), 1)
        self.assertEqual(len(evs[0]["streams"]), 2)
        self.assertEqual({s["stream_id"] for s in evs[0]["streams"]},
                         {"2178092", "2178094"})
        self.assertEqual(evs[0]["sport"], "Hockey sobre hielo")

    def test_spanish_audio_and_earlier_coverage_stay_separate(self):
        rows = [
            record("2:20 PM EST Almería vs. Albacete 12/11 [ESPN+]", 2178083),
            record("2:20 PM EST En Español-Almería vs. Albacete 12/11 [ESPN+]", 2178084),
            record("2:50 PM EST Elche CF vs. Sevilla FC (Matchday #16) 12/11 [ESPN+]", 2178085),
            record("2:55 PM EST En Español-Elche CF vs. Sevilla FC (Fecha #16) 12/11 [ESPN+]", 2178086)
        ]
        evs = build_agenda(rows)
        self.assertEqual(len(evs), 3)
        almeria = next(x for x in evs if "Almería" in x["match"])
        self.assertEqual(len(almeria["streams"]), 2)
        self.assertEqual({s["language"] for s in almeria["streams"]}, {None, "es"})
        spanish_stream = next(s for s in almeria["streams"] if s["language"] == "es")
        self.assertIn("Español", stream_label(spanish_stream, 2))
        elche = [x for x in evs if "Elche" in x["match"]]
        self.assertEqual(len(elche), 2)
        self.assertNotEqual(elche[0]["local_time"], elche[1]["local_time"])

    def test_tournament_and_program_not_required_to_be_match(self):
        golf = prepare_schedule([record(
            "9:00 AM EST Grant Thornton Invitational: Koivun & Korda "
            "Featured Groups (First Round) 12/11 [ESPN+]", 2178072)])[0]
        darts = prepare_schedule([record(
            "2:00 PM EST 2026/27 World Darts Championship "
            "(First Round) 12/11 [ESPN+]", 2178081)])[0]
        show = prepare_schedule([record(
            "12:00 PM EST The Pat McAfee Show 12/11 [ESPN+]", 2178076)])[0]
        self.assertEqual((golf["sport"], golf["event_type"]), ("Golf", "torneo"))
        self.assertEqual((darts["sport"], darts["event_type"]), ("Dardos", "torneo"))
        self.assertEqual(show["event_type"], "programa")
        self.assertIsNone(show["sport"])
        self.assertIsNone(show["home"])
        self.assertIsNone(show["away"])
        self.assertTrue(show["local_date"])

    def test_unknown_college_sport_not_fabricated(self):
        event = prepare_schedule([record(
            "8:00 PM EST Grand Canyon vs. Memphis 12/11 [ESPN+]", 2178114)])[0]
        self.assertEqual(event["event_type"], "partido")
        self.assertIsNone(event["sport"])
        self.assertEqual(len(filter_agenda([event], day="2026-12-12",
                             sport="Sin identificar")), 1)

    def test_missing_added_no_year_no_local_date(self):
        event = prepare_schedule([record(
            "9:00 PM EST Red Rocks Preview 12/11 [ESPN+]", 2178117, added="")])[0]
        self.assertIsNone(event["date"])
        self.assertIsNone(event["local_datetime"])
        self.assertIn("ano_no_deducible_desde_added", event["warnings"])

    def test_bad_month_day_rejected_and_non_event_kept(self):
        self.assertIsNone(parse_espn_name("3:00 PM EST Event 02/30 [ESPN+]",
                                           added="1796992321"))
        value = normalize_event(record("-= Live During Events Only =-", 2178070))
        self.assertEqual(value["format"], "unparsed")

    def test_other_provider_formats_still_work(self):
        game = prepare_schedule([record(
            "Bundesliga 01ⓧ: Hamburger SV vs. Schalke 04 | "
            "Friday, 11 December 2026 19:30", 2178127)])[0]
        self.assertEqual(game["format"], "dated")
        self.assertEqual(game["local_time"], "20:30")
        self.assertEqual(game["sport"], "Fútbol")

    def test_year_boundary_inference(self):
        # 01/01 just after a late December addition, same explicit EST clock.
        from datetime import datetime, timezone
        added = int(datetime(2026, 12, 31, 16, tzinfo=timezone.utc).timestamp())
        result = parse_espn_name("8:00 PM EST Demo Preview 01/01 [ESPN+]",
                                 added=str(added))
        self.assertEqual(result["date"], "2027-01-01")
        self.assertEqual(result["time"], "20:00")

    def test_other_timezone_explicit_edt(self):
        result = prepare_schedule([record(
            "6:30 PM EDT New York Islanders vs. Carolina Hurricanes 12/11 [ESPN+]",
            2178092)])[0]
        # Explicit -4 offset, even though EDT on Dec 11 would be unusual.
        self.assertEqual(result["source_timezone"], "EDT")
        self.assertEqual(result["local_time"], "23:30")


if __name__ == "__main__":
    unittest.main()
