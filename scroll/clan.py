"""What the clan does together: poll choices, event scores, bounties and prize money. No Discord in here."""
import datetime
import math
import random
import re
import statistics
from collections import Counter, defaultdict

from .bosses import ROTATION, boss_of
from .newsroom import money

SKILLS = ["Attack", "Strength", "Defence", "Ranged", "Prayer", "Magic", "Runecraft", "Hitpoints", "Crafting", "Mining",
          "Smithing", "Fishing", "Cooking", "Firemaking", "Woodcutting", "Agility", "Herblore", "Thieving", "Fletching",
          "Slayer", "Farming", "Construction", "Hunter", "Sailing"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MAX_GP = 100_000_000_000
PLACES = (50, 30, 20)
FOR_EVERYONE = 20  # Percent of a prize pool shared by everyone else who took part


def gp(text):
    """Reads amounts like 500k, 1.5m or 2,000,000. Returns None if it isn't one."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmb]?)", str(text).strip().lower().replace(",", "").removesuffix("gp").strip())
    if not match:
        return None
    amount = round(float(match[1]) * {"": 1, "k": 10**3, "m": 10**6, "b": 10**9}[match[2]])
    return amount if 1 <= amount <= MAX_GP else None


def next_time(now, day, hour, minute=0):
    """The next time it is that weekday and hour. now carries the clan's timezone."""
    found = (now + datetime.timedelta(days=(day - now.weekday()) % 7)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return found if found > now else found + datetime.timedelta(days=7)


def when(text, now):
    """Reads times like "sat 14:00", "tomorrow 7pm" or "2026-12-30 18:00". Returns None if it can't, or if it's past."""
    match = re.fullmatch(r"(\S+)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", " ".join(str(text).lower().split()))
    if not match:
        return None
    word, hour, minute = match[1], int(match[2]), int(match[3] or 0)
    if match[4]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if match[4] == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    if word in ("today", "tomorrow"):
        found = (now + datetime.timedelta(days=word == "tomorrow")).replace(hour=hour, minute=minute, second=0, microsecond=0)
    elif len(word) >= 3 and any(day.lower().startswith(word) for day in DAYS):
        found = next_time(now, next(i for i, day in enumerate(DAYS) if day.lower().startswith(word)), hour, minute)
    else:
        try:
            date = datetime.date.fromisoformat(word)
        except ValueError:
            return None
        found = datetime.datetime.combine(date, datetime.time(hour, minute), now.tzinfo)
    return found if found > now else None


def goal(text):
    """Works out what an idea can be scored on: ("kills", boss), ("xp", skill), or ("other", the words themselves)."""
    words = " ".join(str(text).split())
    boss = boss_of(words)
    if boss:
        return "kills", boss
    for skill in SKILLS:
        if re.search(rf"\b{skill}\b", words, re.I):
            return "xp", skill
    for boss in sorted(ROTATION, key=len, reverse=True):
        if re.search(rf"\b{re.escape(boss.removeprefix('The '))}\b", words, re.I):
            return "kills", boss
    return "other", words


def title(kind, target):
    return {"kills": f"Most {target} kills", "xp": f"Most {target} XP"}.get(kind, target)


# Polls

def choices(news, past, ideas, seed, limit=8):
    """Fills in the weekly poll.

    news is the last couple of weeks, past is finished events (newest first, with "people"), and ideas are members'
    suggestions as {"text", "votes"}. Each choice says why it is there.
    """
    dice, found = random.Random(seed), []
    just_done = {(e["kind"], e["target"]) for e in past[:2]}

    def add(kind, target, why):
        if (kind, target) not in just_done and all((c["kind"], c["target"]) != (kind, target) for c in found) and len(found) < limit:
            found.append({"kind": kind, "target": target, "title": title(kind, target)[:55], "why": why})

    for idea in sorted(ideas, key=lambda i: -i["votes"])[:3]:
        add(*goal(idea["text"]), "a member's idea")
    players, amounts = defaultdict(set), Counter()
    for n in news:
        if n["kind"] in ("kills", "xp"):
            key = (n["kind"], boss_of(n["name"]) if n["kind"] == "kills" else n["name"])
            if key[1]:
                players[key].add(n["rsn"])
                amounts[key] += n["amount"]
    # More people doing something counts for more than one person doing it a lot
    for kind, most in (("kills", 2), ("xp", 2)):
        busiest = sorted((k for k in players if k[0] == kind), key=lambda k: (-len(players[k]), -amounts[k], k[1]))
        for key in busiest[:most]:
            many = len(players[key])
            add(*key, f"{many} member{'s' * (many != 1)} did this lately")
    for event in sorted(past[2:], key=lambda e: -e["people"])[:2]:
        if event["people"] > 1:
            add(event["kind"], event["target"], f"{event['people']} people joined last time")
    spare = [("kills", boss) for boss in ROTATION] + [("xp", skill) for skill in SKILLS]
    dice.shuffle(spare)
    # Always one surprise, and enough of them to make it a real choice
    for i, wild in enumerate(spare):
        before = len(found)
        if before >= limit:
            break
        add(*wild, "a wildcard")
        if len(found) >= 3 and len(found) > before:
            break
    return found


# Scores

def scores(news, kind, target):
    """Returns [(player, amount)], best first."""
    totals = Counter()
    for n in news:
        if n["kind"] == kind and (boss_of(n["name"]) if kind == "kills" else n["name"]) == target:
            totals[n["rsn"]] += n["amount"]
    return sorted(totals.items(), key=lambda pair: (-pair[1], pair[0].lower()))


def split(pool, players):
    """Shares a prize pool: most of it by place, and some for everyone else who took part. Always adds up exactly."""
    if not players or pool <= 0:
        return []
    top, rest = players[:len(PLACES)], players[len(PLACES):]
    each = pool * FOR_EVERYONE // 100 // len(rest) if rest else 0
    main = pool - each * len(rest)
    weights = PLACES[:len(top)]
    prizes = [main * weight // sum(weights) for weight in weights]
    prizes[0] += main - sum(prizes)
    return [(who, prize) for who, prize in zip(top, prizes) if prize] + [(who, each) for who in rest if each]


# Bounties

def bounty_text(bounty):
    amount, target = bounty["amount"], bounty["target"]
    return {
        "kills": f"Kill {target} {amount:,} time{'s' * (amount != 1)}",
        "drop": f"Get {target} as a drop",
        "xp": f"Earn {amount:,} {target} XP",
        "level": f"Reach level {amount} {target}",
    }.get(bounty["kind"], target)


def winner(news, bounty):
    """The first player to meet a bounty, or None. news must be in the order it arrived."""
    totals, kind, target = Counter(), bounty["kind"], bounty["target"]
    for n in news:
        if not bounty["starts"] <= n["at"] <= bounty["ends"] or n["kind"] != kind:
            continue
        if kind == "kills" and boss_of(n["name"]) != target or kind in ("xp", "level") and n["name"] != target:
            continue
        if kind == "drop":
            if n["name"].lower() == target.lower():
                return n["rsn"]
        elif kind == "level":
            if n["amount"] >= bounty["amount"]:
                return n["rsn"]
        else:
            totals[n["rsn"]] += n["amount"]
            if totals[n["rsn"]] >= bounty["amount"]:
                return n["rsn"]
    return None


def bot_bounty(news, boss):
    """A friendly weekly bounty on the boss of the week, a little above what members usually manage."""
    usual = [amount for _, amount in scores(news, "kills", boss)]
    amount = statistics.median(usual) * 1.2 if usual else 10
    return {"kind": "kills", "target": boss, "amount": min(200, max(5, 5 * math.ceil(amount / 5)))}


# Moments worth telling the clan about in game

def moment(who, news):
    """One line about a big moment, or None. Only used for members who turned it on."""
    if news.kind == "drop" and news.value >= 5_000_000:
        return f"{who} got {news.name} from {news.source or 'somewhere'} ({money(news.value)})!"
    if news.kind == "pet" and news.source != "duplicate":
        return f"{who} got a pet: {news.name}!" if news.name else f"{who} got a pet!"
    if news.kind == "level" and news.amount >= 99:
        return f"{who} reached 99 {news.name}!"
    if news.kind == "task" and news.source == "Grandmaster":
        return f"{who} completed the Grandmaster task {news.name}!"
    if news.kind == "diary" and news.source == "Elite":
        return f"{who} finished the Elite {news.name} diary!"
    return None
