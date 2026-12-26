"""Turns a week of news into an issue, in a scribe's voice.

Every line is built from something a member did or said. The wording may be grand, but it never makes up a quote,
a feeling or an event. The same week always gives the same draft, unless you ask for new wording.
"""
import math
import random
from collections import Counter, defaultdict

from .bosses import boss_of

MAX_STORIES = 5
MAX_BRIEFS = 9
MAX_LETTERS = 6
MAX_AWARDS = 5
TOP = 5
MAX_DROPS = 10
MAX_PLAYERS = 10
MAX_NEWCOMERS = 6
STORY_DROP = 1_000_000
PER_PLAYER = 2
SAME_MOMENT = 10 * 60
TASK_SCORE = {"Grandmaster": 7, "Master": 5.5, "Elite": 4}
NOT_SLAIN = {"Barrows", "Chambers of Xeric", "Moons of Peril", "Tempoross", "The Fractured Archive", "The Gauntlet",
             "Theatre of Blood", "Tombs of Amascut", "Wintertodt", "Zalcano"}
BIG_QUESTS = {"Dragon Slayer II", "Song of the Elves", "Monkey Madness II", "While Guthix Sleeps",
              "Desert Treasure II - The Fallen Empire", "Recipe for Disaster", "Desert Treasure I"}

# (headline, what happened). A true detail about the same player is added after each one.
DROP = [
    ("{who} claims {item}", "Won from {source}, and worth {gp}."),
    ("{item} falls to {who}", "The prize came from {source} and is valued at {gp}."),
    ("Treasure for {who}", "{source} gave up {item}, worth {gp}."),
    ("{source} yields {item}", "{who} carried it home, and it is worth {gp}."),
    ("{who} returns with {item}", "Taken from {source}, it would fetch {gp} at the Grand Exchange."),
]
PET = [
    ("{who} gains a companion", "{pet} now walks beside {who}."),
    ("A beast follows {who}", "{pet} has sworn itself to {who}."),
    ("{who} walks alone no more", "{pet} joined {who} this week."),
]
SPARE_PET = [
    ("{who} is followed once more", "A pet came to {who}, who already had one just like it."),
    ("A second beast seeks {who}", "Its like already belongs to {who}, so it went on its way."),
]
LEVEL_99 = [
    ("{who} masters {skill}", "Level 99 is reached, and the cape is earned."),
    ("99 {skill} for {who}", "{who} stands at the height of the craft."),
    ("Hail {who}, master of {skill}", "The road to level 99 ended this week."),
]
LEVEL = [
    ("{who} rises to {level} {skill}", "Levels left before mastery: {left}."),
    ("{level} {skill} for {who}", "Level 99 is now {left} away."),
]
QUEST = [
    ("{who} completes {quest}", "The quest is done, and is set down here in the name of {who}."),
    ("{quest} is finished", "{who} saw it through to the end this week."),
    ("{who} ends the tale of {quest}", "One more quest is struck from the journal."),
]
LOG = [
    ("{who} records {item}", "It fills a new slot in the collection log."),
    ("{item} enters the log of {who}", "The collection grows by one."),
]
TASK = [
    ("{who} passes {a_tier} trial", "The combat task \"{task}\" is complete."),
    ("{who} proves worthy", "\"{task}\", {a_tier} combat task, is complete."),
]
DIARY = [
    ("{who} completes the {area} diary", "Every {tier} task in {area} is done."),
    ("{area} honours {who}", "The {tier} diary there is complete."),
]
LOGS = [
    ("{who} fills {count} log slots", "New to the collection: {items}."),
    ("The log of {who} grows", "{count} new slots were filled: {items}."),
]


def short(value):
    for size, letter in ((10**9, "B"), (10**6, "M"), (10**3, "K")):
        if value >= size:
            return f"{value / size:.1f}".rstrip("0").rstrip(".") + letter
    return f"{value:,}"


def money(value):
    return short(value) + " gp"


