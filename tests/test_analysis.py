import math
import random
import unittest
from datetime import datetime, timedelta, timezone

from app import analysis
from app.storage import WeatherRow

START = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
DAYS = 60


def make_data(cold_effect: float = 0.0, rain_effect: float = 0.0, seed: int = 1, spike_day: int | None = None):
    """Außenwetter und drei Sensoren für DAYS Tage.

    Die Ecke wird feuchter, wenn es draußen kälter ist (cold_effect) oder viel geregnet hat
    (rain_effect). Die Referenz bleibt davon unberührt.
    """
    rnd = random.Random(seed)
    weather, corner, refs = [], [], []
    day_out_t, day_rain = [], []
    for d in range(DAYS):
        day_out_t.append(8 + 7 * math.sin(d / 9) + rnd.uniform(-1.5, 1.5))
        day_rain.append(rnd.choice([0, 0, 0, 0.5, 4, 12]))
    for d in range(DAYS):
        for h in range(24):
            ts = START + d * 86400 + h * 3600
            out_t = day_out_t[d] + 2 * math.sin((h - 9) / 24 * 6.28)
            weather.append(WeatherRow(ts, out_t, 80.0, out_t - 3, day_rain[d] / 24, 10 + (d % 5), 50))
            rain3 = sum(day_rain[max(0, d - 2) : d + 1])
            rh = 55 - cold_effect * (day_out_t[d] - 8) + rain_effect * rain3 + rnd.uniform(-1, 1)
            if spike_day is not None and d == spike_day and 10 <= h <= 14:
                rh += 15
            corner.append((ts, 19.0, rh))
            refs.append((ts, 21.0, 45 + rnd.uniform(-1, 1)))
    readings = {
        "c": {"nickname": "feuchte Ecke oben", "rows": corner},
        "r": {"nickname": "Referenz Schlafzimmer", "rows": refs},
    }
    return readings, weather


def make_scenario(kind: str, seed: int = 3):
    """Zwei klar unterscheidbare Ursachen für eine feuchte Ecke (Referenz: 21 °C, 8 g/m³)."""
    rnd = random.Random(seed)
    weather, corner, refs = [], [], []
    day_out_t = [8 + 7 * math.sin(d / 9) + rnd.uniform(-1.5, 1.5) for d in range(DAYS)]
    day_rain = [rnd.choice([0, 0, 0, 0.5, 4, 12]) for _ in range(DAYS)]

    def rh_from_ah(t: float, ah: float) -> float:
        return ah * (273.15 + t) / (216.7 * analysis._saturation_pressure(t)) * 100

    for d in range(DAYS):
        rain3 = sum(day_rain[max(0, d - 2) : d + 1])
        for h in range(24):
            ts = START + d * 86400 + h * 3600
            out_t = day_out_t[d] + 2 * math.sin((h - 9) / 24 * 6.28)
            weather.append(WeatherRow(ts, out_t, 80.0, out_t - 3, day_rain[d] / 24, 10, 50))
            ref_ah = 8 + rnd.uniform(-0.1, 0.1)
            refs.append((ts, 21.0, rh_from_ah(21.0, ref_ah)))
            if kind == "thermal_bridge":
                t_c, ah_c = 16 + 0.4 * day_out_t[d] + rnd.uniform(-0.1, 0.1), ref_ah  # gleich viel Wasser
            else:  # "intrusion"
                t_c, ah_c = 19.0 + rnd.uniform(-0.1, 0.1), ref_ah + 0.12 * rain3  # nach Regen mehr Wasser
            corner.append((ts, t_c, rh_from_ah(t_c, ah_c)))
    readings = {
        "c": {"nickname": "feuchte Ecke oben", "rows": corner},
        "r": {"nickname": "Referenz Schlafzimmer", "rows": refs},
    }
    return readings, weather


