"""Write any text with the saved letter pieces."""
import difflib
import random
import re

import cv2
import numpy as np
from PIL import Image

import formula
import script as S
from reader import STRAY, bare_letters, label_marks, level, odd_ones

DPI = 300
PAGES = {"a4": (210, 297), "a5": (148, 210), "a3": (297, 420), "letter": (215.9, 279.4)}  # mm
FORMS = {(False, False): "alone", (False, True): "start", (True, True): "middle", (True, False): "end"}


DRAW = "draw"  # a sign made of plain pen strokes, because the person never wrote it
SAME_START = set("ٮڡمصطسلك")


class MissingLetters(Exception):
    def __init__(self, items):
        self.items = items
        super().__init__("not enough samples")


def linked(a, b):
    return S.joins_next(a) and S.is_arabic(b) and b != "ء"


class Hand:
    def __init__(self, pieces, spacing, seed=None):
        self.rng = random.Random(seed)
        self.noise = np.random.default_rng(self.rng.randrange(2 ** 32))
        self.pieces, self.used = [], {}
        self.spacing = spacing
        self.where, self.shapes, self.marks = {}, {}, {}
        pieces = [dict(p) for p in pieces]
        level(pieces)
        odd = {}
        for n, k in odd_ones(pieces):
            odd.setdefault(n, set()).add(k)  # still usable, but a clearer sample goes first
        self.pen = float(np.median([p["pen"] / p["unit"] for p in pieces if "pen" in p] or [.12]))
        self.blanks = False  # leave room for letters without a sample instead of stopping
        self.stand = {}      # sign without a sample -> another sign to write instead, or DRAW
        self.cuttings, self.choices, self.lost = {}, {}, {}
        for n, p in enumerate(pieces):
            p["odd"] = odd.get(n, set())
            self.add(p)
        self.marks = {k: self.usual(v) for k, v in self.marks.items()}

    @staticmethod
    def usual(stock):
        """Leave out dots and hamzas far from the usual size: they are bits of other letters."""
        if len(stock) < 5:
            return stock
        long = [max(m.shape) / u for m, u in stock]
        mid = float(np.median(long))
        return [m for m, v in zip(stock, long) if .55 * mid <= v <= 1.8 * mid] or stock

    def add(self, p):
        p = dict(p)
        ar = S.is_arabic(p["toks"][0])
        owner = label_marks(p)
        n, w = len(p["toks"]), p["ink"].shape[1]
        bare = bare_letters(p, owner)
        edges = [p["span"][0]] + list(p["cuts"]) + [p["span"][1]]
        if ar:  # mirror, so that writing always runs left to right in here
            for k in ("ink", "body"):
                p[k] = p[k][:, ::-1].copy()
            owner = owner[:, ::-1]
            p["slant"] = -p.get("slant", 0)
            owner = np.where(owner == STRAY, STRAY, np.where(owner > 0, n + 1 - owner.astype(int), 0))
            edges = [w - e for e in edges[::-1]]
            p["toks"] = p["toks"][::-1]
            bare = [n - 1 - i for i in bare]
            if isinstance(p.get("whole"), list):
                p["whole"] = [n - 1 - i for i in p["whole"]]
            p["odd"] = {n - 1 - i for i in p["odd"]}
        who = self.split_body(p["body"], edges)
        grown = cv2.dilate(who, np.ones((3, 3), np.uint8))
        whole = p.get("whole") or []  # letters with a wrong cut: good only when the whole piece is written
        p["whole"] = set(range(n) if whole is True else whole) if n > 1 else set()
        p.update(who=np.where(p["body"] > 0, who, grown), bare=set(bare), owner=owner, edges=edges, arabic=ar)
        t = p["toks"]
        p["links"] = [(linked(a, b) if ar else True) for a, b in zip(t, t[1:])]
        num = len(self.pieces)
        self.pieces.append(p)
        for i, tok in enumerate(t):
            into, out = i > 0 and p["links"][i - 1], i < n - 1 and p["links"][i]
            if not p["body"][:, edges[i]:edges[i + 1]].any():
                continue
            self.where.setdefault(tok, []).append((num, i, into, out))
            if ar and i not in p["bare"] and i not in p["whole"]:
                self.shapes.setdefault((S.body(tok, out), into, out), []).append((num, i))
            if tok in S.MARKS and i not in p["whole"] and (owner == i + 1).any():
                self.keep_mark(p, i, S.MARKS[tok])

    @staticmethod
    def split_body(body, edges):
        """Give every body pixel to a letter. A tail that swings under its neighbour stays with its own letter."""
        n = len(edges) - 1
        who = np.zeros(body.shape, np.uint8)
        for i in range(n):
            a, b = edges[i], edges[i + 1]
            part = body[:, a:b].copy()
            count, lab, st, _ = cv2.connectedComponentsWithStats(part, connectivity=8)
            main = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA])) if count > 1 else 0
            for c in range(1, count):
                x, w = st[c, cv2.CC_STAT_LEFT], st[c, cv2.CC_STAT_WIDTH]
                to = i
                if c != main and i < n - 1 and x + w >= b - a:
                    to = i + 1
                elif c != main and i > 0 and x == 0:
                    to = i - 1
                who[:, a:b][lab == c] = to + 1
        return who

    def keep_mark(self, p, i, how):
        ys, xs = np.where(p["owner"] == i + 1)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        img = np.where(p["owner"][y0:y1, x0:x1] == i + 1, p["ink"][y0:y1, x0:x1], 0)
        self.marks.setdefault(how[2], []).append((img, p["unit"]))

    # ---- choosing samples

    def options(self, toks, links, i):
        """Every way to write some letters starting at i: (end, piece, first letter, donor token, cost)."""
        key = tuple(toks), tuple(links), i
        if key not in self.choices:
            found = [(DRAW,)] if self.stand.get(toks[i]) == DRAW else self.find(toks, links, i, bool(i and links[i - 1]))
            self.choices[key] = [
                (i + 1, DRAW, 0, toks[i], 0) if o[0] == DRAW else
                o[:4] + (o[4] + 3 * sum(o[2] + q in self.pieces[o[1]]["odd"] for q in range(o[0] - i)),) for o in found]
        return self.choices[key]

    def find(self, toks, links, i, prev_link):
        n, tok, out = len(toks), toks[i], []
        for num, a, into, leaves in self.where.get(tok, []):
            p = self.pieces[num]
            size, whole = len(p["toks"]), False
            if (p["arabic"] and into != prev_link) or (a and a in p["whole"]):
                continue
            if a in p["bare"] and a not in p["whole"]:  # its dots are lost, so lend it some from another letter
                here = i < n - 1 and links[i]
                if (not p["arabic"] or leaves == here) and self.donors(S.MARKS[tok][2]):
                    out.append((i + 1, num, a, tok, 1.5))
                continue
            k = 0
            while True:
                whole |= a + k in p["whole"]
                if whole and a:
                    break
                last_out = a + k < size - 1 and p["links"][a + k]
                want_out = i + k < n - 1 and links[i + k]
                if (not p["arabic"] or last_out == want_out) and (not whole or k == size - 1):
                    out.append((i + k + 1, num, a, None, 0))
                k += 1
                if i + k >= n or a + k >= size or p["toks"][a + k] != toks[i + k] \
                        or (a + k in p["bare"] and a + k not in p["whole"]):
                    break
                if p["arabic"] and p["links"][a + k - 1] != links[i + k - 1]:
                    break
        if S.is_arabic(tok):
            nxt = i < n - 1 and links[i]
            need = S.MARKS.get(tok)
            own = {o[1:3] for o in out if o[3] is None and o[4] == 0}
            if len(own) < 3 and (not need or self.donors(need[2])):  # enough real samples are better than borrowed dots
                shape = S.body(tok, nxt)
                for num, a in self.shapes.get((shape, prev_link, nxt), []):
                    if self.pieces[num]["toks"][a] != tok:
                        out.append((i + 1, num, a, tok, 1.5))
                if nxt and shape in SAME_START:  # these look alike at the start and in the middle of a word
                    for num, a in self.shapes.get((shape, not prev_link, nxt), []):
                        out.append((i + 1, num, a, tok if self.pieces[num]["toks"][a] != tok else None, 2.6))
            if not out:
                usable = [w for w in self.where.get(tok, []) if w[1] not in self.pieces[w[0]]["whole"]]
                out = [(i + 1, num, a, None, 4) for num, a, _, o in usable if o == nxt] or \
                      [(i + 1, num, a, tok, 4.5) for num, a in self.shapes.get((S.body(tok, nxt), not prev_link, nxt), [])
                       if not need or self.donors(need[2])] or \
                      [(i + 1, num, a, None, 5) for num, a, _, o in usable]
        return out

    def donors(self, count):
        if count in (2, 3):
            return self.marks.get(count) or self.marks.get(1)
        return self.marks.get(count)

    def choose(self, toks, links):
        n = len(toks)
        best = [(0, None, None)] + [None] * n  # cost, step, height where its last stroke was cut
        used, rnd = self.used, self.rng.random
        # joined Arabic reads best in long stretches the person really wrote
        step = 1.8 if S.is_arabic(toks[0]) else 1
        for i in range(n):
            if best[i] is None:
                continue
            cost, _, height = best[i]
            joined = i and links[i - 1] and height is not None
            for end, num, a, donor, extra in self.options(toks, links, i) or [(i + 1, None, 0, None, 50)]:
                c, out = cost + step + extra + .7 * rnd(), None
                if num is not None and num != DRAW:
                    c += 1.2 * sum([used.get((num, q), 0) for q in range(a, a + end - i)]) / (end - i)
                    if best[end] and c >= best[end][0]:
                        continue
                    if links[i - 1:i] == [True] or links[end - 1:end] == [True]:
                        cut = self.cutting(num, a, end - i)
                        out = cut["out"]
                        if joined:  # strokes that meet at different heights look broken
                            c += 2.5 * max(0, abs(cut["in"] - height) - .12)
                if best[end] is None or c < best[end][0]:
                    best[end] = (c, (i, end, num, a, donor), out)
        path, at = [], n
        while at:
            path.append(best[at][1])
            at = path[-1][0]
        path.reverse()
        bad = [i for i, _, num, _, _ in path if num is None]
        if not bad:
            for k in self.used:
                self.used[k] *= .985
            for i, end, num, a, _ in path:
                for q in range(end - i if num != DRAW else 0):
                    self.used[num, a + q] = self.used.get((num, a + q), 0) + 1
        return path, bad

    # ---- drawing

    def cutting(self, num, a, count):
        """Some letters of a piece without their neighbours, and the heights where their strokes were cut."""
        key = num, a, count
        if key in self.cuttings:
            return self.cuttings[key]
        p = self.pieces[num]
        c0, c1, base = p["edges"][a], p["edges"][a + count], p["base"]
        near_mark = cv2.dilate((p["owner"] > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        mine = (p["who"] > a) & (p["who"] <= a + count) & (~near_mark | (p["body"] > 0))
        bare = np.where(mine, p["ink"], 0).astype(np.float32)

        def edge(x):  # height of the stroke where it was cut, without any dots
            col = bare[:, max(0, x - 2):x + 2].sum(1)
            return float((col * np.arange(len(col))).sum() / col.sum()) - base if col.sum() > .2 else 0.0
        own = np.isin(p["owner"], range(a + 1, a + count + 1)).astype(np.uint8)
        own = cv2.dilate(own, np.ones((3, 3), np.uint8)) > 0
        full = np.maximum(bare, np.where(own, p["ink"], 0) * (cv2.dilate(p["body"], np.ones((2, 2), np.uint8)) == 0))
        ys, xs = np.where(full > .02)
        if len(ys):
            y0, y1, x0, x1 = max(0, ys.min() - 1), ys.max() + 2, max(0, xs.min() - 1), xs.max() + 2
        else:
            y0, y1, x0, x1 = 0, 2, c0, c0 + 2
        self.cuttings[key] = got = {
            "in": edge(c0 + 1) / p["unit"], "out": edge(c1 - 1) / p["unit"], "base": base - y0, "c0": c0 - x0, "c1": c1 - x0,
            "bare": bare[y0:y1, x0:x1].copy(), "full": full[y0:y1, x0:x1].astype(np.float32)}
        got["seen"] = np.flatnonzero(got["full"].max(0) > .3)
        return got

    def draw(self, num, a, count, donor, size, join_y):
        """One sample, scaled and slightly bent. Returns image, baseline row, body start, body end, exit height."""
        p, cut = self.pieces[num], self.cutting(num, a, count)
        img, base, c0, c1 = cut["full"], cut["base"], cut["c0"], cut["c1"]
        if donor in S.MARKS:
            img, base, shift = self.dress(self.stroked(cut, p, donor), base, p, c0, c1, S.MARKS[donor], cut["bare"], .22 if donor == "ز" else .5)
            c0, c1 = c0 + shift, c1 + shift
        elif donor is not None:
            img = self.stroked(cut, p, donor)
        seen = cut["seen"] if img is cut["full"] else np.flatnonzero(img.max(0) > .3)
        r = self.rng
        k = size / p["unit"] * r.uniform(.96, 1.04)

        drop = 0 if join_y is None else float(np.clip(join_y - cut["in"] * p["unit"] * k, -size * .5, size * .5))
        slant = p.get("slant", 0)
        pad = int(size * .2 + abs(drop) + (abs(slant) + .04) * max(img.shape[0], abs(base)) * k) + 4
        W, H = int(img.shape[1] * k) + 2 * pad, int(img.shape[0] * k) + 2 * pad
        # where every pixel comes from, worked out for a coarse grid only, because it changes slowly
        w, h = W // 6 + 2, H // 6 + 2
        X = ((np.arange(w, dtype=np.float32) + .5) * W / w - .5)[None]
        Y = ((np.arange(h, dtype=np.float32) + .5) * H / h - .5)[:, None]
        t = np.clip((X - pad - c0 * k) / max((c1 - c0) * k, 1), 0, 1)
        calm = np.sin(np.pi * t)  # no bending where letters meet
        wob = cv2.resize(self.noise.normal(0, size * .025, (4, 5, 2)), (w, h), interpolation=cv2.INTER_CUBIC) * calm[..., None]
        lean = r.uniform(-.035, .035)
        dy = drop * (1 - t) + wob[..., 0]
        dx = wob[..., 1] + (lean * calm + slant) * (base * k + pad - Y)
        way = cv2.resize(np.dstack([(X - pad - dx) / k, (Y - pad - dy) / k]).astype(np.float32), (W, H))
        src = cv2.GaussianBlur(img, (0, 0), .45 / k) if k < .8 else img
        out = cv2.remap(src, way, None, cv2.INTER_LINEAR)
        s0 = c0 if a or not len(seen) else min(c0, seen[0])
        seen = np.flatnonzero(cv2.reduce(out, 0, cv2.REDUCE_MAX)[0] > .02)
        x0 = int(seen[0]) if len(seen) else 0
        out = out[:, x0:int(seen[-1]) + 1 if len(seen) else None]
        return out, base * k + pad, s0 * k + pad - x0, c1 * k + pad - x0, cut["out"] * p["unit"] * k

    @staticmethod
    def stroked(cut, p, tok):
        """A letter without its dots. The upright of ط and ظ is often a stroke of its own, so that one stays."""
        if tok not in "طظ":
            return cut["bare"]
        extra = np.where(cut["bare"] > .02, 0, cut["full"])
        n, lab, st, _ = cv2.connectedComponentsWithStats((extra > .02).astype(np.uint8))
        keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_HEIGHT] > .55 * p["unit"]]
        return np.where(np.isin(lab, keep), cut["full"], cut["bare"]) if keep else cut["bare"]

    def dress(self, img, base, p, c0, c1, how, body, at):
        """Put borrowed dots on a letter that has the right shape but other dots. body: the letter without any stroke.
        at: how far along the letter they go; over the curve of ز they would make it a ن."""
        _, side, count = how
        stock = self.marks.get(count)
        if stock:
            m, u = self.rng.choice(stock)
        else:
            dots = [self.rng.choice(self.marks[1]) for _ in range(count)]
            u = dots[0][1]
            d = max(max(x.shape) for x, _ in dots) + max(1, int(u * .08))
            m = np.zeros((d * (count - 1), d * 2), np.float32)
            for (x, _), (r, c) in zip(dots, [(count - 2, 0), (count - 2, d), (0, d // 2)]):
                r = r * d if r else 0
                m[r:r + x.shape[0], c:c + x.shape[1]] = x[:m.shape[0] - r, :m.shape[1] - c]
        f = p["unit"] / u
        m = cv2.resize(m.astype(np.float32), (max(2, round(m.shape[1] * f)), max(2, round(m.shape[0] * f))))
        g = int(p["unit"] * 1.6)
        img, body = np.pad(img, g), np.pad(body, g)
        h, w = m.shape
        cx = int(c0 + (c1 - c0) * at + g + self.rng.uniform(-.05, .05) * p["unit"])
        rows = np.where((body[:, max(0, cx - w // 2):cx + w // 2 + 1] > .3).any(1))[0]
        if not len(rows):
            rows = np.array([int(base + g)])
        away = int(p["unit"] * self.rng.uniform(.16, .3))
        y = rows[0] - away - h if side == "above" else rows[-1] + away
        y, x = int(np.clip(y, 0, img.shape[0] - h)), int(np.clip(cx - w // 2, 0, img.shape[1] - w))
        img[y:y + h, x:x + w] = np.maximum(img[y:y + h, x:x + w], m)
        return img, base + g, g

    def gap(self, key, low, high, usual):
        v = self.spacing.get(key) or []
        if len(v) < 5:
            return usual + self.rng.uniform(-.06, .06)
        a, b = np.percentile(v, [25, 75])
        return float(np.clip(self.rng.uniform(a, b), low, high))

    def split(self, arabic, text):
        """The signs to write, with the chosen signs in place of missing ones, and which of them are joined."""
        toks = S.tokens(text) if arabic else list(text)
        toks = [t if self.stand.get(t, DRAW) == DRAW else self.stand[t] for t in toks]
        return toks, [linked(a, b) if arabic else None for a, b in zip(toks, toks[1:])]

    def run(self, arabic, text, size):
        """Draw one Arabic or non-Arabic run. Returns image and baseline row."""
        toks, links = self.split(arabic, text)
        path, bad = self.choose(toks, links)
        if bad and not self.blanks:
            raise MissingLetters([(toks[i], FORMS[bool(i and links[i - 1]), bool(i < len(toks) - 1 and links[i])]
                                   if arabic else "") for i in bad])
        up, H = int(size * 5), int(size * 9)
        canvas = np.zeros((H, int(size * (3 * len(toks) + 8))), np.float32)
        ends = np.full(H, -1e6)
        pen, y_out, prev_cut = size * 3.0, None, False
        for i, end, num, a, donor in path:
            if num is None:
                pen, y_out, prev_cut = pen + size * 1.2, None, False
                continue
            if num == DRAW:
                cut_in = cut_out = join = False
                img, base = formula.sketch(self, toks[i], size)
                s0, s1, y_next = 0, img.shape[1], None
            else:
                p = self.pieces[num]
                cut_in, last = a > 0 and p["links"][a - 1], a + end - i
                cut_out = last < len(p["toks"]) and p["links"][last - 1]
                join = i > 0 and y_out is not None and (links[i - 1] if arabic else (cut_in and prev_cut))
                img, base, s0, s1, y_next = self.draw(num, a, end - i, donor, size, y_out if join else None)
            top = up - int(round(base))
            img = img[max(0, -top):][:H - max(top, 0)]
            top = max(top, 0)
            ink = img > .3
            first = np.where(ink.any(1), ink.argmax(1), 1e6)
            if join:
                x = pen - s0 - max(1, size * .03)
            elif i == 0:
                x = pen - s0
            else:
                x = pen + self.gap("arabic" if arabic else "latin", -.3 if arabic else .02, .4, .14) * size - s0
                near = ends[top:top + len(img)].copy()
                r = max(1, int(size * .06))
                near = cv2.dilate(near.astype(np.float32).reshape(-1, 1), np.ones((2 * r + 1, 1), np.uint8)).ravel()
                x += max(0, size * .1 - float((x + first - near).min()))
            x = max(0, int(round(x)))
            w = min(img.shape[1], canvas.shape[1] - x)
            view = canvas[top:top + len(img), x:x + w]
            np.maximum(view, img[:, :w], out=view)
            last = np.where(ink.any(1), x + img.shape[1] - 1 - ink[:, ::-1].argmax(1), -1e6)
            ends[top:top + len(img)] = np.maximum(ends[top:top + len(img)], last)
            pen, y_out, prev_cut = x + s1, y_next, cut_out
        cols = np.where((canvas > .1).any(0))[0]
        if bad:  # keep the empty room at the ends
            cols = np.append(cols, [int(size * 3), int(pen)])
        canvas = canvas[:, cols.min():cols.max() + 1]
        return (canvas[:, ::-1] if arabic else canvas), up

    def parts(self, atoms, size):
        """Draw every part of one word: [(image, baseline row)]."""
        out, bad = [], []
        for _, arabic, run in atoms:
            try:
                out.append(formula.draw(self, run, size) if arabic == "formula" else self.run(arabic, run, size))
            except MissingLetters as e:
                bad += e.items
        if bad:
            raise MissingLetters(bad)
        return out

    def can(self, sign):
        return sign in self.where or sign in self.stand

    def replace(self, stand):
        """Choose what is written for signs without a sample."""
        if stand != self.stand:
            self.stand, self.choices, self.lost = dict(stand), {}, {}

    def missing(self, text):
        out = set()
        rng, noise = self.rng.getstate(), dict(self.used)
        for line in S.loose(S.clean(text)):
            for _, arabic, run in [x for w in S.split_words(line, True)[0] for x in w] if line.strip() else []:
                runs = [(arabic, run)]
                if arabic == "formula":
                    # simple strokes are drawn, and some signs are built from others
                    runs = [(a, formula.MADE[r][0] if r in formula.MADE and not self.can(r) else r)
                            for a, r in formula.leaves(formula.parse(run)) if r in self.where or r in self.stand or r not in formula.DRAWN]
                for ar, part in runs:
                    if (ar, part) not in self.lost:
                        toks, links = self.split(ar, part)
                        self.lost[ar, part] = {toks[i] for i in self.choose(toks, links)[1]}
                    out |= self.lost[ar, part]
        self.rng.setstate(rng)
        self.used = noise
        return sorted(out)


def join(parts, size):
    """Put the parts of a word side by side. Returns the image without empty rows, and its baseline row."""
    up = max(b for _, b in parts)
    H = up + max(i.shape[0] - b for i, b in parts)
    row = []
    for img, base in parts:
        if row:
            row.append(np.zeros((H, max(1, int(size * .16))), np.float32))
        row.append(np.pad(img, ((up - base, H - up + base - img.shape[0]), (0, 0))))
    img, base = np.hstack(row), up
    ys = np.where((img > .02).any(1))[0]
    if not len(ys):
        return np.zeros((2, img.shape[1]), np.float32), 1
    return img[ys[0]:ys[-1] + 1].copy(), base - int(ys[0])


def paper(kind, W, H, gap, top, bottom):
    img = np.full((H, W, 3), 255, np.float32)
    if kind in ("lined", "grid"):
        for y in np.arange(top, H - bottom + 1, gap):
            img[int(y):int(y) + 2] = (178, 200, 224)
    if kind == "grid":
        for x in np.arange(gap / 2, W, gap):
            img[:, int(x):int(x) + 2] = (205, 219, 234)
    return img


class Layout:
    """A text placed on pages. Every word is a picture of its own, so it can be moved, recolored or drawn again."""

    def __init__(self, hand, text, kind="white", page="a4", spacing_mm=None, size_mm=None, margin_mm=None,
                 align="auto", old=None, blanks=False, fresh=False, tell=lambda what, done, total: None):
        """old: the layout before a change, so that only changed words are drawn. fresh: draw all of them anyway.
        tell is called with what happens now, how much is done and how much there is."""
        text = S.clean(text).rstrip()
        if not text.strip():
            raise ValueError("the text is empty")
        tell("check", 0, 0)
        lost = hand.missing(text)
        if lost and not blanks:
            raise MissingLetters(lost)
        self.lost, hand.blanks = lost, blanks
        mm = DPI / 25.4
        self.hand, self.kind = hand, kind
        self.W, self.H = (int(v * mm) for v in PAGES[page])
        W, H = self.W, self.H
        self.gap = gap = (spacing_mm or (5 if kind == "grid" else 9)) * mm
        step = gap * (2 if kind == "grid" and not spacing_mm else 1)
        self.size = size = (size_mm * mm) if size_mm else step * .27
        self.margin = margin = margin_mm * mm if margin_mm else W * .086
        self.top, self.bottom = 25 * mm, 18 * mm
        room = W - 2 * margin
        r = hand.rng

        blocks, flat = [], []  # a line is (text, words, gaps, number of its first word); a table is a list of rows of lines

        def take(line):
            words, gaps = S.split_words(line, True) if line.strip() else ([], [])
            flat.extend(words)
            return line, words, gaps, len(flat) - len(words)
        at, sides = [], []
        for b in S.blocks(text, at):
            new = isinstance(b, str) and S.NEW_PAGE.fullmatch(b)
            side, b = S.side_of(b) if isinstance(b, str) else (None, b)
            sides.append(side)
            blocks.append(None if new else take(b) if isinstance(b, str) else [[take(c) for c in r] for r in b])
        lines = text.split("\n")
        self.lines = {}  # row on the page -> (line of the text, its first word there, whether it can go up)
        self.was = {}  # word number -> its number in the old layout, for the words that did not change
        if old and old.hand is hand:
            m = difflib.SequenceMatcher(None, [str(w) for w in old.flat], [str(w) for w in flat], autojunk=False)
            self.was = {b + i: a + i for a, b, n in m.get_matching_blocks() for i in range(n)}
        self.flat = flat
        self.room, self.stand = room, dict(hand.stand)
        same = set()  # words that stay as they are
        if self.was and not fresh and old.size == size and old.room == room:
            other = {k for k in {**old.stand, **self.stand} if old.stand.get(k) != self.stand.get(k)}
            same = {n for n in self.was if not any(c in part for _, _, part in flat[n] for c in other)}
        self.same, self.drawn, todo, made = same, [], len(flat) - len(same), 0
        for n, w in enumerate(flat):
            if n in same:
                self.drawn.append(old.drawn[self.was[n]])
                continue
            self.drawn.append(self.fit(hand.parts(w, size), room))
            made += 1
            tell("draw", made, todo)
        tell("place", 0, 0)

        # The same text always gets the same lines: a change further down does not move what is above it.
        self.seed = old.seed if old and old.hand is hand and not fresh else r.getrandbits(32)
        after = r.getstate()

        def tall(at, k, up=.62, down=.34):
            """Free lines a formula needs above and below its own."""
            if not any(kind == "formula" for _, kind, _ in flat[at + k]):
                return 0, 0
            img, base = join(self.drawn[at + k], size)
            return (max(0, int(np.ceil((v - step * f) / step - .05))) for v, f in ((base, up), (img.shape[0] - base, down)))

        def width(at, words, k):
            return sum(i.shape[1] for i, _ in self.drawn[at + k]) + (len(words[k]) - 1) * int(size * .16)

        def wrap(item, room, **roof):
            """Break a line into rows: [(first word, the space before each word, free lines above, free lines below)]."""
            _, words, _, at = item
            r.seed(f"{self.seed} {at}")
            out, cur, used, start = [], [], 0.0, 0
            for k in range(len(words)):
                wide, space = min(room, width(at, words, k)), hand.gap("word", .8, 1.8, 1.1) * size
                if cur and used + space + wide > room:
                    out.append((start, cur))
                    cur, used, start = [], 0.0, k
                used += wide + (space if cur else 0)
                cur.append(space)
            out.append((start, cur))
            free = [[tuple(tall(at, start + k, **roof)) for k in range(len(cur))] for start, cur in out]
            return [(*o, *(max([v[q] for v in f] + [0]) for q in (0, 1))) for o, f in zip(out, free)]

        per = max(1, int((H - self.top - self.bottom) // step) + 1)
        self.words, self.tight = {}, {}  # tight: word number -> the width of its cell, for words wider than that

        def write(item, start, spaces, here, side, left, right, row, table=None):
            """Put one row of words between left and right. side is "left", "right" or "middle"."""
            line, words, gaps, at = item
            chunks = [[]]  # parts of one word that sit together; None is a space
            for spot in S.visual(words[start:start + len(spaces)], gaps, start):
                if spot is None:
                    chunks += [None, []]
                elif chunks[-1] and chunks[-1][-1][0] != spot[0]:
                    chunks.append([spot])
                else:
                    chunks[-1].append(spot)
            made, spare, count = [], iter(spaces[1:]), {}
            for c in [c for c in chunks if c is None or c]:
                if c is None:
                    made.append(next(spare))
                    continue
                if made and not isinstance(made[-1], float):
                    made.append(size * .16)
                w = c[0][0]
                parts = self.drawn[at + w]
                if width(at, words, w) > right - left:
                    self.tight[at + w] = right - left
                    parts = self.fit(parts, right - left)
                img, base = join([parts[k] for _, k in c], size)
                count[w] = count.get(w, 0) + 1
                text_ = "".join(words[w][k][2] for _, k in sorted(c))
                made.append((f"{at + w}.{count[w]}", at + w, [k for _, k in c], text_, img, base))
            total = sum(m if isinstance(m, float) else m[4].shape[1] for m in made)
            indent = 0 if table is not None else r.uniform(0, 1) * min(size * .5, max(right - left - total, 0))
            x = (left + right - total) / 2 if side == "middle" else right - total - indent if side == "right" else left + indent
            tilt = r.uniform(-1, 1) * (.0012 if kind != "white" else .004)
            y0 = self.top + here % per * step - size * (.06 if kind != "white" else 0)
            lift = 0.0
            for m in made:
                if isinstance(m, float):
                    x += m
                    continue
                i, word, ks, text_, img, base = m
                lift = lift * .6 + r.gauss(0, size * .03)
                self.words[i] = dict(id=i, word=word, parts=ks, text=text_, img=img, base=base, page=int(here // per), row=row,
                                     table=table, rtl=S.goes_left(line), x=int(round(x)),
                                     y=int(round(y0 + tilt * (x - left) + lift)) - base)
                x += img.shape[1]

        def rule(table, page, x0, y0, x1, y1):
            """One line of a table, drawn along a ruler with the person's pen."""
            pen = formula.Writer(hand, False)
            pen.k = size
            over = size * .12
            a, b = r.uniform(0, over), r.uniform(0, over)
            ends = [(x0 - a, y0), (x1 + b, y1)] if y1 - y0 < x1 - x0 else [(x0, y0 - a), (x1, y1 + b)]
            img, x, y = pen.stroke([(px + r.uniform(-1, 1) * size * .05, py + r.uniform(-1, 1) * size * .05)
                                    for px, py in ends]).items[0]
            i = f"t{table}.{sum(w['table'] == table and w['word'] is None for w in self.words.values()) + 1}"
            self.words[i] = dict(id=i, word=None, parts=[], text="", img=img, base=0, page=page, row=f"t{table}", table=table,
                                 rtl=False, x=int(round(x)), y=int(round(y)))

        def grid(rows, n, table):
            """Write a table under line n. Returns the last line it uses."""
            pad = size * .6
            sides = [S.is_rtl(w) for row in rows for c in row for w in [S.hold(c[0])[0]] if any(ch.isalpha() for ch in w)]
            rtl = bool(sides) and 2 * sum(sides) >= len(sides)  # the first column of a mostly Arabic table is on the right
            cols = list(zip(*rows))
            most, least = [], []  # width of every column without breaking lines, and with a break after every word
            for col in cols:
                one = [[width(at, words, k) for k in range(len(words))] for _, words, _, at in col]
                most.append(max(sum(w) + 1.6 * size * max(0, len(w) - 1) for w in one) + 2 * pad + size * .3)
                least.append(min(max([size] + [v for w in one for v in w]) + 2 * pad + size * .3, room / 2))
            if sum(most) <= room:
                k = max(1, min(1.5, .7 * room / sum(most)))
                wide = [w * k for w in most]
            elif sum(least) < room:
                wide, left, todo = [0] * len(most), room, len(most)
                for c in sorted(range(len(most)), key=lambda c: most[c]):  # narrow columns stay on one line
                    others = sum(least[d] for d in range(len(most)) if not wide[d] and d != c)
                    wide[c] = min(most[c], max(least[c], min(left / todo, left - others)))
                    left, todo = left - wide[c], todo - 1
            else:
                wide = [w * room / sum(least) for w in least]
            edge = np.cumsum([(W - sum(wide)) / 2] + (wide[::-1] if rtl else wide))
            spans = list(zip(edge, edge[1:]))[::-1 if rtl else 1]
            low = step * .34  # a border runs this far below the line the letters stand on
            begin, page = None, None
            made = [[wrap(c, b - a - 2 * pad, up=.6, down=.2) for c, (a, b) in zip(row, spans)] for row in rows]
            highs = [max(sum(1 + f[2] + f[3] for f in fold) for fold in folds) for folds in made]
            if sum(highs) <= per < (n + 1) % per + sum(highs):  # a table that fits on one page is not split
                n += per - (n + 1) % per

            def close(last):
                for x in edge:
                    rule(table, page, x, self.top + begin % per * step - step + low, x, self.top + last % per * step + low)
            for q, (row, folds, high) in enumerate(zip(rows, made, highs)):
                over = (n + 1) % per + high > per and (n + 1) % per
                if begin is not None and (over or (n + 1) // per != page):  # the table goes on on the next page
                    close(n)
                    begin = None
                if over:
                    n += per - (n + 1) % per
                if begin is None:
                    begin, page = n + 1, (n + 1) // per
                    y = self.top + begin % per * step - step + low
                    rule(table, page, edge[0], y, edge[-1], y)
                for c, (item, fold, (a, b)) in enumerate(zip(row, folds, spans)):
                    spare = high - sum(1 + f[2] + f[3] for f in fold)  # short cells sit in the middle of a high row
                    here = n + (spare / 2 if kind == "white" else spare // 2)
                    for start, spaces, above, below in fold:
                        here += 1 + above
                        if spaces:
                            side = "middle" if len(fold) == 1 else "right" if S.goes_left(item[0]) else "left"
                            write(item, start, spaces, here, side, a + pad, b - pad, f"t{table}.{q}.{c}", table)
                        here += below
                n += high
                y = self.top + n % per * step + low
                rule(table, page, edge[0], y, edge[-1], y)
            close(n)
            return n

        n, tables = -1, 0
        for block, at, own in zip(blocks, at, sides):
            up = at > 0 and (not lines[at - 1].strip() or bool(S.NEW_PAGE.fullmatch(lines[at - 1])))
            if block is None:
                n += -(n + 1) % per
                continue
            if isinstance(block, list):
                self.lines[f"t{tables}"] = at, 0, up
                n, tables = grid(block, n, tables), tables + 1
                continue
            line = block[0]
            rtl = S.goes_left(line)
            side = own or ("middle" if re.fullmatch(r"\s*(\$\$.+\$\$|\\\[.+\\\])\s*", line)
                    else align if align != "auto" else "right" if rtl else "left")
            for start, spaces, above, below in wrap(block, room):
                n += 1 + above
                if above + below and n % per + below >= per:  # a tall formula does not hang over the edge
                    n += per - n % per + above
                if spaces:
                    self.lines[n] = at, start, up and not start
                    write(block, start, spaces, n, side, margin, W - margin, n)
                n += below
        self.pages = max(0, n) // per + 1
        r.setstate(after)

    @staticmethod
    def fit(parts, room):
        k = room / max(1, sum(i.shape[1] for i, _ in parts) * 1.05)
        if k >= 1:
            return parts
        return [(cv2.resize(i, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), int(b * k)) for i, b in parts]

    def again(self, i):
        """Draw one word with other letter shapes, in the same place."""
        w = self.words[i]
        if w["word"] is None:  # a line of a table
            return w
        new = self.fit(self.hand.parts(self.flat[w["word"]], self.size), self.room)
        self.drawn[w["word"]] = new
        new = self.fit(new, self.tight.get(w["word"], self.room))
        img, base = join([new[k] for k in w["parts"]], self.size)
        if w["rtl"]:
            w["x"] += w["img"].shape[1] - img.shape[1]
        w.update(y=w["y"] + w["base"] - base, img=img, base=base)
        return w

    def render(self, color=(24, 42, 120), changes=None, tell=lambda what, done, total: None):
        """Page pictures. changes: {word id: (moved right, moved down, color or None, pages further)} in pixels."""
        W, H, pages, changes = self.W, self.H, [], changes or {}
        for n in range(self.pages):
            page = paper(self.kind, W, H, self.gap, self.top, self.bottom)
            flow = cv2.resize(self.hand.noise.uniform(.84, 1, (H // 60, W // 60)).astype(np.float32), (W, H),
                              interpolation=cv2.INTER_CUBIC)
            tell("page", n, self.pages)
            for i, w in self.words.items():
                dx, dy, own, far = (*changes.get(i, (0, 0, None)), 0)[:4]
                if w["page"] + far != n:
                    continue
                x, y, img = w["x"] + int(round(dx)), w["y"] + int(round(dy)), w["img"]
                a, b = max(0, -y), max(0, -x)
                img = img[a:max(a, H - y), b:max(b, W - x)]
                if not img.size:
                    continue
                spot = np.s_[y + a:y + a + img.shape[0], x + b:x + b + img.shape[1]]
                alpha = (np.clip(img * 1.12, 0, 1) * flow[spot])[..., None]
                page[spot] = page[spot] * (1 - alpha) + np.array(own or color, np.float32) * alpha
            pages.append(Image.fromarray(np.clip(page, 0, 255).astype(np.uint8)))
        return pages


def save(pages, out):
    pages[0].save(out, "PDF", resolution=DPI, save_all=True, append_images=pages[1:], quality=93,
                  creator="Unhand", producer="Unhand")


def write(hand, text, out, kind="white", color=(24, 42, 120), spacing_mm=None, size_mm=None, margin_mm=None,
          align="auto", page="a4"):
    pages = Layout(hand, text, kind, page, spacing_mm, size_mm, margin_mm, align).render(color)
    save(pages, out)
    return pages
