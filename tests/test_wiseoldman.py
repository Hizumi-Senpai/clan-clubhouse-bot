import asyncio
import unittest

from scroll import clan, newsroom, wire, wiseoldman as wom
from scroll.store import NameTaken, Store

GUILD, NOW, HOUR = 1, 1_800_000_000, 3600


def player(xp=None, kills=None, id=7, name="Keida", total=-1):
    """An answer in the shape Wise Old Man really gives, with 0 or -1 for what isn't ranked."""
    return {"id": id, "displayName": name, "latestSnapshot": {"data": {
        "skills": {"overall": {"experience": 1, "level": total}, "attack": {"experience": 0}, "hunter": {"experience": -1},
                   **{k: {"experience": v} for k, v in (xp or {}).items()}},
        "bosses": {"zulrah": {"kills": 0}, "nex": {"kills": -1}, **{k: {"kills": v} for k, v in (kills or {}).items()}}}}}


def gained(xp=(), kills=()):
    return {"data": {"skills": {k: {"experience": {"start": a, "end": b, "gained": b - a}} for k, a, b in xp},
                     "bosses": {k: {"kills": {"start": a, "end": b, "gained": g}} for k, a, b, g in kills}}}


class Site:
    """Stands in for Wise Old Man."""

    def __init__(self):
        self.now, self.week, self.status, self.asked = player(), gained(), 200, []

    async def __call__(self, method, path):
        self.asked.append((method, path))
        if path.endswith("period=week"):
            return 200, self.week
        if method == "POST":
            return self.status, self.now if self.status == 200 else {"message": "Player has opted out of tracking."}
        return 200, self.now


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.store, self.site, self.filed = Store(":memory:"), Site(), []
        self.addCleanup(self.store.db.close)

        async def filed(guild):
            self.filed.append(guild)
        self.tracker = wom.Tracker(self.store, filed, self.site, 0)

    def run_it(self, job):
        return asyncio.run(job)

    def link(self, rsn="Keida", user=5, now=NOW):
        return self.run_it(self.tracker.link(GUILD, user, rsn, now))

    def refresh(self, now, rsn="Keida"):
        link = next(l for l in self.store.links(GUILD) if l["rsn"] == rsn)
        return self.run_it(self.tracker.refresh(link, now))

    def news(self, kind=None):
        return [n for n in self.store.news_between(GUILD, 0, 2 * NOW) if kind in (None, n["kind"])]

    def event(self, starts, ends, target="Giant Mole", kind="kills"):
        self.store.add("events", guild=GUILD, title="Event", kind=kind, target=target, starts=starts, ends=ends)

    def scores(self, starts, ends, target="Giant Mole"):
        return clan.scores(self.store.news_between(GUILD, starts, ends), "kills", target)

    # Linking

    def test_linking_brings_the_week_so_far(self):
        self.site.now = player({"fishing": 13_100_000}, {"vorkath": 60, "kreearra": 12})
        self.site.week = gained([("fishing", 12_900_000, 13_100_000)], [("vorkath", 50, 60, 10), ("kreearra", -1, 12, 8)])
        self.link()
        found = {(n["kind"], n["name"]): n["amount"] for n in self.news()}
        self.assertEqual({("xp", "Fishing"): 200_000, ("level", "Fishing"): 99, ("kills", "Vorkath"): 10, ("kills", "Kree'arra"): 8}, found)
        # And it all fits in this week's scroll
        self.assertEqual(4, len(self.store.fresh_news(GUILD, NOW - 14 * 24 * HOUR)))

    def test_old_totals_are_never_news(self):
        self.site.now = player({"fishing": 200_000_000}, {"vorkath": 5000})
        self.link()
        self.assertEqual([], self.news())

    def test_only_linked_characters_are_looked_up(self):
        self.link()
        self.assertTrue(all("/players/Keida" in path for _, path in self.site.asked))

    def test_names_with_spaces(self):
        self.link("Iron Keida")
        self.assertEqual(("POST", "/players/Iron%20Keida"), self.site.asked[0])

    def test_opted_out_or_missing(self):
        self.site.status = 403
        with self.assertRaisesRegex(wom.NotLinked, "opted out"):
            self.link()
        self.site.status = 400
        with self.assertRaisesRegex(wom.NotLinked, "hiscores"):
            self.link()
        self.assertEqual([], self.store.links(GUILD))

    def test_a_character_updated_a_moment_ago_still_links(self):
        self.site.status = 429
        self.site.now = player({"fishing": 1000})
        self.link()
        self.assertEqual(1, len(self.store.links(GUILD)))

    def test_a_character_belongs_to_one_member(self):
        self.link()
        with self.assertRaises(NameTaken):
            self.link(user=6)

    def test_leaving_stops_it_and_deletes_everything(self):
        self.site.now = player({"fishing": 1000})
        self.link()
        self.store.leave(GUILD, 5)
        self.assertEqual(([], []), (self.store.links(GUILD), self.news()))
        self.assertEqual([], self.tracker.due(GUILD, NOW + 100 * HOUR))

    # Keeping up

    def test_only_what_is_new_is_added(self):
        self.site.now = player({"fishing": 1_000_000}, {"vorkath": 50})
        self.link()
        self.site.now = player({"fishing": 1_250_000}, {"vorkath": 53})
        self.refresh(NOW + 6 * HOUR)
        self.refresh(NOW + 12 * HOUR)
        self.assertEqual([250_000], [n["amount"] for n in self.news("xp")])
        self.assertEqual([3], [n["amount"] for n in self.news("kills")])

    def test_a_gap_in_the_hiscores_is_not_a_gain(self):
        self.site.now = player({"fishing": 1_000_000}, {"vorkath": 500})
        self.link()
        self.site.now = player({"cooking": 5}, {"vorkath": -1})
        self.refresh(NOW + 6 * HOUR)
        self.site.now = player({"fishing": 1_000_000, "cooking": 5}, {"vorkath": 501})
        self.refresh(NOW + 12 * HOUR)
        self.assertEqual([("kills", 1)], [(n["kind"], n["amount"]) for n in self.news()])

    def test_a_first_ranked_kill_count_is_never_overstated(self):
        self.site.now = player({"fishing": 5}, {"giant_mole": 0})
        self.link()
        self.site.now = player({"fishing": 5}, {"giant_mole": 30})
        self.refresh(NOW + 6 * HOUR)
        self.assertEqual([26], [n["amount"] for n in self.news("kills")])

    def test_a_name_that_changed_hands_starts_over(self):
        self.site.now = player({"fishing": 1000})
        self.link()
        self.site.now = player({"fishing": 90_000_000}, id=99)
        self.refresh(NOW + 6 * HOUR)
        self.assertEqual([], self.news())

    def test_refreshes_every_few_hours(self):
        self.site.now = player({"fishing": 5})
        self.link()
        self.assertEqual([], self.tracker.due(GUILD, NOW + 5 * HOUR))
        self.assertEqual(1, len(self.tracker.due(GUILD, NOW + 6 * HOUR)))

    def test_waits_after_a_failure_and_keeps_what_it_had(self):
        self.site.now = player({"fishing": 1000})
        self.link()
        self.site.now = {}
        self.assertFalse(self.refresh(NOW + 6 * HOUR))
        self.assertEqual([], self.tracker.due(GUILD, NOW + 6 * HOUR + 60))
        self.assertEqual(1, len(self.tracker.due(GUILD, NOW + 7 * HOUR)))
        self.site.now = player({"fishing": 1500})
        self.refresh(NOW + 7 * HOUR)
        self.assertEqual([500], [n["amount"] for n in self.news("xp")])

    # Fair events

    def test_everyone_is_refreshed_just_before_and_after_an_event(self):
        self.site.now = player({"fishing": 5})
        self.link()
        start, end = NOW + 2 * HOUR, NOW + 4 * HOUR
        self.event(start, end)
        self.assertEqual([], self.tracker.due(GUILD, start - 700))
        self.assertEqual(1, len(self.tracker.due(GUILD, start - 600)))
        self.refresh(start - 600)
        self.assertEqual([], self.tracker.due(GUILD, start + 60))
        self.assertEqual(1, len(self.tracker.due(GUILD, end)))

    def test_only_kills_during_the_event_count(self):
        start, end = NOW + 2 * HOUR, NOW + 4 * HOUR
        self.site.now = player({"fishing": 5}, {"giant_mole": 100})
        self.link()
        self.event(start, end)
        for kills, when in ((140, start - 500), (155, end + 120), (190, end + HOUR)):
            self.site.now = player({"fishing": 5}, {"giant_mole": kills})
            self.refresh(when)
        self.assertEqual([("Keida", 15)], self.scores(start, end))

    def test_earlier_kills_never_count_even_if_the_first_refresh_was_missed(self):
        start = NOW + 2 * HOUR
        self.site.now = player({"fishing": 5}, {"giant_mole": 100})
        self.link()
        self.event(start, start + 10 * HOUR)
        self.site.now = player({"fishing": 5}, {"giant_mole": 400})
        self.refresh(start + HOUR)
        self.site.now = player({"fishing": 5}, {"giant_mole": 410})
        self.refresh(start + 3 * HOUR)
        self.assertEqual([("Keida", 10)], self.scores(start, start + 10 * HOUR))

    def test_a_week_from_before_linking_wins_no_new_bounty(self):
        bounty = self.store.add("bounties", guild=GUILD, kind="kills", target="Giant Mole", amount=20, reward="5m",
                                starts=NOW - HOUR, ends=NOW + 100 * HOUR)
        self.site.now = player({"fishing": 5}, {"giant_mole": 100})
        self.site.week = gained([], [("giant_mole", 40, 100, 60)])
        self.link()
        news = self.store.news_between(GUILD, NOW - HOUR, NOW + 100 * HOUR)
        self.assertIsNone(clan.winner(news, self.store.get("bounties", id=bounty)))
        self.site.now = player({"fishing": 5}, {"giant_mole": 120})
        self.refresh(NOW + 6 * HOUR)
        news = self.store.news_between(GUILD, NOW - HOUR, NOW + 100 * HOUR)
        self.assertEqual("Keida", clan.winner(news, self.store.get("bounties", id=bounty)))
        self.assertEqual([GUILD, GUILD], self.filed)

    # With the plugin

    def join_with_plugin(self, user=5):
        join = self.store.start_join("Keida", NOW)
        self.store.update_join(join["id"], user=user, guild=GUILD)
        return self.store.approve_join(join["id"], {}, NOW)

    def test_nothing_is_counted_twice(self):
        self.site.now = player({"fishing": 1000}, {"vorkath": 50})
        self.link()
        member = self.join_with_plugin()
        self.store.add_batch(GUILD, wire.Batch("b", member["id"], [wire.News("kills", NOW + HOUR, "Vorkath", "", 5, 0)]), NOW + HOUR)
        self.site.now = player({"fishing": 3000}, {"vorkath": 55})
        self.refresh(NOW + 6 * HOUR)
        self.assertEqual(5, sum(n["amount"] for n in self.news("kills")))
        # The plugin doesn't share XP here, so Wise Old Man still does
        self.assertEqual(2000, sum(n["amount"] for n in self.news("xp")))

    def test_the_real_owner_can_take_over_a_name_someone_else_typed(self):
        self.link(user=6)
        self.assertEqual(5, self.join_with_plugin(user=5)["user"])
        self.assertEqual([], self.store.links(GUILD))

    # On the page

    def test_makes_a_whole_scroll(self):
        self.site.now = player({"fishing": 13_100_000}, {"giant_mole": 160})
        self.site.week = gained([("fishing", 12_900_000, 13_100_000)], [("giant_mole", 50, 160, 110)])
        self.link()
        issue = newsroom.write_issue(self.store.fresh_news(GUILD, 0), [], "The Scroll", 1, "Today", "Giant Mole", "Vorkath")
        self.assertIn("99" if "99" in issue["stories"][0]["headline"] else "masters", issue["stories"][0]["headline"].replace("master of", "masters"))
        self.assertEqual(["Keida", "110", ""], issue["boards"][0]["groups"][0][1][0])
        # It can't see drops, so it shouldn't tease anyone about having none
        self.assertNotIn("The Luckless", [a["title"] for a in issue["awards"]])

    def issue(self):
        return newsroom.write_issue(self.store.fresh_news(GUILD, 0), [], "The Scroll", 1, "Today", "Giant Mole", "Vorkath",
                                    newcomers=self.tracker.newcomers(GUILD))

    def test_new_members_fill_a_first_scroll_before_they_have_any_news(self):
        self.site.now = player({"fishing": 13_100_000, "cooking": 5_000_000}, {"vorkath": 466, "zulrah": 30}, total=1842)
        self.link()
        self.site.now = player({"cooking": 5_000_000}, id=8, name="Friend")
        self.link("Friend", 6)
        issue = self.issue()
        self.assertEqual("Friend and Keida join the scroll", issue["stories"][0]["headline"])
        self.assertEqual({"Keida": "Total level 1,842. Master of Fishing. Has faced Vorkath 466 times.",
                          "Friend": "Strongest in Cooking, at level 89."}, {n["title"]: n["text"] for n in issue["newcomers"]})

    def test_everyone_is_introduced_once(self):
        self.site.now = player({"fishing": 1000})
        self.link()
        self.store.save_paper(GUILD, name="S", news_channel=1, editor_channel=2, event_channel=3, editor_role=4, day=6, hour=18,
                              timezone="UTC", boss="Zulrah")
        issue = self.issue()
        self.store.save_draft(GUILD, issue, [], [])
        self.assertEqual(1, len(self.tracker.newcomers(GUILD)))
        self.store.publish(self.store.draft(GUILD), NOW)
        self.assertEqual([], self.tracker.newcomers(GUILD))
        self.assertEqual([], self.issue()["newcomers"])

    def test_a_draft_looks_again_after_a_few_minutes(self):
        self.site.now = player({"fishing": 1000})
        self.link()
        self.site.now = player({"fishing": 5000}, total=50)
        self.run_it(self.tracker.before_draft(GUILD, NOW + 60))
        self.assertEqual([], self.news())
        self.run_it(self.tracker.before_draft(GUILD, NOW + 600))
        self.assertEqual([4000], [n["amount"] for n in self.news("xp")])
        self.assertIn("Total level 50.", self.tracker.newcomers(GUILD)[0]["text"])

    def test_an_introduction_can_be_changed_or_cut(self):
        self.site.now = player({"fishing": 1000})
        self.link()
        issue = self.issue()
        newsroom.reword(issue, "newcomers:0", "Keida the Bold", "Hello.")
        self.assertEqual(("Keida the Bold", "Hello."), newsroom.wording(issue, "newcomers:0"))
        newsroom.cut(issue, "newcomers:0")
        self.assertEqual([], issue["newcomers"])

    def test_an_editor_can_write_the_lead(self):
        issue = newsroom.write_issue([], [], "The Scroll", 1, "Today", "Giant Mole", "Vorkath")
        newsroom.write_story(issue, "The first scroll", "Welcome!")
        self.assertEqual("stories:0", newsroom.parts(issue)[0][0])
        self.assertEqual(("The first scroll", "Welcome!"), newsroom.wording(issue, "stories:0"))


