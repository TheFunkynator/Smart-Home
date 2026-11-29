"""Einlesen der CSV-Dateien, die die Tapo-App per E-Mail exportiert.

Aufbau einer Datei (Beispiel):

    2026/11/23 00:00:00 - 2026/11/30 00:00:00,Temperatur(℃),Abnormal,Luftfeuchtigkeit(%),Abnormal
    2026/11/23 00:15:00,19.6,*,71,*

Die Uhrzeiten sind Ortszeit. Der Sensorname steht nicht in der Datei, deshalb
wird der Sensor beim Import ausgewählt.
"""

import csv
import io
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DATE_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S")


class CsvImportError(ValueError):
    """Die Datei konnte nicht gelesen werden. Die Meldung ist für Anwender gedacht."""


@dataclass(frozen=True)
class ParsedRow:
    ts: int  # Unix-Zeit in Sekunden (UTC)
    temperature: float  # °C
    humidity: int  # %


def _parse_time(value: str, tz: ZoneInfo) -> int | None:
    value = value.strip()
    for fmt in DATE_FORMATS:
        try:
            return int(datetime.strptime(value, fmt).replace(tzinfo=tz).timestamp())
        except ValueError:
            continue
    return None


def parse_export(text: str, tz_name: str) -> list[ParsedRow]:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as err:
        raise CsvImportError(f"Unbekannte Zeitzone: {tz_name}") from err

    table = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not table:
        raise CsvImportError("Die Datei ist leer.")

    header = [cell.strip().lower() for cell in table[0]]
    temp_col = next((i for i, c in enumerate(header) if "temp" in c), 1)
    hum_col = next((i for i, c in enumerate(header) if "feucht" in c or "humid" in c), 3)
    fahrenheit = any(mark in header[temp_col] for mark in ("℉", "°f", "(f)"))

    rows: dict[int, ParsedRow] = {}
    for line in table[1:]:
        if len(line) <= max(temp_col, hum_col):
            continue
        ts = _parse_time(line[0], tz)
        if ts is None:
            continue
        try:
            temperature = float(line[temp_col].replace(",", "."))
            humidity = round(float(line[hum_col].replace(",", ".")))
        except ValueError:
            continue
        if fahrenheit:
            temperature = (temperature - 32) * 5 / 9
        rows[ts] = ParsedRow(ts=ts, temperature=round(temperature, 1), humidity=humidity)

    if not rows:
        raise CsvImportError(
            "In der Datei wurden keine Messwerte gefunden. "
            "Ist das die Exportdatei eines Sensors aus der Tapo-App?"
        )
    return sorted(rows.values(), key=lambda r: r.ts)
