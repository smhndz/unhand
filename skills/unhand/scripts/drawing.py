"""Drawings in a person's hand: shapes, arrows, free lines and labels, and pictures of diagrams turned into pen strokes.

A drawing is {"wide": part of the writing width it takes, "items": [...]} on a sheet 1000 units wide. An item is one of
{"k": "box" | "oval" | "diamond", "x", "y", "w", "h", "t": label}, {"k": "line" | "arrow" | "pen", "p": [[x, y], ...], "t": words
beside the line, "a", "b": shapes at its ends} and {"k": "text", "x", "y", "t"} around a point, with "w" and "h" when it has to fit
in a place. Every item has a number "u" that stays. Items with the same "g" are one thing, such as a dashed line. For words, "to" is
how far they were moved, "ts" how many times larger they were made, and "m" how high a line of them may get. "r" counts how often
another shape was asked for, and "s" of the drawing makes it look unlike others. "frame" is the part of the sheet that has room on
the page; without it, that is what the items take.

On the page every shape, line and label is a picture of its own: see parts()."""
import io
import math
import random
import re
import zlib

import cv2
import numpy as np
from PIL import Image, ImageOps

import script as S
import writer

SHEET = 1000
SHAPES = ("box", "oval", "diamond")
INSIDE = {"box": (.88, .84), "oval": (.72, .68), "diamond": (.56, .52)}  # the part a label may fill
TALLEST = 1600


def check(data):
    """A drawing from outside, with only what is known and within limits."""
    def num(v, low=-SHEET, high=3 * SHEET):
        v = float(v)
        if not math.isfinite(v):
            raise ValueError("bad drawing")
        return round(min(high, max(low, v)), 1)
    out, taken = [], set()
    for i in data["items"][:6000]:
        k, one = i["k"], {"k": i["k"]}
        if k in SHAPES or k == "text":
            one.update(x=num(i["x"]), y=num(i["y"]), t=str(i.get("t") or "")[:400])
            if k in SHAPES or i.get("w"):
                one.update(w=num(i["w"], 1), h=num(i["h"], 1))
            if k == "text" and not one["t"].strip():
                continue
        elif k in ("line", "arrow", "pen"):
            one["p"] = [[num(x), num(y)] for x, y in i["p"][:3000]]
            if len(one["p"]) < 2:
                continue
            if str(i.get("t") or "").strip():
                one["t"] = str(i["t"])[:400]
        else:
            raise ValueError("bad drawing")
        for name in ("u", "a", "b", "g", "r"):
            if i.get(name) is not None and 0 <= int(i[name]) < 10 ** 6:
                one[name] = int(i[name])
        if i.get("to") and any(i["to"]):
            one["to"] = [num(v) for v in i["to"][:2]]
        for name, low, high in (("ts", .3, 6), ("m", 1, SHEET)):
            if i.get(name):
                one[name] = round(min(high, max(low, float(i[name]))), 2)
        if "u" in one and one["u"] in taken:
            del one["u"]
        taken.add(one.get("u"))
        out.append(one)
    if not out:
        raise ValueError("empty drawing")
    free = max([0] + [i["u"] for i in out if "u" in i]) + 1
    for i in out:
        if "u" not in i:
            i["u"], free = free, free + 1
    there = {i["u"] for i in out if i["k"] in SHAPES}
    for i in out:
        for end in "ab":
            if i.get(end) not in there:
                i.pop(end, None)
    more = {"frame": [num(v) for v in data["frame"][:4]]} if data.get("frame") else {}
    return {"wide": min(1, max(.2, float(data.get("wide") or 1))), "s": int(data.get("s") or random.randrange(1, 10 ** 6)), "items": out, **more}


def labels(data):
    return [line for i in data["items"] for line in S.clean(i.get("t") or "").split("\n") if line.strip()]


# ---- writing with the pen

