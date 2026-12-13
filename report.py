"""Terminal tabloları, CSV çıktısı, özet dosyası ve havayolu kapsamı.

Görünüm ayarları config'den gelir: main/kesif başta report.setup(cfg) çağırır.
"""

import csv
from collections import defaultdict
from datetime import date

AYLAR = ["", "Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
GUNLER = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£", "TRY": "₺", "JPY": "¥", "INR": "₹"}

# ── Görünüm ayarları (setup ile config'den) ──
SYM = "€"           # ana para birimi simgesi
CUR2 = None         # ikinci para birimi etiketi (ör. "TL"); None = gösterilmez
SHOW_ROUTE = False  # rota etiketleri tanımlı mı (route_labels)
SHOW_FIT = False    # uyum matrisi tanımlı mı (compat)
SHOW_EXTRA = False  # ek uçuş tanımlı mı (ek_ucus)
SHOW_AGE = False    # dönüşümlü tarama: CSV'de fiyatın kaç günlük olduğu
SHOW_ORIGIN = False  # birden fazla kalkış havalimanı var mı
TRAVELERS = 1


def setup(cfg):
    global SYM, CUR2, SHOW_ROUTE, SHOW_FIT, SHOW_EXTRA, SHOW_AGE, SHOW_ORIGIN, TRAVELERS
    SYM = SYMBOLS.get(cfg["currency"], cfg["currency"])
    CUR2 = cfg["second_currency"]["label"] if cfg["second_currency"] else None
    SHOW_ROUTE = bool(cfg["route_labels"])
    SHOW_FIT = bool(cfg["compat"])
    SHOW_EXTRA = bool(cfg["ek_ucus"])
    SHOW_AGE = cfg["alternate_dates"]
    SHOW_ORIGIN = len(cfg["origins"]) > 1
    TRAVELERS = cfg["travelers"]


def footer_notes():
    many = (f"Fiyatlar 1 kişilik; satın almadan önce {TRAVELERS} kişilik aramayla teyit et "
            f"(en ucuz fiyattan {TRAVELERS} koltuk kalmamış olabilir).") if TRAVELERS > 1 else "Fiyatlar 1 kişilik."
    return [
        "Fiyatlar en ucuz tarife; kabin bagajı genelde dahil değil, havayolu sitesinden kontrol et.",
        many,
        f"Transfer {SYM}{' ve ek uçuş' if SHOW_EXTRA else ''} tahmindir (config.yaml). "
        f"Toplam = gidiş + dönüş + transfer{' + ek uçuş' if SHOW_EXTRA else ''}"
        + ("; sıralama 'orta' uyuma ceza ekler." if SHOW_FIT else "."),
    ]


# ── Biçimlendirme yardımcıları ──

def tr_date(iso):
    d = date.fromisoformat(iso)
    return f"{d.day:2d} {AYLAR[d.month]} {GUNLER[d.weekday()]}"


def times(f):
    return f"{f['dep_time']}→{f['arr_time']}"


def via(f):
    return f["via"] if f["stops"] else "direkt"


def cut(s, n):
    return s if len(s) <= n else s[: n - 1] + "…"


def amt(x):
    """Tutar: 100.0 -> '100', 12.5 -> '12.5'."""
    return f"{x:g}"


def to_cur2(amount, rate2):
    """Ana para birimi -> ikinci para birimi, tam sayıya yuvarlı. Kur yoksa None."""
    return round(amount * rate2) if rate2 else None


def fmt2(amount, rate2):
    """Ekranda ikinci para birimi: binlik ayırıcı nokta (11.392). Kur yoksa boş."""
    v = to_cur2(amount, rate2)
    return f"{v:,}".replace(",", ".") if v is not None else ""


def money(amount, rate2):
    """'193 € (10.724 TL)'; ikinci para birimi yoksa '193 €'."""
    return f"{amt(amount)} {SYM}" + (f" ({fmt2(amount, rate2)} {CUR2})" if CUR2 and rate2 else "")


def fx_line(fx):
    """'Kur: 1 € = 55,57 TL (...)'. İkinci para birimi tanımlı değilse boş."""
    if not CUR2:
        return ""
    if not fx:
        return f"Kur: alınamadı ({CUR2} sütunları boş)"
    rate = f"{fx['rate']:.2f}".replace(".", ",")
    return f"Kur: 1 {SYM} = {rate} {CUR2} ({fx['ref_date']}, {fx['source']})"


def hours(mins):
    return f"{mins // 60}s{mins % 60:02d}"


def signed(d):
    """+5 / -12 / 0"""
    return "0" if d == 0 else f"{d:+g}"


def fmt_diff(c):
    """Tablodaki 'dünden fark': önceki tarama yoksa boş, kombinasyon önceki taramada yoksa 'yeni'."""
    if "diff" not in c:
        return ""
    return "yeni" if c["diff"] is None else signed(c["diff"])


def nights_txt(c):
    """'10' veya gece yarısı kalkışta '11 (fiilen 10)'."""
    n, a = c["nights"], c["actual_nights"]
    return str(n) if n == a else f"{n} (fiilen {a})"


def nights_long(c):
    """Metin içinde: '10 gece' veya '10 gece, fiilen 8'."""
    n, a = c["nights"], c["actual_nights"]
    return f"{n} gece" if n == a else f"{n} gece, fiilen {a}"


def out_notes(f):
    """Gidiş uçuşu işaretleri."""
    return [x for x, ok in [("sabah iniş", f["morning"]), ("gece uçuşu", f["night"]), ("uzun", f["long"])] if ok]


def land(f):
    """Gidiş: 'DUS' veya birden fazla kalkışta 'IST→DUS'."""
    return f"{f['home']}→{f['airport']}" if SHOW_ORIGIN else f["airport"]


def back(f):
    """Dönüş: 'DUS' veya birden fazla kalkışta 'DUS→IST'."""
    return f"{f['airport']}→{f['home']}" if SHOW_ORIGIN else f["airport"]


def land_w():
    return 8 if SHOW_ORIGIN else 4


def headline(best, prev_best, prev_scan, change, rate2):
    """En üstteki satır: bugünün en iyi toplamı vs önceki günün en iyi toplamı."""
    if best is None:
        return "Bugün geçerli kombinasyon yok."
    t = f"Bugün en iyi: {money(best['total'], rate2)}" + (f", rota {best['route']}" if SHOW_ROUTE else "")
    if prev_best is None:
        return t + (f" · önceki taramada ({prev_scan[:10]}) kombinasyon yok" if prev_scan
                    else " · önceki tarama yok, fark hesaplanamadı")
    return t + f" · önceki en iyi ({prev_scan[:10]}): {amt(prev_best['total'])} {SYM} · fark {signed(change)} {SYM}"


def cheapest_line(c, rate2):
    """Uyum cezası olmadan, sadece gerçek toplama göre en ucuz kombinasyon (uyum matrisi yoksa boş)."""
    if c is None or not SHOW_FIT:
        return ""
    o, r = c["out"], c["ret"]
    kind = f"rota {c['route']} (uyum {c['fit']})" if SHOW_ROUTE else f"uyum {c['fit']}"
    return (f"Cezasız en ucuz: {money(c['total'], rate2)} — {kind}, "
            f"{land(o)} → {back(r)}, {tr_date(o['date']).strip()} → {tr_date(r['date']).strip()} "
            f"({nights_long(c)})")


# ── Ana tablo ──

def cols():
    """(kimlik, başlık, genişlik, hizalama). Gizlenen sütunlar listede yok."""
    c = [("i", "#", 2, ">")]
    if SHOW_ROUTE:
        c.append(("route", "rota", 5, "<"))
    c += [
        ("land", "iniş", land_w(), "<"), ("odate", "gidiş tarihi", 10, "<"), ("otime", "gidiş saati", 13, "<"),
        ("oair", "havayolu", 18, "<"), ("ovia", "akt.", 7, "<"), ("back", "dönüş", 8 if SHOW_ORIGIN else 5, "<"),
        ("rdate", "dönüş tarihi", 12, "<"), ("rtime", "dönüş saati", 13, "<"), ("rair", "havayolu", 18, "<"),
        ("rvia", "akt.", 7, "<"), ("nights", "gece", 14, "<"), ("oprice", f"gidiş{SYM}", 6, ">"),
        ("rprice", f"dönüş{SYM}", 6, ">"), ("transfer", f"transf{SYM}", 7, ">"),
    ]
    if SHOW_EXTRA:
        c.append(("extra", f"ek uçuş{SYM}", 8, ">"))
    c.append(("total", f"toplam{SYM}", 7, ">"))
    if CUR2:
        c.append(("total2", f"toplam {CUR2}", 9, ">"))
    c.append(("diff", f"dünden{SYM}", 7, ">"))
    if SHOW_FIT:
        c.append(("fit", "uyum", 4, "<"))
    c.append(("notes", "notlar", 0, "<"))
    return c


def _row(values):
    """values: kimlik -> değer. İlk eksik sütunda durur (ör. 'kombinasyon yok' satırı)."""
    out = []
    for key, _, w, a in cols():
        if key not in values:
            break
        v = values[key]
        out.append(f"{v:{a}{w}}" if w else str(v))
    return "  ".join(out)


def _header():
    return _row({key: head for key, head, _, _ in cols()})


def combo_values(i, c, rate2):
    o, r = c["out"], c["ret"]
    return {
        "i": i, "route": c["route"], "land": land(o), "odate": tr_date(o["date"]), "otime": times(o),
        "oair": cut(o["airline"], 18), "ovia": cut(via(o), 7), "back": back(r), "rdate": tr_date(r["date"]),
        "rtime": times(r), "rair": cut(r["airline"], 18), "rvia": cut(via(r), 7), "nights": nights_txt(c),
        "oprice": amt(o["price"]), "rprice": amt(r["price"]), "transfer": amt(c["transfer"]),
        "extra": amt(c["extra"]), "total": amt(c["total"]), "total2": fmt2(c["total"], rate2), "diff": fmt_diff(c),
        "fit": c["fit"], "notes": ", ".join(c["notes"]),
    }


def print_top(top, rate2, per_pair):
    rank = "toplam + 'orta' cezası" if SHOW_FIT else "toplam"
    print(f"\nEN İYİ {len(top)} KOMBİNASYON (baz fiyat; sıralama = {rank}; "
          f"aynı iniş+dönüş havalimanı çifti en fazla {per_pair} kez)")
    header = _header()
    print(header)
    print("-" * len(header))
    for i, c in enumerate(top, 1):
        print(_row(combo_values(i, c, rate2)))


def print_routes(routes, rate2):
    if not routes:  # rota etiketi tanımlı değil
        return
    print("\nROTA BAŞINA EN İYİ")
    header = _header()
    print(header)
    print("-" * len(header))
    for label, desc, c in routes:
        if c:
            print(_row(combo_values("", c, rate2)))
        else:
            print(_row({"i": "", "route": label, "land": f"kombinasyon yok ({desc})"}))


def print_cheapest_outbound(flights, rate2):
    w = land_w()
    print(f"\nEN UCUZ {len(flights)} GİDİŞ (bilet fiyatı)")
    print(f"  {'#':>2}  {'iniş':{w}}  {'tarih':10}  {'saat':13}  {'havayolu':24}  {'akt.':7}  {'süre':6}  "
          f"{SYM:>4}  " + (f"{CUR2:>6}  " if CUR2 else "") + "not")
    for i, f in enumerate(flights, 1):
        print(f"  {i:>2}  {land(f):{w}}  {tr_date(f['date']):10}  {times(f):13}  {cut(f['airline'], 24):24}  "
              f"{cut(via(f), 7):7}  {hours(f['duration_min']):6}  {amt(f['price']):>4}  "
              + (f"{fmt2(f['price'], rate2):>6}  " if CUR2 else "") + ", ".join(out_notes(f)))


def print_calendar(dates, rows):
    w = land_w()
    print(f"\nGİDİŞ TAKVİMİ (o gün o havalimanına en ucuz bilet, {SYM}; * = satırın en ucuzu; - = uçuş yok)")
    print(f"  {'iniş':{w}}  " + "".join(f"{tr_date(d).strip():>11}" for d in dates))
    for label, prices, low in rows:
        cells = ["-" if p is None else amt(p) + ("*" if p == low else " ") for p in prices]
        print(f"  {label:{w}}  " + "".join(f"{c:>11}" for c in cells))


def print_group_cheapest(rows):
    """rows: [(grup, uçuş, transfer, maliyet)]; ek uçuş tanımlıysa 'ek uçuş dahil' (= maliyet) sütunu."""
    w = land_w()
    extra_head = f"  {'ek uçuş dahil' + SYM:>14}" if SHOW_EXTRA else ""
    print(f"\nHER İNİŞ GRUBU İÇİN EN UCUZ GİDİŞ (fiyat + transfer{' + ek uçuş' if SHOW_EXTRA else ''})")
    print(f"  {'grup':4}  {'iniş':{w}}  {'tarih':10}  {'saat':13}  {'havayolu':24}  {'akt.':7}  "
          f"{'fiyat' + SYM:>6}  {'transf' + SYM:>7}{extra_head}  {'süre':6}  not")
    for g, o, transfer, cost in rows:
        note = ", ".join(out_notes(o))
        extra = f"  {amt(cost):>14}" if SHOW_EXTRA else ""
        print(f"  {g:4}  {land(o):{w}}  {tr_date(o['date']):10}  {times(o):13}  {cut(o['airline'], 24):24}  "
              f"{cut(via(o), 7):7}  {amt(o['price']):>6}  {amt(transfer):>7}{extra}  {hours(o['duration_min']):6}  {note}")


# Gidişe ait notlar başlık satırında zaten var; dönüş satırlarında tekrar etme
OUT_ONLY = {"sabah iniş", "gidiş uzun"}


def print_if_you_take(blocks, rate2):
    """blocks: [(gidiş, gidiş maliyeti, kombinasyonlar)]; ek uçuş tanımlıysa bilet fiyatının yanında 'ek uçuş dahil'."""
    cost_txt = "fiyat + transfer + ek uçuş" if SHOW_EXTRA else "fiyat + transfer"
    print(f"\n\"BU GİDİŞİ ALIRSAN\" — en ucuz 5 gidiş ({cost_txt}) ve şu an uyan en iyi 3 dönüş")
    for k, (o, cost, combos) in enumerate(blocks, 1):
        print(f"\n  {k}) GİDİŞ {land(o)} {tr_date(o['date'])} {times(o)}  {o['airline']} ({via(o)})  {amt(o['price'])} {SYM}"
              + (f"  (ek uçuş dahil {amt(cost)} {SYM})" if SHOW_EXTRA else "")
              + ("  [sabah iniş]" if o["morning"] else "") + ("  [uzun]" if o["long"] else ""))
        for c in combos:
            r = c["ret"]
            print(f"       → dönüş {back(r)} {tr_date(r['date'])} {times(r):13} {cut(r['airline'], 20):20} {cut(via(r), 7):7} "
                  f"{amt(r['price']):>4} {SYM}  {nights_long(c):>17}  toplam {amt(c['total']):>4} {SYM} "
                  + (f"({fmt2(c['total'], rate2):>6} {CUR2})  " if CUR2 and rate2 else " ")
                  + (f"rota {c['route']:5} " if SHOW_ROUTE else "")
                  + (f"uyum {c['fit']:4} " if SHOW_FIT else "")
                  + ", ".join(x for x in c["notes"] if x not in OUT_ONLY))


def print_footer(warnings):
    print()
    for w in warnings:
        print(f"UYARI: {w}")
    for line in footer_notes():
        print(f"Not: {line}")


# ── CSV (Türkçe Excel: ';' ayırıcı, ondalık virgül, utf-8-sig) ──

def _csv_full_header():
    h = [
        "sıra", "rota", "iniş", "gidiş tarihi", "gidiş kalkış", "gidiş varış", "gidiş havayolu", "gidiş aktarma",
        "gidiş süre dk", "dönüş şehri", "dönüş tarihi", "dönüş kalkış", "dönüş varış", "dönüş havayolu",
        "dönüş aktarma", "dönüş süre dk", "gece", "fiili gece", f"gidiş {SYM}", f"dönüş {SYM}", f"transfer {SYM}",
        f"ek uçuş {SYM}", f"gerçek toplam {SYM}", "sıralama puanı", "uyum", "notlar",
    ]
    if CUR2:
        h += [f"toplam_{CUR2.lower()}", "kur"]
    return h + ["fiyat yaşı (gün)", f"dünden fark {SYM}"]


def _csv_hidden():
    """Rota etiketi / uyum matrisi / ek uçuş / dönüşümlü tarama yoksa o sütunlar CSV'de de yok."""
    hidden = set()
    if not SHOW_AGE:
        hidden.add("fiyat yaşı (gün)")
    if not SHOW_EXTRA:
        hidden.add(f"ek uçuş {SYM}")
    if not SHOW_ROUTE:
        hidden.add("rota")
    if not SHOW_FIT:
        hidden |= {"sıralama puanı", "uyum"}
    return hidden


def csv_header():
    return [h for h in _csv_full_header() if h not in _csv_hidden()]


def num(x, digits=2):
    """CSV sayısı Türkçe Excel için: ondalık virgül (55,5669), tam sayıda ondalık yok (100)."""
    if x is None or x == "":
        return ""
    return f"{x:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")