def and_list(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def write_issue(news, letters, paper, number, week_ending, boss, next_boss, edition=0, feats=(), newcomers=()):
    """news, letters and feats come from the store, and newcomers from the tracker. Raise edition to get different wording."""
    dice = random.Random(f"{paper}/{number}/{edition}")
    ranked, count = [], Counter()
    for moment in sorted(_moments(news), key=lambda m: -m["score"]):
        count[moment["who"]] += 1
        ranked.append((count[moment["who"]], moment))
    # Each player's biggest moment comes before anyone's second, so more people get a story
    ranked.sort(key=lambda pair: pair[0])
    stories = [moment for turn, moment in ranked if turn <= PER_PLAYER][:MAX_STORIES]
    told = defaultdict(set)
    for story in stories:
        told[story["who"]].add(story["kind"])

    deeds, used = _deeds(news), set()
    for story in stories:
        options = [t for t in story["wording"] if t not in used] or story["wording"]
        choice = dice.choice(options)
        used.add(choice)
        story["headline"], story["text"] = (_capital(part.format(**story["facts"])) for part in choice)
        detail = _detail(story, deeds[story["who"]], told[story["who"]])
        if detail:
            story["text"] += " " + detail

    # Everyone who shared something is named somewhere on the front page, as far as it fits
    others = [who for who in deeds if who not in told]
    others.sort(key=lambda who: (-len(deeds[who]), who.lower()))
    briefs = [f"{who} {and_list([deed for _, deed in deeds[who]])}." for who in others[:MAX_BRIEFS]]

    newcomers = list(newcomers)[:MAX_NEWCOMERS]
    if newcomers and not stories:
        # With nothing else to tell yet, the news is that they joined
        names = [n["who"] for n in newcomers]
        few = len(names) <= 3
        stories = [{"headline": f"{and_list(names)} {'joins' if len(names) == 1 else 'join'} the scroll" if few
                    else f"{len(names)} adventurers join the scroll",
                    "text": "Their deeds are written down from now on.", "figure": ""}]

    kills = sum(n["amount"] for n in news if n["kind"] == "kills")
    deaths = sum(n["amount"] for n in news if n["kind"] == "deaths")
    loot = sum(n["value"] for n in news if n["kind"] == "drop")
    xp = sum(n["amount"] for n in news if n["kind"] == "xp")
    numbers = [(label, value) for label, value, worth in (
        ("Spoils", money(loot), loot), ("XP gained", short(xp), xp), ("Boss kills", f"{kills:,}", kills),
        ("Deaths", f"{deaths:,}", deaths)) if worth]
    return {
        "paper": paper, "number": number, "week_ending": week_ending, "edition": edition,
        "stories": [{"headline": s["headline"], "text": s["text"], "figure": s["figure"]} for s in stories],
        "briefs": briefs,
        "newcomers": [{"title": n["who"], "text": n["text"]} for n in newcomers if n["text"]],
        "introduces": [n["member"] for n in newcomers],
        "awards": ([{key: feat[key] for key in ("title", "who", "text")} for feat in feats] + _awards(news))[:MAX_AWARDS],
        "last_feat": max([0] + [feat["id"] for feat in feats]),
        "boss": boss, "next_boss": next_boss,
        "boards": boards(news, boss),
        "letters": [{"kind": l["kind"], "author": l["author"], "text": l["text"]} for l in letters],
        "numbers": numbers,
    }


def _capital(text):
    return text[:1].upper() + text[1:]


def _deeds(news):
    """What each player did this week, as {who: [(kind, "slew 12 bosses")]}."""
    kinds = defaultdict(lambda: defaultdict(list))
    for n in news:
        kinds[n["rsn"]][n["kind"]].append(n)

    def mostly(entries):
        totals = Counter()
        for n in entries:
            totals[n["name"]] += n["amount"]
        return sum(totals.values()), _top(totals, 1)[0][0], len(totals) > 1

    def some(count, word):
        return f"{count:,} {word}{'s' * (count != 1)}"

    deeds = {}
    for who, found in kinds.items():
        lines = []
        if found["drop"]:
            lines.append(("drop", f"won {some(len(found['drop']), 'drop')} worth {money(sum(n['value'] for n in found['drop']))}"))
        if found["pet"]:
            lines.append(("pet", "was followed by a pet"))
        if found["kills"]:
            total, name, several = mostly(found["kills"])
            verb = "completed" if boss_of(name) in NOT_SLAIN else "slew"
            lines.append(("kills", f"won {total:,} boss fights, mostly {name}" if several else f"{verb} {name} {some(total, 'time')}"))
        if found["xp"]:
            total, name, several = mostly(found["xp"])
            lines.append(("xp", f"earned {short(total)} XP, mostly in {name}" if several else f"earned {short(total)} XP in {name}"))
        if found["quest"]:
            lines.append(("quest", f"completed {some(len(found['quest']), 'quest')}"))
        if found["diary"]:
            lines.append(("diary", f"finished {some(len(found['diary']), 'diary').replace('diarys', 'diaries')}"))
        if found["task"]:
            lines.append(("task", f"completed {some(len({n['name'] for n in found['task']}), 'combat task')}"))
        if found["clog"]:
            lines.append(("clog", f"filled {some(len(found['clog']), 'log slot')}"))
        if found["level"]:
            best = max(found["level"], key=lambda n: n["amount"])
            lines.append(("level", f"reached {best['amount']} {best['name']}"))
        if found["deaths"]:
            lines.append(("deaths", f"fell in battle {some(sum(n['amount'] for n in found['deaths']), 'time')}"))
        deeds[who] = lines
    return deeds


def _detail(story, deeds, told):
    """One more true thing about the player in a story, which none of their stories has mentioned."""
    first = {"drop": "kills", "level": "xp", "task": "kills"}.get(story["kind"])
    for kind, deed in sorted(deeds, key=lambda d: d[0] != first):
        if kind not in told and not (kind == "clog" and "drop" in told):
            deeds.remove((kind, deed))
            return ("They" if story["who"] in story["text"] else story["who"]) + f" also {deed}."
    return ""


def _moments(news):
    """Everything worth a story of its own, with a score for how big it is."""
    drops = [n for n in news if n["kind"] == "drop"]

    def already_told(entry):
        return any(d["member"] == entry["member"] and d["name"] == entry["name"]
                   and abs(d["at"] - entry["at"]) <= SAME_MOMENT for d in drops)

    for n in drops:
        if n["value"] < STORY_DROP:
            continue
        item = f"{n['amount']:,} x {n['name']}" if n["amount"] > 1 else n["name"]
        yield _moment(n, 4 + 2 * math.log10(max(n["value"], 10**5) / 10**6), DROP,
                      {"item": item, "source": n["source"] or "a hidden place", "gp": money(n["value"])}, money(n["value"]))
    for n in news:
        if n["kind"] == "pet" and n["source"] == "duplicate":
            yield _moment(n, 7, SPARE_PET, {})
        elif n["kind"] == "pet":
            yield _moment(n, 9.5, PET, {"pet": n["name"] or "A new pet"})
        elif n["kind"] == "quest":
            yield _moment(n, 6 if n["name"] in BIG_QUESTS else 3, QUEST, {"quest": n["name"]})
        elif n["kind"] == "task" and TASK_SCORE.get(n["source"], 0):
            yield _moment(n, TASK_SCORE[n["source"]], TASK, {
                "task": n["name"], "tier": n["source"], "a_tier": ("an " if n["source"] == "Elite" else "a ") + n["source"]})
        elif n["kind"] == "diary":
            yield _moment(n, {"Elite": 6.5, "Hard": 5}.get(n["source"], 3), DIARY, {"area": n["name"], "tier": n["source"]})

    best = {}
    for n in news:
        if n["kind"] == "level" and n["amount"] >= best.get((n["member"], n["name"]), n)["amount"]:
            best[n["member"], n["name"]] = n
    for n in best.values():
        level, skill = n["amount"], n["name"]
        facts = {"skill": skill, "level": level, "left": 99 - level}
        yield _moment(n, 8.5 if level >= 99 else 1 + level / 30, LEVEL_99 if level >= 99 else LEVEL, facts)

    logs = defaultdict(list)
    for n in news:
        if n["kind"] == "clog" and not already_told(n):
            logs[n["member"]].append(n)
    for entries in logs.values():
        if len(entries) >= 3:
            names = [e["name"] for e in entries]
            shown = names if len(names) <= 5 else names[:4] + [f"{len(names) - 4} more"]
            yield _moment(entries[0], 5.5, LOGS, {"count": len(names), "items": and_list(shown)})
        else:
            for n in entries:
                yield _moment(n, 4.5, LOG, {"item": n["name"]})


def _moment(news, score, wording, facts, figure=""):
    return {"who": news["rsn"], "kind": news["kind"], "score": score, "wording": wording,
            "facts": {"who": news["rsn"], **facts}, "figure": figure}


def _awards(news):
    totals = defaultdict(Counter)
    for n in news:
        amount = n["value"] if n["kind"] == "drop" else n["amount"] if n["kind"] in ("kills", "deaths") else 1
        totals[n["kind"]][n["rsn"]] += amount
    # Kills with no big drop to show for them, as far as this paper has been told
    # Wise Old Man never sees drops, so its players can't be called unlucky
    unseen = {n["rsn"] for n in news if n["kind"] == "kills" and n["source"] == "Wise Old Man"}
    dry = Counter({who: count for who, count in totals["kills"].items() if who not in totals["drop"] and who not in unseen})
    trades = Counter()
    for who, _ in {(n["rsn"], n["name"]) for n in news if n["kind"] == "xp"}:
        trades[who] += 1
    awards, winners = [], set()
    for title, scores, least, text in (
        ("The Oft-Slain", totals["deaths"], 3, "Fell in battle {n} times."),
        ("The Luckless", dry, 50, "Won {n} boss fights and shared no great drop."),
        ("Keeper of the Log", totals["clog"], 3, "Filled {n} new collection log slots."),
        ("The Learned", totals["quest"], 2, "Completed {n} quests."),
        ("Jack of All Trades", trades, 5, "Trained {n} different skills."),
    ):
        for who, n in sorted(scores.items(), key=lambda pair: (-pair[1], pair[0])):
            if n < least:
                break
            if who not in winners:
                winners.add(who)
                awards.append({"title": title, "who": who, "text": text.format(n=f"{n:,}")})
                break
    return awards


# The scoreboard

def _top(scores, count=TOP):
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0].lower()))[:count]


