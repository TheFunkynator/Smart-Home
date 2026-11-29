# Project notes for Claude

Room-climate dashboard for Tapo T310/T315 sensors (via H100 hub). FastAPI + SQLite + Chart.js.
User-facing docs are in German (README.md, ANLEITUNG_WINDOWS.md).

## How it runs
- On the user's always-on Windows PC: `start.bat` -> `run.py` (supervisor) -> `uvicorn app.main:app`.
- The PC auto-updates from this public GitHub branch (`claude/tapo-sensors-dashboard-09mvk8`) every 60 s,
  restarts itself on code changes (exit code 75) and the open web page reloads itself.
  So: push to that branch = deployed. Changes to `run.py`/`start.bat` need a manual restart by the user: avoid.
- Sensor values are polled from the hub every hour (hub keeps only 24 h of history).
- `seed/` holds Tapo-app CSV exports, mapped to sensor names (as named in the Tapo app) in `seed/sensors.json`.
  They are imported once per file checksum, never overwriting existing values.

## The user
- Not a programmer. Answer in German, simple words, short. No jargon.
- Wants minimal manual steps. Never ask them to paste passwords; credentials live only in `.env` on their PC.
- You cannot access their PC (Remote Control is not available). They send screenshots or text from the black window.

## Weather feature (`/analyse`)
- Goal of the user: show a landlord evidence for a thermal bridge at "feuchte Ecke oben" by relating humidity
  spikes to outdoor weather (Open-Meteo). Location is entered in the web page and stored only in the local
  DB (rounded to 0.01 deg). Never commit a location.
- `analysis.py` separates a cold corner (higher RH, same absolute humidity) from extra moisture (higher
  absolute humidity vs. the "Referenz" sensors). Keep wording as "hint, not proof".
- Open-Meteo's weather endpoints could not be called from the cloud sandbox (shared IP, HTTP 429), so the real
  response format was only tested with fixtures. Check the first real run on the user's PC.

## Design
- Apple/iOS look, requested by the user: shared `app/static/ios.css` (tokens, cards, segmented controls via
  `.range`) and `app/static/ios.js` (Chart.js defaults). Pages only add markup and chart code. Dark mode uses
  pure black like iOS. Chart text/grid use neutral greys so they stay readable under browser forced dark mode.
- `/api/version` hashes all files in `app/static/`, so CSS/JS changes reload open pages.

## Rules
- The repo is public: no secrets or personal data. Only the sensor CSVs in `seed/` were explicitly approved.
- Never touch `.env` or `data/` (apply_zip protects them). Keep all readings, no automatic deletion.
- Check before pushing: `python -m unittest discover -s tests -t .` and `python -m pyflakes app tests run.py`.
- For UI changes, render with Playwright at phone size (412 px) in dark and light mode.

## Open items
- Optional: Windows autostart (Aufgabenplanung), Tailscale for access away from home, temperature chart, alerts.
- Known data fact: no readings from 3 Sep to 15 Nov 2026 (hub offline); the chart shows this as a gap.

## Long conversations
When the conversation gets long, start a fresh session (create_session) with a short summary of the
current task and point it to this file.
