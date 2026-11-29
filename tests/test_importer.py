import os
import tempfile
import unittest
from datetime import datetime, timezone

from app import importer, storage
from app.importer import CsvImportError, ParsedRow
from app.sensors import HistoryPoint

SAMPLE = (
    "2026/11/23 00:00:00 - 2026/11/30 00:00:00,Temperatur(℃),Abnormal,Luftfeuchtigkeit(%),Abnormal\n"
    "2026/11/23 00:15:00,19.6,*,71,*\n"
    "2026/11/23 00:30:00,19.5,,72,*\n"
)


def utc(*args: int) -> int:
    return int(datetime(*args, tzinfo=timezone.utc).timestamp())


class ParseExportTest(unittest.TestCase):
    def test_parses_real_export_format(self) -> None:
        rows = importer.parse_export(SAMPLE, "Europe/Berlin")
        self.assertEqual(
            rows,
            [
                ParsedRow(ts=utc(2026, 11, 22, 23, 15), temperature=19.6, humidity=71),
                ParsedRow(ts=utc(2026, 11, 22, 23, 30), temperature=19.5, humidity=72),
            ],
        )

    def test_summer_time_is_converted_correctly(self) -> None:
        text = SAMPLE.replace("2026/11/23 00:15:00", "2026/07/01 12:00:00")
        rows = importer.parse_export(text, "Europe/Berlin")
        self.assertEqual(rows[0].ts, utc(2026, 7, 1, 10, 0))  # MESZ = UTC+2

    def test_bom_and_english_header(self) -> None:
        text = "﻿2026/11/23 00:00:00 - x,Temperature(℃),Abnormal,Humidity(%),Abnormal\n" \
               "2026/11/23 00:15:00,19.6,*,71,*\n"
        rows = importer.parse_export(text, "Europe/Berlin")
        self.assertEqual((rows[0].temperature, rows[0].humidity), (19.6, 71))

    def test_fahrenheit_is_converted(self) -> None:
        text = "x,Temperatur(℉),Abnormal,Luftfeuchtigkeit(%),Abnormal\n2026/11/23 00:15:00,68.0,*,50,*\n"
        self.assertEqual(importer.parse_export(text, "UTC")[0].temperature, 20.0)

    def test_bad_rows_are_skipped(self) -> None:
        text = SAMPLE + "kaputt\n2026/11/23 00:45:00,abc,*,71,*\n2026/11/23 01:00:00,19.4,*,72,*\n"
        self.assertEqual(len(importer.parse_export(text, "Europe/Berlin")), 3)

    def test_empty_or_wrong_file_is_rejected(self) -> None:
        with self.assertRaises(CsvImportError):
            importer.parse_export("", "Europe/Berlin")
        with self.assertRaises(CsvImportError):
            importer.parse_export("a,b,c\n1,2,3\n", "Europe/Berlin")

    def test_unknown_timezone_is_rejected(self) -> None:
        with self.assertRaises(CsvImportError):
            importer.parse_export(SAMPLE, "Nirgendwo/Stadt")


class ImportHistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self._tmp.name, "t.db")
        storage.init_db(self.db)
        base = 1_800_000_000 // 900 * 900
        self.base = base
        # Hub-Werte der letzten 12 Intervalle für Sensor "a"
        storage.insert_history(
            self.db,
            [HistoryPoint("a", "Bad", base + i * 900, 20.0, 70, True) for i in range(12)],
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _rows(self, humidity: int, start: int, count: int) -> list[ParsedRow]:
        return [ParsedRow(self.base + (start + i) * 900, 19.0, humidity) for i in range(count)]

    def test_adds_new_values_and_keeps_existing(self) -> None:
        # 6 Intervalle davor (neu) + 12 überlappend mit gleichen Werten
        rows = self._rows(70, -6, 18)
        summary = storage.import_history(self.db, "a", rows)
        self.assertEqual((summary.parsed, summary.added, summary.overlap), (18, 6, 12))
        self.assertEqual(summary.mean_diff, 0)

        points = storage.history(self.db, since_ts=0)["a"]["points"]
        self.assertEqual(len(points), 18)
        # vorhandene Hub-Werte (20.0 °C) wurden nicht überschrieben
        self.assertEqual(points[-1]["temperature"], 20.0)

    def test_second_import_adds_nothing(self) -> None:
        rows = self._rows(70, -6, 18)
        storage.import_history(self.db, "a", rows)
        again = storage.import_history(self.db, "a", rows)
        self.assertEqual(again.added, 0)

    def test_wrong_sensor_is_rejected_and_nothing_saved(self) -> None:
        rows = self._rows(50, -6, 18)  # Luftfeuchte weicht um 20 ab
        with self.assertRaises(storage.ImportRejected):
            storage.import_history(self.db, "a", rows)
        self.assertEqual(len(storage.history(self.db, since_ts=0)["a"]["points"]), 12)

    def test_small_overlap_is_not_checked(self) -> None:
        rows = self._rows(50, 10, 10)  # nur 2 überlappende Zeitpunkte
        summary = storage.import_history(self.db, "a", rows)
        self.assertEqual(summary.overlap, 2)
        self.assertEqual(summary.added, 8)

    def test_unknown_sensor_is_rejected(self) -> None:
        with self.assertRaises(storage.ImportRejected):
            storage.import_history(self.db, "gibt-es-nicht", self._rows(70, 0, 3))


if __name__ == "__main__":
    unittest.main()