def boards(news, boss):
    """The leaderboards and lists. A row is [name, score, small print]."""
    kills = [n for n in news if n["kind"] == "kills"]
    drops = sorted((n for n in news if n["kind"] == "drop"), key=lambda n: (-n["value"], n["at"]))

    def drop_row(n):
        item = f"{n['amount']:,} x {n['name']}" if n["amount"] > 1 else n["name"]
        return [item, money(n["value"]), " from ".join(filter(None, (n["rsn"], n["source"])))]

    boss_kills = Counter()
    for n in kills:
        if boss_of(n["name"]) == boss:
            boss_kills[n["rsn"]] += n["amount"]
    boss_drops = [n for n in drops if boss_of(n["source"]) == boss]
    result = [{"title": f"Boss of the Week: {boss}", "ranked": True, "groups": [
        ["Most kills", [[who, f"{n:,}", ""] for who, n in _top(boss_kills)], "No kills were shared this week."],
        ["Best drops", [[row[0], row[1], n["rsn"]] for n in boss_drops[:TOP] for row in [drop_row(n)]],
         "No drops were shared this week."]]}]

    def add(title, rows, ranked=False, more=""):
        if rows:
            result.append({"title": title, "ranked": ranked, "groups": [["", rows, ""]], "more": more})

    totals, favourites = Counter(), defaultdict(Counter)
    for n in kills:
        totals[n["rsn"]] += n["amount"]
        favourites[n["rsn"]][n["name"]] += n["amount"]
    add("Most Boss Kills", [[who, f"{n:,}", f"Mostly {_top(favourites[who], 1)[0][0]}"] for who, n in _top(totals)], True)

    xp, levels, skills = Counter(), Counter(), defaultdict(Counter)
    for n in news:
        if n["kind"] == "xp":
            xp[n["rsn"]] += n["amount"]
            levels[n["rsn"]] += n["value"]
            skills[n["rsn"]][n["name"]] += n["amount"]
    add("Most XP Gained", [[who, short(n), f"Mostly {_top(skills[who], 1)[0][0]}" + (
        f", {levels[who]:,} level{'s' * (levels[who] != 1)} gained" if levels[who] else "")] for who, n in _top(xp)], True)

    extra = len(drops) - MAX_DROPS
    add("Spoils of War", [drop_row(n) for n in drops[:MAX_DROPS]], more=f"And {extra:,} more." if extra > 0 else "")
    add("Great Deeds", _achievements(news))
    return result


