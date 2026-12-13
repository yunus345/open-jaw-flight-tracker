"""Tara -> kaydet -> birleştir -> yazdır.

Kullanım:
  python main.py                   # tam tarama + tablolar + CSV + özet + bildirim
                                   # (bugün zaten tarandıysa hiçbir şey yapmaz; zorlamak için --force)
  python main.py --dry-run         # istek atmadan: kaç sorgu atılacak (dönüşümlü / boş atlama etkisi), ne kadar sürer
  python main.py --mini            # test: config'deki mini_scan, ayrı DB'ye (data/test_mini.sqlite)
  python main.py --no-scan         # tarama yapmadan son taramadan tabloları yeniden üret (bildirim yok)
  python main.py --no-scan --mini  # aynısı, test DB'si üzerinde
"""

import argparse
import logging
import random
import socket
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

import combine
import config
import db
import report
import report_html
from fetch import BotCheck, FetchError, fetch_one
import notify as notifier
from notify import notify

ROOT = Path(__file__).parent
log = logging.getLogger("tarama")


class ScanAborted(Exception):
    """Art arda çok hata geldi; tarama durduruldu."""


def load_config():
    """config.yaml'ı okur, doğrular ve rapor görünümünü ayarlar. Hata varsa anlaşılır mesajla çıkar."""
    try:
        cfg = config.load(ROOT / "config.yaml")
    except config.ConfigError as e:
        sys.exit(f"config.yaml hatası:\n{e}")
    report.setup(cfg)
    notifier.setup(cfg)
    return cfg


