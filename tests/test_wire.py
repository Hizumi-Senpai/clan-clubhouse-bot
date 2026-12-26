import json
import unittest
from pathlib import Path

from scroll import wire

# Written by the plugin's own Java code
REQUEST = json.loads((Path(__file__).parent / "plugin_request.json").read_text())
SENT = REQUEST["news"][0]["at"]


class WireTest(unittest.TestCase):
    def test_reads_a_real_plugin_request(self):
        batch = wire.read_batch("m1", REQUEST, SENT + 5)
        self.assertEqual(["level", "xp", "xp", "drop", "drop", "kills", "pet", "clog", "level", "task", "diary", "quest", "deaths"],
                         [n.kind for n in batch.news])
        self.assertEqual(("Vorkath", 22_006_000), (batch.news[3].source, batch.news[3].value))
        self.assertEqual(("Slayer", 2000, 2), (batch.news[1].name, batch.news[1].amount, batch.news[1].value))

    def test_batches_belong_to_one_member(self):
        self.assertNotEqual(wire.read_batch("m1", REQUEST, SENT).id, wire.read_batch("m2", REQUEST, SENT).id)

    def test_skips_nonsense_items(self):
        items = [{"k": "drop"}, {"k": "bank", "at": SENT, "n": 1, "name": "x"}, {"k": "deaths", "at": SENT, "n": -5}, 7, None,
                 {"k": "drop", "at": SENT, "n": 1, "gp": 10**20, "name": "x"}, {"k": "quest", "at": SENT, "n": 1}, {"k": [], "at": 1, "n": 1},
                 {"k": "deaths", "at": SENT - 30 * 24 * 3600, "n": 1}, {"k": "deaths", "at": SENT, "n": float("inf")},
                 {"k": "deaths", "at": SENT, "n": 2}]
        self.assertEqual([2], [n.amount for n in wire.read_batch("m", {"id": "batch-0001", "news": items}, SENT).news])

    def test_names(self):
        self.assertTrue(wire.valid_character("Crab Fan") and wire.valid_character("x"))
        self.assertFalse(wire.valid_character("way too long name") or wire.valid_character("<@123>") or wire.valid_character(""))
        self.assertEqual(wire.same_name("Crab\u00a0Fan"), wire.same_name("crab_fan"))


if __name__ == "__main__":
    unittest.main()