class PhysicsTest(unittest.TestCase):
    def test_absolute_humidity_reference_value(self) -> None:
        self.assertAlmostEqual(analysis.abs_humidity(20, 50), 8.64, places=1)
        self.assertAlmostEqual(analysis.abs_humidity(0, 100), 4.85, places=1)

    def test_colder_air_with_same_water_has_higher_rh(self) -> None:
        ah = analysis.abs_humidity(21, 45)
        # gleiche Wassermenge bei 19 °C: relative Feuchte steigt
        rh_cold = next(rh for rh in range(30, 80) if analysis.abs_humidity(19, rh) >= ah)
        self.assertGreater(rh_cold, 45)


class StatsTest(unittest.TestCase):
    def test_spearman_known_cases(self) -> None:
        self.assertAlmostEqual(analysis.spearman([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]), 1.0)
        self.assertAlmostEqual(analysis.spearman([1, 2, 3, 4, 5], [10, 8, 6, 4, 2]), -1.0)
        self.assertIsNone(analysis.spearman([1, 2, 3], [5, 5, 5]))  # konstant
        self.assertIsNone(analysis.spearman([1, 2], [1, 2]))  # zu wenig

    def test_ties_get_average_ranks(self) -> None:
        self.assertEqual(analysis._ranks([10, 20, 20, 30]), [1.0, 2.5, 2.5, 4.0])


