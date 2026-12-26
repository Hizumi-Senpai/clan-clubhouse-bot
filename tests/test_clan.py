import datetime
import unittest
from zoneinfo import ZoneInfo

from scroll import clan
from .sample import T, news


def event(kind, target, people=5):
    return {"kind": kind, "target": target, "people": people}


class ClanTest(unittest.TestCase):
    def test_reads_gp(self):
        for text, amount in (("500k", 500_000), ("1.5M", 1_500_000), ("2,000,000", 2_000_000), ("1b gp", 10**9), ("5 m", 5_000_000),
                             ("lots", None), ("0", None), ("-5m", None), ("999b", None), ("", None)):
            self.assertEqual(amount, clan.gp(text), text)

    def test_reads_times(self):
        zone = ZoneInfo("America/Chicago")
        now = datetime.datetime(2026, 12, 26, 13, 0, tzinfo=zone)  # A Saturday
        for text, expected in (("sat 14:00", (26, 14)), ("Saturday 9am", None), ("sun 7pm", (27, 19)), ("tomorrow 19:30", (27, 19)),
                               ("2026-12-30 18:00", (30, 18)), ("today 12:00", None), ("sat 25:00", None), ("soon", None), ("x 5", None)):
            found = clan.when(text, now)
            if text == "Saturday 9am":
                self.assertEqual((1, 2, 9), (found.month, found.day, found.hour))
            else:
                self.assertEqual(expected, found and (found.day, found.hour), text)

    def test_understands_ideas(self):
        for text, expected in (("vorkath", ("kills", "Vorkath")), ("Barrows mass on Friday", ("kills", "Barrows")),
                               ("a fishing competition", ("xp", "Fishing")), ("Hide and seek", ("other", "Hide and seek"))):
            self.assertEqual(expected, clan.goal(text))

    def test_poll_uses_what_members_do_and_say(self):
        week = [news("A", "kills", "Vorkath", 5), news("B", "kills", "Vorkath", 5), news("C", "kills", "Zulrah", 500),
                news("A", "xp", "Fishing", 9000)]
        found = clan.choices(week, [event("kills", "Barrows")], [{"text": "Hide and seek", "votes": 2}, {"text": "barrows", "votes": 9}], 1)
        titles = [c["title"] for c in found]
        self.assertEqual("Hide and seek", titles[0], "Barrows was only just done")
        self.assertLess(titles.index("Most Vorkath kills"), titles.index("Most Zulrah kills"), "more people beats more kills")
        self.assertIn("Most Fishing XP", titles)
        self.assertEqual("a wildcard", found[-1]["why"])
        self.assertEqual(len(titles), len(set(titles)))

    def test_poll_always_has_a_choice(self):
        for seed in range(50):
            self.assertGreaterEqual(len(clan.choices([], [], [], seed)), 3)
        ideas = [{"text": f"Idea {i} " + "x" * 90, "votes": 1} for i in range(20)]
        past = [event("kills", f"B{i}") for i in range(20)]
        found = clan.choices([news(f"P{i}", "kills", "Vorkath") for i in range(20)], past, ideas, 1)
        self.assertLessEqual(len(found), 8)
        self.assertTrue(all(len(c["title"]) <= 55 for c in found))

    def test_scores(self):
        week = [news("A", "kills", "Corrupted Gauntlet", 3), news("A", "kills", "Gauntlet", 2), news("B", "kills", "Gauntlet", 4),
                news("B", "kills", "Zulrah", 50)]
        self.assertEqual([("A", 5), ("B", 4)], clan.scores(week, "kills", "The Gauntlet"))

    def test_prizes_always_add_up(self):
        for pool in (1, 7, 99, 1_000_001, 10**10):
            for people in range(1, 30):
                prizes = clan.split(pool, [f"P{i}" for i in range(people)])
                self.assertEqual(pool, sum(amount for _, amount in prizes))
                self.assertEqual(sorted((a for _, a in prizes[:3]), reverse=True), [a for _, a in prizes[:3]])
        self.assertEqual([], clan.split(100, []))
        self.assertEqual([("A", 400), ("B", 240), ("C", 160), ("D", 100), ("E", 100)], clan.split(1000, list("ABCDE")))

    def test_bounties(self):
        def bounty(kind, target, amount=1):
            return {"kind": kind, "target": target, "amount": amount, "starts": T, "ends": T + 100}
        week = [news("Early", "kills", "Vorkath", 99, at=T - 5), news("A", "kills", "Vorkath", 6), news("B", "kills", "Vorkath", 9),
                news("A", "kills", "Vorkath", 5), news("B", "kills", "Vorkath", 5), news("C", "drop", "Dragon Warhammer", value=1),
                news("C", "level", "Magic", 90), news("D", "xp", "Magic", 500)]
        self.assertEqual("A", clan.winner(week, bounty("kills", "Vorkath", 10)))
        self.assertIsNone(clan.winner(week, bounty("kills", "Vorkath", 50)))
        self.assertEqual("C", clan.winner(week, bounty("drop", "Dragon warhammer")))
        self.assertEqual("C", clan.winner(week, bounty("level", "Magic", 85)))
        self.assertEqual("D", clan.winner(week, bounty("xp", "Magic", 500)))
        self.assertIsNone(clan.winner(week, bounty("other", "Best outfit")))
        self.assertEqual("Kill Vorkath 10 times", clan.bounty_text(bounty("kills", "Vorkath", 10)))

    def test_bot_bounty_is_reachable(self):
        week = [news("A", "kills", "Vorkath", 10), news("B", "kills", "Vorkath", 40), news("C", "kills", "Vorkath", 30)]
        self.assertEqual(40, clan.bot_bounty(week, "Vorkath")["amount"])
        self.assertEqual(10, clan.bot_bounty([], "Vorkath")["amount"])


if __name__ == "__main__":
    unittest.main()
