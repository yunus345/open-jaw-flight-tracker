"""kesif.py karar kuralı testleri."""

import unittest

import kesif


class DecideTest(unittest.TestCase):
    def test_saving(self):
        self.assertEqual(kesif.saving({"price": 70}, {"price": 86}), 16)
        self.assertIsNone(kesif.saving(None, {"price": 86}))     # adayda uçuş yok
        self.assertIsNone(kesif.saving({"price": 70}, None))     # bölgede veri yok

    def test_decide(self):
        self.assertEqual(kesif.decide(16, None, 10), "ekle (gidiş)")
        self.assertEqual(kesif.decide(10, 12, 10), "ekle (gidiş+dönüş)")   # tam 10 € yeter
        self.assertEqual(kesif.decide(9.5, -20, 10), "ekleme")
        self.assertEqual(kesif.decide(None, None, 10), "ekleme")           # uçuş yok


if __name__ == "__main__":
    unittest.main()