class Paper:
    """A sheet that takes strokes. It is larger than the result, so that the edges come out smooth."""
    Z = 3

    def __init__(self, w, h, pen, r, shake):
        self.img = np.zeros((int(h * self.Z) + 1, int(w * self.Z) + 1), np.uint8)
        self.pen, self.r, self.shake = pen, r, shake

    def stroke(self, pts, bow=.004, end=0):
        """One line of the pen through these points. bow: how far it strays, for its length. end: how far it may overshoot."""
        p = np.array(pts, float)
        step = np.hypot(*np.diff(p, axis=0).T)
        p = p[np.r_[True, step > 1e-6]]
        if len(p) < 2:
            p = np.vstack([p[:1], p[:1] + self.pen * .3])
        if end:
            for a, b in ((0, 1), (-1, -2)):
                way = p[a] - p[b]
                p[a] += way / max(1e-6, np.hypot(*way)) * self.r.uniform(-.3, 1) * end
        far = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
        n = max(2, int(far[-1] / (self.pen * 1.4)) + 1)
        at = np.linspace(0, far[-1], n)
        fine = np.stack([np.interp(at, far, p[:, 0]), np.interp(at, far, p[:, 1])], 1)
        if n > 4:  # the hand strays slowly, and comes back
            knots = min(40, max(4, int(far[-1] / (self.pen * 34)) + 2))
            amp = (self.pen * .22 + far[-1] / knots * bow * 4) * self.shake
            off = np.float32([[self.r.gauss(0, 1) for _ in range(knots)] for _ in "xy"])
            fine += cv2.resize(off, (n, 2), interpolation=cv2.INTER_CUBIC).T * amp
            for _ in range(2):
                fine[1:-1] = (fine[:-2] + fine[1:-1] * 2 + fine[2:]) / 4
        q = np.round(fine * self.Z * 8).astype(np.int32)
        wide = np.interp(np.linspace(0, 5, n), range(6), [self.r.uniform(.84, 1.08) for _ in range(6)]) * self.pen * self.Z
        # stretches of the same width go in one call
        size = np.maximum(1, np.round(wide)).astype(int)
        cuts = [0, *(np.flatnonzero(np.diff(size)) + 1).tolist(), n - 1]
        for a, b in zip(cuts, cuts[1:]):
            if b > a:
                cv2.polylines(self.img, [q[a:b + 1].reshape(-1, 1, 2)], False, 255, int(size[a]), cv2.LINE_AA, 3)

    def ink(self):
        h, w = self.img.shape[0] // self.Z, self.img.shape[1] // self.Z
        return cv2.resize(self.img, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255 * .93


def words_of(line):
    """The words of a line: [(where it starts, where it ends)]."""
    return [(w[0][0], w[-1][1]) for w in S.spans(S.units(line))]


def phrase(hand, line, size, seed):
    """A few words in the person's writing: (picture, baseline row, places of the letters as in writer.Layout.spans)."""
    words, gaps = S.split_words(line, True)
    signs, drawn, r = S.spans(S.units(line)), {}, random.Random(seed)
    for n, w in enumerate(words):
        with hand.steadily(zlib.crc32(b"%d %d" % (seed, n))):
            drawn[n] = hand.parts(w, size), hand.cuts
    parts, x, up, down, spans = [], 0.0, 1, 1, []
    room = [r.random() for _ in words]
    for spot in S.visual(words, gaps, which=True):
        if not isinstance(spot, tuple):
            hand.rng.seed(int(room[spot] * 2 ** 30))
            x += hand.gap("word", .7, 1.3, 1) * size
            continue
        (img, base), cuts = drawn[spot[0]][0][spot[1]], drawn[spot[0]][1][spot[1]]
        if parts and parts[-1][3] == spot[0]:
            x += size * .16
        parts.append((img, base, x, spot[0]))
        level, kind, run = words[spot[0]][spot[1]]
        at = sum(1 if k == "formula" else len(t) for _, k, t in words[spot[0]][:spot[1]])
        own = signs[spot[0]][at:at + (1 if kind == "formula" else len(run))] if spot[0] < len(signs) else ()
        if own:
            spans.append([x, x + img.shape[1], own[0][0], own[-1][1], level % 2, kind == "formula", cuts if cuts and len(cuts) == len(own) - 1 else None])
        x += img.shape[1]
        up, down = max(up, base), max(down, img.shape[0] - base)
    out = np.zeros((int(up + down) + 2, int(x) + 2), np.float32)
    for img, base, at, _ in parts:
        y, at = int(up - base), int(at)
        view = out[y:y + img.shape[0], at:at + img.shape[1]]
        np.maximum(view, img[:view.shape[0], :view.shape[1]], out=view)
    ys = np.flatnonzero(out.max(1) > .02)
    a, b = (int(ys[0]), int(ys[-1]) + 1) if len(ys) else (int(up) - 2, int(up))
    return out[a:b], int(up) - a, spans


STEP = 2.7  # from line to line, in letter heights


def label(hand, text, size, seed, wide=None, high=None, largest=1, times=1):
    """Lines of writing, centered: (picture, rows, room they need at the usual size, or at the one the user gave them). They are broken and made smaller until they
    fit, and then as many times larger as the user made them. A row is [baseline, places of its letters in the text]."""
    text, at = S.origin(text)
    lines, begin = [], 0
    for line in text.split("\n"):
        if line.strip():
            lines.append((line, begin))
        begin += len(line) + 1
    if not lines:
        return None
    space, long = 1.0 * size, []
    for n, (line, _) in enumerate(lines):
        long.append([])
        for a, b in words_of(line):
            with hand.steadily(zlib.crc32(b"%d %d %d" % (seed, n, a))):
                long[-1].append((sum(i.shape[1] for i, _ in hand.parts([x for w in S.split_words(line[a:b], True)[0] for x in w], size)), a, b))

    def wrap(k, wide):
        """The rows of all lines when letters are k times as large: [(line, start, end)], and how wide the longest is."""
        rows, most = [], 0
        for n, ws in enumerate(long):
            cur, used = None, 0
            for w, a, b in ws:
                if cur and wide is not None and used + (space + w) * k > wide:
                    rows.append((n, *cur))
                    cur, used = None, 0
                used += (w + (space if cur else 0)) * k
                cur = (cur[0] if cur else a), b
                most = max(most, used)
            rows.append((n, *cur))
        return rows, most

    def tall(k, rows):
        return (STEP * (len(rows) - 1) + 2.3) * size * k
    k = largest
    for k in (largest, *(v for v in (1.4, 1.2, 1, .85, .72, .6, .5, .42) if v < largest)):
        rows, most = wrap(k, wide)
        if wide is None or most <= wide and tall(k, rows) <= high:
            break
    z = 1
    if times != 1:
        z = max(1, k) * times
        rows = wrap(k * times, wide)[0]
    # at the usual size, in two rows if a little more width is enough for that
    for f in (1, 1.2, 1.4, 1.6):
        usual = wrap(z, wide and wide * f)
        if wide is None or len(usual[0]) <= max(2, len(lines)):
            break
    need = max(usual[1], (wide or 0) if f > 1 and usual[1] < (wide or 0) else 0), tall(z, usual[0])
    s, drawn = size * k * times, []
    for n, a, b in rows:
        img, base, spans = phrase(hand, lines[n][0][a:b], s, zlib.crc32(b"%d %d %d" % (seed, n, a)))
        off = lines[n][1] + a
        drawn.append((img, base, [[x, z, at[off + i], at[off + j - 1] + 1, *more] for x, z, i, j, *more in spans]))
    step = STEP * s
    top = min(n * step - d[1] for n, d in enumerate(drawn))
    low = max(n * step + d[0].shape[0] - d[1] for n, d in enumerate(drawn))
    w = max(d[0].shape[1] for d in drawn)
    out, places = np.zeros((int(np.ceil(low - top)) + 1, w), np.float32), []
    for n, (img, base, spans) in enumerate(drawn):
        y, x = int(n * step - base - top), (w - img.shape[1]) // 2
        view = out[y:y + img.shape[0], x:x + img.shape[1]]
        np.maximum(view, img[:view.shape[0], :view.shape[1]], out=view)
        places.append([y + base, [[a + x, b + x, *more] for a, b, *more in spans]])
    if wide is not None and times == 1 and (w > wide or out.shape[0] > high):
        f = max(.3, min(wide / w, high / out.shape[0]))
        if f < 1:
            s, out = s * f, cv2.resize(out, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
            places = [[y * f, [[a * f, b * f, *more] for a, b, *more in spans]] for y, spans in places]
    return out, places, need, s


def bounds(items, more=0):
    """What the items take on the sheet. more: how far words without a place reach around their point."""
    xs, ys = [], []
    for i in items:
        if "p" in i:
            xs += [p[0] for p in i["p"]]
            ys += [p[1] for p in i["p"]]
            if i.get("t"):
                (ax, ay), (bx, by) = longest(i["p"])
                xs.append((ax + bx) / 2)
                ys += [(ay + by) / 2 - more * 1.6, (ay + by) / 2 + more * .6]
        elif "w" in i:
            xs += [i["x"], i["x"] + i["w"]]
            ys += [i["y"], i["y"] + i["h"]]
        else:
            n = i["t"].strip().count("\n") / 2
            xs += [i["x"] - more, i["x"] + more]
            ys += [i["y"] - more * (1.1 + n * STEP), i["y"] + more * (1.1 + n * STEP)]
    return min(xs), min(ys), max(xs), max(ys)


def longest(p):
    return max(zip(p, p[1:]), key=lambda s: math.dist(*s))


def show(hand, data, room, size, look, press, most, widest, zoom=1):
    """The parts of a drawing as they are on a page with this look and pressure of the pen. zoom: how many times larger the user
    made it, never more than the page has room for: "zoom" of the result. Its words grow with it, and the pen a little."""
    if zoom != 1:
        x0, y0, x1, y1 = data.get("frame") or bounds(data["items"], size / (room * data["wide"] / SHEET))
        fits = min(room * data["wide"] / SHEET, widest / max(1, x1 - x0), most * .94 / max(1, y1 - y0))
        zoom = min(room * zoom * data["wide"] / SHEET, widest / max(1, x1 - x0), most * .94 / max(1, y1 - y0)) / fits
        data, room, size = dict(data, frame=[x0, y0, x1, y1]), fits * zoom * SHEET / data["wide"], size * zoom
    pen, much = max(1.6, hand.pen * size), writer.PRESS[press]
    return dict(parts(hand, data, room, size, look, most, widest, lambda img, seed: writer.inked(img, seed, size, pen, much), press), zoom=zoom)


KEEP = 90e6  # bytes of pictures that a hand remembers


def parts(hand, data, room, size, look=1, most=None, widest=None, ink=lambda img, seed: img, press=0):
    """The drawing in ink, one picture for every shape, line and label.

    room: pixels for a sheet of full width. most, widest: the largest it may get. ink: how the pen leaves its strokes.
    Returns {"k": pixels of one unit, "frame", "w", "h": its size on the page, "parts": [{"id", "n": number of the picture, "img", "x", "y", ...}]}. An id is the
    number of the item, "g" and the number of a group, or the number of the item and "t" for its words. The same part always looks
    the same, wherever it stands and whatever is around it."""
    k = room * data["wide"] / SHEET
    x0, y0, x1, y1 = data.get("frame") or bounds(data["items"], size / k)
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    k = min(k, (widest or room) / (x1 - x0))
    if most and (y1 - y0) * k > most * .94:
        k = most * .94 / (y1 - y0)
    pen, stand = max(1.6, hand.pen * size), sorted(hand.stand.items())
    done, out = hand.__dict__.setdefault("sketches", {}), []
    before = hand.rng, hand.noise, hand.used, hand.typed

    def once(key, make):
        """The picture of a part, from the last time if nothing about it changed."""
        key = repr((key, round(size, 2), look, press, stand, hand.blanks))
        if key not in done:
            seed = zlib.crc32(repr((data["s"], *make[:2])).encode())
            hand.start(seed)
            hand.used, hand.typed = {}, (None, None)
            hand.sketches_made = getattr(hand, "sketches_made", 0) + 1
            done[key] = (hand.sketches_made, make[2](seed))
            hand.sketched = getattr(hand, "sketched", 0) + weight(done[key])
            while hand.sketched > KEEP and len(done) > 1:
                hand.sketched -= weight(done.pop(next(iter(done))))
        done[key] = done.pop(key)  # the last one used goes last
        return done[key]

    def weight(one):
        return one[1][0].nbytes if one[1] else 0

    def strokes(items):
        """Shapes and lines: (picture, where its corner is from the first point)."""
        a, b, c, d = bounds([{q: v for q, v in i.items() if q != "t" or i["k"] not in ("line", "arrow", "pen")} for i in items])
        flat = [[round(v, 1) for v in _numbers(i, a, b, k)] + [i["k"]] for i in items]

        def make(seed):
            pad = pen * 2 + size * .8
            page = Paper((c - a) * k + 2 * pad, (d - b) * k + 2 * pad, pen, hand.rng, (.6, 1, 1.5)[look])
            for i in items:
                draw(page, i, lambda x, y: ((x - a) * k + pad, (y - b) * k + pad), k, size)
            img = page.ink()
            ys, xs = np.flatnonzero(img.max(1) > .03), np.flatnonzero(img.max(0) > .03)
            if not len(ys):
                return np.zeros((2, 2), np.float32), 0, 0
            y, x = max(0, ys[0] - 2), max(0, xs[0] - 2)  # a little air, or the edge looks cut when the page is made smaller
            return ink(img[y:ys[-1] + 3, x:xs[-1] + 3].copy(), seed), x - pad, y - pad
        name = "g%d" % items[0]["g"] if "g" in items[0] else str(items[0]["u"])
        turn = max(i.get("r", 0) for i in items)
        n, (img, dx, dy) = once(("ink", data["s"], name, turn, flat), (name, turn, make))
        out.append(dict(id=name, n=n, img=img, x=(a - x0) * k + dx, y=(b - y0) * k + dy, kind=items[0]["k"] if len(items) == 1 else "pen"))

    def words(i):
        name, turn, wide, high, largest = f"{i['u']}t", i.get("r", 0), None, None, 1
        if i["k"] in SHAPES:
            f, g = INSIDE[i["k"]]
            wide, high, largest = max(4, i["w"] * k * f - pen * 2), max(4, i["h"] * k * g - pen * 2), 1.2
        elif "w" in i:
            wide, high = max(4, i["w"] * k * 1.15), max(4, i["h"] * k * 1.7)
            largest = i["h"] * k / (i["t"].strip().count("\n") + 1) / 2 / size  # as large as the words in the picture
        if i.get("m"):
            largest = i["m"] * k / 2 / size
        largest, times = min(2, max(.42, largest)), i.get("ts", 1)

        def make(seed):
            one = label(hand, i["t"], size, seed, wide, high, largest, times)
            return one and (ink(one[0], seed), *one[1:])
        n, one = once(("words", data["s"], name, turn, i["t"], *(v and round(v) for v in (wide, high)), round(largest, 2), times), (name, turn, make))
        if not one:
            return
        img, rows, need, s = one
        if "p" in i:  # beside the middle of the longest part, above it or on its right
            (ax, ay), (bx, by) = longest(i["p"])
            nx, ny = by - ay, ax - bx
            far = max(1e-6, math.hypot(nx, ny)) * (1 if ny < 0 or ny == 0 and nx > 0 else -1)
            nx, ny = nx / far, ny / far
            off = abs(nx) * img.shape[1] / 2 + abs(ny) * img.shape[0] / 2 + size * .5
            x, y = ((ax + bx) / 2 - x0) * k + nx * off, ((ay + by) / 2 - y0) * k + ny * off
        else:
            x, y = (i["x"] + i.get("w", 0) / 2 - x0) * k, (i["y"] + i.get("h", 0) / 2 - y0) * k
        dx, dy = i.get("to", (0, 0))
        more = {}
        if i["k"] in SHAPES:
            f, g = INSIDE[i["k"]]
            more["need"] = [(need[0] + pen * 2 + 4) / f / k, (need[1] + pen * 2 + 4) / g / k]
        out.append(dict(id=name, n=n, img=img, x=x + dx * k - img.shape[1] / 2, y=y + dy * k - img.shape[0] / 2, kind="text", text=i["t"], rows=rows, size=s, **more))
    try:
        groups = {}
        for i in data["items"]:
            if i["k"] == "text":
                continue
            key = ("g", i["g"]) if "g" in i else ("u", i["u"])
            groups.setdefault(key, []).append(i)
        for items in groups.values():
            strokes(items)
        for i in data["items"]:
            if (i.get("t") or "").strip():
                words(i)
    finally:
        hand.rng, hand.noise, hand.used, hand.typed = before
    return dict(k=k, frame=[x0, y0, x1, y1], w=(x1 - x0) * k, h=(y1 - y0) * k, parts=out)


def _numbers(i, a, b, k):
    """The form of an item on the page, without where it stands."""
    if "p" in i:
        return [v for x, y in i["p"] for v in ((x - a) * k, (y - b) * k)]
    return [(i["x"] - a) * k, (i["y"] - b) * k, i["w"] * k, i["h"] * k]


def draw(page, i, at, k, size):
    """The strokes of a shape or a line."""
    r, pen, kind = page.r, page.pen, i["k"]

    def near(p, far=.5):
        return p[0] + r.uniform(-1, 1) * pen * far, p[1] + r.uniform(-1, 1) * pen * far
    if kind in SHAPES:
        a, b, w, h = *at(i["x"], i["y"]), i["w"] * k, i["h"] * k
        if kind == "oval":
            turn, over = r.uniform(-2.2, -1.2), r.uniform(.05, .22)
            t = np.linspace(turn, turn + 2 * math.pi + over, 60)
            grow = 1 + (t - turn - math.pi) * r.uniform(-.004, .006)
            page.stroke(np.stack([a + w / 2 + w / 2 * np.cos(t) * grow, b + h / 2 + h / 2 * np.sin(t) * grow], 1), .003)
            return
        c = [(a, b), (a + w, b), (a + w, b + h), (a, b + h)] if kind == "box" else \
            [(a + w / 2, b), (a + w, b + h / 2), (a + w / 2, b + h), (a, b + h / 2)]
        c = [near(p, .7) for p in c]
        # two strokes that meet, as most people draw a box
        page.stroke([c[0], c[3], c[2]], .003, pen * .9)
        page.stroke([near(c[0]), c[1], near(c[2])], .003, pen * .9)
        return
    p = [at(*q) for q in i["p"]]
    page.stroke(p, .0008 if kind == "pen" else .004)
    if kind == "arrow":
        (ax, ay), (bx, by) = p[-2], p[-1]
        back, long = math.atan2(ay - by, ax - bx), min(size * 1.25, math.dist(p[-1], p[-2]) * .45)
        for side in (-1, 1):
            turn = back + side * r.uniform(.42, .6)
            one = long * r.uniform(.85, 1.1)
            page.stroke([(bx + one * math.cos(turn), by + one * math.sin(turn)), near((bx, by), .3)], .002)


def render(hand, data, room, size, look=1, most=None, widest=None):
    """The whole drawing as one picture, cropped to what is drawn."""
    made = [(p["img"], int(p["x"]), int(p["y"])) for p in parts(hand, data, room, size, look, most, widest)["parts"]]
    x0, y0 = min(x for _, x, _ in made), min(y for _, _, y in made)
    out = np.zeros((max(y + i.shape[0] for i, _, y in made) - y0, max(x + i.shape[1] for i, x, _ in made) - x0), np.float32)
    for img, x, y in made:
        view = out[y - y0:y - y0 + img.shape[0], x - x0:x - x0 + img.shape[1]]
        np.maximum(view, img, out=view)
    return out


# ---- pictures of diagrams

def picture(data):
    """A picture small enough to trace and to read, always the same for the same file."""
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        if img.mode in ("RGBA", "LA", "P"):  # nothing behind the lines is paper
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        img = img.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("not a picture") from None
    k = min(TALLEST / max(img.size), 2.5 if max(img.size) < 700 else 1)
    return img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS) if abs(k - 1) > .01 else img


def places(text):
    """What the agent read in a picture: one "left,top,right,bottom words" on a line."""
    out = []
    for line in text.split("\n"):
        m = re.match(r"\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*[:|]?\s+(\S.*)", line)
        if m:
            x0, y0, x1, y1 = (float(v) for v in m.groups()[:4])
            if x1 > x0 and y1 > y0:
                out.append((x0, y0, x1, y1, m[5].strip().replace("\\n", "\n")))
    return out


def dark(img):
    """The lines of a picture, without the shade of the paper."""
    gray = np.asarray(img).min(2)  # colored lines count as dark
    low, usual, high = np.percentile(light := np.asarray(img).max(2), (.2, 50, 99.8))
    if usual < 120 and high - usual > usual - low:  # light lines on a dark screen
        gray = 255 - light
    k = max(31, min(gray.shape) // 12 | 1)
    small = cv2.resize(gray, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    back = cv2.medianBlur(cv2.dilate(small, np.ones((k // 4 * 2 + 1,) * 2, np.uint8)), min(255, k | 1))
    back = cv2.resize(back, gray.shape[::-1]).astype(np.float32)
    flat = np.clip(gray.astype(np.float32) / np.maximum(back, 40) * 255, 0, 255).astype(np.uint8)
    flat = cv2.GaussianBlur(flat, (0, 0), .7)
    if (flat < 200).mean() < .0002:
        return np.zeros(gray.shape, np.uint8)
    cut = cv2.threshold(flat, 0, 255, cv2.THRESH_OTSU)[0]
    return (flat < min(215, max(120, cut * 1.08))).astype(np.uint8)


def _thin():
    """For every way the eight neighbours of a point can look: may it go in the first and in the second half of a step."""
    out = np.zeros((2, 256), bool)
    for code in range(256):
        p = [code >> i & 1 for i in range(8)]  # clockwise from the top
        turns = sum(p[i] == 0 and p[(i + 1) % 8] == 1 for i in range(8))
        if 2 <= sum(p) <= 6 and turns == 1:
            n, e, s, w = p[0], p[2], p[4], p[6]
            out[0, code], out[1, code] = not (n and e and s or e and s and w), not (n and e and w or n and s and w)
    return out


def _spare():
    """The ways in which a point is not needed: what is around it holds together without it."""
    ring = [(0, 1), (0, 2), (1, 2), (2, 2), (2, 1), (2, 0), (1, 0), (0, 0)]  # the bits, clockwise from the top
    out = np.zeros(256, bool)
    for code in range(256):
        on = [p for i, p in enumerate(ring) if code >> i & 1]
        if len(on) < 2:
            continue
        held, more = {on[0]}, [on[0]]
        while more:
            y, x = more.pop()
            for q in on:
                if q not in held and max(abs(q[0] - y), abs(q[1] - x)) == 1:
                    held.add(q)
                    more.append(q)
        out[code] = len(held) == len(on)
    return out


THIN, SPARE = _thin(), _spare()
AROUND = np.float32([[128, 1, 2], [64, 0, 4], [32, 16, 8]])
NEXT = [(-1, 0), (0, 1), (1, 0), (0, -1), (-1, 1), (1, 1), (1, -1), (-1, -1)]


def middle(mask):
    """The middle line of everything in a mask."""
    img = np.pad(mask, 1).astype(np.uint8)
    for _ in range(80):
        before = cv2.countNonZero(img)
        for half in (0, 1):
            code = cv2.filter2D(img, cv2.CV_32F, AROUND, borderType=cv2.BORDER_CONSTANT)
            img[(img > 0) & THIN[half][code.astype(np.int32)]] = 0
        if cv2.countNonZero(img) == before:
            break
    for a, b in ((0, 0), (1, 1), (0, 1), (1, 0)):  # slanted lines are steps of two points: one is enough
        code = cv2.filter2D(img, cv2.CV_32F, AROUND, borderType=cv2.BORDER_CONSTANT).astype(np.int32)
        part = img[a::2, b::2]
        part[(part > 0) & SPARE[code[a::2, b::2]]] = 0
    return img[1:-1, 1:-1]


def lines(thin, wide):
    """Long strokes along a middle line: lists of (x, y). Where lines cross, the straightest pairs stay one stroke."""
    img = np.pad(thin, 1)
    count = cv2.filter2D(img, cv2.CV_32F, np.float32([[1, 1, 1], [1, 0, 1], [1, 1, 1]]), borderType=cv2.BORDER_CONSTANT) * img
    knots = cv2.dilate((count > 2).astype(np.uint8), np.ones((3, 3), np.uint8)) & img
    n, knot, _, mid = cv2.connectedComponentsWithStats(knots, connectivity=8)
    left = {(int(y), int(x)) for y, x in zip(*np.where((img > 0) & (knots == 0)))}

    def walk(at):
        out = [at]
        left.discard(at)
        while True:
            for dy, dx in NEXT:
                to = at[0] + dy, at[1] + dx
                if to in left:
                    left.discard(to)
                    out.append(to)
                    at = to
                    break
            else:
                return out

    def touching(p):
        return next((int(knot[p[0] + dy, p[1] + dx]) for dy, dx in NEXT if knot[p[0] + dy, p[1] + dx]), 0)
    ends = [p for p in left if sum((p[0] + dy, p[1] + dx) in left for dy, dx in NEXT) < 2]
    found = []
    for p in sorted(ends) + sorted(left):
        if p in left:
            path = walk(p)
            loop = len(path) > 8 and math.dist(path[0], path[-1]) < 2
            a, b = touching(path[0]), touching(path[-1])
            if loop and not a and not b:
                path.append(path[0])
            found.append([[(x - 1, y - 1) for y, x in path], a, b])
    # a short stub with a loose end comes from the thickness of the line
    found = [f for f in found if (f[1] and f[2]) or len(f[0]) > max(2, wide * (.6 if f[1] or f[2] else .4))]
    at = {}
    for i, f in enumerate(found):
        for side in (1, 2):
            if f[side]:
                at.setdefault(f[side], []).append((i, side))

    def way(i, side):
        p = found[i][0] if side == 1 else found[i][0][::-1]
        q = p[min(len(p) - 1, int(wide * 2.5) + 3)]
        return math.atan2(q[1] - p[0][1], q[0] - p[0][0])
    link = {}
    for k, those in at.items():
        pairs = sorted((abs(abs((way(*a) - way(*b) + math.pi) % (2 * math.pi) - math.pi) - math.pi), a, b)
                       for m, a in enumerate(those) for b in those[m + 1:])
        for off, a, b in pairs:
            if (off < .6 or len(those) == 2) and a not in link and b not in link and a[0] != b[0]:
                link[a], link[b] = b, a
    for i, f in enumerate(found):  # a stroke that ends at another one goes on straight until it touches it
        for side in (1, 2):
            if f[side] and (i, side) not in link:
                (x, y), turn, k = f[0][0 if side == 1 else -1], way(i, side) + math.pi, mid[f[side]]
                if not any(e in link for e in at[f[side]]):  # nothing goes through here, so all of them meet in the middle
                    f[0].insert(0 if side == 1 else len(f[0]), (k[0] - 1, k[1] - 1))
                    continue
                on = max(0, (k[0] - 1 - x) * math.cos(turn) + (k[1] - 1 - y) * math.sin(turn))
                f[0].insert(0 if side == 1 else len(f[0]), (x + on * math.cos(turn), y + on * math.sin(turn)))
    out, seen = [], set()
    for start in [(i, s) for i in range(len(found)) for s in (1, 2) if (i, s) not in link] + [(i, 1) for i in range(len(found))]:
        i, side = start
        if i in seen:
            continue
        path = []
        while i not in seen:
            seen.add(i)
            path += found[i][0] if side == 1 else found[i][0][::-1]
            to = link.get((i, 3 - side))
            if not to:
                break
            i, side = to
        out.append(path)
    return out


def found_shapes(ink, wide):
    """Boxes, ovals and diamonds in a picture: [(kind, x, y, w, h)] of their middle lines."""
    H, W = ink.shape
    contours, tree = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    out = []
    for c, about in zip(contours, tree[0] if tree is not None else ()):
        x, y, w, h = cv2.boundingRect(c)
        if about[3] < 0 or min(w, h) < max(10, W * .018, wide * 4) or max(w / W, h / H) > .97:
            continue
        real = np.zeros((h + 2, w + 2), np.uint8)
        round_ = cv2.convexHull(c)
        if cv2.contourArea(c) < .93 * cv2.contourArea(round_):
            continue
        cv2.drawContours(real, [round_ - [x - 1, y - 1]], -1, 1, -1)
        best = None
        for kind in SHAPES:
            ideal, a, b = np.zeros_like(real), w + 1, h + 1
            if kind == "box":
                ideal[1:-1, 1:-1] = 1
            elif kind == "oval":
                cv2.ellipse(ideal, ((a / 2, b / 2), (w, h), 0), 1, -1)
            else:
                cv2.fillPoly(ideal, [np.int32([(a / 2, 1), (a - 1, b / 2), (a / 2, b - 1), (1, b / 2)])], 1)
            same = (real & ideal).sum() / max(1, (real | ideal).sum())
            if same > .93 and (not best or same > best[0]):
                best = same, kind
        if best:
            m = wide / 2
            out.append((best[1], x - m, y - m, w + 2 * m, h + 2 * m))
    # lines between shapes also close a room, and the cells of a table share their sides: such a line belongs to one shape only
    lines_ = [outline(s, ink.shape, max(3, int(wide * 1.5))) for s in out]
    while len(out) > 1:
        total = np.sum(lines_, 0, dtype=np.int32)
        share = [float(((total > 1) & (l > 0)).sum() / max(1, l.sum())) for l in lines_]
        n = max(range(len(out)), key=lambda i: (share[i], out[i][3] * out[i][4]))
        if share[n] < .12:
            break
        del out[n], lines_[n]
    return out


def outline(shape, size, thick):
    kind, x, y, w, h = shape
    out = np.zeros(size, np.uint8)
    if kind == "box":
        cv2.rectangle(out, (round(x), round(y)), (round(x + w), round(y + h)), 1, thick)
    elif kind == "oval":
        cv2.ellipse(out, ((x + w / 2, y + h / 2), (w, h), 0), 1, thick)
    else:
        cv2.polylines(out, [np.int32(np.round([(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]))], True, 1, thick)
    return out


def together(ink):
    """The number of the thing that every point belongs to: what is joined, and small bits near each other, as in a dashed line."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    H, W = ink.shape
    small = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) < W * .028
    small[0] = False
    r = max(3, int(W * .007))
    near = cv2.dilate(small[lab].astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    _, bits = cv2.connectedComponents(near)
    return np.where(small[lab], bits + n, lab)


def without(ink, whole, x0, y0, x1, y1):
    """Take the letters out of a place. A line that only passes through it, such as the edge of a circle, stays."""
    spot = whole[y0:y1, x0:x1]
    if not spot.size:
        return
    h, w = spot.shape
    far = max(6, int(h * .5))  # a line goes on for a while outside, a letter does not
    X0, Y0 = max(0, x0 - far), max(0, y0 - far)
    n, lab, st, _ = cv2.connectedComponentsWithStats(whole[Y0:y1 + far, X0:x1 + far], connectivity=8)
    edge = np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    dots = [i for i in range(1, n) if max(st[i][2:4]) < h * .4 and x0 - X0 <= st[i][0] + st[i][2] / 2 <= x1 - X0 and i not in edge]
    if len(dots) < 40:  # the dots of a letter may be outside
        ink[Y0:y1 + far, X0:x1 + far][np.isin(lab, dots)] = 0
    out = np.isin(lab, np.unique(edge[edge > 0]))[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0]
    n, lab = cv2.connectedComponents(spot, connectivity=8)
    ring = np.concatenate([lab[0], lab[1:, -1], lab[-1, -2::-1], lab[-2:0:-1, 0]])  # once around the place
    for i in range(1, n):
        on = ring == i
        doors = int((on & ~np.roll(on, 1)).sum())
        if doors < 2 or not out[lab == i].any():
            ink[y0:y1, x0:x1][lab == i] = 0


def trace(img, words=()):
    """A picture of a diagram as a drawing of pen strokes. words: see places(); they are written instead of traced."""
    ink = dark(img)
    H, W = ink.shape
    whole = ink.copy()  # printed words may touch the shape around them
    for x0, y0, x1, y1, _ in words:
        without(ink, whole, max(0, int(x0) - 2), max(0, int(y0) - 2), int(x1) + 3, int(y1) + 3)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    small = max(4, (W + H) / 500)
    keep = np.r_[False, (np.maximum(st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT]) >= small) & (st[1:, cv2.CC_STAT_AREA] >= small)]
    ink = keep[lab].astype(np.uint8)
    if not ink.any() and not words:
        raise ValueError("no lines")
    if ink.mean() > .4:
        raise ValueError("not a drawing")
    strokes, shapes, things = [], [], None
    if ink.any():
        deep = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
        thin = middle(ink)
        wide = max(1.5, 2 * float(np.median(deep[thin > 0])))
        shapes = found_shapes(whole, wide)
        for one in shapes:
            line = outline(one, ink.shape, int(wide * 2) + 3)
            ink[line > 0] = thin[line > 0] = 0
        things = together(ink)
        # filled places, such as the tip of an arrow: their edge, and strokes of the pen across
        r = int(wide * 1.3) + 2
        full = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        if full.any():
            near = cv2.dilate(full, np.ones((3, 3), np.uint8), iterations=r + 1) & ink
            thin &= 1 - cv2.erode(near, np.ones((3, 3), np.uint8), iterations=int(wide / 2) + 1)
            for c in cv2.findContours(cv2.erode(near, np.ones((3, 3), np.uint8)), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)[0]:
                if len(c) > 6:
                    c = c[:, 0].tolist()
                    strokes.append(c + c[:1])
            count, lab, st, _ = cv2.connectedComponentsWithStats(near)
            gap = max(3, int(W / SHEET * 5))
            for i in range(1, count):
                x, y, w, h, area = st[i]
                if area > .012 * W * H:
                    continue
                one = lab[y:y + h, x:x + w] == i
                for d in range(gap // 2, w + h, gap):
                    ys = np.arange(max(0, d - w + 1), min(h, d + 1))
                    on = np.flatnonzero(one[ys, d - ys])
                    for part in np.split(on, np.flatnonzero(np.diff(on) > 1) + 1) if len(on) else ():
                        if len(part) > 3:
                            a, b = ys[part[0]], ys[part[-1]]
                            strokes.append([(x + d - a, y + a), (x + d - b, y + b)])
        strokes += lines(thin, wide)
        count, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)  # dashes and dots are too short for that
        seen = {int(v) for s in strokes for x, y in s for v in lab[max(0, int(y) - 1):int(y) + 2, max(0, int(x) - 1):int(x) + 2].flat}
        for i in range(1, count):
            x, y, w, h, _ = st[i].tolist()
            if i not in seen and max(w, h) >= small:
                strokes.append([(x, y + h / 2), (x + w - 1, y + h / 2)] if w >= h else [(x + w / 2, y), (x + w / 2, y + h - 1)])
    if len(strokes) > 5000:
        raise ValueError("not a drawing")
    pts = [p for s in strokes for p in s] + [p for _, x, y, w, h in shapes for p in ((x, y), (x + w, y + h))] + [p for x0, y0, x1, y1, _ in words for p in ((x0, y0), (x1, y1))]
    if not pts:
        raise ValueError("no lines")
    (x0, y0), (x1, y1) = np.min(pts, 0), np.max(pts, 0)
    k = SHEET / max(x1 - x0, (y1 - y0) / 1.25, 1)
    items, groups = [], {}
    for kind, x, y, w, h in shapes:
        items.append({"k": kind, "x": (x - x0) * k, "y": (y - y0) * k, "w": w * k, "h": h * k, "t": ""})
    for s in strokes:
        thing = next((int(things[int(y), int(x)]) for x, y in (s[len(s) // 2], *s) if 0 <= y < H and 0 <= x < W and things[int(y), int(x)]), 0)
        p = np.array(s, float)
        if len(p) > 8:  # the steps of the pixels go, the corners stay
            soft = p.copy()
            soft[1:-1] = (p[:-2] + p[1:-1] * 2 + p[2:]) / 4
            p = soft
        p = cv2.approxPolyDP(p.astype(np.float32).reshape(-1, 1, 2), .5, False)[:, 0]
        if len(p) > 1:
            groups.setdefault(thing, []).append([[(float(x) - x0) * k, (float(y) - y0) * k] for x, y in p])
    order = sorted(groups.values(), key=len, reverse=True)
    for n, g in enumerate(order[:300] + [[p for g in order[300:] for p in g]]):
        items += [{"k": "pen", "p": p, **({"g": n + 1} if len(g) > 1 else {})} for p in g]
    for a, b, c, d, text in sorted(words, key=lambda w: w[1]):
        a, b, w, h = (a - x0) * k, (b - y0) * k, (c - a) * k, (d - b) * k
        home = min((i for i in items if i["k"] in SHAPES and i["x"] < a + w / 2 < i["x"] + i["w"] and i["y"] < b + h / 2 < i["y"] + i["h"]
                    and w * h > .02 * i["w"] * i["h"]), key=lambda i: i["w"] * i["h"], default=None)
        high = h / (text.count("\n") + 1)
        if home and not home["t"]:
            home.update(t=text, m=high)
        elif home and b > home["last"]:
            home.update(t=home["t"] + "\n" + text, m=min(home["m"], high))
        else:
            items.append({"k": "text", "x": a, "y": b, "w": w, "h": h, "t": text})
            continue
        home["last"] = b + h * .5
    return check({"wide": 1 if (x1 - x0) * k > 700 else .8, "items": items})
