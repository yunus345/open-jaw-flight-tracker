"""config.yaml: okuma, doğrulama ve varsayılan değerler.

Kodun geri kalanı ayarlara sadece buradan dönen sözlükle erişir; isteğe bağlı her
anahtarın varsayılanı burada doldurulur. Bilinmeyen anahtarlar hata verir (yazım
hatası veya eski bir anahtar adı sessizce yok sayılmasın).
"""

import re
from datetime import date
from pathlib import Path

import yaml

IATA_RE = re.compile(r"^[A-Z]{3}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TELEGRAM_TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
FIT_VALUES = ("iyi", "orta", "kaçın")
FIT_ALIASES = {"good": "iyi", "medium": "orta", "avoid": "kaçın"}  # İngilizce yazım da kabul edilir

# İsteğe bağlı anahtarlar ve varsayılanları (zorunlu olanlar: origins, airports,
# outbound_dates, return_dates, trip_nights)
DEFAULTS = {
    "origin_transfer": {},
    "ek_ucus": {},
    "require_same_origin": False,
    "currency": "EUR",
    "second_currency": None,
    "language": "en-GB",
    "travelers": 1,
    "delay_seconds": {"min": 2, "max": 5},
    "max_consecutive_errors": 5,
    "bot_wait_seconds": [15, 30, 60],
    "alternate_dates": False,
    "skip_empty": None,
    "bot_breaker": None,
    "include_bags": False,
    "morning_arrival_before": "12:00",
    "late_departure_after": "14:00",
    "midnight_departure_before": "05:00",
    "long_flight_hours": 10,
    "max_duration_hours": None,
    "compat": {},
    "medium_penalty": 25,
    "route_labels": [],
    "top_n": 15,
    "top_max_per_pair": 2,
    "notify_threshold": None,
    "notify_drop": 20,
    "schedule_time": "09:00",
    "telegram": None,
    "mini_scan": None,
    "kesif": None,
}
REQUIRED = ("origins", "airports", "outbound_dates", "return_dates", "trip_nights")
AIRPORT_KEYS = {"name", "group", "transfer"}
ROUTE_LABEL_KEYS = {"land", "ret", "label", "land_airport", "require_morning_arrival"}
MINI_KEYS = {"db", "airports", "outbound_dates", "return_dates"}
KESIF_KEYS = {"outbound_dates", "return_dates", "min_saving", "airports", "alt_origin"}
KESIF_AIRPORT_KEYS = {"name", "compare", "transfer_hours", "transfer"}
ALT_ORIGIN_KEYS = {"code", "name", "airports", "access_cost", "access_label"}
TELEGRAM_KEYS = {"bot_token", "chat_id"}
SKIP_EMPTY_DEFAULTS = {"after": 2, "retry_days": 7}
BOT_BREAKER_DEFAULTS = {"max_pages": 20, "pause_minutes": 120, "max_stops": 3}


class ConfigError(Exception):
    """config.yaml geçersiz; mesaj tüm sorunları satır satır listeler."""


# ── Tek değer doğrulayıcıları (ayarla.py de kullanır) ──

def is_iata(code):
    return isinstance(code, str) and bool(IATA_RE.match(code))


def parse_iata(text):
    """'  dus ' -> 'DUS'. Geçersizse ValueError."""
    code = str(text).strip().upper()
    if not IATA_RE.match(code):
        raise ValueError(f"'{text}' geçerli bir IATA havalimanı kodu değil (3 harf, ör. IST)")
    return code


def parse_date(text):
    """'2027-01-22' (veya YAML tarih nesnesi) -> '2027-01-22'. Geçersizse ValueError."""
    if isinstance(text, date):
        return text.isoformat()
    try:
        return date.fromisoformat(str(text).strip()).isoformat()
    except ValueError:
        raise ValueError(f"'{text}' geçerli bir tarih değil (YYYY-AA-GG, ör. 2027-01-22)") from None


def parse_date_range(start, end, label="tarih aralığı"):
    """İki tarih -> (başlangıç, bitiş); başlangıç bitişten sonra olamaz."""
    s, e = parse_date(start), parse_date(end)
    if s > e:
        raise ValueError(f"{label}: başlangıç ({s}) bitişten ({e}) sonra olamaz")
    return s, e


def parse_hhmm(text):
    t = str(text).strip()
    if not HHMM_RE.match(t):
        raise ValueError(f"'{text}' geçerli bir saat değil (SS:DD, ör. 09:00)")
    return t


# ── Yükleme ──

def load(path):
    path = Path(path)
    if not path.exists():
        raise ConfigError(
            f"{path.name} bulunamadı. Oluşturmak için: python ayarla.py "
            f"(veya config.example.yaml dosyasını {path.name} adıyla kopyalayıp düzenle)."
        )
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return normalize(raw)


def normalize(raw):
    """Ham YAML sözlüğü -> doğrulanmış, varsayılanları doldurulmuş ayarlar. Hata varsa ConfigError."""
    errors = []
    unknown = set(raw) - set(DEFAULTS) - set(REQUIRED)
    if unknown:
        errors.append(f"bilinmeyen anahtar(lar): {', '.join(sorted(unknown))} (config.example.yaml'a bak)")
    missing = [k for k in REQUIRED if k not in raw]
    if missing:
        errors.append(f"eksik zorunlu anahtar(lar): {', '.join(missing)}")
    if errors:
        raise ConfigError("\n".join(errors))

    cfg = {k: raw.get(k, v) for k, v in DEFAULTS.items()}
    for k in REQUIRED:
        cfg[k] = raw[k]

    def check(fn, label):
        try:
            return fn()
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            errors.append(f"{label}: {e}")
            return None

    # Kalkış havalimanları
    origins = cfg["origins"]
    if isinstance(origins, str):
        origins = [origins]
    cfg["origins"] = [c for c in (check(lambda o=o: parse_iata(o), "origins") for o in origins or []) if c]
    if not cfg["origins"]:
        errors.append("origins: en az bir kalkış havalimanı gerekli")
    cfg["origin_transfer"] = {
        check(lambda k=k: parse_iata(k), "origin_transfer"): float(v or 0)
        for k, v in (cfg["origin_transfer"] or {}).items()
    }

    # Varış havalimanları
    airports = {}
    for code, info in (cfg["airports"] or {}).items():
        c = check(lambda code=code: parse_iata(code), "airports")
        info = dict(info or {})
        extra = set(info) - AIRPORT_KEYS
        if extra:
            errors.append(f"airports.{code}: bilinmeyen alan(lar) {', '.join(sorted(extra))} "
                          f"(kullanılabilir: {', '.join(sorted(AIRPORT_KEYS))})")
        if c:
            airports[c] = {"name": str(info.get("name", c)), "group": str(info.get("group", c)),
                           "transfer": float(info.get("transfer", 0) or 0)}
    if not airports:
        errors.append("airports: en az bir varış havalimanı gerekli")
    cfg["airports"] = airports
    groups = {a["group"] for a in airports.values()}

    # Ek uçuş (isteğe bağlı): grup -> tutar. O gruba inen ya da oradan dönen her kombinasyona bir kez eklenir.
    ek_ucus = {}
    for g, v in (cfg["ek_ucus"] or {}).items():
        if str(g) not in groups:
            errors.append(f"ek_ucus: '{g}' grubu airports içinde yok")
        try:
            ek_ucus[str(g)] = float(v)
            if ek_ucus[str(g)] < 0:
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"ek_ucus.{g}: '{v}' geçersiz (0 ya da pozitif bir tutar olmalı)")
    cfg["ek_ucus"] = ek_ucus

    # Tarihler ve gece sayısı
    for key in ("outbound_dates", "return_dates"):
        r = check(lambda key=key: parse_date_range(cfg[key]["start"], cfg[key]["end"], key), key)
        cfg[key] = {"start": r[0], "end": r[1]} if r else None
    if cfg["outbound_dates"] and cfg["return_dates"] and cfg["return_dates"]["end"] < cfg["outbound_dates"]["start"]:
        errors.append("return_dates: dönüş aralığı gidiş aralığından önce bitiyor")
    tn = cfg["trip_nights"] or {}
    try:
        cfg["trip_nights"] = {"min": int(tn["min"]), "max": int(tn["max"])}
        if cfg["trip_nights"]["min"] > cfg["trip_nights"]["max"]:
            errors.append("trip_nights: min, max'tan büyük olamaz")
    except (KeyError, TypeError, ValueError):
        errors.append("trip_nights: {min: <sayı>, max: <sayı>} olmalı")

    # Para birimleri
    if not CURRENCY_RE.match(str(cfg["currency"])):
        errors.append(f"currency: '{cfg['currency']}' 3 harfli para birimi kodu değil (ör. EUR)")
    sc = cfg["second_currency"]
    if sc:
        if isinstance(sc, str):
            sc = {"code": sc}
        if not CURRENCY_RE.match(str(sc.get("code", ""))):
            errors.append("second_currency.code: 3 harfli para birimi kodu olmalı (ör. TRY)")
        cfg["second_currency"] = {"code": sc.get("code"), "label": str(sc.get("label") or sc.get("code"))}

    # Saatler
    for key in ("morning_arrival_before", "late_departure_after", "midnight_departure_before", "schedule_time"):
        cfg[key] = check(lambda key=key: parse_hhmm(cfg[key]), key)

    # Uyum matrisi (isteğe bağlı): değerler iyi / orta / kaçın (good / medium / avoid)
    compat = {}
    for lg, row in (cfg["compat"] or {}).items():
        compat[str(lg)] = {}
        for rg, fit in (row or {}).items():
            fit = FIT_ALIASES.get(fit, fit)
            if fit not in FIT_VALUES:
                errors.append(f"compat.{lg}.{rg}: '{fit}' geçersiz ({' / '.join(FIT_VALUES)} "
                              f"veya {' / '.join(FIT_ALIASES)})")
            compat[str(lg)][str(rg)] = fit
    cfg["compat"] = compat

    # Rota etiketleri (isteğe bağlı). land / ret: bir grup ya da grup listesi (içeride hep liste)
    labels = cfg["route_labels"] or []
    for r in labels:
        extra = set(r) - ROUTE_LABEL_KEYS
        if extra or not {"land", "ret", "label"} <= set(r):
            errors.append(f"route_labels: {r} — land, ret ve label gerekli "
                          f"(land / ret bir grup ya da grup listesi; isteğe bağlı: land_airport, "
                          f"require_morning_arrival)")
            continue
        for key in ("land", "ret"):
            r[key] = [str(g) for g in r[key]] if isinstance(r[key], list) else [str(r[key])]
        for g in r["land"] + r["ret"]:
            if g not in groups:
                errors.append(f"route_labels: '{g}' grubu airports içinde yok")
        if r.get("land_airport") and r["land_airport"] not in airports:
            errors.append(f"route_labels: land_airport '{r['land_airport']}' airports içinde yok")
    cfg["route_labels"] = labels

    # Google yükünü azaltma (isteğe bağlı): dönüşümlü tarama, boş sorgu atlama, devre kesici
    if not isinstance(cfg["alternate_dates"], bool):
        errors.append("alternate_dates: true ya da false olmalı")
    cfg["skip_empty"] = _int_block(cfg["skip_empty"], "skip_empty", SKIP_EMPTY_DEFAULTS, errors)
    cfg["bot_breaker"] = _int_block(cfg["bot_breaker"], "bot_breaker", BOT_BREAKER_DEFAULTS, errors)

    # Mini tarama (test) — verilmezse ilk 2 havalimanı ve ilk 2'şer tarih
    if cfg["mini_scan"] is not None:
        extra = set(cfg["mini_scan"]) - MINI_KEYS
        if extra:
            errors.append(f"mini_scan: bilinmeyen alan(lar) {', '.join(sorted(extra))}")
    cfg["mini_scan"] = _mini(cfg, errors)

    if cfg["kesif"]:
        cfg["kesif"] = _kesif(cfg["kesif"], errors)

    if cfg["telegram"]:
        cfg["telegram"] = _telegram(cfg["telegram"], errors)

    if errors:
        raise ConfigError("\n".join(errors))
    return cfg