class NamesTest(unittest.TestCase):
    def test_levels(self):
        for xp, level in ((0, 1), (82, 1), (83, 2), (13_034_430, 98), (13_034_431, 99), (200_000_000, 99)):
            self.assertEqual(level, wom.level(xp))

    def test_every_skill_is_known(self):
        self.assertEqual("Runecraft", wom.SKILLS["runecrafting"])
        self.assertEqual(24, len(wom.SKILLS))

    def test_bosses_match_the_rotation(self):
        # Every boss Wise Old Man tracked in December 2026 that can be boss of the week
        for metric in ("amoxliatl barrows_chests chambers_of_xeric chambers_of_xeric_challenge_mode commander_zilyana dagannoth_prime"
                       " dagannoth_rex dagannoth_supreme duke_sucellus general_graardor giant_mole kril_tsutsaroth kalphite_queen"
                       " king_black_dragon kreearra lunar_chests phantom_muspah sarachnis scurrius tempoross the_gauntlet"
                       " the_corrupted_gauntlet the_hueycoatl the_leviathan the_royal_titans the_whisperer theatre_of_blood"
                       " theatre_of_blood_hard_mode tombs_of_amascut tombs_of_amascut_expert vardorvis vorkath wintertodt zalcano zulrah"
                       " calvarion vetion nightmare phosanis_nightmare grotesque_guardians doom_of_mokhaiotl yama nex").split():
            from scroll.bosses import ALL, boss_of
            self.assertIn(boss_of(wom.boss_name(metric)), ALL, metric)


if __name__ == "__main__":
    unittest.main()