def setup_logging(prefix=""):
    (ROOT / "logs").mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    fh = logging.FileHandler(ROOT / "logs" / f"{prefix}{date.today().isoformat()}.log", encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.setLevel(logging.INFO)
    log.handlers = [fh, sh]


def alert_reasons(cfg, best_total, change):
    """Bildirim başlığını 'Fiyat düştü!' yapan sebepler (boşsa normal bildirim)."""
    reasons = []
    limit = cfg["notify_threshold"]
    if limit is not None and best_total < limit:
        reasons.append(f"{report.amt(limit)} {report.SYM} eşiğinin altında")
    if change is not None and change < -cfg["notify_drop"]:
        reasons.append(f"dünden {-change:g} {report.SYM} ucuz")
    return reasons


def notify_summary(cfg, s, test=False):
    """Her taramadan sonra: 'Bugün en iyi: X € (Y TL), rota Z, dünden fark ±N €'."""
    prefix = "[test] " if test else ""
    best = s["best"]
    if best is None:
        notify(prefix + "Uçuş takip: sorun", "Bugün geçerli kombinasyon yok; logs/ klasörüne bak.", sound=True)
        return
    change = s["change"]
    diff = f"dünden fark {report.signed(change)} {report.SYM}" if change is not None else "dünden fark: yok"
    route = f", rota {best['route']}" if report.SHOW_ROUTE else ""
    msg = f"Bugün en iyi: {report.money(best['total'], s['rate2'])}{route}, {diff}"
    reasons = alert_reasons(cfg, best["total"], change)
    title = "Fiyat düştü!" if reasons else "Uçuş takip"
    subtitle = ", ".join(reasons)
    long_text = "\n".join([prefix + title] + ([subtitle] if subtitle else []) + ["", s["text"]])
    notify(prefix + title, msg, subtitle=subtitle, sound=bool(reasons), telegram=long_text)


def wait_for_network(tries=10, pause=15):
    """Mac uykudan yeni uyandıysa ağ birkaç saniye gecikebilir; Google'a bağlanabilene kadar bekle."""
    for i in range(1, tries + 1):
        try:
            socket.create_connection(("www.google.com", 443), timeout=5).close()
            return
        except OSError as e:
            log.warning(f"ağ yok ({e}); {pause} sn sonra tekrar ({i}/{tries})")
            time.sleep(pause)
    raise ScanAborted(f"{tries} denemede ağ bağlantısı kurulamadı")


def build_jobs(cfg, mini):
    """(kalkış, varış, tarih) listesi: her kalkış havalimanı için önce gidişler, sonra dönüşler."""
    if mini:
        m = cfg["mini_scan"]
        airports, out_days, ret_days = m["airports"], m["outbound_dates"], m["return_dates"]
    else:
        airports = list(cfg["airports"])
        out_days = config._days(**cfg["outbound_dates"])
        ret_days = config._days(**cfg["return_dates"])
    jobs = []
    for origin in cfg["origins"]:
        jobs += [(origin, ap, d) for ap in airports for d in out_days]
        jobs += [(ap, origin, d) for ap in airports for d in ret_days]
    return jobs


def half_of(cfg, day):
    """Dönüşümlü tarama yarısı: A = gidiş aralığının ilk günüyle aynı gün aşırı tarihler, B = diğerleri.

    Gün numarasına göre bölünür (ay sonunda da gün aşırı devam eder; iki yarı eşit büyüklükte)."""
    return "A" if (date.fromisoformat(day) - date.fromisoformat(cfg["outbound_dates"]["start"])).days % 2 == 0 else "B"


def pick_half(conn, cfg, jobs, today):
    """En uzun süredir taranmayan yarı; eşitse (ör. ikisi de aynı tam taramada) bugünün gün numarasına göre."""
    planned = set(jobs)
    last = {"A": "", "B": ""}
    for o, d, day, s in conn.execute("SELECT origin, dest, date, MAX(scanned_at) FROM queries GROUP BY origin, dest, date"):
        if (o, d, day) in planned:
            h = half_of(cfg, day)
            last[h] = max(last[h], s)
    if last["A"] != last["B"]:
        return "A" if last["A"] < last["B"] else "B"
    return "AB"[today.toordinal() % 2]


def empty_queries(conn, cfg, today):
    """Son `after` sonucu (hatalar sayılmaz) hep "uçuş yok" olan sorgular. En son denemenin üzerinden
    retry_days gün geçtiyse yeniden denenir (uçuş eklenmiş olabilir)."""
    after, retry = cfg["skip_empty"]["after"], cfg["skip_empty"]["retry_days"]
    hist = defaultdict(list)
    for o, d, day, s, n in conn.execute(
            "SELECT origin, dest, date, scanned_at, results FROM queries WHERE results IS NOT NULL "
            "ORDER BY scanned_at DESC"):
        hist[(o, d, day)].append((s, n))
    empty = set()
    for key, h in hist.items():
        recent = h[:after]
        if (len(recent) == after and not any(n for _, n in recent)
                and (today - date.fromisoformat(recent[0][0][:10])).days < retry):
            empty.add(key)
    return empty


def plan_today(conn, cfg, jobs, today):
    """Bugün taranacak sorgular: dönüşümlü taramada tarihlerin bir yarısı, boş sorgu atlamada son sonuçları
    hep "uçuş yok" olanlar hariç. Dönüş: (sorgular, {"half": "A"/"B"/None, "skipped": atlanan sayısı})."""
    half = None
    if cfg["alternate_dates"]:
        half = pick_half(conn, cfg, jobs, today)
        jobs = [j for j in jobs if half_of(cfg, j[2]) == half]
    skipped = 0
    if cfg["skip_empty"]:
        empty = empty_queries(conn, cfg, today)
        todo = [j for j in jobs if j not in empty]
        skipped, jobs = len(jobs) - len(todo), todo
    return jobs, {"half": half, "skipped": skipped}


def wait_until(t):
    """Duvar saatine göre bekle: Mac arada uyusa da bekleme saatle ölçülür."""
    while (left := t - time.time()) > 0:
        time.sleep(min(left, 60))


def scan(cfg, jobs, conn):
    """Tüm sorguları sırayla atar, sonuçları DB'ye yazar. (scanned_at, istatistikler) döndürür.

    Devre kesici (bot_breaker): bir bölümde robot sayfası max_pages'i geçerse pause_minutes ara verip
    kalan sorgularla devam eder; max_stops'uncu durdurmada bırakır (kalanlar taranmaz)."""
    scanned_at = datetime.now().isoformat(timespec="seconds")
    jobs = random.sample(jobs, len(jobs))  # her taramada farklı sıra (Google'a daha az makine gibi görün)
    bag_variants = [0, 1] if cfg["include_bags"] else [0]
    total = len(jobs) * len(bag_variants)
    lo, hi = cfg["delay_seconds"]["min"], cfg["delay_seconds"]["max"]
    max_err = cfg["max_consecutive_errors"]
    log.info(f"tarama başladı: {scanned_at}, {total} istek")

    bot_waits = cfg["bot_wait_seconds"]
    breaker = cfg["bot_breaker"]
    n = ok = errors = consecutive = bot_pages = bot_waited = 0
    stops = seg_bot = not_scanned = 0  # devre kesici: durdurma sayısı, bu bölümdeki robot sayfası
    fx_warned = set()
    for i, (origin, dest, day) in enumerate(jobs):
        if breaker and seg_bot > breaker["max_pages"]:
            stops += 1
            if stops >= breaker["max_stops"]:
                not_scanned = len(jobs) - i
                log.error(f"devre kesici: {stops}. kez {breaker['max_pages']}'den fazla robot sayfası; "
                          f"tarama bırakıldı, {not_scanned} sorgu taranmadı")
                break
            log.warning(f"devre kesici: bu bölümde {seg_bot} robot sayfası (> {breaker['max_pages']}); "
                        f"{breaker['pause_minutes']} dk ara, sonra kalan {len(jobs) - i} sorguyla devam "
                        f"({stops}. durdurma)")
            wait_until(time.time() + breaker["pause_minutes"] * 60)
            seg_bot = bot_waited = 0
        for bags in bag_variants:
            if n:
                time.sleep(random.uniform(lo, hi))
            n += 1
            tag = f"[{n}/{total}] {origin}->{dest} {day} {'bagajlı' if bags else 'baz'}"
            try:
                try:
                    flights, info = fetch_one(origin, dest, day, cfg["currency"], cfg["language"], carry_on_bags=bags)
                except FetchError as e:
                    # Tek seferlik hatalar sık görülüyor; biraz bekleyip bir kez daha dene.
                    # Robot doğrulama sayfasında bekleme bu tarama içinde kademeli artar (15 -> 30 -> 60 sn).
                    if isinstance(e, BotCheck):
                        wait = bot_waits[min(bot_waited, len(bot_waits) - 1)]
                        bot_waited += 1
                        bot_pages += 1
                        seg_bot += 1
                        log.warning(f"{tag}: robot doğrulama ({bot_pages}. kez), {wait} sn bekleyip tekrar: {e}")
                    else:
                        wait = random.uniform(10, 15)
                        log.warning(f"{tag}: hata, {wait:.0f} sn sonra tekrar denenecek: {e}")
                    time.sleep(wait)
                    flights, info = fetch_one(origin, dest, day, cfg["currency"], cfg["language"], carry_on_bags=bags)
            except FetchError as e:
                if isinstance(e, BotCheck):
                    bot_pages += 1
                    seg_bot += 1
                errors += 1
                consecutive += 1
                log.error(f"{tag}: HATA, atlandı: {e}")
                if not bags:
                    db.insert_query(conn, scanned_at, origin, dest, day, None)
                if consecutive >= max_err:
                    raise ScanAborted(f"art arda {consecutive} hata; son hata: {e}")
                continue
            consecutive = 0
            ok += 1

            fx = None
            if flights:
                cur = info["currency"]
                fx = db.get_fx_rate(conn, cur, cfg["currency"])
                if fx is None and cur not in fx_warned:
                    fx_warned.add(cur)
                    log.warning(f"{cur}->{cfg['currency']} kuru alınamadı; fiyatlar {cur} olarak saklanıyor (price boş)")
            db.insert_quotes(conn, scanned_at, origin, dest, day, bags, flights, fx)
            if not bags:
                db.insert_query(conn, scanned_at, origin, dest, day, len(flights))

            airlines = Counter(f["airline"] for f in flights)
            al = ", ".join(f"{a}×{c}" for a, c in airlines.most_common()) or "-"
            cheapest = f"en ucuz {min(f['price'] for f in flights)} {info['currency']}" if flights else "uçuş yok"
            log.info(f"{tag}: {len(flights)} sonuç | {al} | {cheapest}")
            if info.get("warning"):
                log.warning(f"{tag}: {info['warning']}")

    log.info(f"tarama bitti: {ok} başarılı, {errors} hatalı istek, {bot_pages} robot doğrulama sayfası"
             + (f", devre kesici {stops} kez" if stops else ""))
    return scanned_at, {"jobs": len(jobs), "errors": errors, "bot_pages": bot_pages,
                        "breaker_stops": stops, "not_scanned": not_scanned}


def bag_report(conn, scanned_at):
    """Aynı uçuşun baz ve bagajlı fiyatını eşleştirip havayolu bazında farkı özetler."""
    rows = conn.execute(
        """
        SELECT b.airline, b.origin || '->' || b.dest, b.date, b.dep_time, b.price, g.price
        FROM quotes b JOIN quotes g
          ON g.scanned_at = b.scanned_at AND g.origin = b.origin AND g.dest = b.dest AND g.date = b.date
         AND g.airline = b.airline AND g.dep_time = b.dep_time AND g.arr_time = b.arr_time
         AND g.carry_on_bags = 1
        WHERE b.scanned_at = ? AND b.carry_on_bags = 0
        """,
        (scanned_at,),
    ).fetchall()
    by_airline = defaultdict(list)
    for airline, route, day, dep, base, bag in rows:
        if base is not None and bag is not None:
            by_airline[airline].append(round(bag - base, 2))
    print(f"\nBagaj karşılaştırması (aynı uçuş: bagajlı - baz, {report.SYM})")
    print(f"  {'havayolu':28} {'eşleşen':>7} {'min':>5} {'max':>5}  farklar")
    for airline, diffs in sorted(by_airline.items()):
        uniq = sorted(Counter(diffs).items())
        txt = ", ".join(f"{d:g}{report.SYM}×{c}" for d, c in uniq)
        print(f"  {airline[:28]:28} {len(diffs):>7} {min(diffs):>5g} {max(diffs):>5g}  {txt}")


def breaker_warning(cfg, s):
    """Devre kesici çalıştıysa rapor uyarısı (yoksa None)."""
    b = cfg["bot_breaker"]
    if not (b and s.get("breaker_stops")):
        return None
    pauses = s["breaker_stops"] - (1 if s["not_scanned"] else 0)
    t = f"Devre kesici: robot sayfası bir bölümde {b['max_pages']}'yi {s['breaker_stops']} kez geçti"
    if pauses:
        t += f"; {pauses} kez {b['pause_minutes']} dk ara verildi"
    if s["not_scanned"]:
        t += (f"; tarama bırakıldı, {s['not_scanned']} sorgu taranmadı ("
              + ("bunlar için önceki taramanın fiyatı kullanıldı)" if cfg["alternate_dates"] else "raporda yoklar)"))
    return t + "."


def make_report(cfg, conn, scanned_at, jobs, out_dir, scan_stats=None):
    """Kombinasyonları kurar; tabloları yazdırır, CSV'leri ve özet dosyasını yazar. jobs = tüm plan.

    Bildirim için {"best", "change", "rate2", "text"} döndürür (text: Telegram için kısa özet).
    """
    quotes, outs, rets, combos = combine.combos_for_scan(conn, cfg, scanned_at, jobs)
    warnings = []
    scan_errors = scan_stats["errors"] if scan_stats else None
    if scan_errors:
        warnings.append(f"Taramada {scan_errors} istek hata verdi ve atlandı (ayrıntı: logs/).")
    if scan_stats and scan_stats["bot_pages"]:
        warnings.append(f"Google {scan_stats['bot_pages']} kez robot doğrulama sayfası gösterdi.")
    if scan_stats and breaker_warning(cfg, scan_stats):
        warnings.append(breaker_warning(cfg, scan_stats))
    no_price = [q for q in quotes if q["price"] is None]
    if no_price:
        curs = ", ".join(sorted({q["currency"] for q in no_price}))
        warnings.append(f"{len(no_price)} fiyat için kur alınamadı ({curs}); bunlar kombinasyona girmedi (DB'de orijinal tutar duruyor).")
    n = cfg["top_n"]

    # Dünden fark: önceki bir günün son taramasıyla karşılaştır
    prev_scan = combine.previous_scan(conn, scanned_at)
    prev_best = change = None
    if prev_scan:
        prev_combos = combine.combos_for_scan(conn, cfg, prev_scan, jobs)[3]
        combine.add_diffs(combos, prev_combos)
        prev_best = prev_combos[0] if prev_combos else None
    best = combos[0] if combos else None
    if best and prev_best:
        change = round(best["total"] - prev_best["total"], 2)
    # Uyum cezası olmadan, sadece gerçek toplama göre en ucuz
    cheapest = min(combos, key=lambda c: (c["total"], c["score"])) if combos else None

    # İkinci para birimi (ör. TL) için günlük kur; alınamazsa o sütunlar boş kalır
    fx = rate2 = None
    second = cfg["second_currency"]
    if second:
        fx = db.get_rate(conn, cfg["currency"], second["code"])
        rate2 = fx["rate"] if fx else None
        if not fx:
            warnings.append(f"{cfg['currency']}->{second['code']} kuru alınamadı; {second['label']} sütunları boş.")

    head = report.headline(best, prev_best, prev_scan, change, rate2)
    cheap_txt = report.cheapest_line(cheapest, rate2)
    print()
    if second:
        print(report.fx_line(fx))
    print(f"Tarama: {scanned_at}  |  {len(quotes)} uçuş teklifi, {len(outs)} aday gidiş, "
          f"{len(rets)} aday dönüş, {len(combos)} geçerli kombinasyon")
    print(head)
    if cheap_txt:
        print(cheap_txt)
    per_pair = cfg["top_max_per_pair"]
    top = combine.diversified_top(combos, n, per_pair)
    routes = combine.best_per_route(combos, cfg)
    cheap_outs = combine.cheapest_outbound(quotes, cfg, 10)
    cal = combine.outbound_calendar(quotes, cfg, jobs)
    day = scanned_at[:10]
    if not combos:
        warnings.append("Hiç geçerli kombinasyon yok.")
    else:
        report.print_top(top, rate2, per_pair)
        report.print_routes(routes, rate2)
    report.print_cheapest_outbound(cheap_outs, rate2)
    report.print_calendar(*cal)
    gidis_csv = out_dir / f"{day}_gidis.csv"
    report.write_gidis_csv(gidis_csv, cheap_outs, *cal, rate2)
    if combos:
        report.print_group_cheapest(combine.cheapest_out_per_group(outs, cfg))
        report.print_if_you_take(combine.if_you_take(combos, cfg), rate2)
        top_csv = out_dir / f"{day}_top.csv"
        all_csv = out_dir / f"{day}_tum.csv"
        report.write_csv(top_csv, top, rate2)
        report.write_csv(all_csv, combos, rate2)
        print(f"\nCSV: {top_csv}\n     {all_csv} (tüm {len(combos)} kombinasyon)")
    print(f"     {gidis_csv} (en ucuz gidişler + gidiş takvimi)")
    n_missing = report.print_coverage(quotes, jobs)
    report.print_footer(warnings)

    notes = []
    if scan_stats and scan_stats.get("half"):
        notes.append(f"dönüşümlü: bugün {scan_stats['half']} yarısı, diğer yarı önceki taramadan")
    if scan_stats and scan_stats.get("skipped"):
        notes.append(f"{scan_stats['skipped']} boş sorgu atlandı")
    if scan_errors:
        notes.append(f"{scan_errors} hatalı")
    n_jobs = scan_stats["jobs"] if scan_stats else len(jobs)
    stats = (f"{n_jobs} sorgu" + (f" ({', '.join(notes)})" if notes else "")
             + f", {len(quotes)} teklif, {len(combos)} geçerli kombinasyon, verisi olmayan sorgu: {n_missing}")
    ozet = out_dir / "latest_ozet.md"
    report.write_ozet(ozet, scanned_at, stats, fx, head, cheap_txt, top[:5], routes, cheap_outs, cal,
                      rate2, warnings)
    print(f"Özet: {ozet}")
    html_path = out_dir / "rapor.html"
    report_html.write_html(
        html_path, scanned_at=scanned_at, stats=stats, fx_text=report.fx_line(fx) if second else "", head=head,
        cheap_txt=cheap_txt, best=best, cheapest=cheapest, change=change, prev_best=prev_best, prev_scan=prev_scan,
        combos=combos, routes=routes, cal=cal, warnings=warnings, rate2=rate2, per_pair=per_pair)
    print(f"HTML: {html_path}")
    text = report.telegram_summary(scanned_at, stats, head, cheap_txt, top[:5], rate2, warnings)
    return {"best": best, "change": change, "rate2": rate2, "text": text}


def dry_run(cfg, conn, jobs, mini):
    """İstek atmadan plan: kaç sorgu, dönüşümlü tarama ve boş sorgu atlamanın etkisi, tahmini süre."""
    per = 2 if cfg["include_bags"] else 1
    avg = (cfg["delay_seconds"]["min"] + cfg["delay_seconds"]["max"]) / 2 + 2  # bekleme + yaklaşık istek süresi
    minutes = lambda n: round(n * per * avg / 60)
    print(f"{len(cfg['origins'])} kalkış × {len(jobs) // len(cfg['origins'])} sorgu = {len(jobs) * per} istek (tüm plan)")
    todo = jobs
    if not mini and (cfg["alternate_dates"] or cfg["skip_empty"]):
        today = date.today()
        empty = empty_queries(conn, cfg, today) if cfg["skip_empty"] else set()
        halves = ["A", "B"] if cfg["alternate_dates"] else [None]
        for h in halves:
            part = [j for j in jobs if h is None or half_of(cfg, j[2]) == h]
            skip = sum(j in empty for j in part)
            label = f"{h} yarısı ({len(part)} sorgu)" if h else f"{len(part)} sorgu"
            print(f"  {label}" + (f" − {skip} boş sorgu atlanır" if cfg["skip_empty"] else "")
                  + f" = {(len(part) - skip) * per} istek, ~{minutes(len(part) - skip)} dk")
        todo, plan = plan_today(conn, cfg, jobs, today)
        if cfg["alternate_dates"]:
            print(f"  Bugün çalışsa: {plan['half']} yarısı; sonraki gün diğeri.")
        if cfg["skip_empty"]:
            se = cfg["skip_empty"]
            print(f"  Boş sorgu: son {se['after']} sonucu \"uçuş yok\" olan; {se['retry_days']} günde bir yeniden denenir.")
    print(f"Bekleme {cfg['delay_seconds']['min']:g}–{cfg['delay_seconds']['max']:g} sn → "
          f"{len(todo) * per} istek, tahmini süre ~{minutes(len(todo))} dk (robot sayfası beklemeleri hariç)")
    b = cfg["bot_breaker"]
    if b:
        print(f"Devre kesici: bir bölümde {b['max_pages']}'den fazla robot sayfası → {b['pause_minutes']} dk ara; "
              f"{b['max_stops']}. durdurmada bırakılır, rapor eldeki verilerle.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mini", action="store_true", help="test için küçük tarama (ayrı DB)")
    ap.add_argument("--no-scan", action="store_true", help="tarama yapma, son taramadan tabloları üret")
    ap.add_argument("--force", action="store_true", help="bugün zaten tarandıysa da tara")
    ap.add_argument("--dry-run", action="store_true", help="istek atmadan plan: kaç sorgu, tahmini süre")
    args = ap.parse_args()

    cfg = load_config()
    (ROOT / "data").mkdir(exist_ok=True)
    db_path = ROOT / (cfg["mini_scan"]["db"] if args.mini else "data/prices.sqlite")
    conn = db.connect(db_path)
    jobs = build_jobs(cfg, mini=args.mini)
    if args.dry_run:
        dry_run(cfg, conn, jobs, args.mini)
        return
    setup_logging()
    out_dir = ROOT / "output" / ("test" if args.mini else "")

    scan_stats = None
    if args.no_scan:
        scanned_at = combine.latest_scan(conn)
        if scanned_at is None:
            sys.exit(f"{db_path} içinde tarama yok.")
    else:
        last = combine.latest_scan(conn)
        if not args.mini and not args.force and last and last[:10] == date.today().isoformat():
            # Günde bir kezden fazla tarama yok (launchd + elle çalıştırma çakışmasın)
            log.info(f"bugün zaten tarandı ({last}); çıkılıyor. Yine de taramak için: --force")
            return
        todo, plan = (jobs, {"half": None, "skipped": 0}) if args.mini else plan_today(conn, cfg, jobs, date.today())
        if plan["half"] or plan["skipped"]:
            log.info(f"plan: {len(jobs)} sorgudan {len(todo)} taranacak"
                     + (f" (dönüşümlü: {plan['half']} yarısı)" if plan["half"] else "")
                     + (f", {plan['skipped']} boş sorgu atlandı" if plan["skipped"] else ""))
        try:
            wait_for_network()
            scanned_at, scan_stats = scan(cfg, todo, conn)
            scan_stats.update(plan)
        except ScanAborted as e:
            log.critical(f"TARAMA DURDURULDU: {e}")
            report.write_failed_ozet(out_dir / "latest_ozet.md", datetime.now().strftime("%Y-%m-%d %H:%M"), str(e))
            notify(("[test] " if args.mini else "") + "Uçuş takip: tarama durdu", str(e), sound=True)
            sys.exit(1)

    if cfg["include_bags"]:
        bag_report(conn, scanned_at)
    summary = make_report(cfg, conn, scanned_at, jobs, out_dir, scan_stats)
    if not args.no_scan:
        notify_summary(cfg, summary, test=args.mini)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Gözetimsiz (launchd) çalışmada sessizce ölmesin
        log.exception("beklenmeyen hata")
        notify("Uçuş takip: hata", f"{type(e).__name__}: {e}", sound=True)
        raise
