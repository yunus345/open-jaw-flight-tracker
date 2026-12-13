"""Gidiş × dönüş kombinasyonları: aday uçuş seçimi, rota uyumu, rota etiketi, sıralama.

Sadece baz fiyatlar (carry_on_bags = 0) kullanılır. Fiyatlar config'deki para biriminde.
Her uçuşta "home" = kalkış havalimanı tarafı (gidişte kalkılan, dönüşte inilen),
"airport" = gezi tarafındaki havalimanı.
"""

from collections import Counter
from datetime import date, timedelta

# Dönüşümlü taramada bir fiyat en fazla bu kadar günlükse kullanılır (normalde 0 ya da 1)
MAX_PRICE_AGE_DAYS = 3


def day_offset(hhmm):
    """'12:40+1' -> 1 (ertesi gün), '08:35' -> 0."""
    return int(hhmm.split("+")[1]) if "+" in hhmm else 0


def actual_nights(out_date, out_arr_time, ret_date, ret_dep_time, midnight_before="05:00"):
    """fiili_gece = dönüşün etkin kalkış tarihi − gidişin varış tarihi.

    Gidişin varış tarihi: gezi tarafına inilen gün (31 Oca 23:00 → 12:40+1 ise 1 Şub).
    Dönüşün etkin kalkış tarihi: kalkış midnight_before (05:00) öncesiyse bir önceki gün.
    """
    arrival = date.fromisoformat(out_date) + timedelta(days=day_offset(out_arr_time))
    leave = date.fromisoformat(ret_date)
    if to_minutes(ret_dep_time) < to_minutes(midnight_before):
        leave -= timedelta(days=1)
    return (leave - arrival).days


def to_minutes(hhmm):
    """'07:40' -> 460. Ertesi gün eki ('12:40+1') saat karşılaştırmasında yok sayılır."""
    h, m = hhmm.split("+")[0].split(":")
    return int(h) * 60 + int(m)


def latest_scan(conn):
    return conn.execute("SELECT MAX(scanned_at) FROM quotes").fetchone()[0]


def previous_scan(conn, scanned_at):
    """scanned_at'ten önceki bir günün en son taraması ("dün"). Aynı günün tekrarları sayılmaz."""
    return conn.execute(
        "SELECT MAX(scanned_at) FROM quotes WHERE substr(scanned_at, 1, 10) < ?",
        (scanned_at[:10],),
    ).fetchone()[0]


def load_quotes(conn, scanned_at):
    keys = ["origin", "dest", "date", "price", "currency", "airline",
            "dep_time", "arr_time", "duration_min", "stops", "via"]
    rows = conn.execute(
        """SELECT origin, dest, date, price, currency_orig, airline,
                  dep_time, arr_time, duration_min, stops, via
           FROM quotes WHERE scanned_at = ? AND carry_on_bags = 0""",
        (scanned_at,),
    ).fetchall()
    return [dict(zip(keys, r)) for r in rows]


def load_latest_quotes(conn, scanned_at, jobs, max_age_days=MAX_PRICE_AGE_DAYS):
    """Dönüşümlü tarama için: her planlı (kalkış, varış, tarih) sorgusunun scanned_at'e kadarki
    en son başarılı taramasındaki teklifler. En son sonuç "uçuş yok" ise o sorgudan teklif gelmez.

    Her teklife "age" eklenir: rapor taramasının günü − teklifin tarandığı gün (0 = bugün, 1 = dün).
    max_age_days'ten eski fiyatlar kullanılmaz.
    """
    day0 = date.fromisoformat(scanned_at[:10])
    oldest = (day0 - timedelta(days=max_age_days)).isoformat()
    last = {}
    for o, d, day, s in conn.execute(
            """SELECT origin, dest, date, MAX(scanned_at) FROM (
                   SELECT origin, dest, date, scanned_at FROM queries WHERE results IS NOT NULL
                   UNION ALL
                   SELECT origin, dest, date, scanned_at FROM quotes WHERE carry_on_bags = 0)
               WHERE scanned_at <= ? AND scanned_at >= ? GROUP BY origin, dest, date""",
            (scanned_at, oldest)):
        last[(o, d, day)] = s
    planned = set(jobs)
    quotes = []
    for scan in sorted(set(last.values())):
        age = (day0 - date.fromisoformat(scan[:10])).days
        for q in load_quotes(conn, scan):
            key = (q["origin"], q["dest"], q["date"])
            if key in planned and last.get(key) == scan:
                quotes.append(dict(q, age=age))
    return quotes


