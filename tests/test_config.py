"""config.py doğrulama testleri ve örnek ayar dosyalarının yüklenebildiği."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

import config
import db

ROOT = Path(__file__).resolve().parent.parent

MINIMAL = {
    "origins": ["IST"],
    "airports": {"LIS": {}, "OPO": {"name": "Porto", "transfer": 3}},
    "outbound_dates": {"start": "2027-05-01", "end": "2027-05-03"},
    "return_dates": {"start": "2027-05-08", "end": "2027-05-10"},
    "trip_nights": {"min": 5, "max": 9},
}


def errors_of(raw):
    with unittest.TestCase().assertRaises(config.ConfigError) as cm:
        config.normalize(raw)
    return str(cm.exception)


class NormalizeTest(unittest.TestCase):
    def test_en_kucuk_ayar_varsayilanlarla_dolar(self):
        cfg = config.normalize(dict(MINIMAL))
        self.assertEqual(cfg["airports"]["LIS"], {"name": "LIS", "group": "LIS", "transfer": 0.0})
        self.assertEqual(cfg["airports"]["OPO"]["transfer"], 3.0)
        self.assertEqual(cfg["compat"], {})
        self.assertEqual(cfg["route_labels"], [])
        self.assertIsNone(cfg["second_currency"])
        self.assertEqual(cfg["currency"], "EUR")
        # mini tarama verilmezse ilk 2 havalimanı ve ilk 2'şer tarih
        self.assertEqual(cfg["mini_scan"]["airports"], ["LIS", "OPO"])
        self.assertEqual(cfg["mini_scan"]["outbound_dates"], ["2027-05-01", "2027-05-02"])

    def test_kucuk_harf_kod_ve_tek_kalkis(self):
        cfg = config.normalize({**MINIMAL, "origins": "ist", "airports": {"lis": {}}})
        self.assertEqual(cfg["origins"], ["IST"])
        self.assertEqual(list(cfg["airports"]), ["LIS"])

    def test_hatalar_birlikte_listelenir(self):
        msg = errors_of({**MINIMAL, "origins": ["ISTANBUL"],
                         "outbound_dates": {"start": "2027-05-03", "end": "2027-05-01"},
                         "compat": {"LIS": {"OPO": "kötü"}}})
        self.assertIn("ISTANBUL", msg)
        self.assertIn("başlangıç", msg)
        self.assertIn("kötü", msg)

    def test_bilinmeyen_ve_eksik_anahtar(self):
        raw = {k: v for k, v in MINIMAL.items() if k != "trip_nights"}
        msg = errors_of({**raw, "notify_threshold_eur": 100})
        self.assertIn("notify_threshold_eur", msg)
        self.assertIn("trip_nights", msg)

    def test_rota_etiketi_bilinmeyen_grup(self):
        msg = errors_of({**MINIMAL, "route_labels": [{"land": "PT", "ret": "LIS", "label": "A"}]})
        self.assertIn("'PT'", msg)

    def test_rota_etiketi_grup_listesi(self):
        raw = {**MINIMAL, "airports": {"LIS": {"group": "PT"}, "MAD": {"group": "ES"}}}
        cfg = config.normalize({**raw, "route_labels": [{"land": "PT", "ret": ["ES", "PT"], "label": "A"}]})
        self.assertEqual((cfg["route_labels"][0]["land"], cfg["route_labels"][0]["ret"]), (["PT"], ["ES", "PT"]))
        self.assertIn("'FR'", errors_of({**raw, "route_labels": [{"land": "PT", "ret": ["ES", "FR"], "label": "A"}]}))

    def test_ek_ucus(self):
        raw = {**MINIMAL, "airports": {"LIS": {"group": "PT"}, "MAD": {"group": "ES"}}}
        self.assertEqual(config.normalize({**raw, "ek_ucus": {"ES": 25}})["ek_ucus"], {"ES": 25.0})
        self.assertEqual(config.normalize(raw)["ek_ucus"], {})
        msg = errors_of({**raw, "ek_ucus": {"FR": 10, "ES": -5, "PT": "çok"}})
        self.assertIn("'FR' grubu airports içinde yok", msg)
        self.assertIn("ek_ucus.ES", msg)
        self.assertIn("ek_ucus.PT", msg)

    def test_yuk_azaltma_ayarlari(self):
        cfg = config.normalize(dict(MINIMAL))
        self.assertEqual((cfg["alternate_dates"], cfg["skip_empty"], cfg["bot_breaker"]), (False, None, None))
        cfg = config.normalize({**MINIMAL, "alternate_dates": True, "skip_empty": True,
                                "bot_breaker": {"max_pages": 10}})
        self.assertEqual(cfg["skip_empty"], {"after": 2, "retry_days": 7})
        self.assertEqual(cfg["bot_breaker"], {"max_pages": 10, "pause_minutes": 120, "max_stops": 3})
        msg = errors_of({**MINIMAL, "alternate_dates": "evet", "skip_empty": {"after": 0, "gun": 3}})
        self.assertIn("alternate_dates", msg)
        self.assertIn("skip_empty.after", msg)
        self.assertIn("gun", msg)

    def test_ikinci_para_birimi_kisa_yazim(self):
        cfg = config.normalize({**MINIMAL, "second_currency": "TRY"})
        self.assertEqual(cfg["second_currency"], {"code": "TRY", "label": "TRY"})

    def test_tek_deger_dogrulayicilari(self):
        self.assertEqual(config.parse_iata(" dus "), "DUS")
        for bad in ("DU", "DUSS", "D1S", ""):
            with self.assertRaises(ValueError):
                config.parse_iata(bad)
        self.assertEqual(config.parse_date("2027-01-05"), "2027-01-05")
        with self.assertRaises(ValueError):
            config.parse_date("2027-02-30")
        with self.assertRaises(ValueError):
            config.parse_date_range("2027-02-02", "2027-02-01")
        with self.assertRaises(ValueError):
            config.parse_hhmm("24:00")


class ExampleFilesTest(unittest.TestCase):
    def test_ornek_ayarlar_yuklenir(self):
        files = [ROOT / "config.example.yaml", *sorted((ROOT / "examples").glob("*.yaml"))]
        files = [f for f in files if f.exists()]
        self.assertTrue(files, "örnek ayar dosyası bulunamadı")
        for f in files:
            with self.subTest(file=f.name):
                config.load(f)


class DbMigrationTest(unittest.TestCase):
    def test_eski_price_eur_sutunu_yeniden_adlandirilir(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.sqlite"
            old = sqlite3.connect(path)
            old.execute("CREATE TABLE quotes (scanned_at TEXT, origin TEXT, dest TEXT, date TEXT, "
                        "carry_on_bags INTEGER, price_eur REAL, price_orig REAL, currency_orig TEXT, "
                        "fx_rate REAL, airline TEXT, dep_time TEXT, arr_time TEXT, duration_min INTEGER, "
                        "stops INTEGER, via TEXT)")
            old.execute("INSERT INTO quotes VALUES ('2026-12-09T09:00:00','ADB','DUS','2027-01-24',0,"
                        "86,86,'EUR',1,'AJet','06:00','08:30',210,0,'')")
            old.commit()
            old.close()
            conn = db.connect(path)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(quotes)")}
            self.assertIn("price", cols)
            self.assertNotIn("price_eur", cols)
            self.assertEqual(conn.execute("SELECT price FROM quotes").fetchone()[0], 86)
            conn.close()


if __name__ == "__main__":
    unittest.main()
