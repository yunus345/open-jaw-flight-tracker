"""Bir kerelik keşif taraması: aday havalimanlarına kalkış havalimanından uçuş var mı, mevcut listeden ucuz mu?
İsteğe bağlı alternatif kalkış (kesif.alt_origin): ör. SAW <-> DUS/AMS, kendi kalkışındaki aynı rotayla karşılaştırılır.
Ayarlar config.yaml -> kesif.

Günlük taramaya karışmaz: ayrı DB (data/kesif.sqlite), ayrı rapor (output/kesif/), ayrı log (logs/kesif_*.log).
Bekleme, robot sayfası, sıra karıştırma ve hata kuralları günlük taramayla aynı (main.scan).

Kullanım:
  python kesif.py --dry-run    # istek atmadan plan: kaç istek, hangi sorgular
  python kesif.py              # tarama + rapor (günlük tarama saatinin 30 dk öncesi - 90 dk sonrası çalışmaz)
  python kesif.py --no-scan    # tarama yapmadan son keşif taramasından raporu yeniden üret
                               # (ör. config'e transfer değerlerini girdikten sonra)
  python kesif.py --force      # keşif zaten yapıldıysa veya sabah saatindeyse yine de tara

Tarama bitince (veya çalışamazsa) masaüstü bildirimi gönderir.
"""

import argparse
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import combine
import db
import main
import report
from notify import notify

ROOT = Path(__file__).parent
DB_PATH = ROOT / "data" / "kesif.sqlite"
DAILY_DB = ROOT / "data" / "prices.sqlite"
OUT_DIR = ROOT / "output" / "kesif"
LONG_HOURS = 10  # setup() ile config'deki long_flight_hours


def setup(cfg):
    global LONG_HOURS
    LONG_HOURS = cfg["long_flight_hours"]


def quiet_window(cfg):
    """Günlük tarama saatinin 30 dk öncesi - 90 dk sonrası: bu aralıkta keşif başlatma (çakışmasın)."""
    t = datetime.strptime(cfg["schedule_time"], "%H:%M")
    return (t - timedelta(minutes=30)).strftime("%H:%M"), (t + timedelta(minutes=90)).strftime("%H:%M")


def home_label(cfg):
    return "/".join(cfg["origins"])


def build_jobs(cfg):
    k = cfg["kesif"]
    jobs = []
    for origin in cfg["origins"]:
        jobs += [(origin, ap, d) for ap in k["airports"] for d in k["outbound_dates"]]
        jobs += [(ap, origin, d) for ap in k["airports"] for d in k["return_dates"]]
    alt = k["alt_origin"]
    if alt:
        jobs += [(alt["code"], ap, d) for ap in alt["airports"] for d in k["outbound_dates"]]
        jobs += [(ap, alt["code"], d) for ap in alt["airports"] for d in k["return_dates"]]
    return jobs


def cheapest(quotes, airports, days, outbound, home):
    """home -> airports (gidiş) veya airports -> home (dönüş) yönünde, verilen tarihlerdeki en ucuz uçuş."""
    best = None
    for q in quotes:
        if q["price"] is None or q["date"] not in days:
            continue
        here, there = (q["origin"], q["dest"]) if outbound else (q["dest"], q["origin"])
        if here not in home or there not in airports:
            continue
        ap = there
        if best is None or (q["price"], q["duration_min"]) < (best["price"], best["duration_min"]):
            best = dict(q, airport=ap)
    return best


def saving(cand, region):
    """Bölgenin en ucuzuna göre ne kadar ucuz (pozitif = aday ucuz). Karşılaştırma yoksa None."""
    if cand is None or region is None:
        return None
    return round(region["price"] - cand["price"], 2)


def decide(out_saving, ret_saving, min_saving):
    """'ekle (gidiş)', 'ekle (dönüş)', 'ekle (gidiş+dönüş)' veya 'ekleme'."""
    dirs = [name for name, sv in [("gidiş", out_saving), ("dönüş", ret_saving)]
            if sv is not None and sv >= min_saving]
    return f"ekle ({'+'.join(dirs)})" if dirs else "ekleme"


