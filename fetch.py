"""Tek bir (kalkış, varış, tarih) için Google Flights'tan tek yön uçuşları çeker.

faster-flights kütüphanesini kullanır. Kütüphanenin varsayılan parse'ı sadece
"Diğer uçuşlar" bloğunu okuyup en ucuz / direkt uçuşları kaçırıyor; bu yüzden
HTML'i kendimiz alıp parse_payload(include_top_results=True) ile iki bloğu da okuyoruz.
"""

import json
import re
from datetime import datetime

from fast_flights import FlightQuery, Passengers, Query, create_query, fetch_flights_html
from fast_flights.parser import parse_payload
from selectolax.lexbor import LexborHTMLParser

# faster-flights protobuf'unda bagaj alanı yok. Orijinal fast-flights'taki tanım:
#   Info.baggage = alan 13, Baggage.carry_on_bags = alan 2.
# Protobuf'ta mesajın sonuna eklenen alan mesaja birleşir; bu baytları sorguya ekliyoruz.
# 0x6a = (13 << 3) | 2 (iç içe mesaj), 0x02 = uzunluk, 0x10 = (2 << 3) | 0 (sayı), 0x01 = 1 bagaj
_CARRY_ON_1 = b"\x6a\x02\x10\x01"


class FetchError(Exception):
    """Sorgu başarısız: engellenme, sayfa yapısı değişikliği, para birimi belirsiz vb."""


class BotCheck(FetchError):
    """Google robot doğrulama sayfası ('Verifying...') veya 429 'çok fazla istek' döndü."""


# Robot doğrulama / engel sayfalarının başlıklarında geçen kelimeler (küçük harf)
_BOT_TITLES = ("verifying", "unusual traffic", "sorry", "captcha")


# HTML içindeki biçimlendirilmiş fiyatlardan para birimini tanımak için (simgesi olanlar).
# Simgesi listede olmayan para birimleri kodla aranır: "CHF 120".
_CURRENCY_PATTERNS = {
    "EUR": r"€\s?\d",
    "TRY": r"(?:TRY|₺)\s?\d",
    "USD": r"(?:US)?\$\s?\d",
    "GBP": r"£\s?\d",
}


def detect_currency(html, expected=None):
    """Sayfadaki fiyat yazılarına bakıp para birimini tahmin eder. Belirsizse None.

    expected: istenen para birimi; simge listesinde yoksa kod olarak aranır.
    """
    patterns = dict(_CURRENCY_PATTERNS)
    if expected and expected not in patterns:
        patterns[expected] = rf"{re.escape(expected)}\s?\d"
    counts = {cur: len(re.findall(pat, html)) for cur, pat in patterns.items()}
    best = max(counts, key=counts.get)
    if counts[best] == 0:
        return None
    others = sum(v for k, v in counts.items() if k != best)
    # Baskın para birimi açık ara önde değilse belirsiz say
    return best if counts[best] >= 3 * others else None


def _hm(t):
    """Google sıfır olan saat/dakikayı atıyor: [8] = 08:00, [None, 31] = 00:31."""
    t = [*(t or []), None, None]
    return (t[0] or 0, t[1] or 0)


def _dt(sd):
    """fast_flights SimpleDatetime -> datetime (yerel saat)."""
    y, m, d = sd.date
    hh, mm = _hm(sd.time)
    return datetime(y, m, d, hh, mm)


