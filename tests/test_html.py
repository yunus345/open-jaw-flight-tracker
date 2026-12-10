"""HTML rapor: örnek veriyle uçtan uca üretim ve kaçış (escape) güvenliği. Ağa çıkmaz."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import combine
import config
import report
import report_html

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "examples"))
import demo  # noqa: E402


def data_of(html):
    blob = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1)
    return json.loads(blob)


class DemoReportTest(unittest.TestCase):
    def test_ornek_veriyle_tum_bolumler(self):
        with tempfile.TemporaryDirectory() as d:
            path = demo.run(out_dir=Path(d) / "out", db_path=Path(d) / "demo.sqlite", quiet=True)
            html = path.read_text(encoding="utf-8")
            csvs = sorted(p.name for p in (Path(d) / "out").glob("*.csv"))
        for part in ("Bugün en iyi", "Cezasız en ucuz", "Dünden fark", "Gidiş takvimi", "Rota başına en iyi",
                     "Kombinasyonlar", "hsl("):
            self.assertIn(part, html)
        data = data_of(html)
        ids = [c["id"] for c in data["cols"]]
        self.assertIn("route", ids)
        self.assertIn("fit", ids)
        self.assertEqual(len(data["rows"]), min(data["total"], report_html.MAX_ROWS))
        self.assertEqual([r[0] for r in data["rows"][:3]], [1, 2, 3])
        self.assertTrue(any(isinstance(r[ids.index("diff")][0], (int, float)) for r in data["rows"]))  # dünden fark var
        self.assertEqual(len(csvs), 3)


class MinimalHtmlTest(unittest.TestCase):
    def test_rota_uyum_yoksa_gizli_ve_metin_kacisli(self):
        cfg = config.normalize({
            "origins": ["IST"], "airports": {"LIS": {}, "OPO": {}},
            "outbound_dates": {"start": "2027-05-01", "end": "2027-05-01"},
            "return_dates": {"start": "2027-05-10", "end": "2027-05-10"},
            "trip_nights": {"min": 5, "max": 12},
        })
        report.setup(cfg)
        q = lambda o, d, day, airline: {"origin": o, "dest": d, "date": day, "price": 80, "currency": "EUR",
                                        "airline": airline, "dep_time": "07:00", "arr_time": "10:00",
                                        "duration_min": 180, "stops": 0, "via": ""}
        quotes = [q("IST", "LIS", "2027-05-01", "</script><b>X</b>"), q("OPO", "IST", "2027-05-10", "A & B")]
        outs = combine.pick_candidates(quotes, cfg, True)
        rets = combine.pick_candidates(quotes, cfg, False)
        combos = combine.build_combos(outs, rets, cfg)
        jobs = [("IST", "LIS", "2027-05-01"), ("OPO", "IST", "2027-05-10")]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rapor.html"
            report_html.write_html(
                path, scanned_at="2027-04-02T09:00:00", stats="2 sorgu", fx_text="", head="Bugün en iyi: 172 €",
                cheap_txt="", best=combos[0], cheapest=combos[0], change=None, prev_best=None, prev_scan=None,
                combos=combos, routes=[], cal=combine.outbound_calendar(quotes, cfg, jobs), warnings=[],
                rate2=None, per_pair=2)
            html = path.read_text(encoding="utf-8")
        self.assertNotIn("<b>X</b>", html)              # ne kartta ne veride ham HTML
        self.assertEqual(html.count("</script>"), 2)    # sadece kendi iki script etiketimiz
        data = data_of(html)
        self.assertEqual(data["rows"][0][[c["id"] for c in data["cols"]].index("oair")], "</script><b>X</b>")
        ids = [c["id"] for c in data["cols"]]
        self.assertNotIn("route", ids)
        self.assertNotIn("fit", ids)
        self.assertNotIn("Rota başına en iyi", html)
        self.assertNotIn("Cezasız en ucuz", html)
        self.assertIn("önceki tarama yok", html)


if __name__ == "__main__":
    unittest.main()
