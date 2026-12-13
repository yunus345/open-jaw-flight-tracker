# Uçuş kombinasyon takipçisi — geliştirici notları

Claude Code için proje bağlamı. Gezinin kendisine ait bilgiler (kim, nereye, bütçe,
kişisel kararlar) burada değil: varsa `CLAUDE.local.md` (git'e girmez) dosyasındadır.

## Ne yapar

Google Flights'tan tek yön fiyatları günde bir kez çeker, SQLite'a yazar ve
**open-jaw** (bir şehre inip başka şehirden dönme) gidiş × dönüş kombinasyonlarını
sıralar: `toplam = gidiş + dönüş + transfer (+ ek uçuş)`, sıralama puanı = toplam + (uyum "orta" ise ceza).
Sonuç terminal tabloları, CSV'ler, `output/latest_ozet.md` ve masaüstü bildirimi.

## Çalışma kuralları

- Kodu basit tut: tek klasör, düz fonksiyonlar, framework / sınıf hiyerarşisi yok.
- Kod yorumları, kullanıcıya görünen metinler ve CSV başlıkları **Türkçe**. README İngilizce + Türkçe.
- Her şey proje içindeki `.venv`'de. Global bir şey kurma (Homebrew, sistem pip'i) — önce sor.
- Script sadece fiyat okur: bilet satın alma, havayolu sitesine giriş, form doldurma **yok**.
- Kibar tarama: istekler arası 2–5 sn rastgele bekleme, günde bir kezden sık tarama yok
  (`main.py` aynı gün ikinci kez çalışırsa çıkar; `--force` ile zorlanır).
- Gezi/rotaya özel hiçbir değer koda yazılmaz; hepsi `config.yaml`'da. Yeni ayar eklerken
  `config.py` → `DEFAULTS` (+ doğrulama), `config.example.yaml` (açıklamalı) ve README'deki
  ayar tablosu birlikte güncellenir.
- Bozulursa hata mesajını göster; sessizce yanlış veri üretme.
- Her mantık değişikliğinde test ekle/güncelle; commit'ten önce testler geçsin.

## Dosyalar

```
config.py        config.yaml okuma, doğrulama, varsayılanlar (bilinmeyen anahtar = hata)
fetch.py         tek (kalkış, varış, tarih) sorgusu: HTML -> uçuş listesi
db.py            SQLite şeması, kayıt (quotes, queries), günlük kur önbelleği (frankfurter.dev / ECB)
combine.py       aday uçuş seçimi, kombinasyon, uyum, rota etiketi, sıralama, dünden fark
report.py        terminal tabloları, CSV'ler, latest_ozet.md, Telegram özeti, havayolu kapsamı
report_html.py   output/rapor.html: tek dosya, dış bağımlılık yok (CSS/JS içinde; veri JSON olarak gömülü)
notify.py        masaüstü bildirimi (macOS osascript / Windows toast / Linux notify-send / terminal)
                 + isteğe bağlı Telegram (urllib + certifi; token config.yaml'da, loglara yazılmaz)
main.py          tara -> kaydet -> birleştir -> yazdır -> bildir (--mini, --no-scan, --force, --dry-run)
kesif.py         bir kerelik keşif taraması (aday havalimanları; ayrı DB ve rapor)
ayarla.py        config.yaml sihirbazı
zamanla.py       günlük çalıştırma: launchd / Görev Zamanlayıcı / cron satırı
kurulum.sh/.bat  .venv + requirements + testler
tests/           python -m unittest discover -s tests
examples/        örnek ayarlar (testte yüklenir) + demo.py: uydurma veriyle raporlar (istek yok)
docs/rapor.png   README ekran görüntüsü (examples/demo.py çıktısı, headless Chrome)
```

`config.yaml`, `data/`, `output/`, `logs/`, `.venv/`, `CLAUDE.local.md` git'e girmez.

## Önemli teknik kararlar

**Veri kaynağı (`fetch.py`)**
- Kütüphane `faster-flights` (import adı `fast_flights`), sürümü `requirements.txt`'te sabit.
  Resmi değil; Google sayfayı değiştirirse bozulabilir.
- Kütüphanenin varsayılanı sadece "Diğer uçuşlar" bloğunu okur ve en ucuz/direkt uçuşları kaçırır.
  Bu yüzden `fetch.py` HTML'i kendisi alıp `parse_payload(payload, include_top_results=True)` çağırır.
- Kütüphane saatleri doldurmuyor (`[8]` = 08:00); `_hm()` düzeltir. Ertesi gün varış `"12:40+1"`.
- Para birimi sayfadaki fiyat yazılarından tespit edilir (belirsizse hata). Okunan en ucuz fiyat
  Google'ın `cheapest_price` değerinden pahalıysa uyarı.