class ReportTest(unittest.TestCase):
    def corr(self, report: dict, key: str) -> dict | None:
        return next((c for c in report["correlations"] if c["id"] == key), None)

    def test_cold_driven_corner_is_detected(self) -> None:
        readings, weather = make_data(cold_effect=1.2)
        report = analysis.build_report(readings, weather, "c", "UTC")
        c = self.corr(report, "out_t")
        self.assertLess(c["r"], -0.7)
        self.assertIn("kälter", c["text"])
        self.assertEqual(report["references"], ["Referenz Schlafzimmer"])
        self.assertGreater(report["days_with_data"], 50)

    def test_rain_driven_corner_is_detected(self) -> None:
        readings, weather = make_data(rain_effect=0.6)
        report = analysis.build_report(readings, weather, "c", "UTC")
        self.assertGreater(self.corr(report, "rain_3d")["r"], 0.6)

    def test_no_relation_is_reported_as_such(self) -> None:
        readings, weather = make_data()
        c = self.corr(analysis.build_report(readings, weather, "c", "UTC"), "out_t")
        self.assertLess(abs(c["r"]), 0.3)
        if c["strength"] == "kein erkennbarer":
            self.assertEqual(c["text"], "Kein erkennbarer Zusammenhang.")

    def test_bins_show_corner_wetter_on_cold_days(self) -> None:
        readings, weather = make_data(cold_effect=1.2)
        report = analysis.build_report(readings, weather, "c", "UTC")
        by = {b["label"].split(" (")[0]: b for b in report["bins"]}
        self.assertGreater(by["Kalte Tage"]["rh_mean"], by["Milde Tage"]["rh_mean"] + 5)
        # Referenz bleibt gleich, die Ecke ist kälter als die Referenz
        self.assertAlmostEqual(by["Kalte Tage"]["d_t"], -2.0, places=1)

    def test_spike_is_found_with_weather_context(self) -> None:
        readings, weather = make_data(spike_day=30)
        report = analysis.build_report(readings, weather, "c", "UTC")
        spike_date = (datetime.fromtimestamp(START, timezone.utc) + timedelta(days=30)).date().isoformat()
        top = max(report["events"], key=lambda e: e["rise"])
        self.assertEqual(top["date"], spike_date)
        self.assertGreater(top["rise"], 12)
        self.assertIsNotNone(top["out_t"])
        self.assertIsNotNone(top["rain_24h"])
        self.assertLess(top["ref_rise"], 5)  # die Referenz hat nicht mit ausgeschlagen

    def test_pure_thermal_bridge_is_cold_effect_not_extra_water(self) -> None:
        """Ecke wird bei Kälte kälter, enthält aber genauso viel Wasser wie die Referenz."""
        readings, weather = make_scenario("thermal_bridge")
        report = analysis.build_report(readings, weather, "c", "UTC")
        self.assertGreater(self.corr(report, "dt_out_t")["r"], 0.7)  # kälter draußen -> Ecke relativ kälter
        self.assertLess(self.corr(report, "out_t")["r"], -0.5)  # und relativ feuchter
        weak = self.corr(report, "dah_out_t")
        self.assertTrue(weak is None or abs(weak["r"]) < 0.4)  # aber nicht mehr Wasser
        by = {b["label"].split(" (")[0]: b for b in report["bins"]}
        self.assertLess(abs(by["Kalte Tage"]["d_ah"]), 0.3)

    def test_moisture_intrusion_shows_as_extra_water_after_rain(self) -> None:
        """Ecke ist konstant etwas kälter, bekommt aber nach Regen mehr Wasser."""
        readings, weather = make_scenario("intrusion")
        report = analysis.build_report(readings, weather, "c", "UTC")
        self.assertGreater(self.corr(report, "dah_rain_3d")["r"], 0.6)
        weak = self.corr(report, "dt_out_t")
        self.assertTrue(weak is None or abs(weak["r"]) < 0.4)

    def test_corner_only_spike_ranks_above_common_rise(self) -> None:
        readings, weather = make_data(spike_day=30)
        # Am Tag 40 steigen Ecke UND Referenz gleich stark (z. B. Duschen, Wetter)
        lo, hi = START + 40 * 86400 + 10 * 3600, START + 40 * 86400 + 14 * 3600
        for key in ("c", "r"):
            readings[key]["rows"] = [(ts, tc, rh + (20 if lo <= ts <= hi else 0)) for ts, tc, rh in readings[key]["rows"]]
        report = analysis.build_report(readings, weather, "c", "UTC")
        by_date = {e["date"]: e for e in report["events"]}
        day = lambda n: (datetime.fromtimestamp(START, timezone.utc) + timedelta(days=n)).date().isoformat()  # noqa: E731
        self.assertGreater(by_date[day(30)]["excess"], 10)  # nur in der Ecke
        self.assertLess(by_date[day(40)]["excess"], 3)  # Anstieg war überall gleich
        self.assertEqual(max(report["events"], key=lambda e: e["excess"])["date"], day(30))

    def test_summary_for_thermal_bridge(self) -> None:
        readings, weather = make_scenario("thermal_bridge")
        s = analysis.build_report(readings, weather, "c", "UTC")["summary"]
        self.assertEqual(s["kind"], "cold")
        self.assertIn("Wärmebrücke", s["verdict"])
        self.assertIn("relativ kälter", s["verdict"])
        self.assertNotIn("mehr Wasser", s["verdict"])
        self.assertTrue(any("kälter als die Referenz" in f for f in s["facts"]))

    def test_summary_facts_keep_unit_capitalisation(self) -> None:
        readings, weather = make_scenario("thermal_bridge")
        facts = " ".join(analysis.build_report(readings, weather, "c", "UTC")["summary"]["facts"])
        self.assertIn("draußen", facts)
        self.assertNotIn("°c", facts)

    def test_summary_for_moisture_from_outside(self) -> None:
        readings, weather = make_scenario("intrusion")
        s = analysis.build_report(readings, weather, "c", "UTC")["summary"]
        self.assertEqual(s["kind"], "rain")
        self.assertIn("Feuchtigkeit von außen", s["verdict"])

    def test_summary_without_relation(self) -> None:
        readings, weather = make_data()
        s = analysis.build_report(readings, weather, "c", "UTC")["summary"]
        self.assertEqual(s["kind"], "none")
        self.assertTrue(s["verdict"].startswith("Weder"))

    def test_summary_is_empty_with_too_little_data(self) -> None:
        readings, weather = make_data()
        short = [w for w in weather if w.ts < START + 5 * 86400]
        self.assertIsNone(analysis.build_report(readings, short, "c", "UTC")["summary"])

    def test_summary_numbers_use_german_format(self) -> None:
        self.assertEqual(analysis._de(2.14, 1), "2,1")
        self.assertEqual(analysis._de(None), "–")

    def _rain3_by_ts(self, weather) -> dict[int, float]:
        daily: dict[int, float] = {}
        for w in weather:
            daily[(w.ts - START) // 86400] = daily.get((w.ts - START) // 86400, 0) + (w.precipitation or 0)
        return {w.ts: sum(daily.get((w.ts - START) // 86400 - k, 0) for k in range(3)) for w in weather}

    def test_rain_chart_groups_days_and_flags_corner_specific_effect(self) -> None:
        readings, weather = make_data(rain_effect=0.6)  # nur die Ecke reagiert auf Regen
        rc = analysis.build_report(readings, weather, "c", "UTC")["rain_chart"]["three_day"]
        cats = {c["label"]: c for c in rc["categories"]}
        self.assertGreater(cats["sehr nass"]["rh_mean"], cats["trocken"]["rh_mean"] + 5)
        self.assertLess(abs(cats["sehr nass"]["ref_rh"] - cats["trocken"]["ref_rh"]), 2)
        self.assertIn("deutlich feuchter", rc["caption"])
        self.assertIn("zusätzlich", rc["caption"])
        self.assertEqual(sum(c["days"] for c in rc["categories"]), 58)  # Tage mit Regen der letzten 3 Tage

    def test_rain_chart_says_normal_when_all_rooms_react(self) -> None:
        readings, weather = make_data(rain_effect=0.6)
        rain3 = self._rain3_by_ts(weather)
        readings["r"]["rows"] = [(ts, tc, rh + 0.6 * rain3[ts]) for ts, tc, rh in readings["r"]["rows"]]
        caption = analysis.build_report(readings, weather, "c", "UTC")["rain_chart"]["three_day"]["caption"]
        self.assertIn("alle Räume feuchter", caption)
        self.assertIn("kein Sonderfall", caption)

    def test_rain_chart_without_effect(self) -> None:
        readings, weather = make_data()
        caption = analysis.build_report(readings, weather, "c", "UTC")["rain_chart"]["daily"]["caption"]
        self.assertIn("kein erkennbarer Unterschied", caption)

    def test_rain_chart_ignores_groups_with_too_few_days_in_caption(self) -> None:
        cats = [
            {"label": "trocken", "rule": "a", "days": 10, "rh_mean": 50.0, "ref_rh": 50.0},
            {"label": "nass", "rule": "b", "days": 2, "rh_mean": 80.0, "ref_rh": 50.0},
        ]
        self.assertIsNone(analysis._rain_caption(cats))

    def test_missing_weather_is_explained(self) -> None:
        readings, _ = make_data()
        report = analysis.build_report(readings, [], "c", "UTC")
        self.assertEqual(report["correlations"], [])
        self.assertIn("Wetterdaten", report["notes"][0])

    def test_few_days_are_flagged(self) -> None:
        readings, weather = make_data()
        short_weather = [w for w in weather if w.ts < START + 5 * 86400]
        report = analysis.build_report(readings, short_weather, "c", "UTC")
        self.assertEqual(report["correlations"], [])
        self.assertIn("Tage", report["notes"][0])

    def test_unknown_sensor_raises(self) -> None:
        readings, weather = make_data()
        with self.assertRaises(KeyError):
            analysis.build_report(readings, weather, "x", "UTC")

    def test_without_references_all_other_sensors_count(self) -> None:
        readings, weather = make_data()
        readings["r"]["nickname"] = "Küche"
        report = analysis.build_report(readings, weather, "c", "UTC")
        self.assertEqual(report["references"], ["Küche"])


if __name__ == "__main__":
    unittest.main()
