import unittest

from scroll.store import NameTaken, Store

PAPER = dict(name="Test", news_channel=1, editor_channel=2, event_channel=3, editor_role=4, day=6, hour=18, timezone="UTC", boss="Vorkath")
from scroll.wire import Batch, News

G = 1
NOW = 1_800_000_000


def batch(member, id="batch-0001", name="Twisted bow"):
    return Batch(id, member["id"], [News("drop", NOW, name, "Chambers of Xeric", 1, 10**9)])


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.store.save_paper(G, **PAPER)
        self.member = self.join(7, "Crab Fan")

    def join(self, user, name):
        join = self.store.start_join(name)
        self.store.update_join(join["id"], user=user, guild=G)
        return self.store.approve_join(join["id"], {})

    def draft(self):
        news, letters = self.store.fresh_news(G, 0), self.store.letters(G, 6)
        self.store.save_draft(G, {"number": self.store.next_number(G), "next_boss": "Zulrah"}, news, letters)
        return self.store.draft(G)

    def test_joining_again_changes_the_token(self):
        again = self.join(7, "crab_fan")
        self.assertEqual(self.member["id"], again["id"])
        self.assertNotEqual(self.member["token"], again["token"])
        with self.assertRaises(NameTaken):
            self.join(8, "CRAB-FAN")

    def test_the_same_batch_only_counts_once(self):
        self.assertTrue(self.store.add_batch(G, batch(self.member)))
        self.assertFalse(self.store.add_batch(G, batch(self.member)))
        self.assertEqual(1, len(self.store.fresh_news(G, 0)))

    def test_leaving_forgets_everything(self):
        self.store.add_batch(G, batch(self.member))
        self.store.add_letter(G, 7, "Crab", "letter", "hi")
        self.draft()
        self.assertEqual(["Crab Fan"], self.store.leave(G, 7))
        self.assertIsNone(self.store.member(self.member["id"]))
        self.assertIsNone(self.store.draft(G))
        for table in ("news", "letters", "members"):
            self.assertEqual(0, self.store.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], table)

    def test_nothing_is_printed_twice_or_lost(self):
        self.store.add_batch(G, batch(self.member))
        for i in range(8):
            self.store.add_letter(G, i, "Crab", "letter", f"letter {i}")
        first = self.draft()
        # These arrive after the draft was written but before it is published
        self.store.add_batch(G, batch(self.member, "batch-0002", "Late item"))
        self.assertTrue(self.store.publish(first, NOW))
        self.assertFalse(self.store.publish(first, NOW))
        self.assertEqual(["Late item"], [n["name"] for n in self.store.fresh_news(G, 0)])
        self.assertEqual(["letter 6", "letter 7"], [l["text"] for l in self.store.letters(G, 6)])
        self.assertEqual("Zulrah", self.store.paper(G)["boss"])
        self.assertEqual(2, self.draft()["number"])

    def test_changing_settings_keeps_the_rest(self):
        self.store.save_paper(G, world=444)
        paper = self.store.paper(G)
        self.assertEqual((444, "Test", 14), (paper["world"], paper["name"], paper["event_hour"]))

    def test_only_received_gp_counts(self):
        event = self.store.add("events", guild=G, title="Race", kind="xp", target="Fishing", starts=1, ends=2)
        pledge = self.store.add("pledges", guild=G, event=event, user=7, name="A", amount=500, kind="donation")
        self.assertEqual(0, self.store.pool(event))
        self.assertTrue(self.store.move("pledges", pledge, "waiting", "received"))
        self.assertFalse(self.store.move("pledges", pledge, "waiting", "received"))
        self.assertEqual(500, self.store.pool(event))

    def test_ideas(self):
        for user, text in ((1, "Barrows"), (2, "barrows"), (3, "Zulrah"), (3, "Vorkath")):
            self.store.idea(G, user, text)
        self.assertEqual([("Barrows", 2), ("Vorkath", 1)], [(i["text"], i["votes"]) for i in self.store.ideas(G)])
        self.store.clear_ideas(G, ["BARROWS"])
        self.assertEqual(1, len(self.store.ideas(G)))

    def test_reminders_happen_once(self):
        self.assertTrue(self.store.first_time(G, "event 1 at 15"))
        self.assertFalse(self.store.first_time(G, "event 1 at 15"))

    def test_an_empty_week_does_not_bring_old_news_back(self):
        self.store.add_batch(G, batch(self.member))
        self.store.publish(self.draft(), NOW)
        self.store.publish(self.draft(), NOW)
        self.assertEqual([], self.store.fresh_news(G, 0))

    def test_quotes_need_a_yes(self):
        self.store.ask(50, G, 9, "Crumbs", "It was the lag")
        self.assertTrue(self.store.being_asked(G, 9))
        self.assertEqual([], self.store.letters(G, 6))
        self.assertTrue(self.store.answer(50, True))
        self.assertFalse(self.store.answer(50, True))
        self.assertEqual([("quote", "It was the lag")], [(l["kind"], l["text"]) for l in self.store.letters(G, 6)])
        self.store.ask(51, G, 9, "Crumbs", "Secret")
        self.assertTrue(self.store.answer(51, False))
        self.assertEqual(1, len(self.store.letters(G, 6)))
        self.store.ask(52, G, 9, "Crumbs", "Another")
        self.store.leave(G, 9)
        self.assertIsNone(self.store.asked(52))

    def test_old_news_is_deleted(self):
        self.store.add_batch(G, batch(self.member))
        self.store.publish(self.draft(), NOW + 40 * 24 * 3600)
        self.assertEqual([], self.store.news_about(G, 7))


if __name__ == "__main__":
    unittest.main()