def build_rows(cfg, kq, dq):
    """Her aday için tek satırlık özet sözlüğü."""
    k = cfg["kesif"]
    home = set(cfg["origins"])
    out_days = set(k["outbound_dates"])
    ret_days = set(k["return_dates"])
    rows = []
    for ap, info in k["airports"].items():
        compare = set(info["compare"])
        out = cheapest(kq, {ap}, out_days, True, home)
        ret = cheapest(kq, {ap}, ret_days, False, home)
        reg_out = cheapest(dq, compare, out_days, True, home)
        reg_ret = cheapest(dq, compare, ret_days, False, home)
        n_out = len({q["date"] for q in kq if q["price"] is not None and q["origin"] in home and q["dest"] == ap})
        n_ret = len({q["date"] for q in kq if q["price"] is not None and q["dest"] in home and q["origin"] == ap})
        out_sv, ret_sv = saving(out, reg_out), saving(ret, reg_ret)
        rows.append({
            "ap": ap, "name": info["name"], "compare": info["compare"],
            "n_out": n_out, "n_ret": n_ret, "out": out, "ret": ret, "reg_out": reg_out, "reg_ret": reg_ret,
            "out_saving": out_sv, "ret_saving": ret_sv,
            "transfer_hours": info["transfer_hours"], "transfer": info["transfer"],
            "decision": decide(out_sv, ret_sv, k["min_saving"]),
        })
    return rows


def build_alt_rows(cfg, kq, dq):
    """Alternatif kalkış: her şehir ve yön için onun en ucuzu ile kendi kalkışımızın aynı tarihlerdeki en ucuzu."""
    k = cfg["kesif"]
    alt = k["alt_origin"]
    code = alt["code"]
    home = set(cfg["origins"])
    extra = alt["access_cost"]
    rows = []
    for outbound, days in [(True, k["outbound_dates"]), (False, k["return_dates"])]:
        days = set(days)
        for city in alt["airports"]:
            s = cheapest(kq, {city}, days, outbound, {code})
            a = cheapest(dq, {city}, days, outbound, home)
            diff = round(s["price"] - a["price"], 2) if s and a else None
            n = len({q["date"] for q in kq if q["price"] is not None and q["date"] in days
                     and (q["origin"], q["dest"]) == ((code, city) if outbound else (city, code))})
            rows.append({
                "dir": "gidiş" if outbound else "dönüş",
                "route": f"{code}→{city}" if outbound else f"{city}→{code}",
                "n": n, "n_days": len(days), "alt": s, "home": a, "diff": diff,
                "diff_adj": round(diff + extra, 2) if diff is not None and extra is not None else None,
            })
    return rows


# ── Biçimlendirme ──

def _dm(iso):
    """'2027-02-02' -> '2 Şub'"""
    d = datetime.strptime(str(iso), "%Y-%m-%d")
    return f"{d.day} {report.AYLAR[d.month]}"


def _flight(f):
    if f is None:
        return "-"
    long = " uzun" if f["duration_min"] > LONG_HOURS * 60 else ""
    return f"{report.amt(f['price'])} {report.SYM} {f['airline']} ({_dm(f['date'])}{long})"


def _region(f):
    return "-" if f is None else f"{report.amt(f['price'])} {report.SYM} {f['airport']}"


def _saving(sv):
    return "-" if sv is None else report.signed(-sv)  # aday − bölge: eksi = aday ucuz


def _transfer(r):
    h = "?" if r["transfer_hours"] is None else f"{r['transfer_hours']:g} sa"
    e = "?" if r["transfer"] is None else f"{r['transfer']:g} {report.SYM}"
    return f"{h} / {e}"


HEAD = ["aday", "gidiş var", "en ucuz gidiş", "bölge gidiş", "fark", "dönüş var", "en ucuz dönüş",
        "bölge dönüş", "fark", "transfer", "karar"]


def _cells(r, n_days):
    return [
        f"{r['ap']} {r['name']}",
        f"{'var' if r['n_out'] else 'yok'} ({r['n_out']}/{n_days[0]})", _flight(r["out"]), _region(r["reg_out"]),
        _saving(r["out_saving"]),
        f"{'var' if r['n_ret'] else 'yok'} ({r['n_ret']}/{n_days[1]})", _flight(r["ret"]), _region(r["reg_ret"]),
        _saving(r["ret_saving"]), _transfer(r), r["decision"],
    ]


