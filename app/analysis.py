"""Auswertung: Hängt die Luftfeuchte an einem Sensor mit dem Wetter draußen zusammen?

Warum absolute Feuchte? Die relative Luftfeuchte (%) steigt, sobald die Luft kälter wird, auch wenn
nicht mehr Wasser in der Luft ist. Eine kalte Stelle (z. B. Wärmebrücke) zeigt deshalb eine höhere
relative Feuchte als ein warmer Raum, bei gleicher absoluter Feuchte (g/m³). Kommt dagegen mehr
Wasser hinzu (z. B. Feuchtigkeit von außen), steigt auch die absolute Feuchte im Vergleich zu den
Referenz-Räumen. Die Auswertung trennt deshalb beide Fälle.

Alle Aussagen sind Hinweise, keine Beweise.
"""

import math
from datetime import date, datetime, timedelta
from statistics import StatisticsError, correlation, fmean
from zoneinfo import ZoneInfo

from app.storage import WeatherRow

MIN_HOURS_PER_DAY = 12
MIN_DAYS_FOR_STATS = 14
SPIKE_WINDOW_H = 12
MIN_SPIKE_RISE = 6.0


# ---------------------------------------------------------------------------
# Physik

def _saturation_pressure(t: float) -> float:
    """Sättigungsdampfdruck in hPa (Magnus-Formel)."""
    return 6.112 * math.exp(17.62 * t / (243.12 + t))


def abs_humidity(t: float, rh: float) -> float:
    """Absolute Feuchte in g/m³ aus Temperatur (°C) und relativer Feuchte (%)."""
    return 216.7 * (rh / 100 * _saturation_pressure(t)) / (273.15 + t)


# ---------------------------------------------------------------------------
# Statistik