def _int_block(v, name, defaults, errors):
    """İsteğe bağlı sayı bloğu: boş / false = kapalı, true = varsayılanlar, sözlük = varsayılanların üstüne."""
    if v is None or v is False:
        return None
    if v is True:
        return dict(defaults)
    if not isinstance(v, dict):
        errors.append(f"{name}: true / false ya da {{{', '.join(defaults)}}} olmalı")
        return None
    extra = set(v) - set(defaults)
    if extra:
        errors.append(f"{name}: bilinmeyen alan(lar) {', '.join(sorted(extra))} "
                      f"(kullanılabilir: {', '.join(defaults)})")
    out = {}
    for k, d in defaults.items():
        try:
            out[k] = int(v.get(k, d))
            if out[k] < 1:
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"{name}.{k}: '{v.get(k)}' 1 ya da daha büyük bir tam sayı olmalı")
    return out


def _days(start, end):
    d, end = date.fromisoformat(start), date.fromisoformat(end)
    out = []
    while d <= end:
        out.append(d.isoformat())
        d = date.fromordinal(d.toordinal() + 1)
    return out


def _mini(cfg, errors):
    m = cfg["mini_scan"] or {}
    if not (cfg["outbound_dates"] and cfg["return_dates"] and cfg["airports"]):
        return None
    try:
        return {
            "db": m.get("db", "data/test_mini.sqlite"),
            "airports": [parse_iata(a) for a in m.get("airports", list(cfg["airports"])[:2])],
            "outbound_dates": [parse_date(d) for d in m.get("outbound_dates",
                                                            _days(**cfg["outbound_dates"])[:2])],
            "return_dates": [parse_date(d) for d in m.get("return_dates", _days(**cfg["return_dates"])[:2])],
        }
    except ValueError as e:
        errors.append(f"mini_scan: {e}")
        return None


