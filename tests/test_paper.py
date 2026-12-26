import io
import unittest

from PIL import Image

from scroll import bosses, newsroom, press
from .sample import LETTERS, T, WEEK, issue, news


def write(week, letters=()):
    return newsroom.write_issue(list(week), list(letters), "Test", 1, "today", "Vorkath", "Zulrah")


class PaperTest(unittest.TestCase):
    def test_biggest_news_leads(self):
        self.assertIn("Twisted bow", issue()["stories"][0]["headline"])

    def test_a_drop_and_its_log_slot_are_one_story(self):
        page = issue()
        self.assertEqual(1, str(page["stories"]).count("Twisted bow"))

    def test_every_player_gets_a_fair_share(self):
        page = write(news("Lucky", "drop", f"Item {i}", value=10**9, source="Zulrah") for i in range(12))
        self.assertEqual(newsroom.PER_PLAYER, len(page["stories"]))

    def test_the_drop_list_is_kept_short(self):
        page = write(news("Lucky", "drop", f"Item {i}", value=10**9, source="Zulrah") for i in range(12))
        drops = page["boards"][-1]
        self.assertEqual((newsroom.MAX_DROPS, "And 2 more."), (len(drops["groups"][0][1]), drops["more"]))

    def test_same_week_same_page_until_asked(self):
        self.assertEqual(issue(), issue())
        self.assertNotEqual(issue()["stories"], issue(edition=1)["stories"])

    def test_every_wording_works(self):
        week = [news("A", "drop", "X", value=10**6, source="Y"), news("B", "drop", "Coins", 5, 10**7), news("C", "pet"),
                news("D", "pet", source="duplicate"), news("E", "level", "Magic", 99), news("F", "level", "Magic", 90),
                news("G", "quest", "Q"), news("H", "clog", "{who}"), news("I", "task", "{who}", source="Elite"),
                news("J", "diary", "Karamja", source="Easy")]
        for edition in range(60):
            for moment in week:
                page = newsroom.write_issue([moment], [], "Test", 1, "today", "Vorkath", "Zulrah", edition)
                self.assertTrue(page["stories"][0]["headline"] and page["stories"][0]["text"])

    def test_only_the_highest_level_counts(self):
        page = write([news("Oak", "level", "Magic", 91), news("Oak", "level", "Magic", 92)])
        self.assertEqual(1, len(page["stories"]))
        self.assertIn("92", page["stories"][0]["headline"])

    def test_editing(self):
        page = issue()
        labels = dict(newsroom.parts(page) + newsroom.board_parts(page))
        second = page["stories"][1]["headline"]
        newsroom.make_lead(page, "stories:1")
        self.assertEqual(second, page["stories"][0]["headline"])
        newsroom.reword(page, "stories:0", "New headline", "New text")
        self.assertEqual(("New headline", "New text"), newsroom.wording(page, "stories:0"))
        for key in reversed(labels):
            self.assertTrue(any(newsroom.wording(page, key)))
            newsroom.cut(page, key)
        self.assertEqual([], newsroom.parts(page) + newsroom.board_parts(page))
        with self.assertRaises(KeyError):
            newsroom.reword(issue(), "boards:0", "x", "y")
        for bad in ("stories:0", "numbers:0", "letters:-1"):
            with self.assertRaises(KeyError):
                newsroom.cut(page, bad)

    def test_prints_awkward_pages(self):
        awkward = [{"kind": "letter", "author": "🦀" * 5, "text": "W" * 280}, {"kind": "classified", "author": "Zoë", "text": "🦀 café"}]
        for page in (write([]), issue(), write(WEEK, awkward), issue(paper="A Very Long Newspaper Name For A Clan!!"),
                     write(news("W" * 12, "drop", "W" * 60, value=10**12, source="W" * 60, at=T + i) for i in range(20))):
            pages, texts = press.print_pages(page), press.describe(page)
            self.assertEqual(len(pages), len(texts))
            for data, text in zip(pages, texts):
                image = Image.open(io.BytesIO(data))
                self.assertEqual(press.WIDTH, image.width)
                self.assertLess(image.height, 5000)
                self.assertLessEqual(len(text), 1024)

    def test_boss_of_the_week(self):
        week = [news("A", "kills", "Vorkath", 5), news("A", "kills", "Vorkath", 6), news("B", "kills", "Vorkath", 9),
                news("B", "kills", "Zulrah", 99), news("B", "drop", "Cheap", value=300_000, source="Vorkath"),
                news("A", "drop", "Dear", value=900_000, source="Vorkath"), news("A", "drop", "Other", value=10**9, source="Zulrah")]
        kills, drops = newsroom.boards(week, "Vorkath")[0]["groups"]
        self.assertEqual([["A", "11", ""], ["B", "9", ""]], kills[1])
        self.assertEqual([["Dear", "900K gp", "A"], ["Cheap", "300K gp", "B"]], drops[1])

    def test_leaderboards(self):
        boards = {b["title"]: b["groups"][0][1] for b in newsroom.boards(WEEK, "Vorkath")}
        self.assertEqual(["Tuna Tycoon", "2M", "Mostly Fishing, 3 levels gained"], boards["Most XP Gained"][0])
        self.assertEqual(["Glass Joe", "91", "Mostly General Graardor"], boards["Most Boss Kills"][2])
        self.assertIn(["Oak Enjoyer", "", "Hard Falador diary, 3 new log slots"], boards["Great Deeds"])

    def test_a_repeated_combat_task_counts_once(self):
        rows = newsroom.boards([news("A", "task", "No Pressure", source="Grandmaster")] * 3, "Vorkath")[1]["groups"][0][1]
        self.assertEqual([["A", "", '"No Pressure" (Grandmaster task)']], rows)

    def test_a_busy_draft_fits_discords_list(self):
        week = [news(f"P{i}", kind, f"Thing {i}", 90 if kind == "level" else 60, 10**9, "Vorkath") for i in range(30)
                for kind in ("drop", "pet", "level", "xp", "quest", "clog", "kills", "deaths", "diary")]
        letters = [LETTERS[0]] * newsroom.MAX_LETTERS
        self.assertLessEqual(len(newsroom.parts(write(week, letters))), 25)

    def test_every_line_is_about_a_member(self):
        names = {n["rsn"] for n in WEEK} | {l["author"] for l in LETTERS}
        for edition in range(20):
            page = issue(edition=edition)
            for line in [s["headline"] + s["text"] for s in page["stories"]] + page["briefs"]:
                self.assertTrue(any(name in line for name in names), line)
            for award in page["awards"]:
                self.assertIn(award["who"], names)

    def test_everyone_who_shared_is_mentioned(self):
        page = issue()
        front = str(page["stories"]) + str(page["briefs"])
        for name in {n["rsn"] for n in WEEK}:
            self.assertIn(name, front)

    def test_stories_do_not_repeat_themselves(self):
        page = write([news("A", "drop", "Bow", value=10**9, source="Zulrah"), news("A", "pet", "Olmlet"), news("A", "kills", "Barrows", 3)])
        text = str(page["stories"])
        self.assertEqual(1, text.count("completed Barrows 3 times"))
        self.assertNotIn("won 1 drop", text)

    def test_roman_numerals(self):
        self.assertEqual(["I", "IV", "IX", "XLII", "MMXXVI"], [press.roman(n) for n in (1, 4, 9, 42, 2026)])

    def test_letters_are_printed(self):
        self.assertIn(LETTERS[0]["text"], press.describe(write([], LETTERS))[0])