def alt_head(cfg):
    code, label = cfg["kesif"]["alt_origin"]["code"], cfg["kesif"]["alt_origin"]["access_label"]
    return ["yön", "rota", f"{code} uçuş", f"{code} en ucuz", f"{home_label(cfg)} en ucuz (aynı tarihler)", "fark",
            f"fark ({label} dahil)"]


def _alt_cells(r):
    diff = lambda d: "-" if d is None else report.signed(d)
    return [r["dir"], r["route"], f"{'var' if r['n'] else 'yok'} ({r['n']}/{r['n_days']})", _flight(r["alt"]),
            _flight(r["home"]), diff(r["diff"]),
            "?" if r["diff"] is not None and r["diff_adj"] is None else diff(r["diff_adj"])]


def alt_note(cfg):
    alt = cfg["kesif"]["alt_origin"]
    code, label, extra = alt["code"], alt["access_label"], alt["access_cost"]
    cost = ("? (henüz girilmedi: config.yaml → kesif → alt_origin → access_cost)" if extra is None
            else f"{extra:g} {report.SYM}")
    return (f"Fark = {code} − {home_label(cfg)} (eksi = {code} ucuz), transfer hariç. {label} tek yön: {cost}; "
            f"'{label} dahil' sütununda her yöne bir kez eklenir.")


def alt_title(cfg, upper=False):
    alt = cfg["kesif"]["alt_origin"]
    if upper:  # terminal başlığı; "ile" küçük kalır (Python "i"yi "I" yapar)
        return f"{alt['code']} ({alt['name'].upper()}) ÇIKIŞI — {home_label(cfg)} ile karşılaştırma"
    return f"{alt['code']} ({alt['name']}) çıkışı — {home_label(cfg)} ile karşılaştırma"


def header_lines(cfg, kscan, dscan):
    k = cfg["kesif"]
    home = home_label(cfg)
    days = lambda ds: ", ".join(_dm(d) for d in ds)
    return [
        f"Keşif taraması: {kscan.replace('T', ' ')[:16] if kscan else 'yok'} · karşılaştırma: günlük tarama "
        f"{dscan.replace('T', ' ')[:16] if dscan else 'yok'}",
        f"Tarihler: gidiş {days(k['outbound_dates'])} ({home} → aday) · dönüş {days(k['return_dates'])} "
        f"(aday → {home}). Bölge fiyatı = günlük taramada aynı tarihlerdeki en ucuz.",
        f"Karar: uçuş var VE en ucuz fiyat bölgenin en ucuzundan en az {report.amt(k['min_saving'])} {report.SYM} "
        "ucuz (transfer hariç) → ekle. Fark = aday − bölge (eksi = aday ucuz).",
        "Transfer: ? = henüz girilmedi (config.yaml → kesif → airports → transfer_hours / transfer).",
    ]


def _print_table(head, body):
    table = [head] + body
    widths = [max(len(row[i]) for row in table) for i in range(len(head))]
    for j, row in enumerate(table):
        print("  ".join(c.ljust(w) for c, w in zip(row, widths)))
        if j == 0:
            print("-" * (sum(widths) + 2 * (len(widths) - 1)))


def print_report(rows, alt_rows, head, n_days, alt):
    print()
    for line in head:
        print(line)
    _print_table(HEAD, [_cells(r, n_days) for r in rows])
    if alt_rows:
        print("\n" + alt["title_upper"])
        print(alt["note"])
        _print_table(alt["head"], [_alt_cells(r) for r in alt_rows])