def _telegram(t, errors):
    """{bot_token, chat_id}. chat_id boş olabilir (python notify.py --telegram-chat-id ile bulunur)."""
    if not isinstance(t, dict):
        errors.append("telegram: {bot_token: ..., chat_id: ...} olmalı")
        return None
    extra = set(t) - TELEGRAM_KEYS
    if extra:
        errors.append(f"telegram: bilinmeyen alan(lar) {', '.join(sorted(extra))}")
    token = str(t.get("bot_token") or "").strip()
    if not TELEGRAM_TOKEN_RE.match(token):
        # token'ın kendisi mesajda gösterilmez
        errors.append("telegram.bot_token: biçim hatalı (BotFather'ın verdiği '123456789:AA...' biçiminde olmalı)")
        return None
    chat = t.get("chat_id")
    if isinstance(chat, str):
        chat = chat.strip()
        if re.fullmatch(r"-?\d+", chat):
            chat = int(chat)
        elif chat and not re.fullmatch(r"@\w{4,}", chat):
            errors.append(f"telegram.chat_id: '{chat}' sayı (ör. 123456789) veya @kanal_adi olmalı")
            return None
    elif chat is not None and not isinstance(chat, int):
        errors.append("telegram.chat_id: sayı (ör. 123456789) veya @kanal_adi olmalı")
        return None
    return {"bot_token": token, "chat_id": chat or None}


