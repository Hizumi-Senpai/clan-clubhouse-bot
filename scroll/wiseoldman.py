"""XP and boss kills from Wise Old Man, for members who linked a character. No plugin needed.

Wise Old Man reads the public hiscores, which the game updates when a player logs out. Only linked characters are ever
looked up, and only a few times a day, because it's a free service run by volunteers.
"""
import asyncio
import logging
import time
import urllib.parse

import aiohttp

from . import clan
from .newsroom import and_list
from .wire import News, plain

log = logging.getLogger("scroll.wiseoldman")
API = "https://api.wiseoldman.net/v2"
AGENT = "clan-clubhouse-bot (https://github.com/Hizumi-Senpai/clan-clubhouse-bot)"
SOURCE = "Wise Old Man"  # Marks its news, so it can be told apart from the plugin's
PAUSE = 4  # Seconds between requests. The limit is 20 a minute
EVERY = 6 * 3600
EVERY_IN_EVENT = 2 * 3600
JUST_BEFORE = 10 * 60  # Everyone is refreshed this long before an event, so earlier kills don't count
AFTER = 15 * 60
A_FEW = 8  # Characters refreshed per minute
RETRY = 30 * 60
LEAST_LEVEL = 50  # Lower levels go by too fast to be news
RANKED_AT = 5  # Bosses only show on the hiscores from this many kills
WEEK_AGO = 6 * 24 * 3600
FRESH = 5 * 60  # A draft looks again at anyone checked longer ago than this

SKILLS = {("runecrafting" if skill == "Runecraft" else skill.lower()): skill for skill in clan.SKILLS}
BOSSES = {
    "barrows_chests": "Barrows", "calvarion": "Calvar'ion", "chambers_of_xeric": "Chambers of Xeric",
    "chambers_of_xeric_challenge_mode": "Chambers of Xeric Challenge Mode", "doom_of_mokhaiotl": "Doom of Mokhaiotl",
    "kreearra": "Kree'arra", "kril_tsutsaroth": "K'ril Tsutsaroth", "lunar_chests": "Lunar Chest", "nightmare": "The Nightmare",
    "phosanis_nightmare": "Phosani's Nightmare", "the_corrupted_gauntlet": "Corrupted Gauntlet",
    "theatre_of_blood": "Theatre of Blood", "theatre_of_blood_hard_mode": "Theatre of Blood Hard Mode",
    "tombs_of_amascut": "Tombs of Amascut", "tombs_of_amascut_expert": "Tombs of Amascut Expert Mode", "tzkal_zuk": "TzKal-Zuk",
    "tztok_jad": "TzTok-Jad", "vetion": "Vet'ion",
}


class NotLinked(Exception):
    """Says why a character can't be linked, in words for its owner."""


class Unavailable(Exception):
    pass


def boss_name(metric):
    return BOSSES.get(metric) or plain(metric.replace("_", " ").title())


def level(xp):
    points = 0
    for n in range(1, 99):
        points += int(n + 300 * 2 ** (n / 7))
        if xp < points // 4:
            return n
    return 99


def totals(player):
    """A player's XP and kill counts, as {"xp": {skill: n}, "kills": {boss: n}}, and their total level if it's known.

    Unranked ones are left out."""
    data = (player.get("latestSnapshot") or {}).get("data") or {}
    return {
        "xp": {SKILLS[key]: int(s["experience"]) for key, s in (data.get("skills") or {}).items()
               if key in SKILLS and int(s.get("experience", -1)) >= 0},
        "kills": {boss_name(key): int(b["kills"]) for key, b in (data.get("bosses") or {}).items() if int(b.get("kills", -1)) > 0},
        "level": max(0, int(((data.get("skills") or {}).get("overall") or {}).get("level") or 0)),
    }