def write_md(path, rows, alt_rows, head, n_days, alt, warnings):
    md = lambda cells: "| " + " | ".join(cells) + " |"
    lines = ["# Keşif taraması", ""] + [f"- {h}" for h in head] + [""]
    lines += [md(HEAD), md(["---"] * len(HEAD))] + [md(_cells(r, n_days)) for r in rows]
    if alt_rows:
        lines += ["", f"## {alt['title']}", "", alt["note"], "",
                  md(alt["head"]), md(["---"] * len(alt["head"]))] + [md(_alt_cells(r)) for r in alt_rows]
    if warnings:
        lines += ["", "## Uyarılar", ""] + [f"- {w}" for w in warnings]
    lines += ["", "_Fiyatlar 1 kişilik, en ucuz tarife (kabin bagajı genelde dahil değil)._", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def make_report(cfg, kconn, dconn, kscan, warnings):
    setup(cfg)
    kq = combine.load_quotes(kconn, kscan) if kscan else []
    dscan = combine.latest_scan(dconn) if dconn else None
    dq = combine.load_quotes(dconn, dscan) if dscan else []
    if not dq:
        warnings.append("Günlük taramada veri yok; bölge karşılaştırması yapılamadı.")
    elif kscan and dscan[:10] != kscan[:10]:
        warnings.append(f"Karşılaştırılan günlük tarama keşifle aynı günden değil ({dscan[:10]}).")
    rows = build_rows(cfg, kq, dq)
    k = cfg["kesif"]
    alt_rows = build_alt_rows(cfg, kq, dq) if k["alt_origin"] else []
    n_days = (len(k["outbound_dates"]), len(k["return_dates"]))
    head = header_lines(cfg, kscan, dscan)
    alt = ({"title": alt_title(cfg), "title_upper": alt_title(cfg, upper=True), "note": alt_note(cfg),
            "head": alt_head(cfg)} if alt_rows else None)
    print_report(rows, alt_rows, head, n_days, alt)
    for w in warnings:
        print(f"UYARI: {w}")
    path = OUT_DIR / f"{(kscan or datetime.now().isoformat())[:10]}_kesif.md"
    write_md(path, rows, alt_rows, head, n_days, alt, warnings)
    print(f"\nRapor: {path}")
    return rows


def dry_run(cfg, jobs):
    k = cfg["kesif"]
    lo, hi = cfg["delay_seconds"]["min"], cfg["delay_seconds"]["max"]
    n_ap, n_o, n_r = len(k["airports"]), len(k["outbound_dates"]), len(k["return_dates"])
    alt = k["alt_origin"]
    home = home_label(cfg)
    n_alt = len(alt["airports"]) * (n_o + n_r) if alt else 0
    n_home = len(cfg["origins"])
    print("KEŞİF TARAMASI — plan (--dry-run, Google'a istek atılmadı)")
    print(f"  adaylar: {n_ap} havalimanı × ({n_o} gidiş + {n_r} dönüş tarihi)"
          + (f" × {n_home} kalkış" if n_home > 1 else "") + f" = {len(jobs) - n_alt} istek")
    if alt:
        print(f"  {alt['code']} çıkışı: {len(alt['airports'])} şehir × ({n_o} gidiş + {n_r} dönüş tarihi) = {n_alt} istek")
    print(f"  TOPLAM: {len(jobs)} istek")
    # istek başına ~1-2 sn + aradaki 2-5 sn bekleme
    print(f"  tahmini süre: ~{len(jobs) * (lo + 1) // 60}-{len(jobs) * (hi + 2) // 60 + 1} dk (robot sayfası gelirse daha uzun)")
    print(f"  DB: {DB_PATH.relative_to(ROOT)}  ·  rapor: {OUT_DIR.relative_to(ROOT)}/<tarih>_kesif.md  ·  log: logs/kesif_<tarih>.log")
    quiet = quiet_window(cfg)
    print(f"  sıra her çalıştırmada karıştırılır; {quiet[0]}-{quiet[1]} arası çalışmaz (günlük tarama saati)")
    print("  sorgular:")
    for ap, info in k["airports"].items():
        outs = ", ".join(sorted({d[5:] for o, t, d in jobs if t == ap and o in cfg["origins"]}))
        rets = ", ".join(sorted({d[5:] for o, t, d in jobs if o == ap and t in cfg["origins"]}))
        print(f"    {ap} {info['name']:18} gidiş {home}→{ap}: {outs}  ·  dönüş {ap}→{home}: {rets}  ·  "
              f"karşılaştırma: {'/'.join(info['compare'])}")
    if alt:
        code = alt["code"]
        for city in alt["airports"]:
            outs = ", ".join(d[5:] for o, t, d in jobs if (o, t) == (code, city))
            rets = ", ".join(d[5:] for o, t, d in jobs if (o, t) == (city, code))
            print(f"    {code}↔{city:15} gidiş {code}→{city}: {outs}  ·  dönüş {city}→{code}: {rets}"
                  f"  ·  karşılaştırma: {home}↔{city}")


def wait_for_daily_scan(log, max_min=40):
    """Günlük tarama (main.py) o an çalışıyorsa bitmesini bekle: Google'a aynı anda iki tarama gitmesin."""
    if not shutil.which("pgrep"):  # Windows: kontrol edilemiyor, beklemeden devam
        return
    pattern = str(ROOT / "main.py")
    for i in range(max_min):
        if subprocess.run(["pgrep", "-f", pattern], capture_output=True).returncode != 0:
            return
        log.info(f"günlük tarama sürüyor; bitmesi bekleniyor ({i + 1}/{max_min} dk)")
        time.sleep(60)
    log.warning(f"günlük tarama {max_min} dk içinde bitmedi; keşif yine de başlıyor")


def stop(log, reason):
    """Keşif çalışamadı: logla, bildir, o günün rapor dosyası yoksa sebebi oraya yaz (eski rapor güncel sanılmasın)."""
    log.error(f"KEŞİF ÇALIŞMADI: {reason}")
    notify("Keşif çalışmadı", reason, sound=True)
    path = OUT_DIR / f"{datetime.now().date().isoformat()}_kesif.md"
    if not path.exists():  # aynı günün başarılı raporunu ezme
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Keşif taraması\n\n**KEŞİF ÇALIŞMADI** ({datetime.now():%Y-%m-%d %H:%M}): {reason}\n",
                        encoding="utf-8")
    sys.exit(1)