def _total_minutes(legs):
    """Uçuş süreleri + aktarma bekleme süreleri (dakika).

    Aktarma aynı havalimanında olduğu için yerel saat farkı doğru beklemeyi verir.
    """
    total = sum(leg.duration for leg in legs)
    for a, b in zip(legs, legs[1:]):
        total += int((_dt(b.departure) - _dt(a.arrival)).total_seconds() // 60)
    return total


def fetch_one(origin, dest, date, currency="EUR", language="en-GB", carry_on_bags=0):
    """Bir tarih için tüm tek yön uçuşları döndürür.

    carry_on_bags=1: Google'dan 1 kabin bagajı ücreti dahil fiyat ister.
    Dönüş: (uçuş listesi, bilgi sözlüğü)
      uçuş: price, currency, airline, dep_time, arr_time, duration_min, stops, via
      bilgi: currency, google_cheapest, n_results
    Hata olursa FetchError fırlatır; boş sonuç hata değildir (boş liste döner).
    """
    q = create_query(
        flights=[FlightQuery(date=date, from_airport=origin, to_airport=dest)],
        trip="one-way",
        seat="economy",
        passengers=Passengers(adults=1),
        language=language,
        currency=currency,
    )
    if carry_on_bags:
        if carry_on_bags != 1:
            raise ValueError("şimdilik sadece carry_on_bags=0 veya 1 destekleniyor")
        q.to_bytes = lambda: Query.to_bytes(q) + _CARRY_ON_1
    try:
        html = fetch_flights_html(q)
    except Exception as e:  # ağ hatası, HTTP 4xx/5xx, zaman aşımı
        if "429" in str(e):
            raise BotCheck(f"çok fazla istek (429): {e}") from e
        raise FetchError(f"istek başarısız: {e}") from e

    page = LexborHTMLParser(html)
    script = page.css_first(r"script.ds\:1")
    if script is None:
        title = page.css_first("title")
        title = title.text().strip()[:80] if title else "?"
        if any(w in title.lower() for w in _BOT_TITLES):
            raise BotCheck(f"robot doğrulama sayfası (başlık: '{title}', boyut: {len(html)} bayt)")
        raise FetchError(
            f"sayfada uçuş verisi yok (Google engellemiş veya sayfa yapısı değişmiş olabilir; "
            f"sayfa başlığı: '{title}', boyut: {len(html)} bayt)"
        )
    try:
        raw = script.text().split("data:", 1)[1].rsplit(",", 1)[0]
        payload = json.loads(raw)
        results = parse_payload(payload, include_top_results=True)
    except Exception as e:
        raise FetchError(f"veri okunamadı (sayfa yapısı değişmiş olabilir): {e}") from e

    info = {
        "currency": None,
        "google_cheapest": results.metadata.shopping.cheapest_price if results.metadata.shopping else None,
        "n_results": len(results),
    }
    if not results:
        return [], info

    page_currency = detect_currency(html, currency)
    if page_currency is None:
        raise FetchError("fiyatların para birimi tespit edilemedi")
    info["currency"] = page_currency

    flights = []
    for r in results:
        legs = r.flights
        if not legs or r.price is None:
            continue
        dep, arr = _dt(legs[0].departure), _dt(legs[-1].arrival)
        day_shift = (arr.date() - dep.date()).days
        arr_time = arr.strftime("%H:%M") + (f"+{day_shift}" if day_shift else "")
        flights.append({
            "price": r.price,
            "currency": page_currency,
            "airline": ", ".join(r.airlines),
            "dep_time": dep.strftime("%H:%M"),
            "arr_time": arr_time,
            "duration_min": _total_minutes(legs),
            "stops": len(legs) - 1,
            "via": "/".join(leg.to_airport.code for leg in legs[:-1]),
        })

    # Güvenlik kontrolü: Google'ın "en ucuz" dediğini biz de görmeliyiz
    gc = info["google_cheapest"]
    if gc is not None and flights and min(f["price"] for f in flights) > gc:
        info["warning"] = f"Google en ucuz {gc} diyor ama okunan en ucuz {min(f['price'] for f in flights)}; sonuç eksik olabilir"

    return flights, info


if __name__ == "__main__":
    # Tek sorgu testi: python fetch.py IST BER 2027-03-10 [bagaj=0|1]
    import sys

    if len(sys.argv) < 4:
        sys.exit("kullanım: python fetch.py KALKIŞ VARIŞ YYYY-AA-GG [bagaj=0|1]")
    o, d, dt = sys.argv[1:4]
    bags = int(sys.argv[4]) if len(sys.argv) >= 5 else 0
    rows, info = fetch_one(o, d, dt, carry_on_bags=bags)
    print(f"{o} -> {d}  {dt}  bagaj={bags}   bilgi: {info}")
    print(f"{'fiyat':>6} {'pb':3}  {'havayolu':22} {'kalkış':6} {'varış':8} {'süre':>6} aktarma")
    for f in sorted(rows, key=lambda x: x["price"]):
        h, m = divmod(f["duration_min"], 60)
        via = f" ({f['via']})" if f["via"] else ""
        print(f"{f['price']:>6} {f['currency']:3}  {f['airline'][:22]:22} {f['dep_time']:6} {f['arr_time']:8} {h:>2}s{m:02d}dk {f['stops']}{via}")