def flag_flights(quotes, cfg, outbound):
    """Bir yöndeki tüm kullanılabilir uçuşlar, işaretleriyle.

    morning: gidiş, sabah iniş (aynı gün)    late: dönüş, geç kalkış
    midnight: dönüş, gece yarısı kalkış      night: gidiş, gece uçuşu (gece kalkış veya ertesi gün iniş)
    long: süre > long_flight_hours
    """
    home = set(cfg["origins"])
    morning = to_minutes(cfg["morning_arrival_before"])
    late = to_minutes(cfg["late_departure_after"])
    midnight = to_minutes(cfg["midnight_departure_before"])
    long_min = cfg["long_flight_hours"] * 60
    max_h = cfg.get("max_duration_hours")

    flights = []
    for q in quotes:
        if q["price"] is None:  # kur alınamadı; ortak para birimi olmadan karşılaştırılamaz
            continue
        if max_h and q["duration_min"] > max_h * 60:
            continue
        is_out = q["origin"] in home
        if is_out != outbound:
            continue
        airport, home_ap = (q["dest"], q["origin"]) if outbound else (q["origin"], q["dest"])
        if airport not in cfg["airports"] or home_ap not in home:  # config'den çıkarılmış (eski veri)
            continue
        f = dict(q, airport=airport, home=home_ap)
        early_dep = to_minutes(f["dep_time"]) < midnight
        f["morning"] = outbound and "+" not in f["arr_time"] and to_minutes(f["arr_time"]) < morning
        f["late"] = (not outbound) and to_minutes(f["dep_time"]) >= late
        f["midnight"] = (not outbound) and early_dep
        f["night"] = outbound and (early_dep or "+" in f["arr_time"])
        f["long"] = f["duration_min"] > long_min
        flights.append(f)
    return flights


def pick_candidates(quotes, cfg, outbound):
    """Her (kalkış, havalimanı, tarih) için en fazla 2 uçuş seçer.

    (a) en ucuz uçuş
    (b) gidişte sabah inen / dönüşte geç kalkan en ucuz uçuş, (a)'dan farklıysa
    """
    groups = {}
    for f in flag_flights(quotes, cfg, outbound):
        groups.setdefault((f["home"], f["airport"], f["date"]), []).append(f)

    picked = []
    for flights in groups.values():
        flights.sort(key=lambda f: (f["price"], f["duration_min"]))
        cheapest = flights[0]
        picked.append(cheapest)
        good_time = "morning" if outbound else "late"
        if not cheapest[good_time]:
            better = next((f for f in flights if f[good_time]), None)
            if better is not None:
                picked.append(better)
    return picked


def leg_transfer(cfg, f):
    """Bir uçuşun ulaşım maliyeti: gezi tarafındaki havalimanı + (varsa) kalkış havalimanına ulaşım."""
    return cfg["airports"][f["airport"]]["transfer"] + cfg["origin_transfer"].get(f["home"], 0)


def leg_extra(cfg, f):
    """Ek uçuş (ek_ucus): uçuşun gezi tarafındaki grup listedeyse tutarı. Her bacak ayrı sayılır:
    aynı gruba inip oradan dönmek iki ek uçuş (ör. BCN -> Paris ve Paris -> BCN)."""
    return cfg["ek_ucus"].get(cfg["airports"][f["airport"]]["group"], 0)


def leg_cost(cfg, f):
    """Tek bacağın gezi maliyeti: bilet + transfer + (varsa) ek uçuş."""
    return f["price"] + leg_transfer(cfg, f) + leg_extra(cfg, f)


def fit_of(cfg, land_group, ret_group):
    """Uyum: compat boşsa '' (tüm çiftler eşit), tabloda olmayan çift 'iyi'."""
    if not cfg["compat"]:
        return ""
    return cfg["compat"].get(land_group, {}).get(ret_group, "iyi")


def route_label(cfg, land_group, ret_group, land_airport):
    for r in cfg["route_labels"]:
        if land_group not in r["land"] or ret_group not in r["ret"]:
            continue
        if r.get("land_airport") and r["land_airport"] != land_airport:
            continue
        return r
    return None