def write_csv(path, combos, rate2):
    """combos sırasıyla yazar (sıra = 1, 2, ...)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig: Excel Türkçe karakterleri doğru açsın
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        full, hidden = _csv_full_header(), _csv_hidden()
        w.writerow(csv_header())
        for i, c in enumerate(combos, 1):
            o, r = c["out"], c["ret"]
            diff = fmt_diff(c)
            row = [
                i, c["route"], land(o), o["date"], o["dep_time"], o["arr_time"], o["airline"], via(o),
                o["duration_min"], back(r), r["date"], r["dep_time"], r["arr_time"], r["airline"],
                via(r), r["duration_min"], c["nights"], c["actual_nights"], num(o["price"]), num(r["price"]),
                num(c["transfer"]), num(c["extra"]), num(c["total"]), num(c["score"]), c["fit"], ", ".join(c["notes"]),
            ]
            if CUR2:
                row += [to_cur2(c["total"], rate2) if rate2 else "", num(rate2, 4)]
            row.append(c["age"])
            row.append(num(c["diff"]) if diff not in ("", "yeni") else diff)
            w.writerow([v for h, v in zip(full, row) if h not in hidden])


def write_gidis_csv(path, flights, dates, rows, rate2):
    """İki bölüm: en ucuz gidişler ve gidiş takvimi."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([f"EN UCUZ {len(flights)} GİDİŞ"])
        w.writerow(["sıra", "iniş", "tarih", "kalkış", "varış", "havayolu", "aktarma", "süre dk", "süre", SYM]
                   + ([CUR2] if CUR2 else []) + ["notlar"])
        for i, x in enumerate(flights, 1):
            w.writerow([i, land(x), x["date"], x["dep_time"], x["arr_time"], x["airline"], via(x),
                        x["duration_min"], hours(x["duration_min"]), num(x["price"])]
                       + ([to_cur2(x["price"], rate2) if rate2 else ""] if CUR2 else []) + [", ".join(out_notes(x))])
        w.writerow([])
        w.writerow([f"GİDİŞ TAKVİMİ (o gün o havalimanına en ucuz bilet, {SYM} — uçuş yoksa -)"])
        w.writerow(["iniş", *[tr_date(d).strip() for d in dates], f"en ucuz {SYM}", "en ucuz gün"])
        for label, prices, low in rows:
            low_days = ", ".join(tr_date(d).strip() for d, p in zip(dates, prices) if p is not None and p == low)
            w.writerow([label, *["-" if p is None else num(p) for p in prices], num(low), low_days])