def _kesif(k, errors):
    extra = set(k) - KESIF_KEYS
    if extra:
        errors.append(f"kesif: bilinmeyen alan(lar) {', '.join(sorted(extra))}")
    try:
        out = {
            "outbound_dates": [parse_date(d) for d in k["outbound_dates"]],
            "return_dates": [parse_date(d) for d in k["return_dates"]],
            "min_saving": float(k.get("min_saving", 10)),
            "airports": {},
            "alt_origin": None,
        }
        for code, info in (k.get("airports") or {}).items():
            info = dict(info or {})
            bad = set(info) - KESIF_AIRPORT_KEYS
            if bad:
                errors.append(f"kesif.airports.{code}: bilinmeyen alan(lar) {', '.join(sorted(bad))}")
            out["airports"][parse_iata(code)] = {
                "name": str(info.get("name", code)),
                "compare": [parse_iata(c) for c in info.get("compare", [])],
                "transfer_hours": info.get("transfer_hours"),
                "transfer": info.get("transfer"),
            }
        alt = k.get("alt_origin")
        if alt:
            bad = set(alt) - ALT_ORIGIN_KEYS
            if bad:
                errors.append(f"kesif.alt_origin: bilinmeyen alan(lar) {', '.join(sorted(bad))}")
            out["alt_origin"] = {
                "code": parse_iata(alt["code"]),
                "name": str(alt.get("name", alt["code"])),
                "airports": [parse_iata(a) for a in alt["airports"]],
                "access_cost": alt.get("access_cost"),
                "access_label": str(alt.get("access_label") or "ulaşım"),
            }
        return out
    except (KeyError, TypeError, ValueError) as e:
        errors.append(f"kesif: {e}")
        return None
