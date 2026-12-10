"""Ayar sihirbazı: birkaç soru sorar, girdileri doğrular ve config.yaml yazar.

Kullanım:  python ayarla.py

Sihirbaz temel ayarları sorar (kalkış, varış havalimanları, tarihler, gece sayısı,
para birimi, bildirim eşiği, tarama saati). Uyum matrisi (compat), rota etiketleri
(route_labels) ve keşif taraması gibi ileri ayarlar için config.yaml'ı elle düzenle;
her anahtarın açıklaması config.example.yaml dosyasında.
"""

import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

import yaml

import config

ROOT = Path(__file__).parent
CONFIG = ROOT / "config.yaml"
MAX_REQUESTS = 400       # bundan fazlası günde bir kez için bile çok: uyar
MAX_DAYS_AHEAD = 330     # Google Flights yaklaşık bu kadar ileriyi gösteriyor
DELAY_AVG = 3.5 + 2      # istek arası ortalama bekleme + yaklaşık istek süresi (sn)


# ── Soru sorma ──

def ask(prompt, parse=str, default=None, optional=False, input_fn=input):
    """Geçerli bir cevap gelene kadar sorar. Boş cevap: varsa varsayılan, optional ise None."""
    hint = f" [{default}]" if default is not None else (" [boş geç]" if optional else "")
    while True:
        text = input_fn(f"{prompt}{hint}: ").strip()
        if not text:
            if default is not None:
                text = str(default)
            elif optional:
                return None
            else:
                print("  Bu soru boş bırakılamaz.")
                continue
        try:
            return parse(text)
        except ValueError as e:
            print(f"  {e}")


def ask_yes(prompt, default=True, input_fn=input):
    return ask(prompt, parse_yes, "E" if default else "H", input_fn=input_fn)


# ── Cevap çözümleyicileri (hatalıysa ValueError) ──

def parse_yes(text):
    t = text.strip().lower()
    if t in ("e", "evet", "y", "yes"):
        return True
    if t in ("h", "hayır", "hayir", "n", "no"):
        return False
    raise ValueError("E (evet) veya H (hayır) yaz")


def parse_codes(text):
    """'adb, ist' -> ['ADB', 'IST']; tekrar edenler bir kez."""
    codes = [config.parse_iata(c) for c in re.split(r"[\s,;]+", text) if c]
    if not codes:
        raise ValueError("en az bir kod gerekli")
    return list(dict.fromkeys(codes))


def parse_money(text):
    try:
        v = float(text.replace(",", "."))
    except ValueError:
        raise ValueError(f"'{text}' sayı değil (ör. 12 veya 7,5)") from None
    if v < 0:
        raise ValueError("negatif olamaz")
    return int(v) if v == int(v) else v


def parse_count(lo, hi):
    def parse(text):
        try:
            v = int(text)
        except ValueError:
            raise ValueError(f"'{text}' tam sayı değil") from None
        if not lo <= v <= hi:
            raise ValueError(f"{lo} ile {hi} arasında olmalı")
        return v
    return parse


def parse_currency(text):
    code = text.strip().upper()
    if not config.CURRENCY_RE.match(code):
        raise ValueError(f"'{text}' 3 harfli para birimi kodu değil (ör. EUR, USD, TRY)")
    return code


def parse_future_date(today):
    def parse(text):
        d = config.parse_date(text)
        if d < today.isoformat():
            raise ValueError(f"{d} geçmişte kalmış; Google geçmiş uçuşları göstermez")
        if (date.fromisoformat(d) - today).days > MAX_DAYS_AHEAD:
            raise ValueError(f"{d} çok ileride; Google Flights yaklaşık {MAX_DAYS_AHEAD} gün sonrasını gösteriyor")
        return d
    return parse


def ask_range(label, today, not_before=None, input_fn=input):
    """(başlangıç, bitiş) tarih aralığı; bitiş başlangıçtan önce olamaz."""
    parse = parse_future_date(today)
    while True:
        start = ask(f"{label} — ilk tarih (YYYY-AA-GG)", parse, input_fn=input_fn)
        end = ask(f"{label} — son tarih (YYYY-AA-GG)", parse, input_fn=input_fn)
        try:
            start, end = config.parse_date_range(start, end, label.strip())
        except ValueError as e:
            print(f"  {e}")
            continue
        if not_before and end <= not_before:
            print(f"  {label.strip()} aralığı gidişin ilk gününden ({not_before}) sonra bitmeli (en az 1 gece)")
            continue
        return start, end


# ── Sihirbaz ──

def days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def count_requests(c):
    n_out = days_between(*c["outbound"]) + 1
    n_ret = days_between(*c["return"]) + 1
    return len(c["origins"]) * len(c["airports"]) * (n_out + n_ret)


