# Smart Home – Raumklima-Dashboard

Ein kleines Dashboard, das die Luftfeuchtigkeit und Temperatur deiner
**Tapo-Sensoren T310 / T315** anzeigt. Die Werte werden lokal über den
**Tapo H100 Hub** ausgelesen, in einer SQLite-Datenbank gespeichert und im
Browser (auch auf dem Handy) als Karten und 24-Stunden-Diagramm dargestellt.

## Voraussetzungen

- Tapo **H100** Hub mit gekoppelten Sensoren **T310** oder **T315**
  (Sensoren, die nur per Bluetooth an einem anderen Gerät hängen, werden nicht unterstützt).
- Das **Tapo-Konto** (E-Mail + Passwort), mit dem der Hub in der Tapo-App eingerichtet wurde.
- Der Hub hat eine **feste IP-Adresse** (im Router eine DHCP-Reservierung anlegen).
- Python 3.10 oder neuer.

> Hinweis: Tapo bietet keine offizielle öffentliche API an. Der Zugriff erfolgt über
> die inoffizielle Bibliothek [`tapo`](https://pypi.org/project/tapo/). Sie kann sich bei
> Firmware-Updates von Tapo ändern.

## Einrichtung

```bash
git clone https://github.com/TheFunkynator/Smart-Home.git
cd Smart-Home
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# .env öffnen und TAPO_USERNAME, TAPO_PASSWORD und TAPO_HUB_IP eintragen
```

## Starten

**Unter Windows** einfach die Datei `start.bat` doppelklicken. Eine Schritt-für-Schritt-Anleitung
mit Autostart und Handy-Zugriff steht in [ANLEITUNG_WINDOWS.md](ANLEITUNG_WINDOWS.md).

**Auf anderen Systemen** (Terminal):

```bash
python run.py
set -a; source .env; set +a
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Danach im Browser `http://<IP-des-Rechners>:8000` öffnen. Auf dem Handy funktioniert
die Adresse im selben WLAN.

Die Abfrage läuft im Hintergrund alle `POLL_INTERVAL_S` Sekunden. Standard ist
3600, also einmal pro Stunde. Die Seite lädt sich selbst jede Minute neu, zeigt
dabei aber nur den zuletzt gespeicherten Stand.

## Konfiguration

| Variable         | Standard          | Bedeutung                                   |
|------------------|-------------------|---------------------------------------------|
| `TAPO_USERNAME`  | –                 | Tapo-Konto (E-Mail)                         |
| `TAPO_PASSWORD`  | –                 | Tapo-Konto (Passwort)                       |
| `TAPO_HUB_IP`    | –                 | Lokale IP des H100 Hubs                     |
| `POLL_INTERVAL_S`| `3600`            | Abfrageintervall in Sekunden (3600 = stündlich) |
| `DB_PATH`        | `data/readings.db`| Speicherort der SQLite-Datenbank            |
| `TIMEZONE`       | `Europe/Berlin`   | Zeitzone der Exportdateien aus der Tapo-App |

Die Namen der Sensoren kommen direkt aus der Tapo-App (Feld „Nickname“). Änderst du
dort einen Namen, übernimmt das Dashboard ihn bei der nächsten Abfrage.

## API

- `GET /api/sensors` – letzter Messwert pro Sensor (Temperatur, Feuchte, Online-Status, Alter)
- `GET /api/history?hours=24` – Verlauf der letzten Stunden, gruppiert nach Sensor. Bei langen
  Zeiträumen werden die Werte gemittelt, damit pro Sensor höchstens rund 800 Punkte kommen.
- `POST /api/import?device_id=…` – importiert eine CSV-Exportdatei der Tapo-App (Datei als Text im Body)

Alle Messwerte bleiben dauerhaft in der lokalen Datenbank, es wird nichts automatisch gelöscht.
Der Hub liefert selbst nur 24 Stunden Verlauf. Ältere Werte kommen aus der Datenbank, die jede
Stunde ergänzt wird, und aus dem Import.

## Ältere Werte aus der Tapo-App importieren

Die Tapo-App speichert den Verlauf der Sensoren länger (laut Tapo bis zu zwei Jahre, solange der
Hub online war) und kann ihn per E-Mail exportieren:

1. Tapo-App → Sensor öffnen → **Verlauf** → **Alle anzeigen** → Download-Symbol oben rechts.
2. E-Mail-Adresse eintragen, möglichst langen Zeitraum und das Intervall **15 Minuten** wählen.
3. Die Datei aus der E-Mail speichern. Das für jeden Sensor wiederholen.
4. Im Dashboard unten bei **„Ältere Werte aus der Tapo-App importieren“** den passenden Sensor und
   die Datei auswählen und auf **Importieren** klicken.

Schon vorhandene Zeitpunkte werden nicht überschrieben, eine Datei kann also gefahrlos mehrfach
importiert werden. Die Datei enthält keinen Sensornamen. Überschneidet sie sich mit bereits
gespeicherten Hub-Werten und weicht die Luftfeuchte im Mittel um mehr als 4 Prozentpunkte ab,
wird der Import abgelehnt, weil dann vermutlich der falsche Sensor gewählt wurde.

## Wetter und Auswertung

Die Seite `/analyse` („Wetter & Analyse“, Link auf der Startseite) hilft herauszufinden, ob die Feuchte an
einem Sensor mit dem Wetter draußen zusammenhängt, zum Beispiel bei einer Wärmebrücke an der Fassade.

- **Standort:** Dort den Ortsnamen eingeben (nicht die Adresse, Postleitzahlen findet die Ortssuche nicht zuverlässig). Der Ort wird auf 0,01 Grad
  (rund 1 km) gerundet nur in der lokalen Datenbank gespeichert, nie im Projekt. Ortssuche und Wetterdaten
  kommen von [Open-Meteo](https://open-meteo.com/) (kostenlos, ohne Schlüssel, CC BY 4.0).
- **Wetterdaten:** Stundenwerte für Temperatur, Luftfeuchte, Taupunkt, Regen, Wind und Bewölkung. Sie werden
  ab dem ersten Sensorwert geholt und alle 6 Stunden aufgefrischt.
- **Auswertung** (Tageswerte, Rangkorrelation): Zusammenhang der Ecke mit Außentemperatur, Regen und Wind;
  Vergleich kalter und nasser Tage; die stärksten Anstiege mit dem Wetter zu dem Zeitpunkt.
- **Vergleich mit den Referenz-Sensoren** (Sensoren mit „Referenz“ im Namen, sonst alle anderen): Eine kalte
  Stelle zeigt eine höhere relative Feuchte bei gleicher Wassermenge (Wärmebrücke). Kommt mehr Wasser hinzu,
  steigt die absolute Feuchte (g/m³) gegenüber den Referenzen (z. B. Feuchtigkeit von außen). Die Auswertung
  trennt beide Fälle. Anstiege werden nach dem Überschuss gegenüber den Referenzen sortiert.

Die Ergebnisse sind Hinweise, kein Beweis: Gemessen wird die Luft am Sensor, nicht die Wandoberfläche.

## Mitgelieferte Messwerte

Tapo-Exportdateien können auch fest im Projekt liegen, dann entfällt der Import von Hand: Im Ordner
`seed/` liegen die CSV-Dateien und eine Datei `sensors.json`, die jede Datei dem Namen eines Sensors
zuordnet, z. B. `{"feuchte-ecke-unten.csv": "feuchte Ecke unten"}`. Das Programm übernimmt jede
Datei beim ersten Abruf des Sensors einmalig (Prüfsumme). Vorhandene Werte werden nicht überschrieben,
und bei Verdacht auf einen falschen Sensor wird die Datei übersprungen. Der Sensor wird über den Namen
aus der Tapo-App gefunden. Wird er dort umbenannt, muss `sensors.json` angepasst werden.

## Aktualisieren (automatisch)

`start.bat` bzw. `python run.py` ist ein Aufpasser: Er holt die neueste Version von GitHub, startet
das Dashboard und hält es aktuell.

- Beim Start und danach jede Minute (`UPDATE_INTERVAL_S`, in Sekunden) wird nach einer neuen Version gesucht.
- Gibt es neuen Programmcode, startet sich das Dashboard selbst neu, ohne dass man etwas tun muss.
  Änderungen an der Webseite, an mitgelieferten Messwerten und an der Doku wirken ohne Neustart.
- Eine geöffnete Webseite erkennt die neue Version und lädt sich innerhalb von etwa 15 Sekunden
  von selbst neu.
- Neue Programmteile aus `requirements.txt` werden automatisch installiert.
- Stürzt das Dashboard ab, wartet der Aufpasser eine Minute, sucht nach einem Update und startet neu.
- Ohne Internet läuft die vorhandene Version weiter.

Nie angefasst werden `.env`, der Ordner `data` (Messwerte), `.venv` und `.bat`-Dateien. Ändert sich
`start.bat` oder `run.py` selbst, wird die neue Fassung erst nach einem Neustart von `start.bat` wirksam.

Voraussetzung ist, dass das Repository öffentlich ist **oder** in `.env` ein `UPDATE_TOKEN` mit
Leserecht steht. Mit `AUTO_UPDATE=0` in `.env` lässt sich das Update abschalten.

## Projektstruktur

```
app/
  config.py      Einstellungen aus Umgebungsvariablen
  sensors.py     Abfrage der T310/T315 über den H100 Hub
  storage.py     SQLite-Speicher (Schreiben, Abfragen, Import)
  importer.py    Einlesen der CSV-Exporte aus der Tapo-App
  weather.py     Wetterdaten und Ortssuche (Open-Meteo)
  analysis.py    Auswertung Sensor gegen Wetter und Referenzen
  seed.py        Einmalige Übernahme der mitgelieferten Messwerte (Ordner seed/)
  updater.py     Selbst-Aktualisierung beim Start
  main.py        FastAPI-App, Hintergrund-Abfrage, API-Routen
  static/        Dashboard (eine HTML-Datei, Chart.js von cdnjs)
tests/           Tests für Speicher und Import
```

## Tests

```bash
python -m unittest discover -s tests -t .
```

## Bekannte Grenzen

- **Status „offline“:** Der Hub aktualisiert den Online-Status batteriebetriebener
  Sensoren nur langsam. Ein entfernter Sensor kann noch längere Zeit als online gelten.
- **Verlauf:** Der Sensor speichert im Hub alle 15 Minuten einen Mittelwert, der Hub
  behält die letzten 24 Stunden. Die stündliche Abfrage holt alle diese Werte ab, es
  gehen also keine Zwischenwerte verloren, solange der Rechner mindestens einmal
  pro Tag läuft. Ist er länger aus, fehlt der Zeitraum, der über 24 Stunden zurückliegt.
- **Kein Login-Schutz:** Das Dashboard hat keine Anmeldung. Im Heimnetz betreiben, nicht
  direkt ins Internet freigeben.
- Die Zugangsdaten liegen in `.env` im Klartext. Die Datei ist per `.gitignore` vom Repo ausgeschlossen.
