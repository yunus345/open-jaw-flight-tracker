"""Örnek veriyle deneme: Google'a hiç istek atmadan tüm raporları üretir.

  python examples/demo.py

config.example.yaml'daki gezi (İstanbul -> Portekiz / İspanya) için UYDURMA fiyatlar
üretir (havayolu adları da uydurma), iki günlük tarama gibi data/demo.sqlite'a yazar ve
raporları output/demo/ klasörüne koyar: terminal tabloları, CSV'ler, latest_ozet.md, rapor.html.
README'deki rapor.html ekran görüntüsü bununla üretildi.
"""

import contextlib
import io
import random
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import db  # noqa: E402
import main  # noqa: E402
import report  # noqa: E402

AIRLINES = ["Demo Air", "Örnek Hava", "Sample Jet", "Test Wings"]
HUBS = ["FRA", "MUC", "ZRH", "VIE"]
SCANS = ["2027-04-01T09:00:00", "2027-04-02T09:00:00"]   # "dün" ve "bugün"
BASE = {"LIS": 115, "OPO": 125, "MAD": 95, "BCN": 90, "SVQ": 135, "AGP": 120}


def _hhmm(minutes):
    day, m = divmod(minutes, 24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}" + ("+1" if day else "")


def fake_flights(origin, dest, day, scan_no):
    """Bir sorgunun uydurma sonuçları; aynı girdiyle hep aynı (tekrarlanabilir)."""
    rng = random.Random(f"{origin}-{dest}-{day}")
    away = dest if dest in BASE else origin
    weekday = date.fromisoformat(day).weekday()
    base = BASE[away] + (18 if weekday in (4, 6) else 0) + (8 if origin == "SAW" or dest == "SAW" else 0)
    flights = []
    for _ in range(rng.randint(1, 4)):
        stops = int(rng.random() < 0.5)
        dep = rng.randrange(5 * 60, 23 * 60, 5)
        dur = rng.randint(230, 300) + (rng.randint(80, 400) if stops else 0)
        price = base + rng.randint(-25, 45) - (15 if stops else 0)
        # "bugün": fiyatların bir kısmı biraz değişir
        drift = random.Random(f"{origin}-{dest}-{day}-{dep}-{scan_no}")
        if scan_no and drift.random() < 0.5:
            price += drift.choice([-18, -11, -6, -3, 5, 9, 14])
        flights.append({
            "price": max(39, price), "currency": "EUR", "airline": rng.choice(AIRLINES),
            "dep_time": _hhmm(dep), "arr_time": _hhmm(dep + dur), "duration_min": dur,
            "stops": stops, "via": rng.choice(HUBS) if stops else "",
        })
    return flights


def run(out_dir=ROOT / "output" / "demo", db_path=ROOT / "data" / "demo.sqlite", quiet=False):
    cfg = config.load(ROOT / "config.example.yaml")
    report.setup(cfg)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    conn = db.connect(db_path)
    jobs = main.build_jobs(cfg, mini=False)
    for scan_no, scanned_at in enumerate(SCANS):
        for origin, dest, day in jobs:
            db.insert_quotes(conn, scanned_at, origin, dest, day, 0, fake_flights(origin, dest, day, scan_no), 1.0)
    out = io.StringIO() if quiet else sys.stdout
    with contextlib.redirect_stdout(out):
        main.make_report(cfg, conn, SCANS[-1], jobs, out_dir)
    conn.close()
    return out_dir / "rapor.html"


if __name__ == "__main__":
    path = run()
    print(f"\nÖrnek veri (uydurma fiyatlar). Tarayıcıda aç: {path}")
