import io
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock

from app import storage, weather
from app.sensors import HistoryPoint


def ts_of(year: int, month: int, day: int, hour: int = 0) -> int:
    return int(datetime(year, month, day, hour, tzinfo=timezone.utc).timestamp())


GEOCODE_RESPONSE = {
    "results": [
        {"id": 1, "name": "Münster", "latitude": 51.96236, "longitude": 7.62571, "country": "Deutschland",
         "admin1": "Nordrhein-Westfalen", "postcodes": ["48143"]},
        {"id": 2, "name": "Münster", "latitude": 48.0, "longitude": 8.0, "country": "Deutschland"},
    ]
}


def hourly_response(start: int, hours: int) -> dict:
    times = [start + i * 3600 for i in range(hours)]
    return {
        "hourly": {
            "time": times,
            "temperature_2m": [10.0 + i * 0.1 for i in range(hours)],
            "relative_humidity_2m": [80] * hours,
            "dew_point_2m": [6.5] * hours,
            "precipitation": [0.0] * hours,
            "wind_speed_10m": [11.0] * hours,
            "cloud_cover": [50] * hours,
        }
    }


class ParseTest(unittest.TestCase):
    def test_parse_skips_hours_without_temperature_and_tolerates_gaps(self) -> None:
        data = {
            "hourly": {
                "time": [3600, 7200, 10800],
                "temperature_2m": [10.5, None, 12.0],
                "relative_humidity_2m": [80, 70],  # kürzer als "time"
                "precipitation": [0.2, 0.0, None],
            }
        }
        rows = weather.parse_hourly(data)
        self.assertEqual([r.ts for r in rows], [3600, 10800])
        self.assertEqual(rows[0].humidity, 80.0)
        self.assertIsNone(rows[1].humidity)  # fehlt in der Antwort
        self.assertIsNone(rows[1].precipitation)
        self.assertIsNone(rows[0].wind)

    def test_empty_or_odd_response(self) -> None:
        self.assertEqual(weather.parse_hourly({}), [])
        self.assertEqual(weather.parse_hourly({"hourly": {}}), [])


class SearchTest(unittest.TestCase):
    def test_places_are_labelled_and_rounded(self) -> None:
        with mock.patch.object(weather, "_get_json", return_value=GEOCODE_RESPONSE) as get:
            places = weather.search_places(" Münster ")
        self.assertEqual(places[0], weather.Place("Münster, Nordrhein-Westfalen, Deutschland", 51.96, 7.63))
        self.assertEqual(places[1].name, "Münster, Deutschland")
        self.assertEqual(get.call_args.args[1]["name"], "Münster")
        self.assertEqual(get.call_args.args[1]["countryCode"], "DE")  # zuerst nur Deutschland

    def test_falls_back_to_worldwide_search(self) -> None:
        responses = [{"generationtime_ms": 0.1}, GEOCODE_RESPONSE]
        with mock.patch.object(weather, "_get_json", side_effect=responses) as get:
            self.assertEqual(len(weather.search_places("Zürich")), 2)
        self.assertNotIn("countryCode", get.call_args_list[1].args[1])

    def test_postal_code_only_asks_for_place_name(self) -> None:
        with mock.patch.object(weather, "_get_json") as get:
            with self.assertRaises(weather.WeatherError) as ctx:
                weather.search_places("12345")
        self.assertIn("Ortsnamen", str(ctx.exception))
        get.assert_not_called()

    def test_short_query_makes_no_request(self) -> None:
        with mock.patch.object(weather, "_get_json") as get:
            self.assertEqual(weather.search_places("a"), [])
        get.assert_not_called()

    def test_no_results(self) -> None:
        with mock.patch.object(weather, "_get_json", return_value={"generationtime_ms": 0.1}):
            self.assertEqual(weather.search_places("Nirgendwoxyz"), [])


class ErrorTest(unittest.TestCase):
    def test_rate_limit_gives_clear_message(self) -> None:
        body = io.BytesIO(b'{"error":true,"reason":"Daily API request limit exceeded."}')
        error = urllib.error.HTTPError("http://x", 429, "Too Many", {}, body)
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(weather.WeatherError) as ctx:
                weather._get_json("http://x", {})
        self.assertIn("Tageslimit", str(ctx.exception))

    def test_network_failure_gives_clear_message(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("keine Verbindung")):
            with self.assertRaises(weather.WeatherError) as ctx:
                weather._get_json("http://x", {})
        self.assertIn("nicht erreichbar", str(ctx.exception))


class CertificateTest(unittest.TestCase):
    def _ssl_error(self) -> urllib.error.URLError:
        import ssl

        return urllib.error.URLError(ssl.SSLCertVerificationError("certificate has expired"))

    def test_falls_back_to_next_certificate_list(self) -> None:
        import ssl

        first, second = ssl.create_default_context(), ssl.create_default_context()
        seen = []

        def fake_urlopen(request, timeout=None, context=None):
            seen.append(context)
            if context is first:
                raise self._ssl_error()
            return io.BytesIO(b'{"ok": true}')

        with mock.patch.object(weather, "_contexts", return_value=[first, second]):
            with mock.patch("urllib.request.urlopen", fake_urlopen):
                self.assertEqual(weather._get_json("http://x", {}), {"ok": True})
        self.assertEqual(seen, [first, second])

    def test_all_lists_failing_gives_clear_message(self) -> None:
        import ssl

        with mock.patch.object(weather, "_contexts", return_value=[ssl.create_default_context()] * 2):
            with mock.patch("urllib.request.urlopen", side_effect=self._ssl_error()):
                with self.assertRaises(weather.WeatherError) as ctx:
                    weather._get_json("http://x", {})
        self.assertIn("ertifikat", str(ctx.exception))
        self.assertIn("Uhrzeit", str(ctx.exception))

    def test_other_network_errors_do_not_retry(self) -> None:
        import ssl

        calls = []

        def fail(request, timeout=None, context=None):
            calls.append(1)
            raise urllib.error.URLError("keine Verbindung")

        with mock.patch.object(weather, "_contexts", return_value=[ssl.create_default_context()] * 2):
            with mock.patch("urllib.request.urlopen", fail):
                with self.assertRaises(weather.WeatherError):
                    weather._get_json("http://x", {})
        self.assertEqual(len(calls), 1)

    def test_bundled_certificate_list_is_used_first(self) -> None:
        contexts = weather._contexts()
        self.assertGreaterEqual(len(contexts), 2)  # certifi + System


class SyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self._tmp.name, "t.db")
        storage.init_db(self.db)
        self.place = weather.Place("Test", 51.96, 7.63)
        self.now = ts_of(2026, 11, 29, 12)
        self.calls: list[tuple[str, dict]] = []

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _readings_from(self, ts: int) -> None:
        storage.insert_history(self.db, [HistoryPoint("a", "Ecke", ts, 19.0, 60, True)])

    def _fake(self, url: str, params: dict, timeout: float = 30) -> dict:
        self.calls.append((url, params))
        if url == weather.ARCHIVE_URL:
            start = ts_of(*map(int, params["start_date"].split("-")))
            end = ts_of(*map(int, params["end_date"].split("-")))
            return hourly_response(start, (end - start) // 3600 + 24)
        # Vorhersage-Schnittstelle: 7 Tage zurück + heute (inklusive Zukunft)
        start = ts_of(2026, 11, 22)
        return hourly_response(start, 8 * 24)

    def test_first_sync_loads_everything_since_first_reading(self) -> None:
        self._readings_from(ts_of(2026, 7, 7, 18))
        with mock.patch.object(weather, "_get_json", self._fake):
            stored = weather.sync(self.db, self.place, self.now)
        archive = next(p for u, p in self.calls if u == weather.ARCHIVE_URL)
        self.assertEqual((archive["start_date"], archive["end_date"]), ("2026-07-07", "2026-11-28"))
        self.assertEqual(archive["latitude"], 51.96)
        span = storage.weather_span(self.db)
        self.assertEqual(span[0], ts_of(2026, 7, 7))
        self.assertLess(span[1], self.now)  # nichts aus der Zukunft
        self.assertGreater(stored, 3000)

    def test_forecast_part_is_never_stored(self) -> None:
        self._readings_from(ts_of(2026, 11, 20))
        with mock.patch.object(weather, "_get_json", self._fake):
            weather.sync(self.db, self.place, self.now)
        self.assertTrue(all(r.ts < self.now for r in storage.weather_rows(self.db)))

    def test_second_sync_only_refreshes_recent_days(self) -> None:
        self._readings_from(ts_of(2026, 7, 7))
        with mock.patch.object(weather, "_get_json", self._fake):
            weather.sync(self.db, self.place, self.now)
            self.calls.clear()
            weather.sync(self.db, self.place, self.now + 3600)
        archive = next(p for u, p in self.calls if u == weather.ARCHIVE_URL)
        self.assertGreaterEqual(archive["start_date"], "2026-11-15")

    def test_older_readings_added_later_trigger_backfill(self) -> None:
        self._readings_from(ts_of(2026, 11, 25))
        with mock.patch.object(weather, "_get_json", self._fake):
            weather.sync(self.db, self.place, self.now)
            self._readings_from(ts_of(2026, 7, 7))  # z. B. mitgelieferte Messwerte
            self.calls.clear()
            weather.sync(self.db, self.place, self.now)
        archive = next(p for u, p in self.calls if u == weather.ARCHIVE_URL)
        self.assertEqual(archive["start_date"], "2026-07-07")

    def test_partial_failure_keeps_what_worked(self) -> None:
        self._readings_from(ts_of(2026, 11, 20))

        def flaky(url: str, params: dict, timeout: float = 30) -> dict:
            if url == weather.ARCHIVE_URL:
                raise weather.WeatherError("Tageslimit")
            return hourly_response(ts_of(2026, 11, 22), 8 * 24)

        with mock.patch.object(weather, "_get_json", flaky):
            self.assertGreater(weather.sync(self.db, self.place, self.now), 0)

    def test_total_failure_raises(self) -> None:
        self._readings_from(ts_of(2026, 11, 20))
        with mock.patch.object(weather, "_get_json", side_effect=weather.WeatherError("kaputt")):
            with self.assertRaises(weather.WeatherError):
                weather.sync(self.db, self.place, self.now)

    def test_without_readings_loads_last_week_only(self) -> None:
        with mock.patch.object(weather, "_get_json", self._fake):
            weather.sync(self.db, self.place, self.now)
        archive = next(p for u, p in self.calls if u == weather.ARCHIVE_URL)
        self.assertEqual(archive["start_date"], "2026-11-22")


class LocationTest(unittest.TestCase):
    def test_roundtrip_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "t.db")
            storage.init_db(db)
            self.assertIsNone(weather.get_location(db))
            place = weather.Place("Münster, Deutschland", 51.96, 7.63)
            weather.set_location(db, place)
            self.assertEqual(weather.get_location(db), place)
            weather.record_status(db, False, "kaputt")
            self.assertEqual(weather.get_status(db)["message"], "kaputt")

    def test_broken_setting_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "t.db")
            storage.init_db(db)
            storage.set_setting(db, weather.LOCATION_KEY, "{kaputt")
            self.assertIsNone(weather.get_location(db))
            storage.set_setting(db, weather.LOCATION_KEY, '{"x": 1}')
            self.assertIsNone(weather.get_location(db))


if __name__ == "__main__":
    unittest.main()
