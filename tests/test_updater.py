import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app import updater


def make_zip(files: dict[str, bytes], prefix: str = "Owner-Repo-abc123/") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(prefix + name, content)
    return buffer.getvalue()


class ApplyZipTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_writes_new_and_changed_files_only(self) -> None:
        (self.target / "app").mkdir()
        (self.target / "app" / "same.py").write_bytes(b"gleich")
        (self.target / "app" / "old.py").write_bytes(b"alt")
        data = make_zip(
            {"app/same.py": b"gleich", "app/old.py": b"neu", "app/new.py": b"frisch", "README.md": b"x"}
        )
        changed = updater.apply_zip(data, self.target)

        self.assertCountEqual(changed, ["app/old.py", "app/new.py", "README.md"])
        self.assertEqual((self.target / "app" / "old.py").read_bytes(), b"neu")
        self.assertEqual((self.target / "app" / "new.py").read_bytes(), b"frisch")
        self.assertFalse(list(self.target.rglob("*.new")))  # keine Reste

    def test_protected_files_are_never_touched(self) -> None:
        (self.target / "data").mkdir()
        (self.target / "data" / "readings.db").write_bytes(b"messwerte")
        (self.target / ".env").write_bytes(b"geheim")
        (self.target / "start.bat").write_bytes(b"alt")
        data = make_zip(
            {
                "data/readings.db": b"ueberschrieben",
                ".env": b"ueberschrieben",
                "start.bat": b"ueberschrieben",
                ".venv/lib.py": b"x",
                "app/__pycache__/x.pyc": b"x",
                "run.py": b"ok",
            }
        )
        changed = updater.apply_zip(data, self.target)

        self.assertEqual(changed, ["run.py"])
        self.assertEqual((self.target / "data" / "readings.db").read_bytes(), b"messwerte")
        self.assertEqual((self.target / ".env").read_bytes(), b"geheim")
        self.assertEqual((self.target / "start.bat").read_bytes(), b"alt")

    def test_path_traversal_is_ignored(self) -> None:
        outside = self.target.parent / "boese.txt"
        data = make_zip({"../boese.txt": b"x", "ok.txt": b"y"})
        changed = updater.apply_zip(data, self.target)

        self.assertEqual(changed, ["ok.txt"])
        self.assertFalse(outside.exists())

    def test_empty_zip_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            updater.apply_zip(make_zip({}), self.target)

    def test_update_downloads_and_applies(self) -> None:
        data = make_zip({"run.py": b"neu"})
        with mock.patch.object(updater, "_download", return_value=data) as download:
            changed = updater.update(self.target, url="http://test", token="t")
        self.assertEqual(changed, ["run.py"])
        download.assert_called_once_with("http://test", "t", 20)


class NeedsRestartTest(unittest.TestCase):
    def test_code_and_requirements_need_restart(self) -> None:
        self.assertTrue(updater.needs_restart(["app/storage.py"]))
        self.assertTrue(updater.needs_restart(["README.md", "run.py"]))
        self.assertTrue(updater.needs_restart(["requirements.txt"]))

    def test_web_page_data_and_docs_do_not(self) -> None:
        self.assertFalse(updater.needs_restart(["app/static/index.html", "seed/x.csv", "README.md"]))
        self.assertFalse(updater.needs_restart(["tests/test_storage.py"]))
        self.assertFalse(updater.needs_restart([]))


class TouchesSeedDataTest(unittest.TestCase):
    def test_detects_seed_changes(self) -> None:
        self.assertTrue(updater.touches_seed_data(["README.md", "seed/sensors.json"]))
        self.assertFalse(updater.touches_seed_data(["app/seed.py", "README.md"]))
        self.assertFalse(updater.touches_seed_data([]))


class VersionEndpointTest(unittest.TestCase):
    def test_version_changes_with_page_content(self) -> None:
        from app import main

        with tempfile.TemporaryDirectory() as tmp:
            static = Path(tmp)
            (static / "index.html").write_text("eins")
            (static / "manifest.webmanifest").write_text("{}")
            with mock.patch.object(main, "STATIC_DIR", static):
                first = main.version()["version"]
                self.assertEqual(first, main.version()["version"])
                (static / "index.html").write_text("zwei")
                self.assertNotEqual(first, main.version()["version"])


if __name__ == "__main__":
    unittest.main()