def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Rangkorrelation (-1 bis 1). Robust gegen Ausreißer und Regen-Tage mit 0 mm."""
    if len(xs) < 3:
        return None
    try:
        return correlation(_ranks(xs), _ranks(ys))
    except StatisticsError:
        return None  # ein Wert ist konstant


def _strength(r: float) -> str:
    a = abs(r)
    if a < 0.2:
        return "kein erkennbarer"
    if a < 0.4:
        return "schwacher"
    if a < 0.6:
        return "mittlerer"
    if a < 0.8:
        return "starker"
    return "sehr starker"


def _mean(values: list[float | None]) -> float | None:
    clean = [v for v in values if v is not None]
    return fmean(clean) if clean else None


def _r(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


# ---------------------------------------------------------------------------
# Auswertung

def is_reference(nickname: str) -> bool:
    return "referenz" in nickname.lower()


def build_report(
    readings: dict[str, dict],
    weather: list[WeatherRow],
    target_id: str,
    tz_name: str = "Europe/Berlin",
) -> dict:
    """readings: {device_id: {"nickname": …, "rows": [(ts, °C, %)]}} (Stundenmittel)."""
    if target_id not in readings:
        raise KeyError(target_id)
    tz = ZoneInfo(tz_name)
    day_of = lambda ts: datetime.fromtimestamp(ts, tz).date()  # noqa: E731

    target = readings[target_id]
    others = {k: v for k, v in readings.items() if k != target_id}
    reference_ids = [k for k, v in others.items() if is_reference(v["nickname"])] or list(others)
    wx = {row.ts: row for row in weather}

    tgt = {ts: (t, rh) for ts, t, rh in target["rows"]}
    ref: dict[int, tuple[float, float, float]] = {}  # ts -> (°C, %, g/m³), Mittel der Referenzen
    collected: dict[int, list[tuple[float, float]]] = {}
    for rid in reference_ids:
        for ts, t, rh in others[rid]["rows"]:
            collected.setdefault(ts, []).append((t, rh))
    for ts, vals in collected.items():
        ref[ts] = (
            fmean(v[0] for v in vals),
            fmean(v[1] for v in vals),
            fmean(abs_humidity(*v) for v in vals),
        )

    # --- Wetter je Tag (Ortszeit)
    wday: dict[date, dict[str, list[float]]] = {}
    for row in weather:
        d = wday.setdefault(day_of(row.ts), {"t": [], "ah": [], "rain": [], "wind": [], "rh": []})
        d["t"].append(row.temperature)
        if row.humidity is not None:
            d["rh"].append(row.humidity)
            d["ah"].append(abs_humidity(row.temperature, row.humidity))
        if row.precipitation is not None:
            d["rain"].append(row.precipitation)
        if row.wind is not None:
            d["wind"].append(row.wind)

    def rain_of(day: date) -> float | None:
        values = wday.get(day, {}).get("rain", [])
        return sum(values) if len(values) >= 20 else None  # fast ganzer Tag nötig

    # --- Sensor je Tag
    sensor_days: dict[date, dict[str, list[float]]] = {}
    for ts, (t, rh) in tgt.items():
        d = sensor_days.setdefault(day_of(ts), {"rh": [], "t": [], "ah": [], "dt": [], "dah": [], "refrh": []})
        d["rh"].append(rh)
        d["t"].append(t)
        d["ah"].append(abs_humidity(t, rh))
        if ts in ref:
            d["dt"].append(t - ref[ts][0])
            d["dah"].append(abs_humidity(t, rh) - ref[ts][2])
            d["refrh"].append(ref[ts][1])

    daily = []
    for day in sorted(set(wday) | set(sensor_days)):
        s, w = sensor_days.get(day), wday.get(day)
        have_s = s is not None and len(s["rh"]) >= MIN_HOURS_PER_DAY
        have_w = w is not None and len(w["t"]) >= MIN_HOURS_PER_DAY
        r3 = [rain_of(day - timedelta(days=i)) for i in range(3)]
        daily.append(
            {
                "date": day.isoformat(),
                "rh_mean": _r(fmean(s["rh"])) if have_s else None,
                "rh_max": _r(max(s["rh"])) if have_s else None,
                "t_in": _r(fmean(s["t"])) if have_s else None,
                "ah_in": _r(fmean(s["ah"]), 2) if have_s else None,
                "ref_rh": _r(_mean(s["refrh"])) if have_s and len(s["refrh"]) >= MIN_HOURS_PER_DAY else None,
                "d_t": _r(_mean(s["dt"]), 2) if have_s and len(s["dt"]) >= MIN_HOURS_PER_DAY else None,
                "d_ah": _r(_mean(s["dah"]), 2) if have_s and len(s["dah"]) >= MIN_HOURS_PER_DAY else None,
                "out_t": _r(fmean(w["t"])) if have_w else None,
                "out_ah": _r(_mean(w["ah"]), 2) if have_w else None,
                "rain": _r(rain_of(day)),
                "rain_3d": _r(sum(r3)) if all(v is not None for v in r3) else None,
                "wind": _r(_mean(w["wind"])) if have_w else None,
            }
        )
    joint = [d for d in daily if d["rh_mean"] is not None and d["out_t"] is not None]

    report: dict = {
        "target": target["nickname"],
        "references": [others[i]["nickname"] for i in reference_ids],
        "days_with_data": len(joint),
        "weather_hours": len(weather),
        "period": {"from": joint[0]["date"], "to": joint[-1]["date"]} if joint else None,
        "daily": daily,
        "correlations": [],
        "bins": [],
        "events": [],
        "notes": [],
        "summary": None,
        "rain_chart": None,
    }
    if not weather:
        report["notes"].append("Es liegen noch keine Wetterdaten vor.")
        return report
    if len(joint) < MIN_DAYS_FOR_STATS:
        report["notes"].append(
            f"Erst {len(joint)} Tage mit Sensor- und Wetterdaten. Aussagekräftig wird es ab etwa {MIN_DAYS_FOR_STATS} Tagen."
        )
    else:
        report["correlations"] = _correlations(joint, bool(reference_ids))
        report["bins"] = _bins(joint)
        report["summary"] = _summary(report["correlations"], report["bins"])
        report["rain_chart"] = _rain_chart(joint)

    report["events"], report["event_summary"] = _events(tgt, ref, wx, daily, day_of)
    if not reference_ids:
        report["notes"].append("Es gibt keine Referenz-Sensoren, deshalb fehlt der Vergleich der Ecke mit anderen Räumen.")
    return report


def _correlations(joint: list[dict], has_reference: bool) -> list[dict]:
    specs = [
        # (id, Titel, Zielgröße, Einflussgröße, Satz bei r > 0, Satz bei r < 0)
        ("out_t", "Außentemperatur", "rh_mean", "out_t",
         "Je wärmer es draußen ist, desto feuchter ist die Ecke.",
         "Je kälter es draußen ist, desto feuchter ist die Ecke."),
        ("out_ah", "Feuchtigkeit der Außenluft", "rh_mean", "out_ah",
         "Je mehr Wasser in der Außenluft ist, desto feuchter ist die Ecke.",
         "Je trockener die Außenluft, desto feuchter ist die Ecke."),
        ("rain", "Regen am selben Tag", "rh_mean", "rain",
         "An Regentagen ist die Ecke feuchter.",
         "An Regentagen ist die Ecke trockener."),
        ("rain_3d", "Regen der letzten drei Tage", "rh_mean", "rain_3d",
         "Nach mehreren Regentagen ist die Ecke feuchter.",
         "Nach mehreren Regentagen ist die Ecke trockener."),
        ("wind", "Wind", "rh_mean", "wind",
         "Bei viel Wind ist die Ecke feuchter.",
         "Bei viel Wind ist die Ecke trockener."),
    ]
    if has_reference:
        specs += [
            ("dt_out_t", "Temperaturunterschied Ecke zu Referenz, je nach Außentemperatur", "d_t", "out_t",
             "Je kälter es draußen ist, desto kälter ist die Ecke im Vergleich zu den Referenz-Räumen (passt zu einer Wärmebrücke).",
             "Je kälter es draußen ist, desto wärmer ist die Ecke im Vergleich zu den Referenz-Räumen."),
            ("dah_out_t", "Mehr Wasser in der Ecke als in den Referenz-Räumen, je nach Außentemperatur", "d_ah", "out_t",
             "Je wärmer es draußen ist, desto mehr Wasser ist in der Ecke im Vergleich zu den Referenz-Räumen.",
             "Je kälter es draußen ist, desto mehr Wasser ist in der Ecke im Vergleich zu den Referenz-Räumen."),
            ("dah_rain_3d", "Mehr Wasser in der Ecke als in den Referenz-Räumen, je nach Regen (3 Tage)", "d_ah", "rain_3d",
             "Nach Regentagen ist in der Ecke mehr Wasser als in den Referenz-Räumen (kann auf Feuchtigkeit von außen hindeuten).",
             "Nach Regentagen ist in der Ecke weniger Wasser als in den Referenz-Räumen."),
        ]
    result = []
    for key, title, y_key, x_key, up, down in specs:
        pairs = [(d[x_key], d[y_key]) for d in joint if d[x_key] is not None and d[y_key] is not None]
        if len(pairs) < MIN_DAYS_FOR_STATS:
            continue
        r = spearman([p[0] for p in pairs], [p[1] for p in pairs])
        if r is None:
            continue
        strength = _strength(r)
        text = "Kein erkennbarer Zusammenhang." if strength == "kein erkennbarer" else f"{strength.capitalize()} Zusammenhang: {up if r > 0 else down}"
        result.append({"id": key, "label": title, "r": round(r, 2), "n": len(pairs), "strength": strength, "text": text})
    return result


def _de(value: float | None, digits: int = 0) -> str:
    return "–" if value is None else f"{value:.{digits}f}".replace(".", ",")


STRONG = 0.4  # ab dieser Rangkorrelation gilt ein Zusammenhang als deutlich


def _summary(correlations: list[dict], bins: list[dict]) -> dict | None:
    """Kurzfazit: Hängt die Feuchte der Ecke mit Kälte, mit Regen, mit beidem oder mit keinem von beiden zusammen?"""
    r = {c["id"]: c["r"] for c in correlations}
    if "out_t" not in r:
        return None
    cold = r["out_t"] <= -STRONG
    rain = max(r.get("rain_3d", 0), r.get("dah_rain_3d", 0)) >= STRONG
    cold_confirmed = r.get("dt_out_t", 0) >= STRONG  # Ecke ist bei Kälte relativ kälter als die Referenz
    extra_water = r.get("dah_out_t", 0) <= -STRONG  # bei Kälte kommt mehr Wasser hinzu

    if cold and not rain:
        verdict = "Die Ecke ist an kalten Tagen deutlich feuchter. Das passt zu Auskühlung (eine Wärmebrücke ist möglich)."
        if cold_confirmed:
            verdict += " Der Vergleich mit den Referenz-Räumen bestätigt das: Bei Kälte ist die Ecke relativ kälter."
        if extra_water:
            verdict += " Zusätzlich kommt bei Kälte mehr Wasser in die Ecke."
        kind = "cold"
    elif rain and not cold:
        verdict = "Die Ecke ist nach Regen deutlich feuchter. Das passt eher zu Feuchtigkeit von außen als zu Auskühlung."
        kind = "rain"
    elif rain and cold:
        verdict = "Sowohl Kälte als auch Regen hängen mit der Feuchte der Ecke zusammen. Beides kann eine Rolle spielen."
        kind = "both"
    else:
        verdict = "Weder mit der Außentemperatur noch mit Regen ist ein klarer Zusammenhang erkennbar."
        kind = "none"

    by = {b["label"]: b for b in bins}
    facts = []
    cold_bin = by.get("Kalte Tage") or by.get("Kühle Tage")
    mild_bin = by.get("Milde Tage")
    if cold_bin and mild_bin:
        facts.append(
            f"{cold_bin['label']} ({cold_bin['rule'].replace('Außen', 'draußen')}): Ecke {_de(cold_bin['rh_mean'])} %"
            + (f", Referenz {_de(cold_bin['ref_rh'])} %" if cold_bin["ref_rh"] is not None else "")
            + f". Milde Tage: Ecke {_de(mild_bin['rh_mean'])} %"
            + (f", Referenz {_de(mild_bin['ref_rh'])} %." if mild_bin["ref_rh"] is not None else ".")
        )
        if cold_bin["d_t"] is not None and mild_bin["d_t"] is not None:
            facts.append(
                f"Die Ecke ist bei Kälte im Schnitt {_de(abs(cold_bin['d_t']), 1)} °C "
                f"{'kälter' if cold_bin['d_t'] < 0 else 'wärmer'} als die Referenz "
                f"(an milden Tagen {_de(abs(mild_bin['d_t']), 1)} °C {'kälter' if mild_bin['d_t'] < 0 else 'wärmer'})."
            )
    wet, dry = by.get("Nasse Tage"), by.get("Trockene Tage")
    if wet and dry:
        facts.append(f"Nach viel Regen: Ecke {_de(wet['rh_mean'])} %, an trockenen Tagen {_de(dry['rh_mean'])} %.")
    return {"kind": kind, "verdict": verdict, "facts": facts}


RAIN_STEPS = {
    # Regen am selben Tag (mm)
    "daily": ("rain", [
        ("trocken", "unter 0,2 mm", lambda v: v < 0.2),
        ("leicht", "0,2 bis 3 mm", lambda v: 0.2 <= v < 3),
        ("mäßig", "3 bis 10 mm", lambda v: 3 <= v < 10),
        ("stark", "ab 10 mm", lambda v: v >= 10),
    ]),
    # Regen der letzten drei Tage (mm)
    "three_day": ("rain_3d", [
        ("trocken", "unter 1 mm", lambda v: v < 1),
        ("leicht", "1 bis 5 mm", lambda v: 1 <= v < 5),
        ("nass", "5 bis 15 mm", lambda v: 5 <= v < 15),
        ("sehr nass", "ab 15 mm", lambda v: v >= 15),
    ]),
}
MIN_DAYS_PER_CATEGORY = 3


def _rain_caption(cats: list[dict]) -> str | None:
    """Ein Satz zum Vergleich der trockensten mit der nassesten Gruppe (mindestens 3 Tage je Gruppe)."""
    solid = [c for c in cats if c["days"] >= MIN_DAYS_PER_CATEGORY]
    if len(solid) < 2:
        return None
    dry, wet = solid[0], solid[-1]
    d_corner = wet["rh_mean"] - dry["rh_mean"]
    d_ref = wet["ref_rh"] - dry["ref_rh"] if wet["ref_rh"] is not None and dry["ref_rh"] is not None else None
    base = f"Bei „{wet['label']}“ ({wet['rule']}) im Vergleich zu „{dry['label']}“ ({dry['rule']})"
    corner = f"Ecke {_de(dry['rh_mean'])} % → {_de(wet['rh_mean'])} %"
    ref = f", Referenz {_de(dry['ref_rh'])} % → {_de(wet['ref_rh'])} %" if d_ref is not None else ""
    if abs(d_corner) < 3:
        return f"{base}: kein erkennbarer Unterschied ({corner}{ref})."
    if d_corner < 0:
        return f"{base} war die Ecke sogar trockener ({corner}{ref}). Regen allein erklärt die Feuchte der Ecke also nicht."
    if d_ref is None or d_corner - d_ref >= 3:
        return (
            f"{base} war die Ecke deutlich feuchter ({corner}{ref}). "
            "Die Referenz-Räume reagieren weniger auf Regen. Das spricht dafür, dass Regen die Ecke zusätzlich beeinflusst."
        )
    return (
        f"{base} sind alle Räume feuchter ({corner}{ref}). "
        "Das ist normal und kein Sonderfall der Ecke."
    )


def _rain_chart(joint: list[dict]) -> dict:
    """Feuchte der Ecke und der Referenz, nach Regenmenge gruppiert (Regen am Tag / in 3 Tagen)."""
    result = {}
    for name, (key, steps) in RAIN_STEPS.items():
        cats = []
        for label, rule, cond in steps:
            days = [d for d in joint if d[key] is not None and cond(d[key])]
            if not days:
                continue
            cats.append(
                {
                    "label": label,
                    "rule": rule,
                    "days": len(days),
                    "rh_mean": _r(_mean([d["rh_mean"] for d in days])),
                    "ref_rh": _r(_mean([d["ref_rh"] for d in days])),
                }
            )
        result[name] = {"categories": cats, "caption": _rain_caption(cats)}
    return result


def _bins(joint: list[dict]) -> list[dict]:
    """Mittelwerte für kalte/milde Tage und für trockene/nasse Tage."""
    groups = [
        ("Kalte Tage", "Außen unter 5 °C", lambda d: d["out_t"] is not None and d["out_t"] < 5),
        ("Kühle Tage", "Außen 5 bis 12 °C", lambda d: d["out_t"] is not None and 5 <= d["out_t"] < 12),
        ("Milde Tage", "Außen ab 12 °C", lambda d: d["out_t"] is not None and d["out_t"] >= 12),
        ("Trockene Tage", "kein Regen in 3 Tagen", lambda d: d["rain_3d"] is not None and d["rain_3d"] < 1),
        ("Nasse Tage", "über 10 mm in 3 Tagen", lambda d: d["rain_3d"] is not None and d["rain_3d"] > 10),
    ]
    bins = []
    for label, rule, cond in groups:
        days = [d for d in joint if cond(d)]
        if not days:
            continue
        bins.append(
            {
                "label": label,
                "rule": rule,
                "days": len(days),
                "rh_mean": _r(_mean([d["rh_mean"] for d in days])),
                "ref_rh": _r(_mean([d["ref_rh"] for d in days])),
                "d_t": _r(_mean([d["d_t"] for d in days])),
                "d_ah": _r(_mean([d["d_ah"] for d in days]), 2),
                "out_t": _r(_mean([d["out_t"] for d in days])),
                "rain": _r(_mean([d["rain"] for d in days])),
            }
        )
    return bins


def _events(tgt, ref, wx, daily, day_of) -> tuple[list[dict], dict | None]:
    """Stärkste Anstiege der Luftfeuchte gegenüber dem Tiefstwert der letzten 12 Stunden.

    Steigen alle Räume gleichzeitig (Tagesgang, Duschen, Wetter), sagt das nichts über die Ecke.
    Deshalb zählt der Überschuss: Anstieg der Ecke minus Anstieg der Referenz-Räume.
    """
    hours = sorted(tgt)

    def ref_rise_at(ts: int) -> float | None:
        window = [ref[h][1] for h in range(ts - SPIKE_WINDOW_H * 3600, ts + 1, 3600) if h in ref]
        return ref[ts][1] - min(window) if ts in ref and len(window) >= 4 else None

    candidates = []  # (Überschuss, Anstieg, ts, Tiefstwert, Anstieg der Referenz)
    for i, ts in enumerate(hours):
        window = [tgt[h][1] for h in hours[max(0, i - SPIKE_WINDOW_H) : i] if ts - h <= SPIKE_WINDOW_H * 3600]
        if len(window) < 6:
            continue
        rise = tgt[ts][1] - min(window)
        if rise >= MIN_SPIKE_RISE:
            rr = ref_rise_at(ts)
            candidates.append((rise - (rr or 0.0), rise, ts, min(window), rr))
    candidates.sort(reverse=True)

    chosen = []
    for cand in candidates:
        if all(abs(cand[2] - c[2]) > SPIKE_WINDOW_H * 3600 for c in chosen):
            chosen.append(cand)
        if len(chosen) == 10:
            break
    chosen.sort(key=lambda c: c[2])

    def weather_at(ts: int) -> WeatherRow | None:
        return wx.get(ts // 3600 * 3600)

    events = []
    for excess, rise, ts, low, rr in chosen:
        w = weather_at(ts)
        w_before = weather_at(ts - SPIKE_WINDOW_H * 3600)
        rain6 = [weather_at(ts - h * 3600) for h in range(0, 6)]
        rain24 = [weather_at(ts - h * 3600) for h in range(0, 24)]
        events.append(
            {
                "ts": ts,
                "date": day_of(ts).isoformat(),
                "rh_before": _r(low),
                "rh_peak": _r(tgt[ts][1]),
                "rise": _r(rise),
                "ref_rise": _r(rr),
                "excess": _r(excess),
                "t_in": _r(tgt[ts][0]),
                "out_t": _r(w.temperature) if w else None,
                "out_t_change": _r(w.temperature - w_before.temperature) if w and w_before else None,
                "out_rh": _r(w.humidity, 0) if w and w.humidity is not None else None,
                "rain_6h": _r(sum(x.precipitation or 0 for x in rain6 if x)) if any(rain6) else None,
                "rain_24h": _r(sum(x.precipitation or 0 for x in rain24 if x)) if any(rain24) else None,
                "wind": _r(w.wind) if w else None,
            }
        )

    summary = None
    event_days = {e["date"] for e in events}
    in_events = [d for d in daily if d["date"] in event_days and d["out_t"] is not None]
    others = [d for d in daily if d["date"] not in event_days and d["out_t"] is not None]
    if len(in_events) >= 3 and len(others) >= 3:
        summary = {
            "event_days": len(in_events),
            "other_days": len(others),
            "out_t_events": _r(_mean([d["out_t"] for d in in_events])),
            "out_t_others": _r(_mean([d["out_t"] for d in others])),
            "rain_events": _r(_mean([d["rain"] for d in in_events])),
            "rain_others": _r(_mean([d["rain"] for d in others])),
            "rain_3d_events": _r(_mean([d["rain_3d"] for d in in_events])),
            "rain_3d_others": _r(_mean([d["rain_3d"] for d in others])),
        }
    return events, summary
