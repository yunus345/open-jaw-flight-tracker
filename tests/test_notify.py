"""Telegram: ayar doğrulama ve gönderim (ağa çıkmadan; urlopen taklit edilir)."""

import contextlib
import io
import json
import unittest
import urllib.error
from unittest import mock

import config
import notify

TOKEN = "123456789:AAH" + "x" * 32
MINIMAL = {
    "origins": ["IST"], "airports": {"LIS": {}},
    "outbound_dates": {"start": "2027-05-01", "end": "2027-05-03"},
    "return_dates": {"start": "2027-05-08", "end": "2027-05-10"},
    "trip_nights": {"min": 5, "max": 9},
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class TelegramConfigTest(unittest.TestCase):
    def test_gecerli_ayar_ve_sayi_metni(self):
        cfg = config.normalize({**MINIMAL, "telegram": {"bot_token": TOKEN, "chat_id": "-100123"}})
        self.assertEqual(cfg["telegram"], {"bot_token": TOKEN, "chat_id": -100123})
        cfg = config.normalize({**MINIMAL, "telegram": {"bot_token": TOKEN}})
        self.assertIsNone(cfg["telegram"]["chat_id"])   # sonra --telegram-chat-id ile bulunur
        self.assertIsNone(config.normalize(dict(MINIMAL))["telegram"])

    def test_hatali_token_mesajda_gosterilmez(self):
        secret = "123:kisa-ve-gizli"
        with self.assertRaises(config.ConfigError) as cm:
            config.normalize({**MINIMAL, "telegram": {"bot_token": secret, "chat_id": 1}})
        self.assertIn("bot_token", str(cm.exception))
        self.assertNotIn(secret, str(cm.exception))

    def test_hatali_chat_id_ve_bilinmeyen_alan(self):
        for bad in ({"bot_token": TOKEN, "chat_id": "benim kanalim"},
                    {"bot_token": TOKEN, "chat_id": 1, "token": "x"}):
            with self.assertRaises(config.ConfigError):
                config.normalize({**MINIMAL, "telegram": bad})


class TelegramSendTest(unittest.TestCase):
    def setUp(self):
        notify.setup({"telegram": {"bot_token": TOKEN, "chat_id": 42}})
        self.addCleanup(notify.setup, {})

    def test_mesaj_dogru_adrese_dogru_icerikle_gider(self):
        sent = []

        def fake_urlopen(req, timeout, context):
            sent.append(req)
            return FakeResponse(json.dumps({"ok": True, "result": {"message_id": 1}}).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            self.assertTrue(notify.telegram_send("Bugün en iyi: 193 € ✓\n" + "x" * 5000))
        (req,) = sent
        self.assertEqual(req.full_url, f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        body = json.loads(req.data)
        self.assertEqual(body["chat_id"], 42)
        self.assertTrue(body["text"].startswith("Bugün en iyi: 193 € ✓"))
        self.assertEqual(len(body["text"]), notify.TELEGRAM_LIMIT)   # uzun metin kısaltılır

    def test_hata_taramayi_durdurmaz_ve_token_loga_dusmez(self):
        def fake_urlopen(req, timeout, context):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {},
                                         io.BytesIO(b'{"ok": false, "description": "Unauthorized"}'))

        with mock.patch("urllib.request.urlopen", fake_urlopen), self.assertLogs("tarama", "WARNING") as logs:
            self.assertFalse(notify.telegram_send("deneme"))
        self.assertIn("Unauthorized", logs.output[0])
        self.assertNotIn(TOKEN, "".join(logs.output))

    def test_chat_id_yoksa_gonderilmez(self):
        notify.setup({"telegram": {"bot_token": TOKEN, "chat_id": None}})
        with mock.patch("urllib.request.urlopen") as m, self.assertLogs("tarama", "WARNING"):
            self.assertFalse(notify.telegram_send("deneme"))
        m.assert_not_called()

    def test_masaustu_bildirimi_telegrama_da_gider(self):
        with mock.patch.object(notify, "telegram_send") as tg, mock.patch.object(notify, "_command", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()):
            notify.notify("Başlık", "mesaj", subtitle="alt")
            notify.notify("Başlık", "mesaj", telegram="uzun özet")
        self.assertEqual([c.args[0] for c in tg.call_args_list], ["Başlık\nalt\nmesaj", "uzun özet"])


if __name__ == "__main__":
    unittest.main()
