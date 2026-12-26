"""The scriptorium: parchment, inks, illuminated borders and letters, all drawn in code."""
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

INK = (46, 30, 18)
FADED = (92, 66, 40)
RED = (156, 36, 24)
BLUE = (32, 62, 118)
GREEN = (64, 92, 48)
GOLD = (198, 150, 44)
PALE = (247, 232, 196)
STEEL = (206, 206, 200)
FINE = 2  # Drawings are made this many times larger, then shrunk, for smooth edges


class Quill:
    """Collects drawings and lettering for one page. Lettering always ends up on top."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.art = Image.new("RGBA", (width * FINE, height * FINE), (0, 0, 0, 0))
        self.pen = ImageDraw.Draw(self.art)
        self.letters = []

    @staticmethod
    def _up(points):
        return [(x * FINE, y * FINE) for x, y in points]

    def shape(self, points, fill, outline=None, width=1.5):
        points = self._up(points)
        self.pen.polygon(points, fill=fill)
        if outline:
            self.pen.line(points + points[:2], fill=outline, width=round(width * FINE), joint="curve")

    def stroke(self, points, color, width=2.0):
        self.pen.line(self._up(points), fill=color, width=max(1, round(width * FINE)), joint="curve")

    def oval(self, x0, y0, x1, y1, fill, outline=None, width=1.0):
        self.pen.ellipse([x0 * FINE, y0 * FINE, x1 * FINE, y1 * FINE], fill=fill, outline=outline,
                         width=round(width * FINE) if outline else 0)

    def dot(self, x, y, radius, fill, outline=None, width=1.0):
        self.oval(x - radius, y - radius, x + radius, y + radius, fill, outline, width)

    def box(self, x, y, width, height, fill=None, outline=None, thick=1.5):
        self.pen.rectangle([x * FINE, y * FINE, (x + width) * FINE, (y + height) * FINE], fill=fill, outline=outline,
                           width=max(1, round(thick * FINE)) if outline else 0)

    def write(self, face, x, y, text, color):
        self.letters.append((face, x, y, text, color))

    def finish(self, seed):
        page = parchment(self.width, self.height, seed)
        sheet = page.getchannel("A")
        page.alpha_composite(self.art.resize((self.width, self.height), Image.LANCZOS))
        pen = ImageDraw.Draw(page)
        for face, x, y, text, color in self.letters:
            face.draw(pen, x, y, text, color)
        page.putalpha(sheet)
        return page


def _blotches(width, height, grain, spread):
    small = Image.effect_noise((max(2, width // grain), max(2, height // grain)), spread)
    return small.resize((width, height), Image.BICUBIC)


def parchment(width, height, seed):
    """An old sheet with mottled skin, dark edges and a torn outline. Outside the sheet is see-through."""
    size = (width, height)
    light, dark = Image.new("RGB", size, (240, 224, 186)), Image.new("RGB", size, (216, 190, 140))
    mottled = ImageChops.add(_blotches(width, height, 90, 70), _blotches(width, height, 14, 40), 2)
    page = Image.composite(light, dark, mottled.point(lambda v: min(255, int(v * 1.35))))
    fibres = _blotches(width, height, 2, 26).point(lambda v: min(255, 250 + (v - 128) // 3))
    page = ImageChops.multiply(page, Image.merge("RGB", [fibres] * 3))

    dice, edge = random.Random(seed), []
    for x0, y0, x1, y1 in ((0, 0, width, 0), (width, 0, width, height), (width, height, 0, height), (0, height, 0, 0)):
        length, depth = abs(x1 - x0) + abs(y1 - y0), 6.0
        for step in range(0, length, 7):
            depth = min(13, max(2, depth + dice.uniform(-2.4, 2.4)))
            x, y = x0 + (x1 - x0) * step / length, y0 + (y1 - y0) * step / length
            edge.append((min(width - depth, max(depth, x)), min(height - depth, max(depth, y))))
    sheet = Image.new("L", size, 0)
    ImageDraw.Draw(sheet).polygon(edge, fill=255)

    small = (width // 8, height // 8)
    middle = Image.new("L", small, 0)
    ImageDraw.Draw(middle).rectangle((8, 8, small[0] - 9, small[1] - 9), fill=255)
    middle = middle.filter(ImageFilter.GaussianBlur(7)).resize(size, Image.BICUBIC)
    burnt = ImageChops.multiply(page, Image.new("RGB", size, (176, 128, 74)))
    page = Image.composite(page, burnt, middle)
    page.putalpha(sheet.filter(ImageFilter.GaussianBlur(0.8)))
    return page


def _turn(points, x, y, angle):
    c, s = math.cos(angle), math.sin(angle)
    return [(x + px * c - py * s, y + px * s + py * c) for px, py in points]


def _scale(points, size):
    return [(x * size, y * size) for x, y in points]


def leaf(quill, x, y, angle, size, color):
    """A pointed three-lobed leaf with a pale vein."""
    outline = [(0, 0), (.22, -.24), (.40, -.18), (.46, -.44), (.68, -.24), (1, 0), (.68, .24), (.46, .44), (.40, .18), (.22, .24)]
    quill.shape(_turn(_scale(outline, size), x, y, angle), color, INK, 1)
    quill.stroke(_turn([(size * .1, 0), (size * .8, 0)], x, y, angle), PALE, 1)


def vine(quill, x0, y0, x1, y1, sway=10, wave=112):
    """A winding stem with leaves and gold berries, from one point to another."""
    length, angle = math.hypot(x1 - x0, y1 - y0), math.atan2(y1 - y0, x1 - x0)
    turns = max(1, round(length / wave))
    wave = length / turns

    def at(t):
        return _turn([(t, sway * math.sin(t / wave * 2 * math.pi))], x0, y0, angle)[0]

    quill.stroke([at(t) for t in range(0, int(length) + 1, 3)], GREEN, 3)
    colors = [RED, BLUE, GREEN]
    for i in range(turns * 2):
        t = (i + .5) * wave / 2
        side = 1 if i % 2 else -1
        x, y = at(t)
        leaf(quill, x, y, angle + side * 1.05, 23, colors[i % 3])
        leaf(quill, x, y, angle + math.pi - side * 1.05, 17, colors[(i + 1) % 3])
        bx, by = at(t + wave / 4)
        for reach in (-12, 12):
            cx, cy = _turn([(0, reach)], bx, by, angle)[0]
            quill.stroke([(bx, by), (cx, cy)], GREEN, 1.4)
            quill.dot(cx, cy, 4.2, GOLD, INK)


def rosette(quill, x, y, size):
    quill.box(x - size, y - size, size * 2, size * 2, BLUE, INK, 2)
    quill.box(x - size + 4, y - size + 4, size * 2 - 8, size * 2 - 8, None, GOLD, 2)
    for i in range(8):
        petal = _scale([(.18, 0), (.42, -.17), (.74, 0), (.42, .17)], size)
        quill.shape(_turn(petal, x, y, i * math.pi / 4), RED if i % 2 else PALE, INK, 1)
    quill.dot(x, y, size * .2, GOLD, INK)


def border(quill, inset, band):
    """A frame of vines between two gold rules, with a rosette in each corner."""
    w, h, middle = quill.width, quill.height, inset + band / 2
    for at, thick in ((inset, 2), (inset + band, 5)):
        quill.box(at, at, w - 2 * at, h - 2 * at, None, INK, thick + 2)
        quill.box(at + 1, at + 1, w - 2 * at - 2, h - 2 * at - 2, None, GOLD, thick)
    gap = inset + band + 6
    for ends in ((gap, middle, w - gap, middle), (w - middle, gap, w - middle, h - gap),
                 (w - gap, h - middle, gap, h - middle), (middle, h - gap, middle, gap)):
        vine(quill, *ends)
    for x in (middle, w - middle):
        for y in (middle, h - middle):
            rosette(quill, x, y, band / 2 + 5)


def _spiral(quill, x, y, size, start, way, color):
    points = []
    for t in range(25):
        reach, angle = size * (1 - t / 26), start + way * t * .36
        points.append((x + reach * math.cos(angle), y + reach * math.sin(angle)))
    quill.stroke(points, color, 1.3)


def illuminated(quill, x, y, size, ground):
    """The painted square behind a great initial."""
    quill.box(x, y, size, size, GOLD, INK, 2)
    quill.box(x + 7, y + 7, size - 14, size - 14, ground, INK, 1.5)
    for i, (cx, cy) in enumerate(((.24, .24), (.76, .24), (.76, .76), (.24, .76))):
        _spiral(quill, x + cx * size, y + cy * size, size * .15, i * math.pi / 2, 1 if i % 2 else -1, PALE)
    for i in range(4):
        cx, cy = _turn([(0, -size * .37)], x + size / 2, y + size / 2, i * math.pi / 2)[0]
        quill.dot(cx, cy, 3.4, GOLD, INK)


def ribbon(quill, x, y, width, height, color=RED):
    """A banner with folded, forked tails."""
    tail, drop, shade = 34, 9, tuple(int(c * .62) for c in color)
    for side in (-1, 1):
        edge = x if side < 0 else x + width
        far, near = edge + side * tail, edge - side * 14
        quill.shape([(near, y + drop), (far, y + drop), (far - side * 13, y + drop + height / 2), (far, y + drop + height),
                     (near, y + drop + height)], color, INK)
        quill.shape([(edge, y + height), (near, y + height), (near, y + height + drop)], shade, INK)
    quill.box(x, y, width, height, color, INK)
    quill.box(x + 5, y + 5, width - 10, height - 10, None, GOLD, 1)


def panel(quill, x, y, width, height):
    """A ruled box with a gold diamond on each corner."""
    quill.box(x, y, width, height, (250, 236, 200, 110), INK, 2)
    quill.box(x + 6, y + 6, width - 12, height - 12, None, RED, 1)
    for cx in (x, x + width):
        for cy in (y, y + height):
            quill.shape([(cx - 9, cy), (cx, cy - 9), (cx + 9, cy), (cx, cy + 9)], GOLD, INK)


def divider(quill, x, y, width, color=RED):
    """A thin rule that swells to a diamond in the middle."""
    middle = x + width / 2
    for side in (-1, 1):
        quill.shape([(middle + side * 20, y - 1.6), (middle + side * width / 2, y - .5), (middle + side * width / 2, y + .5),
                     (middle + side * 20, y + 1.6)], INK)
    quill.shape([(middle - 11, y), (middle, y - 7), (middle + 11, y), (middle, y + 7)], color, INK)


def crest(quill, x, y, size):
    """A quartered shield over crossed swords. x is the middle and y the top."""
    cx, cy = x, y + size * .52
    for way in (-1, 1):
        angle = math.pi / 2 + way * .82
        for points, color in (
            ([(-.95, 0), (-.82, -.045), (.55, -.045), (.55, .045), (-.82, .045)], STEEL),
            ([(.53, -.17), (.60, -.17), (.60, .17), (.53, .17)], GOLD),
            ([(.60, -.04), (.80, -.04), (.80, .04), (.60, .04)], RED),
        ):
            quill.shape(_turn(_scale(points, size), cx, cy, angle), color, INK)
        px, py = _turn([(size * .85, 0)], cx, cy, angle)[0]
        quill.dot(px, py, size * .06, GOLD, INK)

    def side(way, inner=0.0):
        half = size * .42 - inner
        curve = [(x + way * half, y + inner), (x + way * half, y + size * .5)]
        for t in range(1, 11):
            angle = t / 10 * math.pi / 2
            curve.append((x + way * half * math.cos(angle), y + size * .5 + (size * .5 - inner) * math.sin(angle)))
        return curve

    quill.shape(side(-1) + side(1)[::-1], GOLD, INK, 2)
    waist = y + size * .46
    for way, top, low in ((-1, RED, BLUE), (1, BLUE, RED)):
        curve = side(way, 5)
        quill.shape([(x, y + 5), curve[0], (curve[1][0], waist), (x, waist)], top)
        quill.shape([(x, waist), (curve[1][0], waist)] + curve[1:], low)
    quill.stroke([(x, y + 5), (x, y + size - 5)], GOLD, 4)
    quill.stroke([(x - size * .42 + 4, waist), (x + size * .42 - 4, waist)], GOLD, 4)


def seal(quill, x, y, radius, seed):
    """A blob of red wax, pressed in the middle."""
    dice = random.Random(seed)
    lumps = [dice.uniform(.93, 1.12) for _ in range(14)]
    points = []
    for i in range(140):
        spot, share = divmod(i / 10, 1)
        near, far = lumps[int(spot) % 14], lumps[(int(spot) + 1) % 14]
        reach = radius * (near + (far - near) * (1 - math.cos(share * math.pi)) / 2)
        angle = i / 140 * 2 * math.pi
        points.append((x + reach * math.cos(angle), y + reach * math.sin(angle)))
    quill.shape(points, (140, 24, 20), (84, 12, 12), 2)
    quill.dot(x, y, radius * .76, (164, 38, 30), (96, 14, 14), 2.5)
    quill.dot(x, y, radius * .66, None, (190, 70, 56), 1)


def crab(quill, x, y, size):
    """A small crab knight, like the odd creatures scribes drew in margins. x is the middle and y the ground."""
    shell = (190, 72, 36)

    def limb(points, width):
        quill.stroke(points, INK, width + 2.4)
        quill.stroke(points, shell, width)

    for way in (-1, 1):
        for i in range(3):
            hip, knee = (x + way * size * (.42 + i * .1), y - size * .34), (x + way * size * (.80 + i * .14), y - size * (.52 - i * .15))
            limb([hip, knee, (knee[0] + way * size * .1, y)], 2.2)
        hand = (x + way * size * .74, y - size * 1.08)
        limb([(x + way * size * .5, y - size * .55), (x + way * size * .88, y - size * .74), hand], 4.5)
        for bend in (-.5, .5):
            flip = 1 if bend < 0 else -1
            claw = [(px * size, py * size * flip) for px, py in ((0, -.10), (.24, -.20), (.42, 0), (.22, -.03), (0, .10))]
            quill.shape(_turn(claw, *hand, -math.pi / 2 + bend), shell, INK)
        quill.stroke([(x + way * size * .16, y - size * .7), (x + way * size * .2, y - size * .96)], INK, 2.5)
        quill.dot(x + way * size * .2, y - size, size * .085, PALE, INK)
        quill.dot(x + way * size * .2, y - size, size * .035, INK)
    quill.oval(x - size * .66, y - size * .80, x + size * .66, y - size * .12, shell, INK, 2)
    smile = [(x + size * .2 * math.cos(t / 10 * math.pi), y - size * .36 + size * .1 * math.sin(t / 10 * math.pi)) for t in range(11)]
    quill.stroke(smile, INK, 2)
    hx, hy = x + size * .74, y - size * 1.2
    quill.shape([(hx - 2.5, hy), (hx - 2.5, hy - size * .85), (hx, hy - size * .97), (hx + 2.5, hy - size * .85), (hx + 2.5, hy)], STEEL, INK, 1)
    quill.box(hx - size * .14, hy, size * .28, size * .06, GOLD, INK, 1)
    crown = [(-.2, 0), (-.24, -.24), (-.1, -.12), (0, -.3), (.1, -.12), (.24, -.24), (.2, 0)]
    quill.shape([(x + px * size, y - size * .78 + py * size) for px, py in crown], GOLD, INK, 1.2)
