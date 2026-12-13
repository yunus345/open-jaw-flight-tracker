"""combine.py birim testleri. Çalıştır: .venv/bin/python -m unittest discover -s tests -v"""

import sqlite3
import unittest

import combine
import config
import db
import report


class ActualNightsTest(unittest.TestCase):
    def test_ertesi_gun_inis_ve_gece_yarisi_donus(self):
        # 31 Oca 23:00 → 1 Şub 12:40 gidiş, 10 Şub 00:15 dönüş:
        # varış 1 Şub, etkin dönüş 9 Şub → fiili 8 gece
        self.assertEqual(combine.actual_nights("2027-01-31", "12:40+1", "2027-02-10", "00:15"), 8)

    def test_normal_gunduz_ucuslari(self):
        # 30 Oca 06:35 → 08:35 gidiş, 8 Şub 16:35 dönüş: takvim gecesi = fiili gece = 9
        self.assertEqual(combine.actual_nights("2027-01-30", "08:35", "2027-02-08", "16:35"), 9)

    def test_sinirlar(self):
        # 05:00 kalkış gece yarısı sayılmaz; 04:59 sayılır
        self.assertEqual(combine.actual_nights("2027-01-30", "08:35", "2027-02-08", "05:00"), 9)
        self.assertEqual(combine.actual_nights("2027-01-30", "08:35", "2027-02-08", "04:59"), 8)


def _flight(airport, day, dep, arr, price, midnight=False, home="ADB"):
    return {"airport": airport, "home": home, "date": day, "dep_time": dep, "arr_time": arr, "price": price,
            "morning": False, "late": False, "midnight": midnight, "long": False, "duration_min": 180}


def make_cfg(**over):
    """Gerçek yükleme yolundan (config.normalize) geçen küçük bir ayar sözlüğü."""
    raw = {
        "origins": ["ADB"],
        "airports": {"DUS": {"group": "DE", "transfer": 5}, "AMS": {"group": "NL", "transfer": 6}},
        "outbound_dates": {"start": "2027-01-22", "end": "2027-01-31"},
        "return_dates": {"start": "2027-01-31", "end": "2027-02-13"},
        "trip_nights": {"min": 8, "max": 12},
        "compat": {"NL": {"DE": "iyi", "NL": "orta"}, "DE": {"DE": "orta", "NL": "iyi"}},
        "medium_penalty": 25,
    }
    raw.update(over)
    return config.normalize(raw)


CFG = make_cfg()


class BuildCombosTest(unittest.TestCase):
    def test_filtre_ve_gosterim_fiili_geceye_gore(self):
        out = _flight("AMS", "2027-01-31", "23:00", "12:40+1", 80)
        ret_gece = _flight("DUS", "2027-02-10", "00:15", "10:15", 80, midnight=True)   # 10 takvim, fiilen 8
        ret_kisa = _flight("DUS", "2027-02-09", "00:15", "10:15", 80, midnight=True)   # 9 takvim, fiilen 7 → elenir
        ret_uzun = _flight("DUS", "2027-02-13", "16:00", "20:00", 80)                  # 13 takvim, fiilen 12 → girer
        combos = combine.build_combos([out], [ret_gece, ret_kisa, ret_uzun], CFG)
        by_date = {c["ret"]["date"]: c for c in combos}
        self.assertNotIn("2027-02-09", by_date)
        self.assertEqual(by_date["2027-02-10"]["actual_nights"], 8)
        self.assertEqual(report.nights_txt(by_date["2027-02-10"]), "10 (fiilen 8)")
        self.assertEqual(report.nights_txt(by_date["2027-02-13"]), "13 (fiilen 12)")
        self.assertIn("gece yarısı kalkış", by_date["2027-02-10"]["notes"])

    def test_orta_uyum_cezasi_siralamaya_girer_toplama_girmez(self):
        out = _flight("AMS", "2027-01-24", "07:00", "10:00", 50)
        ret_nl = _flight("AMS", "2027-02-03", "16:00", "18:00", 50)   # NL→NL: orta
        ret_de = _flight("DUS", "2027-02-03", "16:00", "18:00", 60)   # NL→DE: iyi
        combos = combine.build_combos([out], [ret_nl, ret_de], CFG)
        nl = next(c for c in combos if c["ret"]["airport"] == "AMS")
        self.assertEqual(nl["fit"], "orta")
        self.assertEqual(nl["total"], 112)            # 50 + 50 + 6 + 6
        self.assertEqual(nl["score"], 137)            # + 25 ceza
        self.assertEqual(combos[0]["ret"]["airport"], "DUS")   # 121 < 137

    def test_kacin_elenir(self):
        cfg = make_cfg(compat={"NL": {"DE": "kaçın"}})
        out = _flight("AMS", "2027-01-24", "07:00", "10:00", 50)
        ret = _flight("DUS", "2027-02-03", "16:00", "18:00", 60)
        self.assertEqual(combine.build_combos([out], [ret], cfg), [])

    def test_uyum_matrisi_ve_rota_yoksa_hepsi_esit(self):
        cfg = make_cfg(compat={})
        out = _flight("AMS", "2027-01-24", "07:00", "10:00", 50)
        ret = _flight("AMS", "2027-02-03", "16:00", "18:00", 50)
        (c,) = combine.build_combos([out], [ret], cfg)
        self.assertEqual((c["fit"], c["route"], c["score"]), ("", "", c["total"]))
        self.assertEqual(combine.best_per_route([c], cfg), [])

    def test_rota_etiketi_ve_sabah_sarti(self):
        cfg = make_cfg(route_labels=[
            {"land": "NL", "ret": "DE", "label": "B", "require_morning_arrival": True}])
        out = _flight("AMS", "2027-01-24", "11:00", "14:00", 50)   # öğleden sonra iniş
        ret = _flight("DUS", "2027-02-03", "16:00", "18:00", 60)
        ret_nl = _flight("AMS", "2027-02-03", "16:00", "18:00", 60)
        combos = combine.build_combos([out], [ret, ret_nl], cfg)
        by_ret = {c["ret"]["airport"]: c for c in combos}
        self.assertEqual(by_ret["DUS"]["route"], "B")
        self.assertIn("B için geç", by_ret["DUS"]["notes"])
        self.assertEqual(by_ret["AMS"]["route"], "diğer")


