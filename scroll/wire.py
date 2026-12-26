"""Checks what the RuneLite plugin sends. Nothing from a player's computer is trusted until it has been through here."""
import re
from dataclasses import dataclass

KINDS = {"drop", "pet", "clog", "level", "xp", "quest", "task", "diary", "kills", "deaths"}
CHARACTER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 _-]{0,10}[A-Za-z0-9])?")
BATCH = re.compile(r"[A-Za-z0-9-]{8,64}")
MAX_AGE = 8 * 24 * 3600
CLOCK_SLACK = 15 * 60
MAX_ITEMS = 100


@dataclass(frozen=True)
class News:
    kind: str
    at: int
    name: str
    source: str
    amount: int
    value: int  # What a drop is worth, or how many levels came with XP


@dataclass(frozen=True)
class Batch:
    id: str
    member_id: str
    news: list


def same_name(name):
    """RuneScape treats spaces, underscores and hyphens in names as the same thing."""
    return re.sub(r"[\s_-]+", " ", name.replace("\u00a0", " ")).strip().lower()


def valid_character(name):
    return isinstance(name, str) and bool(CHARACTER.fullmatch(name))


def read_batch(member_id, data, now):
    """Returns the news in a request, or None if there is none. Items that make no sense are left out."""
    batch_id, items = data.get("id"), data.get("news")
    if not items or not isinstance(items, list) or not isinstance(batch_id, str) or not BATCH.fullmatch(batch_id):
        return None
    news = [item for item in (_item(raw, now) for raw in items[:MAX_ITEMS]) if item]
    # Kept apart by member, so one player's batch can never block another's
    return Batch(f"{member_id}:{batch_id}", member_id, news)


def _item(raw, now):
    try:
        kind = raw["k"]
        item = News(kind, int(raw["at"]), plain(raw.get("name", "")), plain(raw.get("src", "")),
                    int(raw["n"]), int(raw.get("lv" if kind == "xp" else "gp", 0)))
        fits = (kind in KINDS and now - MAX_AGE <= item.at <= now + CLOCK_SLACK
                and 1 <= item.amount <= 10**9 and 0 <= item.value <= 10**13)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None
    needs_name = kind not in ("pet", "deaths")
    return item if fits and (item.name or not needs_name) else None


def plain(text, limit=60):
    """Plain printable text only, on one line."""
    return re.sub(r"\s+", " ", re.sub(r"[^ -~]", "", str(text))).strip()[:limit]
