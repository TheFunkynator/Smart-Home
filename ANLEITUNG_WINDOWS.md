# Anleitung: Dashboard auf dem Windows-PC einrichten

Diese Anleitung richtet das Programm einmal ein. Danach läuft es automatisch,
sobald du deinen PC einschaltest und dich anmeldest.

## Schritt 1: Python installieren (einmalig)

1. Öffne https://www.python.org/downloads/ und lade die neueste Version herunter.
2. Starte die Installation und setze **unten ein Häkchen bei „Add python.exe to PATH“**.
   Das ist wichtig.
3. Klicke auf „Install Now“.

## Schritt 2: Projekt herunterladen

1. Öffne https://github.com/TheFunkynator/Smart-Home (das Repository ist privat, du musst bei
   GitHub angemeldet sein) und wechsle oben links auf den Branch
   `claude/tapo-sensors-dashboard-09mvk8`.
2. Klicke auf den grünen Button **„Code“** und dann auf **„Download ZIP“**.
3. Entpacke die ZIP-Datei an einen festen Ort, z. B. `C:\Smart-Home`.

## Schritt 3: Deine Zugangsdaten eintragen

1. Öffne im Ordner `Smart-Home` die Datei `.env.example` mit dem Editor (Rechtsklick → Öffnen mit → Editor).
2. Speichere eine Kopie unter dem Namen **`.env`** (Menü Datei → Speichern unter, Dateiname `.env`).
3. Trage in `.env` deine Werte ein:
   - `TAPO_USERNAME`: deine Tapo-E-Mail-Adresse
   - `TAPO_PASSWORD`: dein Tapo-Passwort
   - `TAPO_HUB_IP`: die IP-Adresse deines H100 (Router → verbundene Geräte → „H100“ oder „Tapo“)
4. Speichern und schließen.

Hinweis: Die Datei `.env` enthält dein Passwort. Gib sie niemandem weiter.

## Schritt 4: Erster Start

1. Doppelklick auf **`start.bat`**.
2. Beim ersten Mal lädt das Programm benötigte Teile herunter. Das dauert ein bis zwei Minuten.
3. Windows fragt eventuell nach einer Firewall-Freigabe. Klicke auf **„Zugriff zulassen“** (Privatnetzwerk reicht).
4. Ein schwarzes Fenster bleibt offen. Das ist normal, es darf nicht geschlossen werden, solange das Dashboard laufen soll.
5. Öffne im Browser **http://localhost:8000**. Du solltest deine Sensoren sehen.

Erscheint eine Fehlermeldung im schwarzen Fenster, kopiere den Text und schick ihn mir.

## Schritt 5: Vom Handy aus öffnen (im WLAN zu Hause)

1. Finde die IP-Adresse deines PCs: Start → „cmd“ eingeben → im Fenster `ipconfig` eingeben → die Zeile „IPv4-Adresse“ notieren, z. B. `192.168.1.50`.
2. Öffne auf dem Handy im selben WLAN: **http://192.168.1.50:8000** (mit deiner Adresse).
3. Optional: Im Browser des Handys „Zum Startbildschirm hinzufügen“ wählen, dann liegt ein Symbol für das Dashboard auf dem Handy.

## Schritt 6: Automatischer Start nach dem Einschalten

1. Drücke `Windows-Taste`, tippe **„Aufgabenplanung“** und öffne sie.
2. Rechts auf **„Einfache Aufgabe erstellen“** klicken.
3. Name: `Raumklima-Dashboard`. Weiter.
4. Auslöser: **„Beim Anmelden“**. Weiter.
5. Aktion: **„Programm starten“**. Weiter.
6. Programm/Skript: Klicke auf „Durchsuchen“ und wähle `start.bat` im Ordner `Smart-Home`. Weiter, dann Fertig stellen.

Damit startet das Dashboard jedes Mal, wenn du dich am PC anmeldest.

**Wichtig:** Der PC darf nicht in den Ruhezustand gehen. Stelle unter
Einstellungen → System → Netzbetrieb und Energie → „Bildschirm und Energiesparen“
bei „Bei Netzbetrieb in den Energiesparmodus wechseln“ auf **„Nie“**.

## Häufige Probleme

- **„Python wurde nicht gefunden“:** Python neu installieren und das Häkchen bei „Add python.exe to PATH“ setzen.
- **Keine Sensoren sichtbar:** Prüfe `TAPO_HUB_IP` und die Zugangsdaten in `.env`. Der PC muss im selben Netz wie der Hub sein.
- **Handy kann nicht öffnen:** Firewall-Freigabe prüfen, und ob PC und Handy im selben WLAN sind.

## Programm aktualisieren

Das passiert von selbst, du musst nichts tun. Das Programm sucht beim Start und danach alle
15 Minuten nach einer neuen Version auf GitHub. Gibt es eine, startet es sich selbst neu, und eine
geöffnete Webseite lädt sich innerhalb von etwa 15 Sekunden von selbst neu.

Wichtig: Das schwarze Fenster darf nicht geschlossen werden, es enthält den Aufpasser. Nur wenn der
PC neu startet oder du das Fenster schließt, musst du `start.bat` wieder starten (mit dem Autostart
aus Schritt 6 passiert auch das von selbst).

Das funktioniert nur, wenn das GitHub-Repository öffentlich ist. Steht im schwarzen Fenster
„Update nicht möglich“, ist das Repository noch privat. Das Programm startet dann trotzdem
mit der vorhandenen Version.

## Ältere Werte importieren

Im Dashboard ganz unten gibt es den Bereich **„Ältere Werte aus der Tapo-App importieren“**.
Dort wählst du den Sensor und die Datei aus, die dir die Tapo-App per E-Mail geschickt hat
(Anleitung dazu steht direkt auf der Seite). Das funktioniert auch vom Handy aus.
