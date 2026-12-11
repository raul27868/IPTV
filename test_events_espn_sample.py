"""Sanitized regression sample of category 330 from 11 Dec 2026.

Only channel titles are included; no provider credentials or playback URLs.
"""
import unittest
from event_grid import build_agenda

TITLES = [
    "-= Live During Events Only =-",
    "5:40 AM EST Perth Glory vs. Melbourne City FC 12/11 [ESPN+]",
    "9:00 AM EST Grant Thornton Invitational: Koivun & Korda Featured Groups (First Round) 12/11 [ESPN+]",
    "10:00 AM EST The Golics 12/11 [ESPN+]",
    "12:00 PM EST Denver vs. UTSA 12/11 [ESPN+]",
    "12:00 PM EST Fri, 12/11 - The Rich Eisen Show 12/11 [ESPN+]",
    "12:00 PM EST The Pat McAfee Show 12/11 [ESPN+]",
    "12:05 PM EST Hamilton vs. Colgate 12/11 [ESPN+]",
    "12:15 PM EST Houston vs. Rice 12/11 [ESPN+]",
    "1:00 PM EST Fortuna Dusseldorf vs. Viktoria Koln 12/11 [ESPN+]",
    "1:00 PM EST Jackson State vs. Northwestern State 12/11 [ESPN+]",
    "2:00 PM EST 2026/27 World Darts Championship (First Round) 12/11 [ESPN+]",
    "2:00 PM EST UTSA Postgame Press Conference 12/11 [ESPN+]",
    "2:20 PM EST Almería vs. Albacete 12/11 [ESPN+]",
    "2:20 PM EST En Español-Almería vs. Albacete 12/11 [ESPN+]",
    "2:50 PM EST Elche CF vs. Sevilla FC (Matchday #16) 12/11 [ESPN+]",
    "2:55 PM EST En Español-Elche CF vs. Sevilla FC (Fecha #16) 12/11 [ESPN+]",
    "5:00 PM EST Holy Cross (NY) vs. Vianney (MO) 12/11 [ESPN+]",
    "5:00 PM EST Fri, 12/11 - ESPN FC 12/11 [ESPN+]",
    "5:30 PM EST Haudenosaunee vs. Australia (W) 12/11 [ESPN+]",
    "6:00 PM EST Dartmouth vs. Vermont 12/11 [ESPN+]",
    "6:00 PM EST Howard vs. St. Bonaventure 12/11 [ESPN+]",
    "6:30 PM EST New York Islanders vs. Carolina Hurricanes 12/11 [ESPN+]",
    "6:30 PM EST Calgary Flames vs. Philadelphia Flyers 12/11 [ESPN+]",
    "6:30 PM EST New York Islanders vs. Carolina Hurricanes 12/11 [ESPN+]",
    "6:30 PM EST St. Pius X (MO) vs. Kearney (MO) 12/11 [ESPN+]",
    "6:30 PM EST Logan-Rogersville (MO) vs. Lee's Summit West (MO) 12/11 [ESPN+]",
    "6:30 PM EST Calgary Flames vs. Philadelphia Flyers 12/11 [ESPN+]",
    "7:00 PM EST Mercyhurst vs. Cleveland State 12/11 [ESPN+]",
    "7:00 PM EST Shippensburg vs. Robert Morris 12/11 [ESPN+]",
    "7:00 PM EST #19 Northeastern vs. #20 Boston University 12/11 [ESPN+]",
    "7:00 PM EST Devils vs. Chargers (Championship) 12/11 [ESPN+]",
    "7:00 PM EST Maine vs. UMass Lowell 12/11 [ESPN+]",
    "7:00 PM EST Massachusetts vs. #15 Merrimack 12/11 [ESPN+]",
    "7:00 PM EST Tennessee State vs. Western Illinois 12/11 [ESPN+]",
    "7:00 PM EST Cumberland vs. North Alabama 12/11 [ESPN+]",
    "7:00 PM EST Red Lobster Band of The Year 12/11 [ESPN+]",
    "7:00 PM EST Army vs. Columbia 12/11 [ESPN+]",
    "7:00 PM EST Kentucky Christian vs. Liberty 12/11 [ESPN+]",
    "7:00 PM EST South Carolina State vs. Northern Kentucky 12/11 [ESPN+]",
    "7:05 PM EST New Hampshire vs. #2 Providence 12/11 [ESPN+]",
    "7:30 PM EST North Carolina Central vs. Drake 12/11 [ESPN+]",
    "7:30 PM EST United States vs. Canada (W) 12/11 [ESPN+]",
    "8:00 PM EST Platte County (MO) vs. Kearney (MO) 12/11 [ESPN+]",
    "8:00 PM EST Grand Canyon vs. Memphis 12/11 [ESPN+]",
    "8:00 PM EST Benton (AR) vs. Webster Groves (MO) 12/11 [ESPN+]",
    "9:00 PM EST San Diego State vs. Pacific 12/11 [ESPN+]",
    "9:00 PM EST Red Rocks Preview 12/11 [ESPN+]",
    "9:30 PM EST Prairie View A&M vs. San Diego 12/11 [ESPN+]",
    "9:30 PM EST Bartlett (TN) vs. Vashon (MO) 12/11 [ESPN+]",
    "9:30 PM EST Los Angeles Kings vs. San Jose Sharks 12/11 [ESPN+]",
    "9:30 PM EST Los Angeles Kings vs. San Jose Sharks 12/11 [ESPN+]",
    "10:00 PM EST Northern Iowa vs. UC Irvine 12/11 [ESPN+]",
    "10:55 PM EST Auckland FC vs. Sydney FC 12/11 [ESPN+]",
]


class Category330SampleTests(unittest.TestCase):
    def test_complete_source_is_parsed_without_losing_streams(self):
        self.assertEqual(len(TITLES), 54)
        records = [{"name": name, "stream_id": str(2178070 + i),
                    "category_id": "330", "num": i + 1,
                    "added": "1796992321"} for i, name in enumerate(TITLES)]
        events = build_agenda(records)
        parsed = [e for e in events if e["format"] == "espn_est"]
        unparsed = [e for e in events if e["format"] == "unparsed"]
        self.assertEqual(len(parsed), 50)
        self.assertEqual(len(unparsed), 1)
        self.assertEqual(sum(len(e["streams"]) for e in parsed), 53)
        self.assertEqual(sum(len(e["streams"]) for e in events), 54)
        self.assertTrue(all(e["local_date"] is not None for e in parsed))
        self.assertEqual(sum(e["local_date"] == "2026-12-11" for e in parsed), 17)
        self.assertEqual(sum(e["local_date"] == "2026-12-12" for e in parsed), 33)


if __name__ == "__main__":
    unittest.main()
