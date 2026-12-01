import os
import tempfile
import time
import unittest

from app import storage
from app.sensors import HistoryPoint, Reading


def _reading(device_id: str, nickname: str, humidity: int, temperature: float = 21.5) -> Reading:
    return Reading(
        device_id=device_id,
        nickname=nickname,
        temperature=temperature,
        humidity=humidity,
        online=True,
    )


class StorageTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self._tmp.name, "test.db")
        storage.init_db(self.db)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_latest_returns_newest_value_per_sensor(self) -> None:
        now = int(time.time())
        storage.insert_readings(self.db, now - 120, [_reading("a", "Wohnzimmer", 40)])
        storage.insert_readings(self.db, now - 60, [_reading("a", "Wohnzimmer", 45)])
        storage.insert_readings(self.db, now, [_reading("b", "Bad", 70)])

        latest = {r.device_id: r for r in storage.latest_readings(self.db)}
        self.assertEqual(latest["a"].humidity, 45)
        self.assertEqual(latest["a"].ts, now - 60)
        self.assertEqual(latest["b"].humidity, 70)

    def test_latest_weather_ignores_forecast_hours(self) -> None:
        rows = [storage.WeatherRow(ts, t, None, None, None, None, None) for ts, t in ((100, 5.0), (200, 6.0), (300, 7.0))]
        storage.insert_weather(self.db, rows)
        self.assertEqual(storage.latest_weather(self.db, 250).temperature, 6.0)
        self.assertIsNone(storage.latest_weather(self.db, 50))

    def test_history_filters_by_time_and_groups_by_sensor(self) -> None:
        now = int(time.time())
        storage.insert_readings(self.db, now - 10 * 3600, [_reading("a", "Wohnzimmer", 30)])
        storage.insert_readings(self.db, now - 3600, [_reading("a", "Wohnzimmer", 50)])
        storage.insert_readings(self.db, now, [_reading("b", "Bad", 60)])

        hist = storage.history(self.db, since_ts=now - 24 * 3600)
        self.assertEqual([p["humidity"] for p in hist["a"]["points"]], [30, 50])
        self.assertEqual(hist["b"]["nickname"], "Bad")

        recent = storage.history(self.db, since_ts=now - 2 * 3600)
        self.assertEqual([p["humidity"] for p in recent["a"]["points"]], [50])

    def test_old_values_are_kept(self) -> None:
        now = int(time.time())
        storage.insert_readings(self.db, now - 700 * 86400, [_reading("a", "Alt", 40)])
        storage.insert_readings(self.db, now, [_reading("a", "Alt", 41)])

        hist = storage.history(self.db, since_ts=0)
        self.assertEqual([p["humidity"] for p in hist["a"]["points"]], [40, 41])

    def test_history_buckets_average_values(self) -> None:
        base = 1_800_000_000 // 3600 * 3600
        storage.insert_history(
            self.db,
            [HistoryPoint("a", "Bad", base + i * 900, 20.0, 60 + i, True) for i in range(8)],
        )
        points = storage.history(self.db, since_ts=base, bucket_s=3600)["a"]["points"]
        self.assertEqual(len(points), 2)
        self.assertEqual(points[0]["humidity"], 61.5)  # Mittel aus 60, 61, 62, 63
        self.assertEqual(points[1]["humidity"], 65.5)

    def test_choose_bucket_limits_point_count(self) -> None:
        self.assertEqual(storage.choose_bucket(24 * 3600), 900)
        self.assertEqual(storage.choose_bucket(7 * 24 * 3600), 900)
        two_years = 2 * 365 * 24 * 3600
        bucket = storage.choose_bucket(two_years)
        self.assertEqual(bucket % 900, 0)
        self.assertLessEqual(two_years // bucket, 800)

    def test_history_overlap_does_not_duplicate(self) -> None:
        base = int(time.time()) // 900 * 900
        first = [HistoryPoint("a", "Wohnzimmer", base + i * 900, 21.0, 40 + i, True) for i in range(4)]
        # zweite Abfrage überlappt mit der ersten und bringt einen neuen Wert
        second = [HistoryPoint("a", "Wohnzimmer", base + i * 900, 21.0, 40 + i, True) for i in range(1, 5)]
        storage.insert_history(self.db, first)
        storage.insert_history(self.db, second)

        points = storage.history(self.db, since_ts=0)["a"]["points"]
        self.assertEqual([p["humidity"] for p in points], [40, 41, 42, 43, 44])

    def test_same_timestamp_is_not_duplicated(self) -> None:
        now = int(time.time())
        storage.insert_readings(self.db, now, [_reading("a", "Wohnzimmer", 40)])
        storage.insert_readings(self.db, now, [_reading("a", "Wohnzimmer", 42)])
        hist = storage.history(self.db, since_ts=0)
        self.assertEqual(len(hist["a"]["points"]), 1)
        self.assertEqual(hist["a"]["points"][0]["humidity"], 42)


if __name__ == "__main__":
    unittest.main()
