"""SQLite-Speicher für die Sensorwerte."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from app.importer import ParsedRow
from app.sensors import HistoryPoint, Reading

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts          INTEGER NOT NULL,   -- Unix-Zeit in Sekunden (UTC)
    device_id   TEXT    NOT NULL,
    nickname    TEXT    NOT NULL,
    temperature REAL    NOT NULL,   -- °C
    humidity    INTEGER NOT NULL,   -- %
    online      INTEGER NOT NULL,   -- 1 = vom Hub als online gemeldet
    PRIMARY KEY (device_id, ts)
);
CREATE INDEX IF NOT EXISTS readings_ts ON readings (ts);

-- Wetterdaten am Standort der Wohnung (stündlich, Quelle: Open-Meteo)
CREATE TABLE IF NOT EXISTS weather (
    ts            INTEGER PRIMARY KEY,   -- Unix-Zeit in Sekunden (UTC), Beginn der Stunde
    temperature   REAL NOT NULL,         -- °C
    humidity      REAL,                  -- % relative Luftfeuchte
    dew_point     REAL,                  -- °C
    precipitation REAL,                  -- mm in der Stunde
    wind          REAL,                  -- km/h in 10 m Höhe
    cloud         REAL                   -- % Bewölkung
);

-- Einstellungen, die nur auf diesem Rechner gelten (z. B. der Standort)
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Mitgelieferte Messwerte (Ordner seed/), die schon übernommen wurden
CREATE TABLE IF NOT EXISTS seed_log (
    name   TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL
);
"""


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db_path)) as conn, conn:
        conn.executescript(SCHEMA)


def _insert(db_path: str, rows: list[tuple]) -> None:
    """Doppelte Zeitpunkte pro Sensor werden ersetzt, Abfragen lassen sich gefahrlos wiederholen."""
    if not rows:
        return
    with closing(_connect(db_path)) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO readings "
            "(ts, device_id, nickname, temperature, humidity, online) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )


def insert_readings(db_path: str, ts: int, readings: list[Reading]) -> None:
    _insert(db_path, [(ts, r.device_id, r.nickname, r.temperature, r.humidity, int(r.online)) for r in readings])


def insert_history(db_path: str, points: list[HistoryPoint]) -> None:
    _insert(db_path, [(p.ts, p.device_id, p.nickname, p.temperature, p.humidity, int(p.online)) for p in points])


class ImportRejected(ValueError):
    """Der Import wurde abgelehnt. Die Meldung ist für Anwender gedacht."""


@dataclass(frozen=True)
class ImportSummary:
    nickname: str
    parsed: int  # Werte in der Datei
    added: int  # davon neu gespeichert
    first_ts: int
    last_ts: int
    overlap: int  # Zeitpunkte, zu denen schon Hub-Werte vorlagen
    mean_diff: float | None  # mittlere Abweichung der Luftfeuchte auf diesen Zeitpunkten