def build_combos(outs, rets, cfg):
    """Tüm geçerli gidiş × dönüş çiftleri, sıralama puanına göre sıralı."""
    ap = cfg["airports"]
    lo, hi = cfg["trip_nights"]["min"], cfg["trip_nights"]["max"]
    penalty = cfg["medium_penalty"]
    labels = bool(cfg["route_labels"])

    combos = []
    for o in outs:
        o_day = date.fromisoformat(o["date"])
        for r in rets:
            if cfg["require_same_origin"] and r["home"] != o["home"]:
                continue
            nights = (date.fromisoformat(r["date"]) - o_day).days
            # Ertesi gün iniş ve gece yarısı kalkış gezideki geceyi azaltır
            actual = actual_nights(o["date"], o["arr_time"], r["date"], r["dep_time"],
                                   cfg["midnight_departure_before"])
            if not lo <= actual <= hi:
                continue
            lg, rg = ap[o["airport"]]["group"], ap[r["airport"]]["group"]
            fit = fit_of(cfg, lg, rg)
            if fit == "kaçın":
                continue
            transfer = leg_transfer(cfg, o) + leg_transfer(cfg, r)
            extra = leg_extra(cfg, o) + leg_extra(cfg, r)
            total = o["price"] + r["price"] + transfer + extra
            rule = route_label(cfg, lg, rg, o["airport"]) if labels else None

            notes = []
            if o["morning"]:
                notes.append("sabah iniş")
            if r["late"]:
                notes.append("geç dönüş")
            if r["midnight"]:
                notes.append("gece yarısı kalkış")
            if rule and rule.get("require_morning_arrival") and not o["morning"]:
                notes.append(f"{rule['label']} için geç")
            if o["long"]:
                notes.append("gidiş uzun")
            if r["long"]:
                notes.append("dönüş uzun")

            combos.append({
                "out": o,
                "ret": r,
                "nights": nights,
                "actual_nights": actual,
                "fit": fit,
                "route": (rule["label"] if rule else "diğer") if labels else "",
                "transfer": transfer,
                "extra": extra,
                "total": total,
                "score": total + (penalty if fit == "orta" else 0),
                "notes": notes,
                "age": max(o.get("age", 0), r.get("age", 0)),  # fiyatın kaç günlük olduğu (dönüşümlü tarama)
            })
    combos.sort(key=lambda c: (c["score"], c["total"]))
    return combos


def diversified_top(combos, n, per_pair):
    """Sıralı listeden ilk n; aynı (iniş, dönüş) havalimanı çifti en fazla per_pair kez."""
    seen = Counter()
    top = []
    for c in combos:
        k = (c["out"]["home"], c["out"]["airport"], c["ret"]["airport"], c["ret"]["home"])
        if seen[k] < per_pair:
            seen[k] += 1
            top.append(c)
            if len(top) == n:
                break
    return top


def cheapest_outbound(quotes, cfg, n=10):
    """En ucuz n gidiş uçuşu (bilet fiyatı; aynı uçuş bir kez)."""
    uniq = {}
    for f in flag_flights(quotes, cfg, outbound=True):
        k = (f["home"], f["airport"], f["date"], f["airline"], f["dep_time"], f["arr_time"])
        if k not in uniq or f["price"] < uniq[k]["price"]:
            uniq[k] = f
    return sorted(uniq.values(), key=lambda f: (f["price"], f["duration_min"]))[:n]


def outbound_calendar(quotes, cfg, jobs):
    """Gidiş takvimi: satır = havalimanı, sütun = gidiş tarihi, hücre = o günün en ucuz bileti (yoksa None).

    Birden fazla kalkış havalimanı varsa satır etiketi "IST→DUS" gibidir.
    Dönüş: (tarihler, [(satır etiketi, [fiyat|None, ...], satırın en ucuzu|None)])
    """
    home = set(cfg["origins"])
    pairs = list(dict.fromkeys((o, d) for o, d, _ in jobs if o in home))
    dates = sorted({day for o, _, day in jobs if o in home})
    best = {}
    for f in flag_flights(quotes, cfg, outbound=True):
        k = (f["home"], f["airport"], f["date"])
        if k not in best or f["price"] < best[k]:
            best[k] = f["price"]
    rows = []
    for o, ap in pairs:
        prices = [best.get((o, ap, d)) for d in dates]
        have = [p for p in prices if p is not None]
        label = ap if len(cfg["origins"]) == 1 else f"{o}→{ap}"
        rows.append((label, prices, min(have) if have else None))
    return dates, rows


