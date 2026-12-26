"""Sets an issue on parchment, in the manner of an illuminated manuscript."""
import io
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from . import art
from .art import BLUE, FADED, GOLD, INK, PALE, RED
from .clan_details import MOTTO

FONTS = Path(__file__).parent / "fonts"
FILES = {"Title": "Cardo-Bold", "Regular": "Cardo-Regular", "Bold": "Cardo-Bold"}
WIDTH = 1240
INSET, BAND = 24, 46
MARGIN = INSET + BAND + 40
FULL = WIDTH - 2 * MARGIN
GUTTER = 52
COLUMN = (FULL - GUTTER) // 2


class Face:
    """A typeface at one size. "Title" sets small letters as smaller capitals, like an old inscription."""

    def __init__(self, style, size):
        self.size, self.title = size, style == "Title"
        self.font = ImageFont.truetype(str(FONTS / f"{FILES[style]}.ttf"), size)
        self.small = ImageFont.truetype(str(FONTS / f"{FILES[style]}.ttf"), round(size * .78)) if self.title else None
        self.space = size * .035 if self.title else 0

    def _pick(self, letter):
        """The font and letter to print for one letter of a title."""
        return (self.small, letter.upper()) if letter.islower() else (self.font, letter)

    def _step(self, letter):
        font, letter = self._pick(letter)
        return font.getlength(letter) + self.space

    def length(self, text):
        return sum(self._step(c) for c in text) - self.space if self.title and text else self.font.getlength(text)

    def draw(self, pen, x, y, text, color):
        base = y + self.size
        if not self.title:
            pen.text((x, base), text, font=self.font, fill=color, anchor="ls")
            return
        for c in text:
            font, letter = self._pick(c)
            pen.text((x, base), letter, font=font, fill=color, anchor="ls")
            x += self._step(c)


@lru_cache(maxsize=64)
def face(style, size):
    return Face(style, size)


def printable(text):
    """The typefaces cover Western European text. Emoji and the rest would print as empty boxes."""
    text = "".join(c for c in text if c == "\n" or " " <= c <= "~" or "\u00a1" <= c <= "\u017f" or c in "–—‘’“”…•")
    return " ".join(text.split())


def curly(text):
    """Straight quotes to typographic ones."""
    out = []
    for i, c in enumerate(text):
        opening = i == 0 or text[i - 1] in " (“‘—"
        out.append({'"': "“" if opening else "”", "'": "‘" if opening else "’"}.get(c, c))
    return "".join(out)