def _achievements(news):
    """One row per player, busiest first."""
    done = defaultdict(lambda: defaultdict(dict))
    for n in news:
        if n["kind"] in ("diary", "task", "quest", "clog") or (n["kind"] == "level" and n["amount"] >= 99):
            # Kept by name, so a repeated combat task counts once
            done[n["rsn"]][n["kind"]][n["name"], n["source"] if n["kind"] == "diary" else ""] = n["source"]
    rows = []
    for who, kinds in done.items():
        bits = [f"99 {skill}" for skill, _ in kinds["level"]]
        bits += [f"{tier} {area} diary" for area, tier in kinds["diary"]]
        tasks, tiers = kinds["task"], Counter(kinds["task"].values())
        if len(tasks) <= 2:
            bits += [f'"{task}" ({tier} task)' for (task, _), tier in tasks.items()]
        else:
            bits += [f"{count} {tier} combat task{'s' * (count != 1)}" for tier in
                     ("Grandmaster", "Master", "Elite", "Hard", "Medium", "Easy") if (count := tiers[tier])]
        quests = [name for name, _ in kinds["quest"]]
        bits += [and_list(quests)] if 1 <= len(quests) <= 2 else [f"{len(quests)} quests"] if quests else []
        slots = [name for name, _ in kinds["clog"]]
        bits += [f"logged {and_list(slots)}"] if 1 <= len(slots) <= 2 else [f"{len(slots)} new log slots"] if slots else []
        rows.append((sum(len(found) for found in kinds.values()), [who, "", ", ".join(bits)]))
    return [row for _, row in sorted(rows, key=lambda pair: (-pair[0], pair[1][0].lower()))[:MAX_PLAYERS]]


