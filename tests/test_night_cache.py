import unittest
from tools.night_cache import cached


class NightCacheTest(unittest.TestCase):
    def test_isolates_live_guards_from_cached_evidence(self):
        cache = {}
        calls = []
        def calculate():
            calls.append(1)
            return {"rooms": {"r": {"direction": "increase"}}}
        first = cached(cache, "z", (1, 2), calculate)
        first["rooms"]["r"]["direction"] = "observe"
        second = cached(cache, "z", (1, 2), calculate)
        self.assertEqual(second["rooms"]["r"]["direction"], "increase")
        self.assertEqual(len(calls), 1)
        second["rooms"].clear()
        self.assertIn("r", cached(cache, "z", (1, 2), calculate)["rooms"])

    def test_new_window_and_snapshot(self):
        cache = {}
        self.assertEqual(cached(cache, "z", (1, 2), lambda: 1), 1)
        self.assertEqual(cached(cache, "z", (1, 3), lambda: 2), 2)
        self.assertEqual(len(cache), 1)
        cache.clear()
        self.assertEqual(cached(cache, "z", (1, 3), lambda: 3), 3)
        self.assertEqual(cached(None, "z", (1, 3), lambda: 4), 4)