- Bagaj: protobuf `Info.baggage(13) { carry_on_bags(2) = 1 }` baytları elle eklenir
  (`include_bags: true` ile; varsayılan kapalı).
- Robot doğrulama sayfası (`Verifying...` başlığı veya HTTP 429) -> `BotCheck`.

**Tarama (`main.scan`)**
- İstek sırası her taramada karıştırılır. Hatalı istek 10–15 sn sonra bir kez tekrar denenir;
  robot sayfasında bekleme tarama içinde kademeli artar (`bot_wait_seconds`).
- Art arda `max_consecutive_errors` hata -> tarama durur, `latest_ozet.md`'ye "TARAMA DURDU", bildirim.
- Taramadan önce ağ beklenir (uykudan uyanış).
- Her baz sorgunun sonucu `queries` tablosuna (uçuş sayısı; hata = NULL). Bunu kullanan isteğe bağlı ayarlar:
  `alternate_dates` (tarihler gün aşırı A/B yarısı; en uzun süredir taranmayan yarı taranır),
  `skip_empty` (son `after` sonucu "uçuş yok" olan sorgu atlanır, `retry_days` sonra yeniden denenir).
- `bot_breaker`: bir bölümde robot sayfası `max_pages`'i geçerse `pause_minutes` ara (duvar saatiyle),
  `max_stops`'uncu durdurmada bırakır; rapor eldeki verilerle, uyarıda yazar.
- Dönüşümlü taramada rapor `combine.load_latest_quotes` ile her sorgunun en son taranan fiyatını kullanır
  (`age` = kaç günlük; CSV'de "fiyat yaşı (gün)"). Dünden fark: önceki taramanın aynı birleşik verisiyle.

**Saklama (`db.py`)**
- `quotes(scanned_at, origin, dest, date, carry_on_bags, price, price_orig, currency_orig, fx_rate,
  airline, dep_time, arr_time, duration_min, stops, via)`. `price` = config'deki para biriminde.
  Eski DB'lerdeki `price_eur` sütunu ilk açılışta `price` olarak yeniden adlandırılır.
- `fx(day, base, quote, rate, ref_date, source)`: günlük kur önbelleği. python.org Python'u
  macOS sertifikalarını görmediği için `certifi` kullanılır.

**Kombinasyon (`combine.py`)**
- Her (kalkış, havalimanı, tarih) için en fazla 2 aday: en ucuz + (gidişte sabah inen /
  dönüşte geç kalkan en ucuz), farklıysa.
- Fiili gece = dönüşün etkin kalkış günü − gidişin varış günü. `midnight_departure_before`
  öncesi kalkan dönüş bir önceki güne sayılır. `trip_nights` filtresi fiili geceye göre.
- `compat` boşsa tüm çiftler eşit (uyum "", ceza yok); tabloda olmayan çift "iyi". `kaçın` elenir.
- `route_labels` boşsa rota sütunu ve "rota başına en iyi" bölümü gizlenir. `land` / `ret` tek grup ya da
  liste olabilir; `config.normalize` ikisini de listeye çevirir.
- `ek_ucus` (grup -> tutar): her bacak ayrı sayılır (`leg_extra`): gruba iniş bir, gruptan dönüş bir kez daha;
  `ek uçuş` sütunu. Tek bacak tablolarında `leg_cost` = bilet + transfer + ek uçuş ("ek uçuş dahil").
  Boşsa sütunlar gizlenir, sıra değişmez.
- Birden fazla kalkış: `origin_transfer` her bacağa eklenir; `require_same_origin` ile aynı
  havalimanına dönüş zorunlu olur.
- Dünden fark: anahtar (kalkış, iniş, gidiş tarihi, dönüş havalimanı, dönüş kalkışı, dönüş tarihi);
  "dün" = önceki bir günün son taraması.
- En iyi N listesinde aynı (iniş, dönüş) havalimanı çifti en fazla `top_max_per_pair` kez.

**Çıktı (`report.py`)**
- Görünüm ayarları `report.setup(cfg)` ile: para birimi simgesi, ikinci para birimi, rota/uyum/kalkış
  sütunları. Çıktı biçimine dokunan bir değişiklikte `--no-scan` çıktısını önce/sonra karşılaştır.
- CSV Türkçe Excel için: utf-8-sig, ayırıcı `;`, ondalık virgül, tam sayıda ondalık yok.
- Bildirim metni osascript'e AppleScript koduna gömülmeden `argv` ile geçer.

## Komutlar

```
.venv/bin/python main.py --dry-run         # kaç istek
.venv/bin/python main.py --mini            # küçük test taraması (ayrı DB)
.venv/bin/python main.py --no-scan         # son taramadan raporları yeniden üret (istek yok)
.venv/bin/python -m unittest discover -s tests -v
```