# Changes an editor can make to a draft

def parts(issue):
    """Every part of the front page an editor can change, as (key, label). Discord shows up to 25."""
    listed = [(f"stories:{i}", ("Lead: " if i == 0 else "Story: ") + s["headline"]) for i, s in enumerate(issue["stories"])]
    listed += [(f"briefs:{i}", "Tidings: " + b) for i, b in enumerate(issue["briefs"])]
    listed += [(f"newcomers:{i}", f"New: {n['title']}") for i, n in enumerate(issue.get("newcomers", []))]
    listed += [(f"awards:{i}", f"Award: {a['title']}, {a['who']}") for i, a in enumerate(issue["awards"])]
    listed += [(f"letters:{i}", f"{l['kind'].title()}: {l['text']}") for i, l in enumerate(issue["letters"])]
    return listed


def board_parts(issue):
    return [(f"boards:{i}", b["title"]) for i, b in enumerate(issue["boards"])]


def _find(issue, key):
    section, index = key.split(":")
    if section not in ("stories", "briefs", "newcomers", "awards", "letters", "boards") or not 0 <= int(index) < len(issue.get(section, [])):
        raise KeyError(key)
    return section, int(index)


def cut(issue, key):
    section, index = _find(issue, key)
    del issue[section][index]


def write_story(issue, headline, text):
    """Puts an editor's own story at the top."""
    issue["stories"].insert(0, {"headline": headline, "text": text, "figure": ""})


def make_lead(issue, key):
    section, index = _find(issue, key)
    if section != "stories":
        raise KeyError(key)
    issue["stories"].insert(0, issue["stories"].pop(index))


def wording(issue, key):
    """The (title, text) an editor can reword. Either is None where there isn't one, so boards have no text."""
    section, index = _find(issue, key)
    part = issue[section][index]
    if section == "briefs":
        return None, part
    if section == "boards":
        return part["title"], None
    return {"stories": part.get("headline"), "awards": part.get("title"), "newcomers": part.get("title"), "letters": None}[section], part["text"]


def reword(issue, key, title, text):
    section, index = _find(issue, key)
    if section == "boards":
        raise KeyError(key)
    if section == "briefs":
        issue["briefs"][index] = text
        return
    part = issue[section][index]
    part["text"] = text
    if section == "stories":
        part["headline"] = title
    elif section in ("awards", "newcomers"):
        part["title"] = title
