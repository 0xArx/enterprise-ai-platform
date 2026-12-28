import unittest

from scripts.synthesize import accept, local_url
from src.retrieval import chunks, terms, embed, infer


class Evidence(unittest.TestCase):
    def test_chunks(self):
        parts = list(chunks("a"*1803+"\n\n next line "))
        self.assertEqual(list(map(len, parts)), [900, 900, 3, 9])

    def test_projection(self):
        a = embed("calibration pressure")
        self.assertEqual(len(a), 384)
        self.assertAlmostEqual(sum(x*x for x in a), 1, places=5)
        self.assertEqual(a, embed("PRESSURE calibration"))
        self.assertEqual(terms("what are the"), [])

    def test_local_endpoint_only(self):
        for bad in ["https://example.org", "http://127.0.0.1.example.org", "http://localhost@evil.invalid"]:
            with self.assertRaises(ValueError):
                local_url(bad)

    def test_synthetic_filter(self):
        text = "The calibration team checks pressure gauges every six months."
        self.assertTrue(accept("Who checks pressure gauges?", text))
        self.assertFalse(accept("Who checks pressure gauges every six months?", text))
        self.assertFalse(accept("Who checks vehicle pressure?", text))
        self.assertFalse(accept("Who checks 46 pressure gauges?", text))

    def test_offline(self):
        from unittest.mock import patch
        with patch.dict("os.environ", {"MODEL_URL": ""}):
            self.assertEqual(infer("policy", [{"text": "quoted"}]), ("quoted", 0, "extractive"))
