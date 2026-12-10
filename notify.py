"""Bildirimler: masaüstü (macOS, Windows, Linux; hiçbiri yoksa terminal) ve isteğe bağlı Telegram.

Bildirim gösterilemezse tarama durmaz; sadece log'a uyarı düşer.

Telegram kurulumu (ayrıntı README'de):
  python notify.py --telegram-chat-id   # bota mesaj attıktan sonra: chat_id'yi bulur
  python notify.py --telegram-test      # deneme mesajı gönderir
"""

import json
import logging
import os
import platform
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

import certifi

log = logging.getLogger("tarama")

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"
TELEGRAM_LIMIT = 4096  # Telegram mesajı en fazla bu kadar karakter
_SSL = ssl.create_default_context(cafile=certifi.where())
_telegram = None  # setup(cfg) ile config'deki telegram bölümü


def setup(cfg):
    global _telegram
    _telegram = cfg.get("telegram")

# Windows 10/11: PowerShell 5.1 ile "toast" bildirimi. Metinler ortam değişkeninden
# okunur (komut satırına gömülmez, tırnak/kaçış sorunu olmaz).
_WINDOWS_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$texts = $xml.GetElementsByTagName('text')
$texts.Item(0).AppendChild($xml.CreateTextNode($env:FT_TITLE)) | Out-Null
$texts.Item(1).AppendChild($xml.CreateTextNode($env:FT_BODY)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def _command(title, message, subtitle, sound):
    """(komut, ek ortam değişkenleri) ya da bu sistemde bildirim aracı yoksa None."""
    system = platform.system()
    if system == "Darwin":
        # Metinler AppleScript koduna gömülmez, argüman (argv) olarak geçer
        show = "display notification (item 2 of argv) with title (item 1 of argv) subtitle (item 3 of argv)"
        if sound:
            show += ' sound name "Glass"'
        return ["osascript", "-e", "on run argv", "-e", show, "-e", "end run", title, message, subtitle], None
    body = f"{subtitle}\n{message}" if subtitle else message
    if system == "Windows" and shutil.which("powershell"):
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _WINDOWS_TOAST]
        return cmd, {"FT_TITLE": title, "FT_BODY": body}
    if system == "Linux" and shutil.which("notify-send"):
        return ["notify-send", "--app-name=flight-tracker", title, body], None
    return None


def notify(title, message, subtitle="", sound=False, telegram=None):
    """Masaüstü bildirimi gösterir; Telegram ayarlıysa oraya da gönderir (telegram = uzun metin, yoksa
    başlık + alt başlık + mesaj). Hata verirse sadece loglar."""
    if _telegram:
        telegram_send(telegram or "\n".join(t for t in (title, subtitle, message) if t))
    try:
        found = _command(title, message, subtitle, sound)
        if found is None:
            # Bildirim aracı yok: terminalde görünsün
            print(f"\n*** {title}" + (f" — {subtitle}" if subtitle else "") + f"\n*** {message}")
        else:
            cmd, extra_env = found
            env = {**os.environ, **extra_env} if extra_env else None
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.strip())
        log.info(f"bildirim: {title} | {subtitle} | {message}")
    except Exception as e:
        log.warning(f"bildirim gösterilemedi: {e}")


# ── Telegram ──

def telegram_call(token, method, params=None, timeout=15):
    """Telegram Bot API çağrısı; sonucu döndürür. Hata: RuntimeError (mesajda token geçmez)."""
    req = urllib.request.Request(
        TELEGRAM_API.format(token=token, method=method),
        data=json.dumps(params or {}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            body = json.load(e)  # Telegram hata açıklamasını JSON olarak verir
        except Exception:
            raise RuntimeError(f"HTTP {e.code}") from None
    except Exception as e:  # ağ hatası, zaman aşımı
        raise RuntimeError(f"bağlantı hatası: {getattr(e, 'reason', e)}") from None
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "bilinmeyen hata"))
    return body["result"]


def telegram_send(text):
    """Telegram'a düz metin gönderir. Ayarlı değilse veya hata olursa False (tarama durmaz)."""
    if not _telegram:
        return False
    if not _telegram.get("chat_id"):
        log.warning("telegram: chat_id yok, gönderilmedi (bulmak için: python notify.py --telegram-chat-id)")
        return False
    if len(text) > TELEGRAM_LIMIT:
        text = text[: TELEGRAM_LIMIT - 1] + "…"
    try:
        telegram_call(_telegram["bot_token"], "sendMessage",
                      {"chat_id": _telegram["chat_id"], "text": text, "disable_web_page_preview": True})
        log.info(f"telegram: gönderildi ({len(text)} karakter)")
        return True
    except Exception as e:
        log.warning(f"telegram gönderilemedi: {e}")
        return False


def _cli():
    import argparse
    from pathlib import Path

    import config

    ap = argparse.ArgumentParser(description="Telegram ayarını dene.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--telegram-chat-id", action="store_true", help="bota son mesaj atanların chat_id'lerini göster")
    g.add_argument("--telegram-test", action="store_true", help="deneme mesajı gönder")
    args = ap.parse_args()
    try:
        cfg = config.load(Path(__file__).resolve().parent / "config.yaml")
    except config.ConfigError as e:
        sys.exit(f"config.yaml hatası:\n{e}")
    t = cfg["telegram"]
    if not t:
        sys.exit("config.yaml içinde telegram: {bot_token: ...} yok (README -> Telegram).")
    if args.telegram_chat_id:
        try:
            me = telegram_call(t["bot_token"], "getMe")
            updates = telegram_call(t["bot_token"], "getUpdates")
        except RuntimeError as e:
            sys.exit(f"Telegram hatası: {e}")
        chats = {}
        for u in updates:
            msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
            chat = msg.get("chat")
            if chat:
                name = chat.get("title") or chat.get("username") or chat.get("first_name") or ""
                chats[chat["id"]] = f"{chat.get('type', '?')} {name}".strip()
        print(f"Bot: @{me.get('username')}")
        if not chats:
            sys.exit("Mesaj bulunamadı. Telegram'da bota bir mesaj yaz (ör. /start) ve tekrar çalıştır.")
        for cid, desc in chats.items():
            print(f"  chat_id: {cid}   ({desc})")
        print("Bunu config.yaml -> telegram -> chat_id olarak yaz.")
    else:
        setup(cfg)
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        ok = telegram_send("Uçuş takip: Telegram bildirimi çalışıyor ✓")
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    _cli()