# ── Özet dosyası (output/latest_ozet.md) ──

def _flight_md(f, outbound):
    return (f"{land(f) if outbound else back(f)} {tr_date(f['date']).strip()} {times(f)}, {f['airline']}, "
            f"{via(f)}, {amt(f['price'])} {SYM}")


def _combo_cols():
    return (["gidiş", "dönüş", "gece", f"toplam {SYM}"] + ([f"toplam {CUR2}"] if CUR2 else [])
            + [f"dünden fark {SYM}", "notlar"])


def _combo_md(c, rate2):
    """Markdown tablo hücreleri: gidiş | dönüş | gece | toplam | (ikinci para birimi) | dünden fark | notlar"""
    return ([_flight_md(c["out"], True), _flight_md(c["ret"], False), nights_txt(c), amt(c["total"])]
            + ([fmt2(c["total"], rate2)] if CUR2 else []) + [fmt_diff(c), ", ".join(c["notes"])])


def write_ozet(path, scanned_at, stats, fx, head, cheapest, top, routes, outs, cal, rate2, warnings):
    """Her taramadan sonra üzerine yazılan kısa özet."""
    md = lambda cells: "| " + " | ".join(cells) + " |"
    cols_ = _combo_cols()
    lines = ["# Uçuş takip özeti", "", f"- Tarama: {scanned_at.replace('T', ' ')[:16]} · {stats}"]
    if fx_line(fx):
        lines.append(f"- {fx_line(fx)}")
    lines.append(f"- **{head}**")
    if cheapest:
        lines.append(f"- {cheapest}")
    lead = ["#", "rota"] if SHOW_ROUTE else ["#"]
    lines += ["", f"## En iyi {len(top)} kombinasyon", "", md(lead + cols_), md(["---"] * (len(cols_) + len(lead)))]
    lines += [md([str(i)] + ([c["route"]] if SHOW_ROUTE else []) + _combo_md(c, rate2)) for i, c in enumerate(top, 1)]
    if routes:
        lines += ["", "## Rota başına en iyi", "", md(["rota", *cols_]), md(["---"] * (len(cols_) + 1))]
        for label, desc, c in routes:
            name = f"{label} ({desc})"
            lines.append(md([name, *_combo_md(c, rate2)]) if c else md([name, "kombinasyon yok", *[""] * (len(cols_) - 1)]))
    out_cols = ["#", "iniş", "tarih", "saat", "havayolu", "aktarma", "süre", SYM] + ([CUR2] if CUR2 else []) + ["not"]
    lines += ["", f"## En ucuz {len(outs)} gidiş", "", md(out_cols), md(["---"] * len(out_cols))]
    lines += [md([str(i), land(f), tr_date(f["date"]).strip(), times(f), f["airline"], via(f),
                  hours(f["duration_min"]), amt(f["price"])] + ([fmt2(f["price"], rate2)] if CUR2 else [])
                 + [", ".join(out_notes(f))])
              for i, f in enumerate(outs, 1)]
    dates, rows = cal
    lines += ["", "## Gidiş takvimi", "", f"O gün o havalimanına en ucuz bilet ({SYM}). **Kalın** = satırın en ucuzu, - = uçuş yok.", "",
              md(["iniş", *[tr_date(d).strip() for d in dates]]), md(["---"] * (len(dates) + 1))]
    for label, prices, low in rows:
        lines.append(md([label, *["-" if p is None else (f"**{amt(p)}**" if p == low else amt(p)) for p in prices]]))
    lines += ["", "## Uyarılar", ""] + [f"- {w}" for w in warnings or ["Yok."]]
    check = f" Satın almadan önce {TRAVELERS} kişilik aramayla teyit et." if TRAVELERS > 1 else ""
    lines += ["", "_Fiyatlar 1 kişilik, en ucuz tarife (kabin bagajı genelde dahil değil), tahmini transfer dahil."
                  f"{check}_", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def telegram_summary(scanned_at, stats, head, cheapest, top, rate2, warnings, html_path=None):
    """Telefonda okunacak kısa günlük özet (Telegram): üst satırlar, en iyi 5, uyarılar."""
    lines = [f"Tarama {scanned_at.replace('T', ' ')[:16]} · {stats}", "", head]
    if cheapest:
        lines.append(cheapest)
    if top:
        lines += ["", f"En iyi {len(top)}:"]
    for i, c in enumerate(top, 1):
        o, r = c["out"], c["ret"]
        route = f"{c['route']} · " if SHOW_ROUTE else ""
        diff = fmt_diff(c)
        diff = "" if diff == "" else (" · yeni" if diff == "yeni" else f" · dünden {diff} {SYM}")
        lines += [
            f"{i}) {route}{land(o)} {tr_date(o['date']).strip()} {times(o)} {o['airline']} ({via(o)})",
            f"   dönüş {back(r)} {tr_date(r['date']).strip()} {times(r)} {r['airline']} ({via(r)})",
            f"   {money(c['total'], rate2)} · {nights_long(c)}{diff}",
        ]
    if warnings:
        lines += ["", "Uyarılar:"] + [f"- {w}" for w in warnings]
    if html_path:
        lines += ["", f"Ayrıntı: {html_path}"]
    return "\n".join(lines)


def write_failed_ozet(path, when, reason):
    """Tarama yarıda kaldıysa özet dosyasına bunu yaz (eski özet bugüne aitmiş gibi durmasın)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Uçuş takip özeti\n\n"
        f"**TARAMA DURDU** ({when}): {reason}\n\n"
        "Bugün yeni fiyat yok. output/ içindeki CSV'ler önceki taramaya ait. Ayrıntı: logs/\n",
        encoding="utf-8",
    )


# ── Kapsam ──

def print_coverage(quotes, expected_jobs):
    """Havayolu başına kaç rotada (kalkış->varış çifti) görüldü + verisi olmayan sorgular."""
    routes = defaultdict(set)
    counts = defaultdict(int)
    for q in quotes:
        for airline in q["airline"].split(", "):
            routes[airline].add(f"{q['origin']}->{q['dest']}")
            counts[airline] += 1
    all_routes = {f"{q['origin']}->{q['dest']}" for q in quotes}
    print(f"\nHAVAYOLU KAPSAMI (taramada {len(all_routes)} rotada veri var)")
    print(f"  {'havayolu':28} {'rota':>4} {'teklif':>6}  rotalar")
    for airline in sorted(routes, key=lambda a: (-len(routes[a]), a)):
        rs = sorted(routes[airline])
        print(f"  {cut(airline, 28):28} {len(rs):>4} {counts[airline]:>6}  {', '.join(rs)}")

    have = {(q["origin"], q["dest"], q["date"]) for q in quotes}
    missing = [j for j in expected_jobs if j not in have]
    if missing:
        print(f"\n  Verisi olmayan {len(missing)} sorgu (uçuş yok veya hata): "
              + ", ".join(f"{o}->{d} {day[5:]}" for o, d, day in missing))
    return len(missing)