class BossTest(unittest.TestCase):
    def test_knows_the_games_names(self):
        for name, boss in (("Lunar", "Moons of Peril"), ("Lunar Chest", "Moons of Peril"), ("Gauntlet", "The Gauntlet"),
                           ("Corrupted Gauntlet", "The Gauntlet"), ("Supply crate (Wintertodt)", "Wintertodt"),
                           ("Reward pool (Tempoross)", "Tempoross"), ("Tombs of Amascut: Expert Mode", "Tombs of Amascut"),
                           ("Chambers of Xeric Challenge Mode", "Chambers of Xeric"), ("Kree'Arra", "Kree'arra"),
                           ("Dagannoth Rex", "Dagannoth Kings"), ("Dusk", "Grotesque Guardians"), ("Hueycoatl", "The Hueycoatl"),
                           ("The Nightmare", "The Nightmare"), ("Phosani's Nightmare", "The Nightmare"), ("Goblin", None)):
            self.assertEqual(boss, bosses.boss_of(name), name)
        for boss in bosses.ALL:
            self.assertEqual(boss, bosses.boss_of(boss))

    def test_everyone_gets_a_turn(self):
        count = len(bosses.ROTATION)
        self.assertEqual(set(bosses.ROTATION), {bosses.turn(5, n) for n in range(1, count + 1)})
        self.assertEqual(bosses.turn(5, 1), bosses.turn(5, count + 1))


if __name__ == "__main__":
    unittest.main()
