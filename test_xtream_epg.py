"""EPG query routing and safe presentation, with no live Xtream account."""
import unittest
from unittest.mock import Mock, patch

from xtream_epg import get_short_epg, live_stream_id, format_short_epg


class EPGTests(unittest.TestCase):
    def test_only_tv_with_numeric_stream_id(self):
        self.assertEqual(live_stream_id("TV", {"stream_id": 1183430}), "1183430")
        self.assertIsNone(live_stream_id("Películas", {"stream_id": 1183430}))
        self.assertIsNone(live_stream_id("TV", {"stream_id": "1&limit=200"}))
        self.assertIsNone(live_stream_id("Series", {"series_id": 20}))

    def test_exact_short_epg_request_and_limit(self):
        fake = Mock(return_value={"epg_listings": []})
        result = get_short_epg("https://example.test", "username", "password",
                               1183430, limit=10, requester=fake)
        fake.assert_called_once_with("https://example.test", "username", "password",
                                     "action=get_short_epg&stream_id=1183430&limit=10")
        self.assertEqual(result, {"epg_listings": []})

    def test_rejects_invalid_id_and_limit(self):
        for ident in ("no", "1&username=other", "../123", "１２３"):
            with self.subTest(ident=ident), self.assertRaises(Exception):
                get_short_epg("server", "u", "p", ident, requester=Mock())
        with self.assertRaises(Exception):
            get_short_epg("server", "u", "p", "123", limit=500, requester=Mock())

    def test_readable_base64_and_local_timestamps(self):
        data = {"epg_listings": [
            {"start_timestamp": "1700000000", "stop_timestamp": "1700003600",
             "title": "Tm90aWNpYXM=", "description": "Qm9sZXTDrW4="},
            {"title": "Otra emisión", "description": "Sin codificar"},
        ]}
        displayed = format_short_epg(data)
        self.assertIn("Noticias", displayed)
        self.assertIn("Boletín", displayed)
        self.assertIn("Otra emisión", displayed)

    def test_no_epg_returns_message(self):
        self.assertIn("Sin programación", format_short_epg({"epg_listings": []}))
        self.assertIn("Sin programación", format_short_epg(None))
        self.assertIn("Sin programación", format_short_epg({}))

    def test_urls_hidden_in_epg_description(self):
        result = format_short_epg({"epg_listings": [
            {"title": "Hoy", "description": "https://example.test/secret?token=abc"},
        ]})
        self.assertNotIn("token=abc", result)
        self.assertIn("[URL OCULTA]", result)


if __name__ == "__main__":
    unittest.main()
