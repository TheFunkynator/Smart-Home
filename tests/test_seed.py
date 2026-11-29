import json
import tempfile
import unittest
from pathlib import Path

from app import seed, storage
from app.sensors import HistoryPoint

BASE = 1_800_000_000 // 900 * 900


def csv_text(humidity: int = 70, start: int = 0, count: int = 3) -> str:
    # Ortszeit Europe/Berlin (UTC+1 im Winter), Zeitpunkte als lokale Uhrzeit
    from datetime import datetime, timedelta, timezone
    lines = ["2026/01/01 00:00:00 - x,Temperatur(℃),Abnormal,Luftfeuchtigkeit(%),Abnormal"]
    for i in range(start, start + count):
        local = datetime.fromtimestamp(BASE + i * 900, tz=timezone.utc) + timedelta(hours=1)
        lines.append(f"{local:%Y/%m/%d %H:%M:%S},19.0,*,{humidity},*")
    return "\n".join(lines) + "\n"


class SeedTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = str(root / "t.db")
        self.seed_dir = root / "seed"
        self.seed_dir.mkdir()
        storage.init_db(self.db)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write(self, text: str, mapping: dict | None = None) -> None:
        (self.seed_dir / "bad.csv").write_text(text, encoding="utf-8")
        (self.seed_dir / "sensors.json").write_text(
            json.dumps(mapping or {"bad.csv": "Bad"}), encoding="utf-8"
        )

    def _hub(self, humidity: int = 70) -> None:
        storage.insert_history(
            self.db, [HistoryPoint("a", "Bad", BASE + 10 * 900 + i * 900, 20.0, humidity, True) for i in range(1)]
        )

    def _count(self) -> int:
        return len(storage.history(self.db, since_ts=0).get("a", {"points": []})["points"])

    def test_applies_once_and_not_again(self) -> None:
        self._hub()
        self._write(csv_text(count=5))
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 5)
        self.assertEqual(self._count(), 6)
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 0)

    def test_waits_until_sensor_is_known(self) -> None:
        self._write(csv_text())
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 0)
        self._hub()
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 3)

    def test_changed_file_is_applied_again(self) -> None:
        self._hub()
        self._write(csv_text(count=3))
        seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir)
        self._write(csv_text(count=6))
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 3)

    def test_wrong_sensor_is_rejected_and_retried_later(self) -> None:
        # Hub-Werte überschneiden sich mit der Datei, weichen aber stark ab
        storage.insert_history(
            self.db, [HistoryPoint("a", "Bad", BASE + i * 900, 20.0, 40, True) for i in range(10)]
        )
        self._write(csv_text(humidity=70, count=10))
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 0)
        self.assertFalse(storage.seed_done(self.db, "bad.csv", "egal"))
        self.assertEqual(self._count(), 10)

    def test_missing_manifest_or_file_is_harmless(self) -> None:
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 0)
        (self.seed_dir / "sensors.json").write_text('{"fehlt.csv": "Bad", "../x.csv": "Bad"}')
        self._hub()
        self.assertEqual(seed.apply_seeds(self.db, "Europe/Berlin", self.seed_dir), 0)



class ShippedSeedFilesTest(unittest.TestCase):
    """Die tatsächlich mitgelieferten Dateien müssen gültig sein."""

    def test_all_shipped_files_exist_and_parse(self) -> None:
        from app import importer

        manifest = seed.SEED_DIR / "sensors.json"
        if not manifest.is_file():
            self.skipTest("keine mitgelieferten Messwerte")
        mapping = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertTrue(mapping)
        for filename, nickname in mapping.items():
            self.assertTrue(nickname.strip())
            text = (seed.SEED_DIR / filename).read_text(encoding="utf-8-sig")
            rows = importer.parse_export(text, "Europe/Berlin")
            self.assertGreater(len(rows), 100, filename)


if __name__ == "__main__":
    unittest.main()
