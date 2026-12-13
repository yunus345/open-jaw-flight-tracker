"""main.py tarama planı ve devre kesici testleri (ağ yok, bellek içi DB)."""

import unittest
from datetime import date
from unittest import mock

import config
import db
import main
from fetch import BotCheck

RAW = {
    "origins": ["ADB"],
    "airports": {"AMS": {}, "DUS": {}},
    "outbound_dates": {"start": "2027-01-30", "end": "2027-02-02"},   # ay sonunu geçer
    "return_dates": {"start": "2027-02-05", "end": "2027-02-06"},
    "trip_nights": {"min": 3, "max": 9},
}


def cfg_with(**over):
    return config.normalize({**RAW, **over})


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")

    def test_yarilar_gun_asiri_ay_sonunda_da(self):
        cfg = cfg_with(alternate_dates=True)
        days = ["2027-01-30", "2027-01-31", "2027-02-01", "2027-02-02"]
        self.assertEqual([main.half_of(cfg, d) for d in days], ["A", "B", "A", "B"])
        jobs = main.build_jobs(cfg, mini=False)
        halves = [main.half_of(cfg, d) for _, _, d in jobs]
        self.assertEqual(halves.count("A"), halves.count("B"))

    def test_en_uzun_suredir_taranmayan_yari_secilir(self):
        cfg = cfg_with(alternate_dates=True)
        jobs = main.build_jobs(cfg, mini=False)
        today = date(2026, 12, 15)
        first, _ = main.plan_today(self.conn, cfg, jobs, today)          # geçmiş yok: gün numarasına göre
        half = main.half_of(cfg, first[0][2])
        self.assertEqual(half, "AB"[today.toordinal() % 2])
        for o, d, day in first:
            db.insert_query(self.conn, "2026-12-15T09:00:00", o, d, day, 3)
        second, plan = main.plan_today(self.conn, cfg, jobs, date(2026, 12, 16))
        self.assertNotEqual(plan["half"], half)
        self.assertEqual(sorted(first + second), sorted(jobs))

    def test_bos_sorgu_atlanir_haftada_bir_denenir(self):
        cfg = cfg_with(skip_empty=True)
        jobs = main.build_jobs(cfg, mini=False)
        empty, flaky = jobs[0], jobs[1]
        for s in ("2026-12-13T09:00:00", "2026-12-14T09:00:00"):
            db.insert_query(self.conn, s, *empty, 0)
        db.insert_query(self.conn, "2026-12-13T09:00:00", *flaky, 0)
        db.insert_query(self.conn, "2026-12-14T09:00:00", *flaky, None)   # hata: sayılmaz, 1 boş sonuç yetmez
        todo, plan = main.plan_today(self.conn, cfg, jobs, date(2026, 12, 15))
        self.assertNotIn(empty, todo)
        self.assertIn(flaky, todo)
        self.assertEqual(plan["skipped"], 1)
        todo, _ = main.plan_today(self.conn, cfg, jobs, date(2026, 12, 21))   # son denemeden 7 gün sonra
        self.assertIn(empty, todo)


class BreakerTest(unittest.TestCase):
    def test_robot_sayfasi_sinirinda_ara_ve_birak(self):
        cfg = cfg_with(bot_breaker={"max_pages": 2, "pause_minutes": 5, "max_stops": 2},
                       max_consecutive_errors=100, delay_seconds={"min": 0, "max": 0})
        jobs = main.build_jobs(cfg, mini=False)[:6]
        conn = db.connect(":memory:")
        with mock.patch.object(main, "fetch_one", side_effect=BotCheck("robot")), \
                mock.patch.object(main.time, "sleep"), \
                mock.patch.object(main, "wait_until") as wait, \
                self.assertLogs("tarama", level="INFO"):
            _, stats = main.scan(cfg, jobs, conn)
        # her sorgu 2 robot sayfası (ilk deneme + tekrar): 2 sorgudan sonra 4 > 2 → ara; 4'ten sonra 2. durdurma → bırak
        self.assertEqual(wait.call_count, 1)
        self.assertEqual((stats["breaker_stops"], stats["not_scanned"], stats["bot_pages"]), (2, 2, 8))
        self.assertEqual(conn.execute("SELECT count(*) FROM queries WHERE results IS NULL").fetchone()[0], 4)
        warn = main.breaker_warning(cfg, stats)
        self.assertIn("1 kez 5 dk ara", warn)
        self.assertIn("2 sorgu taranmadı", warn)


if __name__ == "__main__":
    unittest.main()
