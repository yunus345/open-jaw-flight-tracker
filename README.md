# Flight combo tracker

Find the cheapest way out and back when your airports and dates are flexible. Once a
day it checks Google Flights for several candidate airports and every day in your
travel windows. Instead of watching single routes, it prices every
*outbound × return* combination and adds the cost of getting from each airport into
town. Then it tells you which combination is cheapest today and how that changed
since yesterday.

Its stand-out feature is **open-jaw** trips: fly into one city, travel overland and
fly home from another. Returns from the airport you landed at are included too, and
they are ranked side by side with the open-jaw options, so you see which is
actually cheaper.

> **Output language:** reports, CSV headers and notifications are in Turkish
> (the project started as a Turkish students' trip planner). A short glossary is
> [below](#reading-the-output). The [Turkish section](#türkçe) is at the end.

## Why

Flexible dates and several nearby airports add up fast. With six candidate airports
on each side and ten possible days in each direction, there are thousands of ways to
book a trip. The cheapest outbound flight is often not part of the cheapest *trip*:
it may only pair with an expensive or badly timed return, or land somewhere that
costs an extra half-day and €25 to get out of. For a multi-city trip you may also
not want to fly home from where you landed.

This tool:

- searches every one-way flight from your home airport(s) to each candidate airport
  on every day in your outbound window, and back on every day in your return window;
- builds all outbound × return pairs that fit your trip length, both open-jaw and
  back from the airport you landed at;
- adds per-airport transfer estimates, and optionally a penalty for routes you find
  awkward (for a multi-city trip: landing and leaving from the same region, or from
  the "wrong" corner);
- keeps the price history in SQLite and compares each combination with the previous day.

It also answers the practical question *"if I book this outbound now, which returns
fit it best?"*, because in practice you book one leg first and the other a day later.

## Example output

A real run of [`examples/western-europe.yaml`](examples/western-europe.yaml)
(Izmir → Amsterdam / Brussels / Paris / Cologne, 189 requests). The table is cut on
the right; the full one also has the change since yesterday, the route-fit and notes columns.

```
Kur: 1 € = 55,57 TL (2026-12-09, ECB / frankfurter.dev)
Tarama: 2026-12-09T21:03:50  |  1433 uçuş teklifi, 162 aday gidiş, 131 aday dönüş, 8177 geçerli kombinasyon
Bugün en iyi: 193 € (10.724 TL), rota B · önceki tarama yok, fark hesaplanamadı
Cezasız en ucuz: 174 € (9.669 TL) — rota diğer (uyum orta), DUS → DUS, 31 Oca Paz → 10 Şub Çar (10 gece, fiilen 9)

EN İYİ 15 KOMBİNASYON (baz fiyat; sıralama = toplam + 'orta' cezası; aynı iniş+dönüş havalimanı çifti en fazla 2 kez)
 #  rota   iniş  gidiş tarihi  gidiş saati    havayolu            akt.     dönüş  dönüş tarihi  dönüş saati    havayolu            akt.     gece            gidiş€  dönüş€  transf€  toplam€  toplam TL
-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
 1  B      AMS   30 Oca Cmt  06:35→08:35    SunExpress          direkt   DUS     8 Şub Pzt    16:35→06:55+1  AJet                SAW      9                  100      82       11      193     10.724
 2  B      AMS   30 Oca Cmt  06:35→08:35    SunExpress          direkt   DUS    10 Şub Çar    15:45→01:25+1  Pegasus             SAW      11                 100      82       11      193     10.724
 3  B      AMS   30 Oca Cmt  06:35→08:35    SunExpress          direkt   CGN    10 Şub Çar    00:15→10:15    AJet                SAW      11 (fiilen 10)     100      82       11      193     10.724
 4  B      AMS   27 Oca Çar  21:40→15:40+1  AJet                SAW      CGN    10 Şub Çar    00:15→10:15    AJet                SAW      14 (fiilen 12)     101      82       11      194     10.780
…

"BU GİDİŞİ ALIRSAN" — en ucuz 5 gidiş (fiyat + transfer) ve şu an uyan en iyi 3 dönüş

  1) GİDİŞ DUS 31 Oca Paz 23:00→12:40+1  AJet (SAW)  82 €  [uzun]
       → dönüş DUS 10 Şub Çar 15:45→01:25+1 Pegasus              SAW       82 €  10 gece, fiilen 9  toplam  174 € ( 9.669 TL)  rota diğer uyum orta geç dönüş
       → dönüş CGN 10 Şub Çar 00:15→10:15   AJet                 SAW       82 €  10 gece, fiilen 8  toplam  174 € ( 9.669 TL)  rota diğer uyum orta gece yarısı kalkış
       → dönüş ORY  9 Şub Sal 15:45→02:45+1 Pegasus              SAW      112 €   9 gece, fiilen 8  toplam  211 € (11.725 TL)  rota A     uyum iyi  geç dönüş
```

Each run also writes:

| File | Content |
|---|---|
| `output/rapor.html` | interactive HTML report, overwritten every run ([below](#html-report)) |
| `output/YYYY-MM-DD_top.csv` | the top N combinations |
| `output/YYYY-MM-DD_tum.csv` | every valid combination (filter it in Excel) |
| `output/YYYY-MM-DD_gidis.csv` | cheapest outbound flights and an airport × date price calendar |
| `output/latest_ozet.md` | a short Markdown summary, overwritten every run (handy for other tools) |
| `data/prices.sqlite` | every quote ever seen (`quotes` table) and daily exchange rates (`fx`) |

CSV files are formatted for Excel with a Turkish locale: UTF-8 with BOM, `;` as
separator, decimal comma.

### HTML report

`output/rapor.html` is a single self-contained file: the CSS and JavaScript are inside it
and it loads nothing from the internet. Open it in any browser. It has:

- summary cards: today's best, cheapest without penalties, change since yesterday;
- the outbound calendar as a heat map (green = cheap, red = expensive, framed = cheapest
  day for that airport);
- the best combination per route label;
- a table of combinations (the best 5,000 by score). Click a header to sort; filter by
  text, route, airports, fit, maximum price and nights, or allow at most N rows per airport pair.

It follows the system light/dark setting. The screenshot below uses **generated sample
data** (made-up prices and airline names), not real fares.

![HTML report with sample data](docs/rapor.png)

To produce it yourself without sending a single request to Google:

```sh
.venv/bin/python examples/demo.py     # writes output/demo/ (rapor.html, CSVs, summary)
```

### Reading the output

| Turkish | English |
|---|---|
| iniş / dönüş | landing airport / airport you fly home from |
| gidiş tarihi, saati | outbound date, departure→arrival time (`+1` = next day) |
| akt. (aktarma) | connection airport, or `direkt` |
| gece (fiilen N) | nights; *actual* nights when an overnight flight costs one |
| transf€ / toplam€ | transfer estimate / real total (tickets + transfers) |
| uyum: iyi / orta / kaçın | route fit: good / medium (penalised) / avoid (dropped) |
| rota, diğer | your route label, or "other" |
| dünden | change since the previous day's scan (`yeni` = new) |
| notlar: sabah iniş, geç dönüş, gece yarısı kalkış, uzun | morning arrival, late return, after-midnight departure, long flight |
| Bugün en iyi / Cezasız en ucuz | today's best (by score) / cheapest by real total, ignoring penalties |
| "BU GİDİŞİ ALIRSAN" | "if you book this outbound": best returns for the 5 cheapest outbounds |

## How it works

```
 config.yaml
     │
     ▼
 fetch.py ──► data/prices.sqlite ──► combine.py ──► report.py ──► notify.py
 Google Flights   every quote,        candidates,     tables, CSV,    desktop notification
 one request per  timestamped         pairs, fit,     latest_ozet.md, (macOS / Windows /
 (from, to, day)                      ranking, diffs  rapor.html      Linux), Telegram
```

1. **fetch** – one request per (origin, destination, day), with a random 2–5 s pause,
   in random order. Retries once on errors, backs off on robot-check pages, stops
   after too many errors in a row. Uses the unofficial
   [`faster-flights`](https://pypi.org/project/faster-flights/) parser on the page
   Google returns.
2. **store** – every flight goes into SQLite with the scan timestamp, so nothing is
   lost if you change the ranking later.
3. **combine** – for each (airport, day) keep the cheapest flight, plus the cheapest
   one with a better time (morning arrival / afternoon return). Pair them, keep pairs
   within `trip_nights`, add transfers, extra flights and penalties, sort. Returns from the airport
   you landed at are pairs like any other. Every price is the sum of two one-way
   tickets: the round-trip fare that full-service airlines sell as a single ticket is
   not queried (see [Limitations](#limitations-and-disclaimer)).
4. **report** – terminal tables, CSVs, the Markdown summary and the HTML report.
5. **notify** – one desktop notification per run with today's best total and the
   change since yesterday; the title changes to *"Fiyat düştü!"* (price dropped)
   below your threshold or after a big drop.

Running it twice on the same day does nothing (use `--force` to override), so a
scheduler that fires twice cannot double the load on Google.

## Setup

Requirements: Python 3.10+ and an internet connection. Everything is installed into a
project-local virtual environment (`.venv`); nothing is installed globally.

```sh
git clone <this repo> && cd <repo>
sh kurulum.sh          # macOS / Linux  (Windows: kurulum.bat)
```

The script creates `.venv`, installs the pinned dependencies, runs the tests, and,
if there is no `config.yaml` yet, starts the setup wizard (`ayarla.py`). The wizard asks
for home airports, candidate airports, date windows, trip length, currency and a
notification threshold. It validates IATA codes and dates and writes `config.yaml`.
To set things up by hand instead, copy [`config.example.yaml`](config.example.yaml)
to `config.yaml` and edit it.

Then:

```sh
.venv/bin/python main.py --dry-run   # how many requests, how long
.venv/bin/python main.py --mini      # small test scan into a separate database
.venv/bin/python main.py             # full scan
.venv/bin/python main.py --no-scan   # rebuild the reports from the last scan, no requests
```

(On Windows use `.venv\Scripts\python.exe` instead of `.venv/bin/python`.)

## Configuration

`config.yaml` holds everything trip-specific; the code has no airports or dates in
it. Unknown keys are rejected with a message, so typos do not go unnoticed.
[`config.example.yaml`](config.example.yaml) explains every key in place.

| Key | Default | Meaning |
|---|---|---|
| `origins` | *required* | home airport(s), e.g. `[IST, SAW]` |
| `airports` | *required* | candidate airports: `CODE: {name, group, transfer}`; `group` (default: the code) is used by `compat` and `route_labels`, `transfer` is the airport ↔ city cost per person |
| `outbound_dates` | *required* | `{start, end}`; every day is searched |
| `return_dates` | *required* | `{start, end}` |
| `trip_nights` | *required* | `{min, max}`, compared with *actual* nights |
| `origin_transfer` | `{}` | cost of reaching a home airport, added to each leg that uses it |
| `ek_ucus` | `{}` | extra flight per group, e.g. `{ES: 25}` when reaching or leaving that group needs one more flight during the trip. Counted per leg: landing in the group adds it once, flying home from it once more (both = twice). Shown as the `ek uçuş` (extra flight) column, and the one-leg tables gain an `ek uçuş dahil` (extra flight included) column and are sorted by it. Empty = no column |
| `require_same_origin` | `false` | return to the airport you left from |
| `currency` | `EUR` | currency requested from Google |
| `second_currency` | none | `{code, label}`: also show totals in this currency (daily ECB rate) |
| `travelers` | `1` | prices are for 1 adult; >1 adds a "check N seats" note |
| `language` | `en-GB` | Google Flights interface language for the request |
| `delay_seconds` | `{min: 2, max: 5}` | random pause between requests |
| `max_consecutive_errors` | `5` | stop the scan after this many errors in a row |
| `bot_wait_seconds` | `[15, 30, 60]` | escalating waits after robot-check pages |
| `alternate_dates` | `false` | scan every other date each day, see [Reducing load on Google](#reducing-load-on-google) |
| `skip_empty` | none | `{after: 2, retry_days: 7}` (or `true`): skip queries whose last results had no flights |
| `bot_breaker` | none | `{max_pages: 20, pause_minutes: 120, max_stops: 3}` (or `true`): pause after too many robot pages |
| `include_bags` | `false` | also query fares with one carry-on bag (doubles requests) |
| `morning_arrival_before` | `"12:00"` | outbound landing before this = morning arrival |
| `late_departure_after` | `"14:00"` | return leaving after this = late return |
| `midnight_departure_before` | `"05:00"` | return leaving before this counts as the previous night |
| `long_flight_hours` | `10` | longer flights are flagged |
| `max_duration_hours` | none | longer flights are dropped |
| `compat` | `{}` | route fit matrix, landing group → return group → `iyi`/`orta`/`kaçın` (or `good`/`medium`/`avoid`). Empty = all pairs equal, same-airport returns included, with no penalty. When set, unlisted pairs count as good, and a return from the group you landed in (e.g. `PT → PT`) can be penalised (`medium`) or dropped (`avoid`) |
| `medium_penalty` | `25` | added to the ranking score (not the price) of `orta` pairs |
| `route_labels` | `[]` | `{land, ret, label, land_airport?, require_morning_arrival?}`; `land` / `ret` is a group or a list of groups; empty = no route column |
| `top_n` | `15` | rows in the main table |
| `top_max_per_pair` | `2` | max rows per (landing, return) airport pair in it |
| `notify_threshold` | none | "price dropped" alert when the best total is below this |
| `notify_drop` | `20` | "price dropped" alert when the best total fell more than this since yesterday |
| `schedule_time` | `"09:00"` | daily run time used by `zamanla.py` |
| `telegram` | none | `{bot_token, chat_id}`: also send the summary to Telegram, see [Telegram](#telegram-optional) |
| `mini_scan` | first 2 airports and dates | small test scan for `--mini` |
| `kesif` | none | one-off discovery scan, see below |

**How nights are counted.** Calendar nights = return date − outbound date. *Actual*
nights = (return departure day, minus one if it leaves before
`midnight_departure_before`) − (outbound **arrival** day). A flight leaving 31 Jan
23:00 that lands 1 Feb 12:40, with a return on 10 Feb at 00:15, is 10 calendar nights
but 8 actual nights. The `trip_nights` filter uses actual nights.

### Example: another trip

[`examples/italy-minimal.yaml`](examples/italy-minimal.yaml) is the smallest useful
config. It flies from Berlin or Hamburg to any of six Italian airports and back to the
same city, with no route-fit matrix:

```yaml
origins: [BER, HAM]
require_same_origin: true

airports:
  FCO: {name: Rome Fiumicino, transfer: 14}
  CIA: {name: Rome Ciampino,  transfer: 6}
  MXP: {name: Milan Malpensa, transfer: 13}
  BGY: {name: Bergamo,        transfer: 10}
  NAP: {name: Naples,         transfer: 5}
  VCE: {name: Venice,         transfer: 10}

outbound_dates: {start: 2027-09-03, end: 2027-09-10}
return_dates:   {start: 2027-09-10, end: 2027-09-20}
trip_nights:    {min: 6, max: 10}

currency: EUR
notify_threshold: 120
```

That is 2 × 6 × (8 + 11) = 228 requests per day, about 20 minutes. A larger example
with a route-fit matrix and route labels is [`config.example.yaml`](config.example.yaml)
(Istanbul → Portugal / Spain), and the original trip is
[`examples/western-europe.yaml`](examples/western-europe.yaml).

Keep the number of requests modest: the wizard warns above 400 per scan.

## Running it every day

```sh
.venv/bin/python zamanla.py            # install, at schedule_time from config.yaml
.venv/bin/python zamanla.py --durum    # status: installed? last run, exit code
.venv/bin/python zamanla.py --kaldir   # remove
.venv/bin/python zamanla.py --goster   # print what would be installed, change nothing
```

| System | What `zamanla.py` does | If the computer is off / asleep at that time |
|---|---|---|
| macOS | writes `~/Library/LaunchAgents/local.ucakbileti.tarama.plist` and loads it with `launchctl`; output in `logs/launchd.log` | asleep: runs once on wake. Off: skipped that day |
| Windows | creates the Task Scheduler task `UcakBileti\Tarama` (runs only while you are logged in, so notifications can show); output in `logs\gorev.log` | runs as soon as possible after start-up |
| Linux / other | prints a `crontab` line to add yourself (`crontab -e`) | skipped; desktop notifications usually do not show from cron. Read `logs/cron.log` and `output/latest_ozet.md` |

### Reducing load on Google

If Google starts showing many robot-check pages, three optional settings cut the
number of requests. `python main.py --dry-run` shows their effect.

- **`alternate_dates: true`.** The dates are split into two halves, A and B: every
  other day, counted from the first outbound date. Each run scans the half that was
  scanned longest ago, which halves the requests. Reports use the latest price of every
  (from, to, date) query: today's half plus the other half from the previous run. The
  CSVs gain a `fiyat yaşı (gün)` column (price age in days, usually 0 or 1). The
  day-over-day change compares each price with the previous scan of the same half.
- **`skip_empty`.** A query whose last `after` results (errors not counted) had no
  flights is skipped. It is tried again `retry_days` after its last attempt, in case
  a route was added. Every query's result is stored in the `queries` table for this.
- **`bot_breaker`.** If one stretch of a scan gets more than `max_pages` robot-check
  pages, the scan pauses for `pause_minutes`, then continues where it stopped. At the
  `max_stops`-th stop it gives up, writes the report from the data it has and says so
  in the warnings.

A longer `delay_seconds` (e.g. `{min: 6, max: 12}`) also helps.

Notifications use `osascript` on macOS, a PowerShell toast on Windows and
`notify-send` on Linux; if none is available the message is printed to the terminal
or log. The Windows scheduler and notification code has not been tested on a real
Windows machine yet.

## Telegram (optional)

Get the daily summary on your phone. After every scan the bot sends a message with:

- today's best and cheapest totals and the change since yesterday;
- the top 5 combinations;
- any warnings.

It also forwards the "scan stopped" and error alerts. Desktop notifications keep working as before.

1. In Telegram, open **@BotFather** (the official one, with the blue check mark) and send `/newbot`.
2. Choose a display name, then a username that ends in `bot` (for example `my_fare_tracker_bot`).
3. BotFather replies with a **token** such as `123456789:AAH...`. Treat it like a password.
4. Put the token in `config.yaml`:
   ```yaml
   telegram:
     bot_token: "123456789:AAH..."
   ```
5. Open your new bot in Telegram (BotFather sends the `t.me/...` link) and press **Start**,
   or send it any message. A bot cannot write to you before you write to it.
6. Find your chat id, then add it under `telegram:` as `chat_id: 123456789`:
   ```sh
   .venv/bin/python notify.py --telegram-chat-id
   ```
7. Send a test message:
   ```sh
   .venv/bin/python notify.py --telegram-test
   ```

To send to a group instead, add the bot to the group, send `/start@your_bot_name` in it, and
run step 6 again. Group ids are negative numbers.

`config.yaml` is in `.gitignore`, so the token is never committed. If it leaks, send
`/revoke` to @BotFather and put the new token in `config.yaml`. If Telegram cannot be
reached, the scan still finishes and the failure is written to the log.

## Discovery scan (optional)

`kesif.py` checks, once, whether extra airports are worth adding. Example: are
Dortmund or Weeze reachable from your home airport, and cheaper than Düsseldorf? It can
also compare leaving from a second home airport (`alt_origin`). It uses its own
database (`data/kesif.sqlite`) and report (`output/kesif/`), and never touches the daily
history. It will not start within 30 minutes before to 90 minutes after `schedule_time`.

```sh
.venv/bin/python kesif.py --dry-run    # the plan and request count
.venv/bin/python kesif.py              # scan + report
.venv/bin/python kesif.py --no-scan    # rebuild the report (e.g. after filling in transfer costs)
```

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The tests cover:

- config validation and the example configs;
- the setup wizard's input checks;
- the HTML report, built end to end from the sample data;
- Telegram settings and sending (with a fake connection);
- night counting, pairing, penalties, extra flights and route labels;
- alternate-date planning, empty-query skipping, latest-price merging and the bot breaker;
- multiple home airports;
- the database migration.

They make no network requests.

## Limitations and disclaimer

- **Unofficial scraper.** This tool reads the public Google Flights page through
  an unofficial parser. It is not affiliated with or endorsed by Google, and it can
  break whenever Google changes the page. When that happens it reports an error
  rather than writing wrong data. Automated access may conflict with Google's Terms
  of Service: you are responsible for how you use it.
- **Personal and educational use only.** Do not run it more than once a day, do not
  raise the request volume, and do not use it commercially.
- **Prices are for one adult, in the cheapest fare.** Cabin bags are usually not
  included. Fewer seats may be left at that price than your group needs, and the
  airline's own site can differ slightly. **Always check the price with the airline
  before buying.**
- **One-way fares only.** Every total is two one-way tickets added together. Round-trip
  fares sold as a single ticket are never queried. Full-service airlines sometimes
  price a round trip below two one-ways, so for a same-airport return also check the
  round-trip price.
- Transfer costs and route-fit penalties are your own estimates.
- The script only reads prices. It never books, logs in or fills in forms.

## License

MIT — see [LICENSE](LICENSE).

---

## Türkçe

Havalimanın ve tarihin esnekse, birden çok havalimanı ve tarih için her gün en ucuz
gidiş + dönüşü bulan bir araç. Google Flights fiyatlarını günde bir kez çeker. Tek tek
rotaları değil, tüm *gidiş × dönüş* kombinasyonlarını fiyatlar. Havalimanı–şehir
ulaşımını ekler. Sonunda bugünün en iyi kombinasyonunu ve dünden farkı gösterir.
"Bu gidişi şimdi alırsam hangi dönüşler uyar?" sorusunu da cevaplar.

Öne çıkan özelliği **open-jaw** gezilerdir: bir şehre inip başka bir şehirden dönmek.
İndiğin havalimanından dönüş de hesaba katılır ve open-jaw seçenekleriyle yan yana
sıralanır; hangisinin gerçekten ucuz olduğunu görürsün. İstersen "yanlış köşeden
dönüş" gibi zahmetli rotalara ceza puanı verir.

**Fiyat nasıl hesaplanır:** Her kombinasyonun fiyatı iki tek yön biletin toplamıdır
(üstüne transfer eklenir). Aynı havalimanından gidiş-dönüş de bu şekilde hesaplanır.
Klasik havayollarının tek biletle sattığı gidiş-dönüş fiyatı sorgulanmaz.

**Kurulum**

```sh
sh kurulum.sh        # macOS / Linux   (Windows: kurulum.bat)
```

Proje klasöründe `.venv` kurulur; sisteme global bir şey kurulmaz. `config.yaml` yoksa
`ayarla.py` sihirbazı başlar. Sihirbaz havalimanlarını, tarihleri, gece sayısını, para
birimini ve bildirim eşiğini sorar, girdileri doğrular. Elle ayarlamak istersen
`config.example.yaml` dosyasını `config.yaml` adıyla kopyalayıp düzenle; her anahtar
dosyanın içinde açıklanıyor.

**Kullanım**

```sh
.venv/bin/python main.py --dry-run   # kaç istek atılacak
.venv/bin/python main.py --mini      # küçük deneme taraması (ayrı veritabanı)
.venv/bin/python main.py             # tam tarama
.venv/bin/python main.py --no-scan   # son taramadan raporları yeniden üret
.venv/bin/python zamanla.py          # her gün otomatik çalıştır (--durum, --kaldir)
.venv/bin/python -m unittest discover -s tests -v
```

**HTML rapor:** Her taramada `output/rapor.html` üretilir. Tek dosyadır, internetten bir şey
yüklemez. İçinde şunlar var:
- özet kartları;
- renkli gidiş takvimi;
- rota başına en iyi;
- sıralanıp süzülebilen kombinasyon tablosu.

Google'a istek atmadan örnek veriyle görmek için: `python examples/demo.py`. Bu komut uydurma
fiyatlar kullanır ve sonucu `output/demo/` klasörüne yazar.

**Akış:** `fetch.py` (Google Flights) → `data/prices.sqlite` → `combine.py`
(kombinasyon, uyum, sıralama, dünden fark) → `report.py` (tablolar, CSV, `latest_ozet.md`)
→ `report_html.py` (`rapor.html`) → `notify.py` (masaüstü bildirimi, Telegram).

**Ayarlar:** Gezinin tüm ayarları `config.yaml`'da; kodda havalimanı veya tarih yok.
Uyum matrisi (`compat`) isteğe bağlı. Boşsa tüm çiftler eşit sayılır (aynı havalimanına
dönüş dahil): ceza yoktur ve uyum sütunu gizlenir. Doluysa listede olmayan çiftler "iyi"
sayılır. İndiğin bölgeden dönüşe `orta` verirsen ceza alır, `kaçın` verirsen elenir.
Rota etiketleri (`route_labels`) de isteğe bağlı; boşsa rota sütunu gizlenir. `land` / `ret` bir grup
ya da grup listesi olabilir. Gezinin içinde ek bir uçuş gerektiren gruplar için `ek_ucus` (ör. `{ES: 25}`):
tutar her bacakta ayrı sayılır (o gruba iniş bir, oradan dönüş bir kez daha) ve "ek uçuş" sütununda görünür;
tek bacak tablolarında "ek uçuş dahil" sütunu olur ve sıralama ona göre yapılır.

**Google'a yükü azaltma (isteğe bağlı):** `alternate_dates: true` tarihleri gün aşırı iki yarıya
böler, her gün birini tarar; rapor her sorgunun en son taranan fiyatını kullanır, CSV'de
"fiyat yaşı (gün)" sütunu çıkar. `skip_empty` son sonuçları hep "uçuş yok" olan sorguları atlar
(haftada bir yeniden dener). `bot_breaker` çok sayıda robot sayfası gelince taramaya ara verir.
Etkisini `python main.py --dry-run` gösterir. Birden fazla kalkış havalimanı
(`origins: [IST, SAW]`) desteklenir. Tam liste yukarıdaki *Configuration* tablosunda.
Örnekler `examples/` klasöründe.

**Otomatik çalışma:**
- macOS'ta launchd kullanılır. Mac uykudaysa tarama uyanınca bir kez çalışır.
- Windows'ta Görev Zamanlayıcı kullanılır. Bilgisayar kapalıysa tarama açılınca çalışır.
- Linux'ta `zamanla.py` bir cron satırı yazdırır; satırı kendin eklersin.
- Bildirim gösterilemezse sonuç terminale ve log'a yazılır.

**Telegram (isteğe bağlı):** Günlük özet telefona gelir.
1. Telegram'da **@BotFather**'a `/newbot` yaz.
2. Bota bir ad ve sonu `bot` ile biten bir kullanıcı adı ver.
3. Gelen token'ı `config.yaml`'a yaz: `telegram: {bot_token: "..."}`.
4. Botunu açıp **Start**'a bas.
5. `python notify.py --telegram-chat-id` komutunun gösterdiği numarayı `chat_id` olarak ekle.
6. `python notify.py --telegram-test` ile dene.

Token bir şifredir. `config.yaml` git'e girmez. Token sızarsa @BotFather'a `/revoke` yaz.

**Sınırlamalar ve uyarı:** Bu, resmi olmayan bir Google Flights kazıyıcısıdır. Google'la
bir bağı yoktur ve sayfa değişirse bozulabilir. Kişisel ve eğitim amaçlıdır.
**Günde bir kezden sık çalıştırmayın.** Toplamlar her zaman iki tek yön bilettir; tek
biletle satılan gidiş-dönüş fiyatı sorgulanmaz. Klasik havayolları gidiş-dönüşü bazen iki
tek yönden ucuz satar; aynı havalimanına dönecekseniz gidiş-dönüş fiyatına da bakın.
Fiyatlar 1 kişilik ve en ucuz tarifedir.
Kabin bagajı genelde dahil değildir ve o fiyattan yeterli koltuk kalmamış olabilir.
**Satın almadan önce havayolunun sitesinden kontrol edin.** Script sadece fiyat okur;
bilet almaz, siteye giriş yapmaz, form doldurmaz.