def import_history(
    db_path: str,
    device_id: str,
    rows: list[ParsedRow],
    *,
    min_overlap: int = 8,
    max_mean_diff: float = 4.0,
) -> ImportSummary:
    """Übernimmt Werte aus einem Tapo-Export für einen Sensor.

    Bereits gespeicherte Zeitpunkte bleiben unverändert. Gibt es genug
    Überschneidung mit vorhandenen Hub-Werten und weichen die Luftfeuchten im
    Mittel stark ab, wurde vermutlich der falsche Sensor gewählt: dann wird
    nichts gespeichert.
    """
    first_ts, last_ts = rows[0].ts, rows[-1].ts
    with closing(_connect(db_path)) as conn, conn:
        known = conn.execute(
            "SELECT nickname FROM readings WHERE device_id = ? ORDER BY ts DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        if known is None:
            raise ImportRejected(
                "Dieser Sensor ist unbekannt. Er muss einmal vom Hub abgefragt worden sein."
            )
        nickname = known["nickname"]

        existing = {
            r["ts"]: r["humidity"]
            for r in conn.execute(
                "SELECT ts, humidity FROM readings WHERE device_id = ? AND ts BETWEEN ? AND ?",
                (device_id, first_ts, last_ts),
            )
        }
        diffs = [abs(existing[r.ts] - r.humidity) for r in rows if r.ts in existing]
        mean_diff = sum(diffs) / len(diffs) if diffs else None
        if mean_diff is not None and len(diffs) >= min_overlap and mean_diff > max_mean_diff:
            raise ImportRejected(
                f"Die Datei passt vermutlich nicht zum Sensor „{nickname}“: Die Luftfeuchte "
                f"weicht von den bereits gespeicherten Werten im Mittel um {mean_diff:.0f} % ab. "
                "Bitte den richtigen Sensor wählen. Es wurde nichts gespeichert."
            )

        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO readings "
            "(ts, device_id, nickname, temperature, humidity, online) "
            "VALUES (?, ?, ?, ?, ?, 1)",
            [(r.ts, device_id, nickname, r.temperature, r.humidity) for r in rows],
        )
        added = conn.total_changes - before

    return ImportSummary(
        nickname=nickname,
        parsed=len(rows),
        added=added,
        first_ts=first_ts,
        last_ts=last_ts,
        overlap=len(diffs),
        mean_diff=mean_diff,
    )


def device_id_by_nickname(db_path: str, nickname: str) -> str | None:
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            "SELECT device_id FROM readings WHERE nickname = ? ORDER BY ts DESC LIMIT 1",
            (nickname,),
        ).fetchone()
    return row["device_id"] if row else None


def seed_done(db_path: str, name: str, sha256: str) -> bool:
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT sha256 FROM seed_log WHERE name = ?", (name,)).fetchone()
    return row is not None and row["sha256"] == sha256


def mark_seed_done(db_path: str, name: str, sha256: str) -> None:
    with closing(_connect(db_path)) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO seed_log (name, sha256) VALUES (?, ?)", (name, sha256))


def earliest_ts(db_path: str) -> int | None:
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT MIN(ts) AS first_ts FROM readings").fetchone()
    return row["first_ts"]


