"""A made-up week. Prints an example: python -m tests.sample FOLDER"""
import os
import sys

os.environ.setdefault("MOTTO", "All the news, zero worries")

from scroll import newsroom, press

T = 1_800_000_000


def news(rsn, kind, name="", amount=1, value=0, source="", at=T):
    return {"member": rsn.lower(), "rsn": rsn, "kind": kind, "name": name, "amount": amount, "value": value,
            "source": source, "at": at}


WEEK = [
    news("Mudkip Main", "drop", "Twisted bow", value=1_620_000_000, source="Chambers of Xeric"),
    news("Mudkip Main", "clog", "Twisted bow", at=T + 2),
    news("Mudkip Main", "kills", "Chambers of Xeric", 19),
    news("Mudkip Main", "xp", "Magic", 640_000),
    news("Bucket Baron", "pet", "Vorki"),
    news("Bucket Baron", "drop", "Draconic visage", value=3_400_000, source="Vorkath"),
    news("Bucket Baron", "drop", "Dragon bones", 38, 412_000, "Vorkath"),
    news("Bucket Baron", "kills", "Vorkath", 148),
    news("Bucket Baron", "task", "Ready to Pounce", source="Hard"),
    news("Tuna Tycoon", "level", "Fishing", 99),
    news("Tuna Tycoon", "xp", "Fishing", 1_840_000, 2),
    news("Tuna Tycoon", "xp", "Cooking", 210_000, 1),
    news("Tuna Tycoon", "kills", "Tempoross", 61),
    news("Sir Naps", "quest", "Song of the Elves"),
    news("Sir Naps", "quest", "Cook's Assistant"),
    news("Sir Naps", "quest", "Sheep Shearer"),
    news("Sir Naps", "xp", "Agility", 95_000, 6),
    news("Oak Enjoyer", "level", "Woodcutting", 91),
    news("Oak Enjoyer", "level", "Woodcutting", 92),
    news("Oak Enjoyer", "xp", "Woodcutting", 1_120_000, 2),
    news("Oak Enjoyer", "clog", "Lumberjack hat"),
    news("Oak Enjoyer", "clog", "Lumberjack boots"),
    news("Oak Enjoyer", "clog", "Forestry kit"),
    news("Oak Enjoyer", "diary", "Falador", source="Hard"),
    news("Glass Joe", "drop", "Bandos chestplate", value=17_800_000, source="General Graardor"),
    news("Glass Joe", "kills", "General Graardor", 84),
    news("Glass Joe", "kills", "Vorkath", 7),
    news("Glass Joe", "deaths", amount=14),
    news("Glass Joe", "task", "No Pressure", source="Grandmaster"),
    news("Crumbs", "kills", "Vorkath", 212),
    news("Crumbs", "deaths", amount=4),
    news("Crumbs", "xp", "Ranged", 780_000, 1),
]
LETTERS = [
    {"id": 3, "kind": "quote", "author": "Glass Joe", "text": "I meant to do that."},
    {"id": 1, "kind": "letter", "author": "Crumbs", "text": "I would like it on record that the lag was real this time."},
    {"id": 2, "kind": "classified", "author": "Bucket Baron", "text": "FREE to a good home: 11,000 buckets. No time wasters."},
]


def issue(**changes):
    return newsroom.write_issue(WEEK, LETTERS, **{"paper": "The Zero Worries Scroll", "number": 1, "boss": "Vorkath",
                                                 "next_boss": "Giant Mole", "week_ending": "Sunday 27 December 2026",
                                                 **changes})


if __name__ == "__main__":
    for i, image in enumerate(press.print_pages(issue()), 1):
        with open(f"{sys.argv[1]}/sample-page-{i}.webp", "wb") as page:
            page.write(image)