def main_():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="istek atmadan planı göster")
    ap.add_argument("--no-scan", action="store_true", help="tarama yapmadan son keşiften rapor üret")
    ap.add_argument("--force", action="store_true", help="keşif yapılmış olsa da / sabah saatinde de tara")
    args = ap.parse_args()

    cfg = main.load_config()
    if not cfg["kesif"]:
        sys.exit("config.yaml içinde 'kesif' bölümü yok (config.example.yaml'a bak).")
    jobs = build_jobs(cfg)
    if args.dry_run:
        dry_run(cfg, jobs)
        return

    main.setup_logging("kesif_")
    log = main.log
    kconn = db.connect(DB_PATH)
    dconn = db.connect(DAILY_DB) if DAILY_DB.exists() else None
    warnings = []

    if args.no_scan:
        kscan = combine.latest_scan(kconn)
        if kscan is None:
            sys.exit(f"{DB_PATH.relative_to(ROOT)} içinde keşif taraması yok.")
        make_report(cfg, kconn, dconn, kscan, warnings)
        return

    done = combine.latest_scan(kconn)
    now = datetime.now().strftime("%H:%M")
    if not args.force and done:
        stop(log, f"keşif taraması zaten yapıldı ({done}). Rapor için: --no-scan · yeniden taramak için: --force")
    quiet = quiet_window(cfg)
    if not args.force and quiet[0] <= now < quiet[1]:
        stop(log, f"saat {now}: günlük taramayla çakışmasın diye {quiet[0]}-{quiet[1]} arası çalışmaz "
                  "(zorlamak için --force)")
    try:
        wait_for_daily_scan(log)
        main.wait_for_network()
        kscan, stats = main.scan(cfg, jobs, kconn)
        if stats["errors"]:
            warnings.append(f"{stats['errors']} istek hata verdi ve atlandı (ayrıntı: logs/).")
        if stats["bot_pages"]:
            warnings.append(f"Google {stats['bot_pages']} kez robot doğrulama sayfası gösterdi.")
    except main.ScanAborted as e:
        log.critical(f"KEŞİF TARAMASI DURDU: {e}")
        kscan = combine.latest_scan(kconn)
        if kscan is None or kscan[:10] != datetime.now().date().isoformat():
            stop(log, f"tarama durdu: {e}")
        warnings.append(f"Tarama yarıda kaldı: {e}. Rapor eksik veriyle.")
    rows = make_report(cfg, kconn, dconn, kscan, warnings)
    n_add = sum(r["decision"].startswith("ekle ") for r in rows)
    notify("Keşif bitti", f"Keşif bitti: {n_add} aday 'ekle', {len(rows) - n_add} aday 'ekleme'",
                subtitle=f"{len(warnings)} uyarı, rapora bak" if warnings else "")


if __name__ == "__main__":
    try:
        main_()
    except Exception as e:
        # Gözetimsiz (launchd) çalışmada sessizce ölmesin
        main.log.exception("beklenmeyen hata")
        notify("Keşif: hata", f"{type(e).__name__}: {e}", sound=True)
        raise