def choose_bucket(span_s: int, max_points: int = 800) -> int:
    """Zeitfenster (Sekunden) für die Mittelung, damit ein Diagramm höchstens
    etwa `max_points` Punkte pro Sensor bekommt. Mindestens 15 Minuten."""
    step = 900
    ideal = -(-max(span_s, 1) // max_points)  # aufrunden
    return max(step, -(-ideal // step) * step)


@dataclass(frozen=True)
class LatestReading:
    ts: int
    device_id: str
    nickname: str
    temperature: float
    humidity: int
    online: bool


def latest_readings(db_path: str) -> list[LatestReading]:
    """Jeweils der neueste Messwert pro Sensor."""
    sql = """
        SELECT r.ts, r.device_id, r.nickname, r.temperature, r.humidity, r.online
        FROM readings r
        JOIN (SELECT device_id, MAX(ts) AS max_ts FROM readings GROUP BY device_id) m
          ON r.device_id = m.device_id AND r.ts = m.max_ts
        ORDER BY r.nickname
    """
    with closing(_connect(db_path)) as conn:
        return [
            LatestReading(
                ts=row["ts"],
                device_id=row["device_id"],
                nickname=row["nickname"],
                temperature=row["temperature"],
                humidity=row["humidity"],
                online=bool(row["online"]),
            )
            for row in conn.execute(sql)
        ]


def history(db_path: str, since_ts: int, bucket_s: int | None = None) -> dict[str, dict]:
    """Verlauf seit `since_ts`, gruppiert nach Sensor.

    Mit `bucket_s` werden die Werte je Zeitfenster gemittelt (für lange Zeiträume).
    """
    result: dict[str, dict] = {}
    with closing(_connect(db_path)) as conn:
        if bucket_s:
            cursor = conn.execute(
                """
                SELECT (ts / :b) * :b AS ts, device_id, MAX(nickname) AS nickname,
                       AVG(temperature) AS temperature, AVG(humidity) AS humidity
                FROM readings WHERE ts >= :since
                GROUP BY device_id, (ts / :b) ORDER BY ts
                """,
                {"b": bucket_s, "since": since_ts},
            )
        else:
            cursor = conn.execute(
                """
                SELECT ts, device_id, nickname, temperature, humidity
                FROM readings WHERE ts >= ? ORDER BY ts
                """,
                (since_ts,),
            )
        for row in cursor:
            entry = result.setdefault(
                row["device_id"],
                {"nickname": row["nickname"], "points": []},
            )
            entry["points"].append(
                {
                    "ts": row["ts"],
                    "temperature": round(row["temperature"], 1),
                    "humidity": round(row["humidity"], 1),
                }
            )
    return result


# ---------------------------------------------------------------------------
# Einstellungen und Wetter

@dataclass(frozen=True)
class WeatherRow:
    ts: int
    temperature: float
    humidity: float | None
    dew_point: float | None
    precipitation: float | None
    wind: float | None
    cloud: float | None


def get_setting(db_path: str, key: str) -> str | None:
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(db_path: str, key: str, value: str) -> None:
    with closing(_connect(db_path)) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))


def insert_weather(db_path: str, rows: list[WeatherRow]) -> None:
    """Speichert Stundenwerte. Vorhandene Stunden werden ersetzt."""
    if not rows:
        return
    with closing(_connect(db_path)) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO weather "
            "(ts, temperature, humidity, dew_point, precipitation, wind, cloud) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (r.ts, r.temperature, r.humidity, r.dew_point, r.precipitation, r.wind, r.cloud)
                for r in rows
            ],
        )


def clear_weather(db_path: str) -> None:
    with closing(_connect(db_path)) as conn, conn:
        conn.execute("DELETE FROM weather")


def weather_rows(db_path: str, since_ts: int = 0) -> list[WeatherRow]:
    with closing(_connect(db_path)) as conn:
        return [
            WeatherRow(**dict(row))
            for row in conn.execute("SELECT * FROM weather WHERE ts >= ? ORDER BY ts", (since_ts,))
        ]


def latest_weather(db_path: str, max_ts: int) -> WeatherRow | None:
    """Die neueste Wetterstunde bis `max_ts` (Vorhersagestunden zählen nicht)."""
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT * FROM weather WHERE ts <= ? ORDER BY ts DESC LIMIT 1", (max_ts,)).fetchone()
    return WeatherRow(**dict(row)) if row else None


def weather_span(db_path: str) -> tuple[int, int, int] | None:
    """(erste Stunde, letzte Stunde, Anzahl) oder None, wenn noch keine Wetterdaten da sind."""
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT MIN(ts) AS a, MAX(ts) AS b, COUNT(*) AS n FROM weather").fetchone()
    return (row["a"], row["b"], row["n"]) if row["n"] else None


def hourly_readings(db_path: str) -> dict[str, dict]:
    """Alle Sensorwerte, je Stunde gemittelt: {device_id: {"nickname": …, "rows": [(ts, °C, %)]}}."""
    result: dict[str, dict] = {}
    with closing(_connect(db_path)) as conn:
        cursor = conn.execute(
            """
            SELECT (ts / 3600) * 3600 AS hour, device_id, MAX(nickname) AS nickname,
                   AVG(temperature) AS temperature, AVG(humidity) AS humidity
            FROM readings GROUP BY device_id, (ts / 3600) ORDER BY hour
            """
        )
        for row in cursor:
            entry = result.setdefault(row["device_id"], {"nickname": row["nickname"], "rows": []})
            entry["rows"].append((row["hour"], row["temperature"], row["humidity"]))
    return result