def wizard(input_fn=input, today=None):
    """Soruları sorar; cevapları sözlük olarak döndürür (render ile YAML'a çevrilir)."""
    today = today or date.today()
    a = lambda *args, **kw: ask(*args, input_fn=input_fn, **kw)
    print("Uçuş takip ayarları. Her sorunun altında açıklama var; [köşeli parantez] = varsayılan.\n")

    print("1) Kalkış: evinize yakın havalimanları (IATA kodu, 3 harf). Birden fazlaysa virgülle ayır.")
    origins = a("   Kalkış havalimanı(ları)", parse_codes)

    print("\n2) Varış: gezide inebileceğin veya dönebileceğin havalimanları. Bitirmek için boş bırak.")
    print("   Transfer: havalimanı ile şehir arası ulaşım, kişi başı tahmini (bilmiyorsan 0).")
    airports = {}
    while True:
        code = a(f"   {len(airports) + 1}. havalimanı kodu", config.parse_iata, optional=bool(airports))
        if code is None:
            break
        if code in airports or code in origins:
            print("  Bu kod zaten listede.")
            continue
        name = a(f"      {code} adı", default=code)
        transfer = a(f"      {code} transfer", parse_money, default=0)
        airports[code] = {"name": name, "transfer": transfer}

    print("\n3) Tarihler: aralıktaki her gün ayrı ayrı aranır.")
    outbound = ask_range("   Gidiş", today, input_fn=input_fn)
    ret = ask_range("   Dönüş", today, not_before=outbound[0], input_fn=input_fn)
    longest = days_between(outbound[0], ret[1])
    print(f"\n4) Gezi süresi (gece). Tarihlerine göre en fazla {longest} gece mümkün.")
    while True:
        lo = a("   En az kaç gece", parse_count(1, longest))
        hi = a("   En fazla kaç gece", parse_count(lo, max(lo, longest)), default=max(lo, min(longest, lo + 4)))
        if days_between(outbound[1], ret[0]) > hi:
            print(f"  Gidişin son günü ile dönüşün ilk günü arası {hi} geceden uzun; hiçbir eşleşme kalmaz.")
            continue
        break

    print("\n5) Para birimi ve kişi sayısı. Fiyatlar her zaman 1 yetişkin için aranır.")
    currency = a("   Para birimi", parse_currency, default="EUR")
    second = a("   Yanında gösterilecek ikinci para birimi (ör. TRY)", parse_currency, optional=True)
    travelers = a("   Kaç kişi gideceksiniz (sadece 'N kişilik teyit et' notu için)", parse_count(1, 9), default=1)

    print("\n6) Bildirim ve otomatik çalıştırma.")
    threshold = a(f"   En iyi toplam bunun altına inerse 'Fiyat düştü!' ({currency})", parse_money, optional=True)
    schedule = a("   Her gün tarama saati (SS:DD)", config.parse_hhmm, default="09:00")

    answers = {
        "origins": origins, "airports": airports, "outbound": outbound, "return": ret,
        "nights": (lo, hi), "currency": currency, "second": second, "travelers": travelers,
        "threshold": threshold, "schedule": schedule,
    }
    n = count_requests(answers)
    print(f"\nHer tarama {n} istek atacak (~{round(n * DELAY_AVG / 60)} dk).")
    if n > MAX_REQUESTS:
        print(f"UYARI: {MAX_REQUESTS} istekten fazlası Google'ı yorar ve engellenme riski artar. "
              "Tarih aralığını veya havalimanı sayısını azaltmayı düşün.")
        if not ask_yes("Yine de devam edilsin mi?", default=False, input_fn=input_fn):
            sys.exit("Vazgeçildi; config.yaml yazılmadı.")
    return answers


def q(text):
    """YAML'da güvenli metin: JSON tırnaklı dize geçerli YAML'dır."""
    return json.dumps(str(text), ensure_ascii=False)


def num(x):
    return f"{x:g}" if isinstance(x, float) else str(x)


def render(c):
    """Cevaplar -> yorumlu config.yaml metni."""
    width = max(len(q(a["name"])) for a in c["airports"].values())
    lines = [
        "# python ayarla.py ile oluşturuldu. Tüm anahtarların açıklaması: config.example.yaml",
        "# Uyum matrisi (compat) ve rota etiketleri (route_labels) için oradaki örneğe bak.",
        "",
        f"origins: [{', '.join(c['origins'])}]",
        "",
        "# transfer: havalimanı <-> şehir ulaşımı, kişi başı tahmin",
        "airports:",
        *[f"  {code}: {{name: {(q(a['name']) + ','):{width + 1}} transfer: {num(a['transfer'])}}}"
          for code, a in c["airports"].items()],
        "",
        f"outbound_dates: {{start: {c['outbound'][0]}, end: {c['outbound'][1]}}}",
        f"return_dates:   {{start: {c['return'][0]}, end: {c['return'][1]}}}",
        f"trip_nights:    {{min: {c['nights'][0]}, max: {c['nights'][1]}}}",
        "",
        f"currency: {c['currency']}",
    ]
    if c["second"]:
        lines.append(f"second_currency: {{code: {c['second']}, label: {c['second']}}}")
    lines += [
        f"travelers: {c['travelers']}",
        "",
        f"notify_threshold: {'null' if c['threshold'] is None else num(c['threshold'])}",
        f"schedule_time: {q(c['schedule'])}",
        "",
    ]
    return "\n".join(lines)


def main():
    if CONFIG.exists():
        print(f"{CONFIG.name} zaten var.")
        if not ask_yes("Üzerine yazılsın mı? (eskisi config.yaml.bak olarak saklanır)", default=False):
            sys.exit("Vazgeçildi; mevcut config.yaml korundu.")
    try:
        answers = wizard()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nVazgeçildi; config.yaml yazılmadı.")
    text = render(answers)
    config.normalize(yaml.safe_load(text))  # yazmadan önce son kontrol
    if CONFIG.exists():
        shutil.copy2(CONFIG, CONFIG.with_name("config.yaml.bak"))
    CONFIG.write_text(text, encoding="utf-8")
    py = ".venv\\Scripts\\python" if sys.platform == "win32" else ".venv/bin/python"
    print(f"\n{CONFIG.name} yazıldı. Sonraki adımlar:")
    print(f"  {py} main.py --dry-run     # kaç istek, ne kadar sürer")
    print(f"  {py} main.py --mini        # küçük deneme taraması (ayrı veritabanı)")
    print(f"  {py} main.py               # ilk tam tarama")
    print(f"  {py} zamanla.py            # her gün {answers['schedule']}'da otomatik çalışsın")


if __name__ == "__main__":
    main()