def change(before, now, at):
    """The news between two sets of totals."""
    news = []
    for skill, xp in now["xp"].items():
        start = before["xp"].get(skill)
        if start is None or xp <= start:
            continue
        old, new = level(start), level(xp)
        news.append(News("xp", at, skill, SOURCE, xp - start, new - old))
        if new > old and new >= LEAST_LEVEL:
            news.append(News("level", at, skill, SOURCE, new, 0))
    for boss, kills in now["kills"].items():
        # A boss that wasn't ranked before had fewer than five kills, but nobody knows how many
        start = before["kills"].get(boss, RANKED_AT - 1 if kills >= RANKED_AT else 0)
        if kills > start:
            news.append(News("kills", at, boss, SOURCE, kills - start, 0))
    return news


def best(before, now):
    """Keeps the highest of each, so a gap in the hiscores is never counted as a gain later."""
    found = {part: {**before[part], **{name: max(n, before[part].get(name, n)) for name, n in now[part].items()}}
             for part in ("xp", "kills")}
    return {**found, "level": max(before.get("level", 0), now.get("level", 0))}


def introduction(totals):
    """What a new member has done so far, in a line or two."""
    masters = sorted(skill for skill, xp in totals["xp"].items() if level(xp) >= 99)
    lines = [f"Total level {totals['level']:,}."] if totals.get("level") else []
    if len(masters) > 3:
        lines.append(f"Master of {len(masters)} skills.")
    elif masters:
        lines.append(f"Master of {and_list(masters)}.")
    elif totals["xp"]:
        skill, xp = max(totals["xp"].items(), key=lambda pair: (pair[1], pair[0]))
        lines.append(f"Strongest in {skill}, at level {level(xp)}.")
    if totals["kills"]:
        boss, kills = max(totals["kills"].items(), key=lambda pair: (pair[1], pair[0]))
        lines.append(f"Has faced {boss} {kills:,} times.")
    return " ".join(lines)


def week_before(gained, now):
    """Turns a week's gains into the totals at its start. gained is what Wise Old Man answers."""
    data, before = gained.get("data") or {}, {"xp": dict(now["xp"]), "kills": dict(now["kills"])}
    for key, s in (data.get("skills") or {}).items():
        start = int((s.get("experience") or {}).get("start", -1))
        if key in SKILLS and start >= 0:
            before["xp"][SKILLS[key]] = start
    for key, b in (data.get("bosses") or {}).items():
        kills = b.get("kills") or {}
        if int(kills.get("gained", 0)) > 0:
            if int(kills.get("start", -1)) > 0:
                before["kills"][boss_name(key)] = int(kills["start"])
            else:
                before["kills"].pop(boss_name(key), None)
    return before


def stamp(last, now, contests):
    """When to say something happened, if it was some time between last and now.

    Kills from before an event or bounty began must not count towards it, and ones that arrive just after an event should.
    """
    began = [c["starts"] for c in contests if last < c["starts"] - JUST_BEFORE and c["starts"] <= now]
    if began:
        return min(began) - 1
    ended = [c["ends"] for c in contests if last < c["ends"] < now <= c["ends"] + AFTER]
    return min(ended) if ended else now