def combos_for_scan(conn, cfg, scanned_at, jobs=None):
    """Bir taramanın teklifleri, aday gidiş/dönüşleri ve sıralı kombinasyonları.

    Dönüşümlü taramada (alternate_dates) her sorgu için en son taranan fiyat kullanılır; jobs = tüm plan.
    """
    if cfg["alternate_dates"]:
        quotes = load_latest_quotes(conn, scanned_at, jobs)
    else:
        quotes = load_quotes(conn, scanned_at)
    outs = pick_candidates(quotes, cfg, outbound=True)
    rets = pick_candidates(quotes, cfg, outbound=False)
    return quotes, outs, rets, build_combos(outs, rets, cfg)


def combo_key(c):
    """Dünden fark anahtarı: (kalkış, iniş havalimanı, gidiş tarihi, dönüş havalimanı, varış, dönüş tarihi)."""
    o, r = c["out"], c["ret"]
    return (o["home"], o["airport"], o["date"], r["airport"], r["home"], r["date"])


def add_diffs(combos, prev_combos):
    """Her kombinasyona 'diff' ekler: toplam − önceki taramada aynı dörtlünün en ucuz toplamı.

    Dörtlü önceki taramada yoksa diff = None ("yeni").
    """
    prev_min = {}
    for c in prev_combos:
        k = combo_key(c)
        if k not in prev_min or c["total"] < prev_min[k]:
            prev_min[k] = c["total"]
    for c in combos:
        p = prev_min.get(combo_key(c))
        c["diff"] = round(c["total"] - p, 2) if p is not None else None


def best_per_route(combos, cfg):
    """Her rota etiketi (A, B, ... , diğer) için en iyi kombinasyon: [(etiket, açıklama, combo|None)].

    'C için geç' gibi işaretli olanlar, işaretsiz bir seçenek varsa ona yer bırakır.
    Rota etiketi tanımlı değilse boş liste.
    """
    if not cfg["route_labels"]:
        return []
    desc = {}
    for r in cfg["route_labels"]:
        desc[r["label"]] = f"{r.get('land_airport') or '/'.join(r['land'])}→{'/'.join(r['ret'])}"
    best = {}
    for c in combos:  # combos puana göre sıralı
        late = any(n.endswith(" için geç") for n in c["notes"])
        if c["route"] not in best or (best[c["route"]][1] and not late):
            best[c["route"]] = (c, late)
    labels = sorted(desc) + ["diğer"]
    return [(lb, desc.get(lb, "diğer çiftler"), best[lb][0] if lb in best else None) for lb in labels]


def cheapest_out_per_group(outs, cfg):
    """Her iniş grubu için en ucuz gidiş: [(grup, uçuş, transfer, maliyet)], maliyet = bilet + transfer
    + ek uçuş. Gruplar config'deki ilk görünme sırasında; ek_ucus tanımlıysa maliyete göre sıralı."""
    ap = cfg["airports"]
    best = {}
    for o in outs:
        g = ap[o["airport"]]["group"]
        cost = leg_cost(cfg, o)
        if g not in best or cost < best[g][1]:
            best[g] = (o, cost)
    order = list(dict.fromkeys(a["group"] for a in ap.values()))
    rows = [(g, best[g][0], leg_transfer(cfg, best[g][0]), best[g][1]) for g in order if g in best]
    if cfg["ek_ucus"]:
        rows.sort(key=lambda row: row[3])
    return rows


def if_you_take(combos, cfg, n_out=5, n_ret=3):
    """En ucuz n_out gidiş (bilet + transfer + ek uçuş) ve her birine uyan en iyi n_ret dönüş.

    Dönüş: [(gidiş, gidiş maliyeti, [kombinasyon, ...])]
    """
    by_out = {}
    for c in combos:  # combos zaten puana göre sıralı
        by_out.setdefault(id(c["out"]), []).append(c)
    outs = sorted(
        (lst[0]["out"] for lst in by_out.values()),
        key=lambda o: (leg_cost(cfg, o), o["duration_min"]),
    )
    return [(o, leg_cost(cfg, o), by_out[id(o)][:n_ret]) for o in outs[:n_out]]