class ExtraFlightTest(unittest.TestCase):
    """ek_ucus: her bacak ayrı: ES'ye iniş bir, ES'den dönüş bir ek uçuş (ES→ES iki)."""
    CFG = make_cfg(
        airports={"DUS": {"group": "DE", "transfer": 5}, "AMS": {"group": "NL", "transfer": 6},
                  "BCN": {"group": "ES", "transfer": 7}},
        compat={}, ek_ucus={"ES": 25},
        route_labels=[{"land": "ES", "ret": ["DE", "NL"], "label": "H"},
                      {"land": ["DE", "NL"], "ret": "ES", "label": "I"}])

    def combo(self, land, ret):
        out = _flight(land, "2027-01-24", "07:00", "10:00", 50)
        r = _flight(ret, "2027-02-03", "16:00", "18:00", 60)
        (c,) = combine.build_combos([out], [r], self.CFG)
        return c

    def test_her_bacak_ayri_sayilir(self):
        for land, ret, extra in [("BCN", "DUS", 25), ("AMS", "BCN", 25), ("BCN", "BCN", 50), ("DUS", "AMS", 0)]:
            c = self.combo(land, ret)
            transfer = self.CFG["airports"][land]["transfer"] + self.CFG["airports"][ret]["transfer"]
            self.assertEqual(c["extra"], extra, (land, ret))
            self.assertEqual(c["total"], 50 + 60 + transfer + extra, (land, ret))

    def test_rota_etiketi_grup_listesi(self):
        self.assertEqual(self.combo("BCN", "AMS")["route"], "H")
        self.assertEqual(self.combo("DUS", "BCN")["route"], "I")
        self.assertEqual(self.combo("BCN", "BCN")["route"], "diğer")
        routes = {lb: desc for lb, desc, _ in combine.best_per_route([self.combo("BCN", "DUS")], self.CFG)}
        self.assertEqual(routes["H"], "ES→DE/NL")
        self.assertEqual(routes["I"], "DE/NL→ES")

    def test_tek_bacak_tablolari_ek_ucus_dahil_siralanir(self):
        bcn = _flight("BCN", "2027-01-24", "07:00", "10:00", 40)    # 40 + 7 + 25 = 72
        ams = _flight("AMS", "2027-01-24", "07:00", "10:00", 60)    # 60 + 6 = 66
        dus = _flight("DUS", "2027-01-24", "07:00", "10:00", 70)    # 70 + 5 = 75
        rows = combine.cheapest_out_per_group([bcn, ams, dus], self.CFG)
        self.assertEqual([(g, t, cost) for g, _, t, cost in rows], [("NL", 6, 66), ("ES", 7, 72), ("DE", 5, 75)])
        ret = _flight("DUS", "2027-02-03", "16:00", "18:00", 60)
        blocks = combine.if_you_take(combine.build_combos([bcn, ams, dus], [ret], self.CFG), self.CFG)
        self.assertEqual([(o["airport"], cost) for o, cost, _ in blocks], [("AMS", 66), ("BCN", 72), ("DUS", 75)])

    def test_ek_ucus_yoksa_grup_sirasi_degismez(self):
        ams = _flight("AMS", "2027-01-24", "07:00", "10:00", 60)
        dus = _flight("DUS", "2027-01-24", "07:00", "10:00", 10)
        self.assertEqual([g for g, *_ in combine.cheapest_out_per_group([ams, dus], CFG)], ["DE", "NL"])

    def test_sutun_sadece_ek_ucus_varsa(self):
        try:
            report.setup(self.CFG)
            self.assertIn("ek uçuş €", report.csv_header())
            self.assertIn("extra", [k for k, *_ in report.cols()])
            report.setup(CFG)
            self.assertNotIn("ek uçuş €", report.csv_header())
            self.assertNotIn("extra", [k for k, *_ in report.cols()])
        finally:
            report.setup(CFG)


