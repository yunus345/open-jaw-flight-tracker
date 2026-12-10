"""ayarla.py sihirbazı: girdi doğrulama ve yazılan config'in geçerliliği."""

import io
import unittest
from contextlib import redirect_stdout
from datetime import date

import yaml

import ayarla
import config

TODAY = date(2027, 3, 1)


def run(answers):
    """Sihirbazı hazır cevaplarla çalıştırır; (sonuç, ekrana yazılan) döndürür."""
    it = iter(answers)
    out = io.StringIO()
    with redirect_stdout(out):
        result = ayarla.wizard(input_fn=lambda prompt: next(it), today=TODAY)
    return result, out.getvalue()


GOOD = [
    "ist, saw",                 # kalkış
    "lis", "Lizbon", "2",       # 1. havalimanı
    "BCN", "", "6,5",           # 2. havalimanı (ad boş = kod)
    "",                         # bitti
    "2027-05-01", "2027-05-05",  # gidiş
    "2027-05-10", "2027-05-15",  # dönüş
    "7", "12",                  # gece
    "", "try", "3",             # para birimi, ikinci, kişi
    "150", "",                  # eşik, saat (varsayılan 09:00)
]


class WizardTest(unittest.TestCase):
    def test_gecerli_cevaplar_gecerli_config_uretir(self):
        answers, _ = run(GOOD)
        cfg = config.normalize(yaml.safe_load(ayarla.render(answers)))
        self.assertEqual(cfg["origins"], ["IST", "SAW"])
        self.assertEqual(cfg["airports"]["LIS"], {"name": "Lizbon", "group": "LIS", "transfer": 2.0})
        self.assertEqual(cfg["airports"]["BCN"]["transfer"], 6.5)
        self.assertEqual(cfg["outbound_dates"], {"start": "2027-05-01", "end": "2027-05-05"})
        self.assertEqual(cfg["trip_nights"], {"min": 7, "max": 12})
        self.assertEqual(cfg["second_currency"], {"code": "TRY", "label": "TRY"})
        self.assertEqual(cfg["notify_threshold"], 150)
        self.assertEqual(cfg["schedule_time"], "09:00")
        self.assertEqual(ayarla.count_requests(answers), 2 * 2 * (5 + 6))

    def test_hatali_girdiler_tekrar_sorulur(self):
        bad = ["istanbul", "ist",          # geçersiz kod
               "IST",                      # kalkışla aynı kod
               "lis", "", "x", "2",        # transfer sayı değil
               "",
               "2027-02-01",                                # geçmiş tarih
               "2027-05-03", "2027-05-01",                  # ters aralık
               "2027-05-01", "2027-05-05",
               "2027-05-01", "2027-05-01",                  # dönüş gidişin ilk günüyle bitiyor
               "2027-05-10", "2027-05-15",
               "7", "12", "", "", "", "", ""]
        answers, out = run(bad)
        self.assertIn("'istanbul' geçerli bir IATA", out)
        self.assertIn("zaten listede", out)
        self.assertIn("'x' sayı değil", out)
        self.assertIn("geçmişte kalmış", out)
        self.assertIn("bitişten", out)
        self.assertIn("en az 1 gece", out)
        self.assertEqual(answers["origins"], ["IST"])
        self.assertEqual(list(answers["airports"]), ["LIS"])

    def test_ozel_karakterli_ad_yaml_da_bozulmaz(self):
        answers, _ = run(["ADB", "CDG", 'Paris: "CDG", #1', "0", ""] + GOOD[8:])
        cfg = config.normalize(yaml.safe_load(ayarla.render(answers)))
        self.assertEqual(cfg["airports"]["CDG"]["name"], 'Paris: "CDG", #1')


if __name__ == "__main__":
    unittest.main()
