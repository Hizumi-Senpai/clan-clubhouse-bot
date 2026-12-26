"""The boss of the week: which bosses take a turn, and how the game names their kills and loot."""
import random
import re

# Bosses that take turns, with the other names the game uses for them. Wilderness bosses and ones that need a
# high Slayer level are left out, so nobody misses a week. Editors can still pick those by hand.
ROTATION = {
    "Amoxliatl": [], "Barrows": [], "Chambers of Xeric": [], "Commander Zilyana": [],
    "Dagannoth Kings": ["Dagannoth Rex", "Dagannoth Prime", "Dagannoth Supreme"],
    "Duke Sucellus": [], "General Graardor": [], "Giant Mole": [], "K'ril Tsutsaroth": [], "Kalphite Queen": [],
    "King Black Dragon": [], "Kree'arra": [], "Moons of Peril": ["Lunar", "Lunar Chest"], "Phantom Muspah": [],
    "Sarachnis": [], "Scurrius": [], "Tempoross": [], "The Gauntlet": ["Corrupted Gauntlet"], "The Hueycoatl": [],
    "The Leviathan": [], "The Royal Titans": ["Branda the Fire Queen", "Eldric the Ice King"], "The Whisperer": [],
    "Theatre of Blood": [], "Tombs of Amascut": [], "Vardorvis": [], "Vorkath": [], "Wintertodt": [], "Zalcano": [],
    "Zulrah": [],
}
BY_HAND = {
    "Abyssal Sire": [], "Alchemical Hydra": [], "Araxxor": [], "Callisto and Artio": ["Callisto", "Artio"],
    "Cerberus": [], "Chaos Elemental": [], "Corporeal Beast": [], "Doom of Mokhaiotl": [],
    "Grotesque Guardians": ["Dusk"], "Hespori": [], "Kraken": [], "Mad Angel": [], "Maggot King": [], "Nex": [],
    "Scorpia": [], "Shellbane Gryphon": [], "The Fractured Archive": [],
    "The Nightmare": ["Phosani's Nightmare"], "Thermonuclear Smoke Devil": [],
    "Venenatis and Spindel": ["Venenatis", "Spindel"], "Vet'ion and Calvar'ion": ["Vet'ion", "Calvar'ion"], "Yama": [],
}
ALL = ROTATION | BY_HAND
RAIDS = ("chambers of xeric", "theatre of blood", "tombs of amascut")


def _plain(name):
    name = name.lower().strip()
    # Reward boxes are named after their boss, like "Supply crate (Wintertodt)"
    inside = re.search(r"\(([^)]+)\)$", name)
    name = inside[1] if inside else name
    for raid in RAIDS:
        # Harder modes of a raid count as the same raid
        if name.startswith(raid):
            return raid
    return name.removeprefix("the ")


_LOOKUP = {_plain(alias): boss for boss, aliases in ALL.items() for alias in [boss, *aliases]}


def boss_of(name):
    """The boss behind a kill count or a loot source, or None."""
    return _LOOKUP.get(_plain(name))


def turn(guild, number):
    """The boss for an issue. Every boss gets a turn before any comes back, in an order of the clan's own."""
    order = sorted(ROTATION)
    random.Random(guild).shuffle(order)
    return order[(number - 1) % len(order)]