class LatestQuotesTest(unittest.TestCase):
    """Dönüşümlü tarama: her sorgu için en son taranan fiyat ve yaşı."""

    def setUp(self):
        self.conn = db.connect(":memory:")
        f = {"price": 50, "currency": "EUR", "airline": "X", "dep_time": "07:00", "arr_time": "10:00",
             "duration_min": 180, "stops": 0, "via": ""}
        d1, d2 = "2026-12-14T09:00:00", "2026-12-15T09:00:00"
        for day in ("2027-01-22", "2027-01-23"):                 # 1. gün: iki tarih de
            db.insert_quotes(self.conn, d1, "ADB", "AMS", day, 0, [f], 1.0)
            db.insert_query(self.conn, d1, "ADB", "AMS", day, 1)
        db.insert_quotes(self.conn, d2, "ADB", "AMS", "2027-01-22", 0, [dict(f, price=40)], 1.0)  # 2. gün: yarısı
        db.insert_query(self.conn, d2, "ADB", "AMS", "2027-01-22", 1)
        db.insert_quotes(self.conn, d1, "ADB", "DUS", "2027-01-22", 0, [f], 1.0)
        db.insert_query(self.conn, d2, "ADB", "DUS", "2027-01-22", 0)      # artık uçuş yok
        self.d2 = d2

    def test_en_son_fiyat_ve_yas(self):
        jobs = [("ADB", "AMS", "2027-01-22"), ("ADB", "AMS", "2027-01-23"), ("ADB", "DUS", "2027-01-22")]
        got = {(q["dest"], q["date"]): (q["price"], q["age"])
               for q in combine.load_latest_quotes(self.conn, self.d2, jobs)}
        self.assertEqual(got, {("AMS", "2027-01-22"): (40, 0), ("AMS", "2027-01-23"): (50, 1)})

    def test_plan_disi_ve_eski_fiyat_kullanilmaz(self):
        jobs = [("ADB", "AMS", "2027-01-23")]
        self.assertEqual(len(combine.load_latest_quotes(self.conn, self.d2, jobs[:0])), 0)
        self.assertEqual(len(combine.load_latest_quotes(self.conn, "2026-12-20T09:00:00", jobs)), 0)  # 6 günlük


class MultiOriginTest(unittest.TestCase):
    CFG = make_cfg(origins=["ADB", "IST"], origin_transfer={"IST": 30})

    def test_kalkis_ulasimi_her_bacaga_eklenir(self):
        out = _flight("AMS", "2027-01-24", "07:00", "10:00", 50, home="IST")
        ret = _flight("DUS", "2027-02-03", "16:00", "18:00", 60, home="ADB")
        (c,) = combine.build_combos([out], [ret], self.CFG)
        self.assertEqual(c["transfer"], 6 + 30 + 5)
        self.assertEqual(c["total"], 50 + 60 + 41)

    def test_ayni_kalkisa_donus_sarti(self):
        cfg = make_cfg(origins=["ADB", "IST"], require_same_origin=True)
        out = _flight("AMS", "2027-01-24", "07:00", "10:00", 50, home="IST")
        ret_adb = _flight("DUS", "2027-02-03", "16:00", "18:00", 60, home="ADB")
        ret_ist = _flight("DUS", "2027-02-03", "16:00", "18:00", 70, home="IST")
        combos = combine.build_combos([out], [ret_adb, ret_ist], cfg)
        self.assertEqual([c["ret"]["home"] for c in combos], ["IST"])

    def test_iki_kalkistan_gelen_teklifler_ayri_aday(self):
        q = lambda o, d, p: {"origin": o, "dest": d, "date": "2027-01-24", "price": p, "currency": "EUR",
                             "airline": "X", "dep_time": "07:00", "arr_time": "10:00", "duration_min": 180,
                             "stops": 0, "via": ""}
        quotes = [q("ADB", "AMS", 80), q("IST", "AMS", 60), q("AMS", "IST", 70), q("SAW", "AMS", 10)]
        outs = combine.pick_candidates(quotes, self.CFG, outbound=True)
        self.assertEqual(sorted(f["home"] for f in outs), ["ADB", "IST"])   # SAW listede yok → alınmaz
        rets = combine.pick_candidates(quotes, self.CFG, outbound=False)
        self.assertEqual([(f["home"], f["airport"]) for f in rets], [("IST", "AMS")])


if __name__ == "__main__":
    unittest.main()