async def fetch(method, path):
    """Returns (status, answer)."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), headers={"User-Agent": AGENT}) as session:
        async with session.request(method, API + path) as reply:
            try:
                return reply.status, await reply.json()
            except (aiohttp.ContentTypeError, ValueError):
                return reply.status, {}


class Tracker:
    def __init__(self, store, filed, ask=fetch, pause=PAUSE):
        self.store, self.filed, self._ask, self.pause = store, filed, ask, pause
        self.lock, self.quiet_until = asyncio.Lock(), 0

    async def ask(self, method, path):
        """One request at a time, with a rest after each."""
        async with self.lock:
            try:
                return await self._ask(method, path)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as error:
                raise Unavailable from error
            finally:
                await asyncio.sleep(self.pause)

    async def player(self, rsn):
        path = "/players/" + urllib.parse.quote(rsn)
        status, found = await self.ask("POST", path)
        if status in (400, 404):
            raise NotLinked("I couldn't find that name on the hiscores. Check the spelling, or try again after you've logged out.")
        if status == 403:
            if "opted out" in str(found.get("message", "")).lower():
                raise NotLinked("That character has opted out of Wise Old Man, so I can't look it up.")
            raise NotLinked("Wise Old Man has put that character on hold. Their Discord can help: https://wiseoldman.net/discord")
        if status in (429, 500, 502, 503, 504):
            # Often it was updated a moment ago, so what's there is fresh enough
            status, found = await self.ask("GET", path)
        if status == 429:
            self.quiet_until = time.time() + 10 * 60
        if status not in (200, 201) or not isinstance(found.get("id"), int) or not totals(found)["xp"]:
            raise Unavailable(f"status {status}")
        return found

    async def link(self, guild, user, rsn, now=None):
        """Adds a character, along with its week so far. Returns its news."""
        found = await self.player(rsn)
        now, name = int(now or time.time()), plain(found.get("displayName") or rsn, 12)
        after, before = totals(found), None
        try:
            status, gained = await self.ask("GET", f"/players/{urllib.parse.quote(rsn)}/gained?period=week")
            if status == 200:
                before = week_before(gained, after)
        except Unavailable:
            pass
        member = self.store.link(guild, user, name, found["id"], after, now)
        news = change(before, after, now - WEEK_AGO) if before else []
        news = self._file(member, found["id"], after, news, now)
        await self.filed(guild)
        return name, news

    def _file(self, member, player, after, news, now):
        # Whatever the plugin already shares is left to the plugin, so nothing is counted twice
        shared = self.store.kinds_from_plugin(member, SOURCE)
        news = [n for n in news if n.kind not in shared]
        self.store.tracked(member, player, after, news, now)
        return news

    async def refresh(self, link, now=None):
        """Brings one character up to date. Returns whether it worked."""
        try:
            found = await self.player(link["rsn"])
        except (NotLinked, Unavailable) as error:
            log.info("Couldn't refresh a character: %s", error)
            # A name that isn't there any more is only looked for now and then
            wait = EVERY - RETRY if isinstance(error, NotLinked) else 0
            self.store.tried(link["member"], int(now or time.time()) + wait)
            return False
        # Things may have changed while waiting
        link, now = self.store.tracking(link["member"]), int(now or time.time())
        if link is None:
            return False
        after = totals(found)
        if found["id"] != link["player"]:
            # Someone else has the name now, so there is nothing to compare with
            self._file(link["member"], found["id"], after, [], now)
            return True
        at = stamp(link["synced"], now, self.store.contests(link["guild"], link["synced"], now))
        self._file(link["member"], found["id"], best(link["totals"], after), change(link["totals"], after, at), now)
        await self.filed(link["guild"])
        return True

    def due(self, guild, now):
        """Characters that need refreshing, longest wait first."""
        contests = self.store.contests(guild, now - AFTER, now + JUST_BEFORE)
        running = any(c["event"] and c["starts"] <= now <= c["ends"] for c in contests)
        found = []
        for link in self.store.links(guild):
            if link["tried"] > now - RETRY and link["tried"] > link["synced"]:
                continue
            late = now - link["synced"] >= (EVERY_IN_EVENT if running else EVERY)
            starting = any(link["synced"] < c["starts"] - JUST_BEFORE and now >= c["starts"] - JUST_BEFORE for c in contests)
            ending = any(c["event"] and link["synced"] < c["ends"] <= now for c in contests)
            if late or starting or ending:
                found.append((not (starting or ending), link["synced"], link))
        return [link for *_, link in sorted(found, key=lambda f: f[:2])]

    async def tick(self, guild, now=None):
        """Runs every minute."""
        if (now or time.time()) < self.quiet_until:
            return
        for link in self.due(guild, int(now or time.time()))[:A_FEW]:
            await self.refresh(link, now)

    def newcomers(self, guild):
        """Linked characters no issue has introduced yet, oldest first."""
        return [{"member": link["member"], "who": link["rsn"], "text": introduction(link["totals"])}
                for link in self.store.not_introduced(guild)]

    async def before_draft(self, guild, now=None):
        """Refreshes the characters that have waited longest, without keeping anyone waiting long."""
        clock = int(now or time.time())
        if clock < self.quiet_until:
            return
        waiting = sorted((l for l in self.store.links(guild) if max(l["synced"], l["tried"]) < clock - FRESH), key=lambda l: l["synced"])
        for link in waiting[:A_FEW]:
            await self.refresh(link, now)
