"""SQLite-Speicher für die Sensorwerte."""

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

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
"""


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db_path)) as conn, conn:
        conn.executescript(SCHEMA)


def insert_readings(db_path: str, ts: int, readings: list[Reading]) -> None:
    if not readings:
        return
    rows = [
        (ts, r.device_id, r.nickname, r.temperature, r.humidity, int(r.online))
        for r in readings
    ]
    with closing(_connect(db_path)) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO readings "
            "(ts, device_id, nickname, temperature, humidity, online) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )


def insert_history(db_path: str, points: list[HistoryPoint]) -> None:
    """Speichert Verlaufswerte. Doppelte Zeitpunkte pro Sensor werden ersetzt,
    sodass sich überlappende Abfragen gefahrlos wiederholen lassen."""
    if not points:
        return
    rows = [
        (p.ts, p.device_id, p.nickname, p.temperature, p.humidity, int(p.online))
        for p in points
    ]
    with closing(_connect(db_path)) as conn, conn:
        conn.executemany(
            "INSERT OR REPLACE INTO readings "
            "(ts, device_id, nickname, temperature, humidity, online) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )


def prune(db_path: str, retention_days: int) -> None:
    cutoff = int(time.time()) - retention_days * 86400
    with closing(_connect(db_path)) as conn, conn:
        conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))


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


def history(db_path: str, since_ts: int) -> dict[str, dict]:
    """Verlauf seit `since_ts`, gruppiert nach Sensor."""
    sql = """
        SELECT ts, device_id, nickname, temperature, humidity
        FROM readings WHERE ts >= ? ORDER BY ts
    """
    result: dict[str, dict] = {}
    with closing(_connect(db_path)) as conn:
        for row in conn.execute(sql, (since_ts,)):
            entry = result.setdefault(
                row["device_id"],
                {"nickname": row["nickname"], "points": []},
            )
            entry["points"].append(
                {
                    "ts": row["ts"],
                    "temperature": row["temperature"],
                    "humidity": row["humidity"],
                }
            )
    return result
