"""SQLite: fiyat geçmişi (quotes), sorgu sonuçları (queries) ve günlük kur önbelleği (fx)."""

import json
import sqlite3
import ssl
import urllib.request
from datetime import date

import certifi

# python.org Python macOS sertifika deposunu kullanmıyor; certifi'nin sertifikalarını veriyoruz
_SSL = ssl.create_default_context(cafile=certifi.where())
_fx_failed = set()  # bu çalıştırmada alınamayan (base, quote) kur çiftleri (tekrar deneme)
FX_SOURCE = "ECB / frankfurter.dev"

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    scanned_at    TEXT,     -- taramanın başlangıç zamanı (aynı taramanın tüm satırlarında aynı)
    origin        TEXT,
    dest          TEXT,
    date          TEXT,     -- uçuş tarihi YYYY-MM-DD
    carry_on_bags INTEGER,  -- 0 = baz tarife, 1 = Google'dan 1 kabin bagajı dahil istenen fiyat
    price         REAL,     -- config'deki para biriminde fiyat (kur alınamadıysa NULL)
    price_orig    REAL,     -- Google'ın verdiği tutar
    currency_orig TEXT,     -- Google'ın verdiği para birimi
    fx_rate       REAL,     -- 1 birim currency_orig = fx_rate birim (config para birimi)
    airline       TEXT,
    dep_time      TEXT,     -- HH:MM (yerel)
    arr_time      TEXT,     -- HH:MM (yerel), ertesi gün ise "+1" eki
    duration_min  INTEGER,  -- aktarma beklemesi dahil toplam süre
    stops         INTEGER,
    via           TEXT      -- aktarma havalimanları, "/" ile
);
CREATE INDEX IF NOT EXISTS ix_quotes_scan ON quotes(scanned_at);
CREATE TABLE IF NOT EXISTS queries (  -- her baz sorgunun sonucu (boş sorgu atlama, dönüşümlü tarama)
    scanned_at TEXT,
    origin     TEXT,
    dest       TEXT,
    date       TEXT,
    results    INTEGER   -- dönen uçuş sayısı (0 = uçuş yok); istek hata verdiyse NULL
);
CREATE INDEX IF NOT EXISTS ix_queries_route ON queries(origin, dest, date);
DROP TABLE IF EXISTS fx_rates;  -- eski kur önbelleği (yerine fx)
CREATE TABLE IF NOT EXISTS fx (
    day      TEXT,   -- kurun çekildiği gün
    base     TEXT,   -- 1 birim base ...
    quote    TEXT,   -- ... = rate birim quote
    rate     REAL,
    ref_date TEXT,   -- ECB referans tarihi (hafta sonu/tatilde önceki iş günü)
    source   TEXT,
    PRIMARY KEY (day, base, quote)
);
"""


def connect(path):
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    # Eski sürümlerde fiyat sütununun adı price_eur'du; bir kez yeniden adlandır
    cols = {row[1] for row in conn.execute("PRAGMA table_info(quotes)")}
    if "price_eur" in cols and "price" not in cols:
        conn.execute("ALTER TABLE quotes RENAME COLUMN price_eur TO price")
        conn.commit()
    return conn


def insert_quotes(conn, scanned_at, origin, dest, day, carry_on_bags, flights, fx_rate):
    rows = []
    for f in flights:
        price = round(f["price"] * fx_rate, 2) if fx_rate is not None else None
        rows.append((
            scanned_at, origin, dest, day, carry_on_bags,
            price, f["price"], f["currency"], fx_rate,
            f["airline"], f["dep_time"], f["arr_time"], f["duration_min"], f["stops"], f["via"],
        ))
    conn.executemany("INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()


def insert_query(conn, scanned_at, origin, dest, day, results):
    """Sorgu sonucu: uçuş sayısı (0 = uçuş yok) ya da hata için None."""
    conn.execute("INSERT INTO queries VALUES (?,?,?,?,?)", (scanned_at, origin, dest, day, results))
    conn.commit()


def get_rate(conn, base, quote):
    """1 base kaç quote? Günde bir kez frankfurter.dev'den (ECB kurları) çekilir, DB'de saklanır.

    Dönüş: {"rate", "ref_date", "source"} veya servise ulaşılamazsa None.
    """
    if base == quote:
        return {"rate": 1.0, "ref_date": None, "source": None}
    today = date.today().isoformat()
    row = conn.execute(
        "SELECT rate, ref_date, source FROM fx WHERE day = ? AND base = ? AND quote = ?",
        (today, base, quote),
    ).fetchone()
    if row:
        return {"rate": row[0], "ref_date": row[1], "source": row[2]}
    if (base, quote) in _fx_failed:
        return None
    # frankfurter.app -> api.frankfurter.dev/v1 adresine taşındı (aynı servis)
    url = f"https://api.frankfurter.dev/v1/latest?from={base}&to={quote}"
    try:
        with urllib.request.urlopen(url, timeout=15, context=_SSL) as resp:
            data = json.load(resp)
        rate, ref_date = data["rates"][quote], data["date"]
    except Exception:
        _fx_failed.add((base, quote))
        return None
    conn.execute("INSERT OR REPLACE INTO fx VALUES (?,?,?,?,?,?)", (today, base, quote, rate, ref_date, FX_SOURCE))
    conn.commit()
    return {"rate": rate, "ref_date": ref_date, "source": FX_SOURCE}


def get_fx_rate(conn, currency, target):
    """Fiyat çevirme için: 1 birim currency kaç target? Alınamazsa None."""
    fx = get_rate(conn, currency, target)
    return fx["rate"] if fx else None