def roman(number):
    out = ""
    for value, letters in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                           (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        out += letters * (number // value)
        number %= value
    return out


def wrap(text, face, width, cap=0):
    """Splits text into lines. The first two are shorter by cap, to make room for a large first letter."""
    lines, line = [], ""

    def room():
        return width - (cap if len(lines) < 2 else 0)

    for word in curly(printable(text)).split():
        while face.length(word) > room():
            if line:
                lines.append(line)
                line = ""
                continue
            cut = next(n for n in range(len(word), 0, -1) if n == 1 or face.length(word[:n] + "-") <= room())
            lines.append(word[:cut] + "-")
            word = word[cut:]
        longer = f"{line} {word}".strip()
        if face.length(longer) <= room():
            line = longer
        else:
            lines.append(line)
            line = word
    return lines + [line] if line else lines


class Text:
    def __init__(self, text, style, size, width, color=INK, align="left", spacing=1.25, after=0, initial=None):
        self.face, self.width, self.color, self.align = face(style, size), width, color, align
        self.step, self.initial, self.cap = round(size * spacing), None, 0
        text = curly(printable(text))
        if initial and text[:1].isalnum():
            self.initial, self.initial_color = text[0], initial
            self.great = face("Bold", round(size * 2.35))
            self.cap = self.great.length(text[0]) + 10
            text = text[1:]
        self.lines = wrap(text, self.face, width, self.cap)
        self.height = self.step * max(len(self.lines), 2 if self.initial else 0) + after

    def draw(self, quill, x, y):
        if self.initial:
            quill.write(self.great, x, y + self.step + self.face.size - self.great.size, self.initial, self.initial_color)
        for i, line in enumerate(self.lines):
            shift = (self.width - self.face.length(line)) / 2 if self.align == "center" else self.cap if i < 2 else 0
            quill.write(self.face, x + shift, y + i * self.step, line, self.color)


class Gap:
    def __init__(self, height):
        self.height = height

    def draw(self, quill, x, y):
        pass


class Divider:
    def __init__(self, width, after=26, color=RED):
        self.width, self.height, self.color = width, 16 + after, color

    def draw(self, quill, x, y):
        art.divider(quill, x, y + 8, self.width, self.color)


class Crest:
    def __init__(self, width, size, after=0):
        self.width, self.size, self.height = width, size, size + after

    def draw(self, quill, x, y):
        middle = x + self.width / 2
        art.crest(quill, middle, y, self.size)
        for side in (-1, 1):
            art.vine(quill, middle + side * self.size * 1.25, y + self.size * .55, middle + side * (self.width / 2 - 10),
                     y + self.size * .55, sway=8, wave=100)


class Lead:
    """The lead story's text beside a painted initial."""

    def __init__(self, text, width, after=0):
        text = curly(printable(text))
        self.letter, self.size = text[:1], 150
        self.body = Text(text[1:], "Regular", 33, min(width - self.size - 28, 800), spacing=1.3)
        widest = max([self.body.face.length(line) for line in self.body.lines] or [0])
        self.shift = (width - self.size - 28 - widest) / 2
        self.height = max(self.size, self.body.height) + after
        self.tall = self.height - after

    def draw(self, quill, x, y):
        x += self.shift
        top = y + (self.tall - self.size) / 2
        art.illuminated(quill, x, top, self.size, BLUE)
        great = face("Bold", 128)
        left, high, right, low = great.font.getbbox(self.letter, anchor="ls")
        at = (x + (self.size - right - left) / 2, top + (self.size - low - high) / 2 - great.size)
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (2, 2)):
            quill.write(great, at[0] + dx, at[1] + dy, self.letter, INK)
        quill.write(great, *at, self.letter, GOLD)
        self.body.draw(quill, x + self.size + 28, y + (self.tall - self.body.height) / 2)


class Stack:
    """Pieces placed one under another."""

    def __init__(self, pieces, width, after=34):
        self.pieces, self.width = pieces, width
        self.height = sum(piece.height for piece in pieces) + after

    def draw(self, quill, x, y):
        for piece in self.pieces:
            piece.draw(quill, x, y)
            y += piece.height


class Panel:
    """Pieces in a ruled box, under a ribbon with a title."""

    PAD = 26

    def __init__(self, title, pieces, width, color=RED, size=31, after=38):
        self.pieces, self.width, self.after, self.color = pieces, width, after, color
        while face("Title", size).length(curly(printable(title))) > width - 160 and size > 20:
            size -= 1
        self.title, self.face = curly(printable(title)), face("Title", size)
        self.band = round(size * 1.6)
        self.top = self.band + 20
        self.height = self.top + sum(piece.height for piece in pieces) + self.PAD + after

    def draw(self, quill, x, y):
        art.panel(quill, x, y + self.band / 2, self.width, self.height - self.after - self.band / 2)
        length = self.face.length(self.title)
        wide = length + 56
        art.ribbon(quill, x + (self.width - wide) / 2, y, wide, self.band, self.color)
        quill.write(self.face, x + (self.width - length) / 2, y + self.band / 2 - self.face.size * .645, self.title, PALE)
        y += self.top
        for piece in self.pieces:
            piece.draw(quill, x + self.PAD, y)
            y += piece.height


class Row:
    """A line of a ledger: place, name, dots and score, with small print underneath."""

    def __init__(self, place, row, width, last=False):
        name, self.score, small = row
        self.place, self.width = roman(place) + "." if place else "", width
        self.indent = 46 if place else 0
        self.bold = face("Bold", 26)
        room = width - self.indent - (self.bold.length(self.score) + 24 if self.score else 0)
        self.name = Text(name, "Bold", 26, room)
        self.small = Text(small, "Regular", 23, width - self.indent, FADED) if small else None
        self.height = self.name.height + (self.small.height if self.small else 0) + (0 if last else 12)

    def draw(self, quill, x, y):
        if self.place:
            quill.write(self.bold, x, y, self.place, RED)
        if self.score:
            start = x + self.indent + self.bold.length(self.name.lines[0]) + 12
            end = x + self.width - self.bold.length(self.score)
            quill.write(self.bold, end, y, self.score, INK)
            while start < end - 12:
                quill.dot(start, y + self.bold.size - 2, 1.3, FADED)
                start += 10
        self.name.draw(quill, x + self.indent, y)
        if self.small:
            self.small.draw(quill, x + self.indent, y + self.name.height)


class Side:
    """Two stacks next to each other."""

    def __init__(self, left, right, gap):
        self.left, self.right, self.gap = left, right, gap
        self.height = max(left.height, right.height)

    def draw(self, quill, x, y):
        self.left.draw(quill, x, y)
        self.right.draw(quill, x + self.left.width + self.gap, y)


class Foot:
    """The week's totals, a wax seal and a crab on guard."""

    def __init__(self, issue, width):
        line = "   •   ".join(f"{label}: {value}" for label, value in issue["numbers"])
        self.totals = Text(line, "Bold", 25, width, align="center", after=16) if line else Gap(0)
        words = [word for word in printable(issue["paper"]).split() if word[0].isalpha() and word.lower() not in ("the", "of", "and")]
        self.initials = "".join(word[0] for word in words[:2]).upper()
        self.seed, self.width, self.height = issue["number"], width, self.totals.height + 124

    def draw(self, quill, x, y):
        self.totals.draw(quill, x, y)
        y += self.totals.height + 20
        middle = x + self.width / 2
        art.seal(quill, middle, y + 52, 48, self.seed)
        letters = face("Title", 36)
        quill.write(letters, middle - letters.length(self.initials) / 2, y + 52 - letters.size * .68, self.initials, (246, 190, 170))
        for side in (-1, 1):
            art.divider(quill, middle + side * 235 - 150, y + 84, 300, BLUE)
        art.crab(quill, middle + 235, y + 78, 46)


def _story(story, width, color):
    pieces = [Text(story["headline"], "Bold", 38, width, spacing=1.12, after=6)]
    if story["figure"]:
        pieces.append(Text(story["figure"], "Bold", 26, width, RED, after=2))
    pieces.append(Text(story["text"], "Regular", 27, width, initial=color))
    return Stack(pieces, width)


def _entries(title, entries, color):
    """entries are (bold line or None, text, small line or None)."""
    width, pieces = COLUMN - 2 * Panel.PAD, []
    for i, (bold, text, small) in enumerate(entries):
        after = 0 if i == len(entries) - 1 else 14
        if bold:
            pieces.append(Text(bold, "Bold", 26, width))
        pieces.append(Text(text, "Regular", 25, width, after=0 if small else after))
        if small:
            pieces.append(Text(small, "Regular", 23, width, FADED, after=after))
    return Panel(title, pieces, COLUMN, color)


def _columns(blocks):
    """Shares blocks between two columns so they end as evenly as possible. The first block stays top left."""
    total, best = sum(block.height for block in blocks), None
    for choice in range(1 << (len(blocks) - 1)):
        left = [blocks[0]] + [b for i, b in enumerate(blocks[1:]) if not choice >> i & 1]
        tall = sum(b.height for b in left)
        tall = max(tall, total - tall)
        if best is None or tall < best[0]:
            best = (tall, left)
    return [best[1], [b for b in blocks if b not in best[1]]], best[0]


def _masthead(title, dateline):
    size = 112
    while face("Title", size).length(curly(printable(title))) > FULL and size > 40:
        size -= 2
    return [Text(title, "Title", size, FULL, align="center", spacing=1.12, after=12), Divider(FULL, 8),
            Text(dateline, "Regular", 26, FULL, FADED, "center", after=8), Divider(FULL, 26)]


def print_pages(issue):
    """Returns the front page and the roll of honour, as WebP images."""
    pages = [_front_page(issue)]
    if issue["boards"]:
        pages.append(_honours(issue))
    return pages


def _front_page(issue):
    top = [Crest(FULL, 118, 16)] + _masthead(
        issue["paper"], f"No. {issue['number']}   •   Week ending {issue['week_ending']}   •   {MOTTO}")
    stories = issue["stories"]
    if stories:
        lead = stories[0]
        top.append(Text(lead["headline"], "Bold", 70, FULL, align="center", spacing=1.08, after=8))
        if lead["figure"]:
            top.append(Text(lead["figure"], "Bold", 42, FULL, RED, "center", after=14))
        top += [Gap(6), Lead(lead["text"], FULL, 30)]
    else:
        top += [Text("A Quiet Week", "Bold", 70, FULL, align="center", spacing=1.08, after=8),
                Text("No deeds were shared with this scribe.", "Regular", 33, FULL, align="center", after=26)]
    top.append(Divider(FULL, 26))

    blocks = [_story(story, COLUMN, BLUE if i % 2 else RED) for i, story in enumerate(stories[1:])]
    if issue["awards"]:
        blocks.append(_entries("Honours of the Week", [(f"{a['title']}: {a['who']}", a["text"], None) for a in issue["awards"]], RED))
    if issue.get("newcomers"):
        blocks.append(_entries("New to the Scroll", [(n["title"], n["text"], None) for n in issue["newcomers"]], BLUE))
    if issue["briefs"]:
        blocks.append(_entries("Tidings of the Clan", [(None, b, None) for b in issue["briefs"]], BLUE))
    for kind, heading, color in (("quote", "Heard in the Hall", BLUE), ("letter", "Letters to the Scribe", RED),
                                 ("classified", "The Notice Board", BLUE)):
        found = [(None, f"“{l['text']}”" if kind == "quote" else l["text"], f"— {printable(l['author']) or 'a masked member'}")
                 for l in issue["letters"] if l["kind"] == kind]
        if found:
            blocks.append(_entries(heading, found, color))
    return _print(top, blocks, Foot(issue, FULL), issue["number"])


def _rows(board, group, width):
    heading, rows, empty = group
    pieces = [Text(heading, "Title", 32, width, BLUE, after=8)] if heading else []
    if not rows:
        return pieces + [Text(empty, "Regular", 25, width, FADED)]
    return pieces + [Row(i + 1 if board["ranked"] else 0, row, width, i == len(rows) - 1) for i, row in enumerate(rows)]


def _honours(issue):
    top = _masthead("The Roll of Honour", f"{issue['paper']}   •   No. {issue['number']}   •   Page 2")
    blocks = []
    for i, board in enumerate(issue["boards"]):
        if len(board["groups"]) == 2:
            inner = FULL - 2 * Panel.PAD
            half = (inner - GUTTER) // 2
            left, right = (Stack(_rows(board, group, half), half, 0) for group in board["groups"])
            top.append(Panel(board["title"], [Side(left, right, GUTTER), Gap(18), Text(
                f"Next week's quarry: {issue['next_boss']}", "Bold", 28, inner, RED, "center")], FULL, RED, 52, 40))
            continue
        inner = COLUMN - 2 * Panel.PAD
        pieces = _rows(board, board["groups"][0], inner)
        if board.get("more"):
            pieces.append(Text(board["more"], "Regular", 23, inner, FADED))
        blocks.append(Panel(board["title"], pieces, COLUMN, RED if i % 2 else BLUE))
    return _print(top, blocks, Foot({**issue, "numbers": []}, FULL), issue["number"] + 1)


def _print(top, blocks, foot, seed):
    """Lays out full-width pieces, then two columns of blocks, then the foot."""
    layout, body = _columns(blocks) if blocks else ([[], []], 0)
    height = 2 * MARGIN + sum(piece.height for piece in top) + body + foot.height
    quill = art.Quill(WIDTH, height)
    art.border(quill, INSET, BAND)
    y = MARGIN
    for piece in top:
        piece.draw(quill, MARGIN, y)
        y += piece.height
    for i, column in enumerate(layout):
        at = y
        for block in column:
            block.draw(quill, MARGIN + i * (COLUMN + GUTTER), at)
            at += block.height
    foot.draw(quill, MARGIN, y + body)
    out = io.BytesIO()
    quill.finish(seed).save(out, "WEBP", quality=90)
    return out.getvalue()


def describe(issue):
    """A text version of each page for screen readers."""
    return [_fit(_describe_front(issue))] + ([_fit(_describe_honours(issue))] if issue["boards"] else [])


def _fit(bits):
    """Discord allows 1,024 characters."""
    text = " ".join(printable(bit) for bit in bits)
    return text if len(text) <= 1024 else text[:1021].rstrip() + "..."


def _describe_honours(issue):
    bits = ["The Roll of Honour."]
    for board in issue["boards"]:
        bits.append(board["title"] + ".")
        for heading, rows, empty in board["groups"]:
            lines = [" ".join(filter(None, (name, score, f"({small})" if small else ""))) for name, score, small in rows]
            bits.append((heading + ": " if heading else "") + ("; ".join(lines) + "." if lines else empty))
    return bits + [f"Next week: {issue['next_boss']}."]


def _describe_front(issue):
    bits = [f"{issue['paper']}, number {issue['number']}, week ending {issue['week_ending']}."]
    bits += [f"{s['headline']}. {s['text']}" for s in issue["stories"]]
    bits += [f"{a['title']}: {a['who']}. {a['text']}" for a in issue["awards"]] + issue["briefs"]
    bits += [f"New to the scroll: {n['title']}. {n['text']}" for n in issue.get("newcomers", [])]
    return bits + [f"{l['kind'].title()} from {l['author']}: {l['text']}" for l in issue["letters"]]
