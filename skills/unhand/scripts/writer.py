"""Write any text with the saved letter pieces."""
import contextlib
import difflib
import functools
import random
import re
import zlib

import cv2
import numpy as np
from PIL import Image

import drawing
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
        self.start(seed)
        self.pieces, self.used = [], {}
        self.spacing = spacing
        self.where, self.shapes, self.marks = {}, {}, {}
        pieces = [dict(p) for p in pieces]
        level(pieces)
        odd = {}
        for n, k in odd_ones(pieces):
            odd.setdefault(n, set()).add(k)  # still usable, but a clearer sample goes first
        self.pen = float(np.median([p["pen"] / p["unit"] for p in pieces if "pen" in p] or [.12]))
        self.steady, self.typed = None, (None, None)  # see steadily()
        self.blanks = False  # leave room for letters without a sample instead of stopping
        self.stand = {}      # sign without a sample -> another sign to write instead, or DRAW
        self.cuttings, self.choices, self.lost, self.usual_gap = {}, {}, {}, {}
        for n, p in enumerate(pieces):
            p["odd"] = odd.get(n, set())
            self.add(p)
        self.marks = {k: self.usual(v) for k, v in self.marks.items()}

    def start(self, seed=None):
        self.rng = random.Random(seed)
        self.noise = np.random.default_rng(self.rng.randrange(2 ** 32))

    # a copy on the disk is smaller with whole numbers
    def __getstate__(self):
        pieces = [dict(p, ink=np.round(p["ink"] * 255).astype(np.uint8)) for p in self.pieces]
        return dict(self.__dict__, pieces=pieces, used={}, cuttings={}, choices={}, lost={}, usual_gap={}, stand={}, steady=None, sketches={}, sketched=0,
                    typed=(None, None), blanks=False, rng=None, noise=None)

    def __setstate__(self, state):
        self.__dict__.update(state)
        for p in self.pieces:
            p["ink"] = p["ink"].astype(np.float32) / 255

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

    @contextlib.contextmanager
    def steadily(self, seed):
        """While a word is typed, the letters that are already there should not change with every key: the same seed gives
        the same letter shapes, whatever comes after them."""
        if seed is None:
            yield
            return
        if self.typed[0] != seed:
            self.typed = seed, dict(self.used)
        self.used = dict(self.typed[1])
        before = self.rng.getstate(), self.noise
        self.steady = seed
        try:
            yield
        finally:
            self.steady = None
            self.rng.setstate(before[0])
            self.noise = before[1]

    def choose(self, toks, links):
        n = len(toks)
        best = [(0, None, None)] + [None] * n  # cost, step, height where its last stroke was cut
        used, rnd = self.used, lambda *_: self.rng.random()
        if self.steady is not None:
            def rnd(*what):
                return zlib.crc32(repr((self.steady, *what)).encode()) / 2 ** 32
        # joined Arabic reads best in long stretches the person really wrote
        step = 1.8 if S.is_arabic(toks[0]) else 1
        for i in range(n):
            if best[i] is None:
                continue
            cost, _, height = best[i]
            joined = i and links[i - 1] and height is not None
            for end, num, a, donor, extra in self.options(toks, links, i) or [(i + 1, None, 0, None, 50)]:
                c, out = cost + step + extra + .7 * rnd(i, end, num, a), None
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
        if self.usual_gap.get(key, (0,))[0] != len(v):
            self.usual_gap[key] = len(v), *(float(x) for x in np.percentile(v, [25, 75]))
        return min(max(self.rng.uniform(*self.usual_gap[key][1:]), low), high)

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
        spots = [(0, 0)] * len(toks)  # from where to where every letter goes
        for i, end, num, a, donor in path:
            if self.steady is not None:
                self.rng.seed(f"{self.steady} {i}")
                self.noise = np.random.default_rng([self.steady, i])
            if num is None:
                spots[i] = pen, pen + size * 1.2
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
            edges = p["edges"][a:a + end - i + 1] if num != DRAW else [0, 1]
            wide = (s1 - s0) / max(1, edges[-1] - edges[0])
            for q in range(end - i):
                spots[i + q] = x + s0 + (edges[q] - edges[0]) * wide, x + s0 + (edges[q + 1] - edges[0]) * wide
        cols = np.where((canvas > .1).any(0))[0]
        if bad:  # keep the empty room at the ends
            cols = np.append(cols, [int(size * 3), int(pen)])
        x0, x1 = int(cols.min()), int(cols.max()) + 1
        canvas, at = canvas[:, x0:x1], []
        for t, one in enumerate(S.tokens(text) if arabic else text):  # letters meet in the middle of the gap
            a = (spots[t][0] + spots[t - 1][1]) / 2 if t else x0
            b = (spots[t][1] + spots[t + 1][0]) / 2 if t + 1 < len(spots) else x1
            at += [a + (b - a) * q / len(one) for q in range(len(one))]
        self.cut = [round(min(1, max(0, (v - x0) / (x1 - x0))), 3) for v in at[1:]]
        return (canvas[:, ::-1] if arabic else canvas), up

    def parts(self, atoms, size):
        """Draw every part of one word: [(image, baseline row)]. self.cuts then tells for every part where its letters
        begin, from 0 to 1 along the part, without the first one; None for a formula."""
        out, bad, self.cuts = [], [], []
        for _, arabic, run in atoms:
            try:
                out.append(formula.draw(self, run, size) if arabic == "formula" else self.run(arabic, run, size))
                self.cuts.append(None if arabic == "formula" else self.cut)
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


# How far the writing strays from a tidy page. For each look, the most that these change: size of a word, slope of a word,
# slope of a line, height of a word, left or right edge, bend of a line (in letter heights), space between words.
LOOKS = {0: (0, 0, 0, .03, 0, 0, 0), 1: (.075, .016, .022, .065, 1.2, .3, .2), 2: (.13, .03, .036, .11, 2.4, .5, .4)}
# How much darker some words and letters get: none, light, medium (as measured on real pages), strong.
PRESS = (0, .5, 1, 1.6)


@functools.lru_cache(1)
def touch():
    """How hard the pen presses, and where the paper takes less ink. One big tile; every word uses another part of it."""
    r, n = np.random.default_rng(11), 1024

    def soft(cell, a, b):
        return cv2.resize(r.uniform(a, b, (n // cell + 2, n // cell + 2)).astype(np.float32), (n, n), interpolation=cv2.INTER_CUBIC)
    return (np.clip(soft(20, .1, 1.35) * .6 + soft(90, .6, 1.1) * .4, .3, 1),
            np.clip(soft(3, .55, 1.25) * .6 + soft(2, .6, 1.2) * .4, .5, 1))


def pressure(img, size, pen, seed):
    """How hard the pen presses at every point of a word; 1 is usual. Measured on real pages: strokes are about a quarter
    paler or darker than the middle, downstrokes a tenth darker than flat ones."""
    r, (h, w) = np.random.default_rng(seed), img.shape
    # the whole word: most are alike, some are written hard, a few with a light hand
    hard = r.choice([r.normal(1, .06), r.uniform(1.18, 1.34), r.uniform(.86, .92)], p=[.77, .16, .07])
    # single letters: a slow change along the word, with a letter now and then that gets more weight
    n = max(3, int(w / size / .8) + 2)
    along = r.normal(0, .06, n) + (r.random(n) < .16) * r.uniform(.18, .34, n)
    force = hard + cv2.resize(along.astype(np.float32)[None], (w, 1), interpolation=cv2.INTER_CUBIC)
    # down is a pull, sideways is a slide
    soft = cv2.GaussianBlur(img, (0, 0), max(.8, pen * .35))
    gx, gy = cv2.Sobel(soft, cv2.CV_32F, 1, 0), cv2.Sobel(soft, cv2.CV_32F, 0, 1)
    gx, gy = (cv2.GaussianBlur(g * g, (0, 0), max(1, pen * .8)) for g in (gx, gy))
    force = force + .09 * (gx - gy) / (gx + gy + 1e-4)
    # turns and crossings hold more ink than a straight stroke
    crowd = cv2.GaussianBlur(img, (0, 0), pen * 1.3)
    usual = np.median(crowd[img > .5]) if (img > .5).any() else 1
    force = force + np.clip(crowd / usual - 1.12, 0, .6) * .5
    # where the pen comes down, it stops for a moment
    count, lab, box, _ = cv2.connectedComponentsWithStats((img > .3).astype(np.uint8))
    down = np.zeros((h, w), np.float32)
    for i in range(1, count):
        x, y, bw, bh, area = box[i]
        if area > pen * pen and r.random() < .6:
            row = np.flatnonzero(lab[y, x:x + bw] == i)
            cv2.circle(down, (int(x + row.mean()), int(y + pen * .5)), max(1, round(pen * .7)), float(r.uniform(.5, 1)), -1)
    return force + cv2.GaussianBlur(down, (0, 0), max(.8, pen * .6)) * .5


def inked(img, seed, size, pen, much=1):
    """Ink as a pen leaves it: dark and a little wider under pressure, thin and pale without, with small gaps from the paper.
    much: how far the pressure strays, 0 for the same everywhere."""
    press, grain = touch()
    n = len(press)
    spot = np.ix_((np.arange(img.shape[0]) + seed % 997) % n, (np.arange(img.shape[1]) + seed // 997 % 991) % n)
    h, w = img.shape
    # pressure changes slowly, so half the points are enough
    small = cv2.resize(img, (max(2, w // 2), max(2, h // 2)), interpolation=cv2.INTER_AREA)
    force = cv2.resize(pressure(small, size / 2, max(1, pen / 2), seed).astype(np.float32), (w, h))
    force = np.clip(1 + (force - 1) * much + (press[spot] - .72) * .25, .78, 1.6)
    img = np.clip(img * (1 + .9 * (force - 1)) - (1 - np.minimum(force, 1)) * .2, 0, 1)
    return img * np.clip(.74 * force - (1 - grain[spot]) * np.clip(1.4 - force, .12, .55), .4, 1)


def weigh(img, thick, dark, pen):
    """A word as written with a thicker pen or darker ink, or a thinner and lighter one: both go from -3 to 3.
    Returns it with the number of pixels added on every side."""
    pad = 0
    if thick:
        r = abs(thick) * pen * (.12 if thick > 0 else .085)
        pad = int(np.ceil(r)) + 1 if thick > 0 else 0
        img = np.pad(img, pad).astype(np.float32)
        # how dark the nearest stroke is, and how much of every point the pen covers
        core = (img > min(.35, img.max() * .6)).astype(np.float32)
        tone = cv2.GaussianBlur(img * core, (0, 0), pen * .6) / np.maximum(cv2.GaussianBlur(core, (0, 0), pen * .6), 1e-6)
        body = cv2.morphologyEx(np.clip(img / np.maximum(tone * .85, .05), 0, 1), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

        def step(k):
            if not k:
                return body
            ring = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
            return cv2.dilate(body, ring) if thick > 0 else cv2.erode(body, ring)
        low = int(r)
        body = step(low) + (step(low + 1) - step(low)) * (r - low)
        img = np.maximum(img, body * np.minimum(tone, 1)) if thick > 0 else img * body
    if dark < 0:
        img = img * (1 + .18 * dark)
    elif dark:
        img = 1 - (1 - np.clip(img, 0, 1)) ** (1 + .6 * dark)
    return img, pad


@functools.lru_cache(8)
def leans(seed):
    """Lines next to each other lean alike. What a line does depends only on its place, not on the text."""
    rows = np.random.default_rng([seed, 1]).normal(size=(3, 600))
    for n in range(1, 600):
        rows[:2, n] = rows[:2, n - 1] * .8 + rows[:2, n] * .5
    return (np.clip(rows, -1.4, 1.4) / 1.4).tolist()


def matched(old, new):
    """Compare the words of a page before and after a change: (word -> the same word before, edited word -> what it was)."""
    a, b = [str(w) for w in old], [str(w) for w in new]
    i = j = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    while j < min(len(a), len(b)) - i and a[-1 - j] == b[-1 - j]:
        j += 1
    was, near = {n: n for n in range(i)}, {}
    was.update({len(b) - n: len(a) - n for n in range(1, j + 1)})
    m = difflib.SequenceMatcher(None, a[i:len(a) - j], b[i:len(b) - j], autojunk=False)
    for how, a0, a1, b0, b1 in m.get_opcodes():
        for n in range(b0, b1):
            if how == "equal":
                was[i + n] = i + a0 + n - b0
            elif how == "replace":
                k = i + min(a0 + n - b0, a1 - 1)
                x, y = ("".join(t for _, _, t in w) for w in (old[k], new[i + n]))
                if x in y or y in x or difflib.SequenceMatcher(None, x, y).ratio() >= .5:
                    near[i + n] = k
    return was, near


def photo(page, seed=1):
    """A page as a phone sees it: paper that is not quite flat, in light from one side. For screens; paper stays white in print."""
    page = page.resize((1654, round(page.height * 1654 / page.width)), Image.LANCZOS)
    img, r = np.asarray(page).astype(np.float32), np.random.default_rng(seed)
    H, W = img.shape[:2]
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    turn, side = r.uniform(0, 6, 4), r.choice([-1, 1])
    across = x / W if side > 0 else 1 - x / W
    light = 1 - .15 * (across * .45 + y / H * .55) - .06 * ((x / W - .5) ** 2 + (y / H - .5) ** 2)
    light += .012 * np.sin(x / W * 4 + turn[0]) * np.sin(y / H * 5 + turn[1])
    fibre = cv2.GaussianBlur(r.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 1.1) * 4
    cloud = cv2.resize(r.normal(0, 1.1, (H // 40, W // 40)).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
    img = (img + (fibre + cloud)[..., None]) * light[..., None] * np.array([.968, .972, .985], np.float32)
    k = W * .005
    img = cv2.remap(img, np.float32(x + k * np.sin(y / H * 3.1 + turn[2])), np.float32(y + k * np.sin(x / W * 3.4 + turn[3])), cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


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


SPACE = .9  # how wide a second space is, in letter heights


TOP, BOTTOM = 25, 18  # mm


def measures(kind="white", page="a4", spacing_mm=None, size_mm=None, margin_mm=None):
    """Pixels: width and height of a page, between its rules, between lines of writing, height of the letters, margin."""
    mm = DPI / 25.4
    W, H = (int(v * mm) for v in PAGES[page])
    gap = (spacing_mm or (5 if kind == "grid" else 9)) * mm
    step = gap * (2 if kind == "grid" and not spacing_mm else 1)
    return W, H, gap, step, (size_mm * mm) if size_mm else step * .27, margin_mm * mm if margin_mm else W * .086


def lines_on(H, step):
    mm = DPI / 25.4
    return max(1, int((H - TOP * mm - BOTTOM * mm) // step) + 1)


class Layout:
    """A text placed on pages. Every word is a picture of its own, so it can be moved, recolored or drawn again."""

    def __init__(self, hand, text, kind="white", page="a4", spacing_mm=None, size_mm=None, margin_mm=None,
                 align="auto", old=None, blanks=False, fresh=False, look=1, press=2, typing=False, rtl=False, drawings=lambda n: None, sizes=None, moved=None,
                 tell=lambda what, done, total: None):
        """old: the layout before a change, so that only changed words are drawn. fresh: draw all of them anyway.
        look: 0 tidy, 1 natural, 2 hurried. press: darker words and letters, 0 none to 3 strong.
        typing: the user writes on the page; an empty text is fine, and an edited word keeps its shapes as far as possible.
        rtl: where an empty page starts. drawings: gives the drawing with this number, or None, see drawing.py.
        sizes: {word number or drawing id: how many times larger than usual}; if None, words keep the size they had.
        moved: {drawing id: the id it had before the user changed it}, so that it keeps its size.
        tell is called with what happens now, how much is done and how much there is."""
        text = S.clean(text).rstrip()
        if not text.strip() and not typing:
            raise ValueError("the text is empty")
        self.text = text
        tell("check", 0, 0)
        found = {n: drawings(n) for n in sorted({int(m[1]) for m in map(S.DRAWING.fullmatch, text.split("\n")) if m})}
        lost = hand.missing("\n".join([text, *(x for d in found.values() if d for x in drawing.labels(d))]))
        if lost and not blanks:
            raise MissingLetters(lost)
        self.lost, hand.blanks, self.found = lost, blanks, found
        mm = DPI / 25.4
        self.hand, self.kind, self.look, self.press = hand, kind, look, press
        big, lean, slope, high, edge_, bend, loose = LOOKS[look]
        if kind != "white":  # a ruled line keeps the hand straight
            slope, bend = slope * .45, bend * .6
        W, H, gap, step, size, margin = self.W, self.H, self.gap, _, self.size, self.margin = measures(kind, page, spacing_mm, size_mm, margin_mm)
        self.top, self.bottom = TOP * mm, BOTTOM * mm
        room = W - 2 * margin
        r = hand.rng

        blocks, flat = [], []  # a line is (text, words, gaps, number of its first word); a table is a list of rows of lines

        def take(line):
            words, gaps = S.split_words(line, True) if line.strip() else ([], [])
            flat.extend(words)
            return line, words, gaps, len(flat) - len(words)
        at, sides = [], []
        for b in S.blocks(text, at):
            new, pic = (isinstance(b, str) and sign.fullmatch(b) for sign in (S.NEW_PAGE, S.DRAWING))
            side, b = S.side_of(b) if isinstance(b, str) else (None, b)
            sides.append(side)
            if pic:  # one that is not there leaves its line empty
                blocks.append(int(pic[1]) if found[int(pic[1])] else take(""))
                continue
            blocks.append(None if new else take(b) if isinstance(b, str) else [[take(c) for c in r] for r in b])
        lines = text.split("\n")
        self.lines = {}  # row on the page -> (line of the text, its first word there, whether it can go up)
        # word number -> its number in the old layout: for the words that did not change, and for edited ones
        self.was, self.near = matched(old.flat, flat) if old and old.hand is hand else ({}, {})
        self.flat = flat
        if sizes is None:  # the words that are still there, also edited ones, stay as large as they were
            had = (getattr(old, "zoom", None) or {}) if old and old.hand is hand else {}
            sizes = {k: v for k, v in had.items() if k[0] == "g"}
            sizes.update({k: had.get(v, 1) for k, v in (moved or {}).items()})
            sizes.update({str(n): had[str(k)] for n, k in [*self.near.items(), *self.was.items()] if str(k) in had})
        self.zoom = {str(k): min(6, max(.4, float(v))) for k, v in sizes.items() if abs(float(v) - 1) > .02}
        self.room, self.stand = room, dict(hand.stand)
        same = set()  # words that stay as they are
        if self.was and not fresh and old.size == size and old.room == room:
            other = {k for k in {**old.stand, **self.stand} if old.stand.get(k) != self.stand.get(k)}
            same = {n for n in self.was if not any(c in part for _, _, part in flat[n] for c in other)}
        self.same, self.drawn, todo, made = same, [], len(flat) - len(same), 0
        # Every word has a mood of its own (size, slope, part of the ink) and keeps it when it or the text around it changes.
        moods = getattr(old, "mood", None) if old and old.hand is hand and not fresh else None
        self.mood = []
        self.cuts, cuts = [], getattr(old, "cuts", None)  # where the letters of every word are, see Hand.parts
        for n, w in enumerate(flat):
            k = self.was[n] if n in same else self.near.get(n)
            self.mood.append(moods[k] if moods and k is not None else
                             (*(float(v) for v in np.clip(hand.noise.normal(size=2), -2, 2)), int(hand.noise.integers(988027))))
            if n in same:
                self.drawn.append(old.drawn[self.was[n]])
                self.cuts.append(cuts[self.was[n]] if cuts else None)
                continue
            with hand.steadily(self.mood[n][2] if typing else None):
                self.drawn.append(self.kept(hand.parts(w, size), room))
                self.cuts.append(hand.cuts)
            made += 1
            tell("draw", made, todo)
        tell("place", 0, 0)
        self.big, seen = big, old.words if old and old.hand is hand else {}

        # The same text always gets the same lines: a change further down does not move what is above it.
        self.seed = old.seed if old and old.hand is hand and not fresh else r.getrandbits(32)
        after = r.getstate()
        rows = leans(self.seed)
        # A row that only moves up or down keeps its lean, so that its words need not be drawn again. first word -> which lean
        self.lean, before = {}, (getattr(old, "lean", None) or {}) if old and old.hand is hand and not fresh else {}

        def tall(at, k, up=None, down=None):
            """Free lines that a formula or an enlarged word needs above and below its own."""
            if any(kind == "formula" for _, kind, _ in flat[at + k]):
                up, down = up or .62, down or .34
            elif self.zoom.get(str(at + k), 1) > 1:
                up, down = up or .95, down or .62  # a little into the next line, as other words
            else:
                return 0, 0
            img, base = join(self.drawn[at + k], size)
            k = self.scale(at + k)
            return (max(0, int(np.ceil((v * k - step * f) / step - .05))) for v, f in ((base, up), (img.shape[0] - base, down)))

        def width(at, words, k):
            return (sum(i.shape[1] for i, _ in self.drawn[at + k]) + (len(words[k]) - 1) * int(size * .16)) * self.scale(at + k)

        def wrap(item, room, **roof):
            """Break a line into rows: [(first word, the space before each word, free lines above, free lines below)]."""
            line, words, _, at = item
            out, cur, used, start = [], [], 0.0, 0
            typed = S.spaces(line)
            for k in range(len(words)):
                r.seed(self.mood[at + k][2] * 2)  # the gap belongs to the word, so typing elsewhere does not change it
                wide, space = min(room, width(at, words, k)), hand.gap("word", .8, 1.8, 1.1) * size
                if loose:
                    space *= r.uniform(1 - loose, 1 + loose)
                space *= 1 + (min(self.zoom.get(str(at + j), 1) for j in (max(0, k - 1), k)) - 1) * .6
                if not k:  # spaces before the first word move it in
                    space = min(typed[0] * size * SPACE, room - wide)
                else:  # every space more than one makes the gap wider
                    space += (typed[k] - 1) * size * SPACE
                if cur and used + space + wide > room:
                    out.append((start, cur))
                    cur, used, start, space = [], 0.0, k, 0
                used += wide + space
                cur.append(space)
            out.append((start, cur))
            free = [[tuple(tall(at, start + k, **roof)) for k in range(len(cur))] for start, cur in out]
            return [(*o, *(max([v[q] for v in f] + [0]) for q in (0, 1))) for o, f in zip(out, free)]

        per = lines_on(H, step)
        self.per, self.step = per, step
        self.rows = []  # every row of the page, also the empty ones, for the pen of the user: see places()
        self.words, self.tight = {}, {}  # tight: word number -> the width of its cell, for words wider than that

        def write(item, start, spaces, here, side, left, right, row, table=None, exact=False):
            """Put one row of words between left and right. side is "left", "right" or "middle". exact: right at that side."""
            line, words, gaps, at = item
            chunks = [[]]  # parts of one word that sit together; a number is the space before that word
            for spot in S.visual(words[start:start + len(spaces)], gaps, start, True):
                if isinstance(spot, int):
                    chunks += [spot, []]
                elif chunks[-1] and chunks[-1][-1][0] != spot[0]:
                    chunks.append([spot])
                else:
                    chunks[-1].append(spot)
            made, count, lead = [], {}, spaces[0]
            lift, lifts = 0.0, []  # up or down, a little like the word before it
            for k in range(len(spaces)):
                r.seed(self.mood[at + start + k][2] * 2 + 1)
                lift = lift * .6 + r.gauss(0, size * high)
                lifts.append(lift)
            own = int(here) % 600
            if at + start in same:
                own = before.get(self.was[at + start], own)
            if table is None:
                self.lean[at + start] = own
            lean_, edge, bow = [v[own] if table is None else 0 for v in rows]
            for c in [c for c in chunks if c != []]:
                if isinstance(c, int):
                    made.append(float(spaces[c - start]))
                    continue
                if made and not isinstance(made[-1], float):
                    made.append(size * .16)
                w = c[0][0]
                if width(at, words, w) > right - left:
                    self.tight[at + w] = right - left
                count[w] = count.get(w, 0) + 1
                ks, was = [k for _, k in c], seen.get(f"{self.was[at + w]}.{count[w]}") if at + w in same else None
                angle = round((self.mood[at + w][1] * lean + lean_ * slope) / .002) * .002
                bent = self.scale(at + w), angle, self.tight.get(at + w), self.mood[at + w][2], press
                if was and was["bend"] == bent and was["parts"] == ks:
                    img, base = was["img"], was["base"]
                else:
                    img, base = self.laid(at + w, ks, angle)
                text_ = "".join(words[w][k][2] for _, k in sorted(c))
                made.append((f"{at + w}.{count[w]}", at + w, ks, text_, img, base, bent))
            r.seed(f"{self.seed} {row if table is not None else own}")
            total = lead + sum(m if isinstance(m, float) else m[4].shape[1] for m in made)
            indent = 0 if table is not None or exact else r.uniform(0, 1) * min(size * .5, max(right - left - total, 0))
            if table is None and not exact:
                indent = min(indent + (edge + 1) / 2 * edge_ * size, max(right - left - total, 0))
            x = (left + right - total) / 2 if side == "middle" else right - total - indent if side == "right" else left + indent + lead
            tilt = r.uniform(-1, 1) * (.0012 if kind != "white" else .004)
            y0 = self.top + here % per * step - size * (.06 if kind != "white" else 0)
            for m in made:
                if isinstance(m, float):
                    x += m
                    continue
                i, word, ks, text_, img, base, bent = m
                lift = lifts[word - at - start]
                way = (x - left) / max(1, right - left)
                bow_ = lean_ * slope * (x - left) + bow * bend * size * np.sin(np.pi * way) - (bent[1] - lean_ * slope) * img.shape[1] / 2
                self.words[i] = dict(id=i, word=word, parts=ks, text=text_, img=img, base=base, page=int(here // per), row=row,
                                     table=table, rtl=S.goes_left(line), x=int(round(x)), bend=bent,
                                     y=int(round(y0 + tilt * (x - left) + lift + (bow_ if look else 0))) - base)
                x += img.shape[1]

        def rule(table, page, x0, y0, x1, y1):
            """One line of a table, drawn along a ruler with the person's pen."""
            ruled[table] = ruled.get(table, 0) + 1
            i, wide, high = f"t{table}.{ruled[table]}", round(x1 - x0), round(y1 - y0)
            bent, was = (self.seed, i, wide, high, size, press), seen.get(i)
            if was and was["bend"] == bent:  # drawn before: this is the slowest part of a page
                img, x, y = was["img"], *was["off"]
            else:
                pen = formula.Writer(hand, False)
                pen.k, pen.r = size, type(r)(f"{self.seed} {i}")
                a, b = pen.r.uniform(0, size * .12), pen.r.uniform(0, size * .12)
                ends = [(-a, 0), (wide + b, high)] if high < wide else [(0, -a), (wide, high + b)]
                img, x, y = pen.stroke([(px + pen.r.uniform(-1, 1) * size * .05, py + pen.r.uniform(-1, 1) * size * .05)
                                        for px, py in ends]).items[0]
                img = inked(img.astype(np.float32), zlib.crc32(f"{self.seed} {i}".encode()), size, hand.pen * size, PRESS[press])
            self.words[i] = dict(id=i, word=None, parts=[], text="", bend=bent, off=(x, y), img=img, base=0, page=page, row=f"t{table}",
                                 table=table, rtl=False, x=int(round(x0 + x)), y=int(round(y0 + y)))
        ruled = {}

        def grid(rows, n, table):
            """Write a table under line n. Returns the last line it uses."""
            pad = size * .6
            sides = [S.is_rtl(w) for row in rows for c in row for w in [S.hold(c[0])[0]] if any(ch.isalpha() for ch in w)]
            rtl = bool(sides) and 2 * sum(sides) >= len(sides)  # the first column of a mostly Arabic table is on the right
            cols = list(zip(*rows))
            most, least = [], []  # width of every column without breaking lines, and with a break after every word
            for col in cols:
                one = [[width(at, words, k) for k in range(len(words))] for _, words, _, at in col]
                more = [size * SPACE * (sum(S.spaces(c[0])) - len(c[1]) + 1) if c[1] else 0 for c in col]
                most.append(max(sum(w) + 1.6 * size * max(0, len(w) - 1) + m for w, m in zip(one, more)) + 2 * pad + size * .3)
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
                        self.rows.append(dict(key=f"t{table}.{q}.{c}", at=here, top=n + 1, end=n + high, line=(q, c), first=item[3] + start,
                                              start=start, count=len(spaces), left=a + pad, right=b - pad, rtl=S.goes_left(item[0]) if item[0] else rtl,
                                              side="middle" if len(fold) == 1 else None))
                        if spaces:
                            side = "middle" if len(fold) == 1 else "right" if S.goes_left(item[0]) else "left"
                            write(item, start, spaces, here, side, a + pad, b - pad, f"t{table}.{q}.{c}", table)
                        here += below
                n += high
                y = self.top + n % per * step + low
                rule(table, page, edge[0], y, edge[-1], y)
            close(n)
            return n

        # drawings: every shape, line and label is a word of its own, see drawing.py
        self.pics, count = {}, {}

        n, tables = -1, 0
        for block, at, own in zip(blocks, at, sides):
            up = at > 0 and (not lines[at - 1].strip() or bool(S.NEW_PAGE.fullmatch(lines[at - 1])))
            if block is None:
                n += -(n + 1) % per
                continue
            if isinstance(block, int):
                count[block] = count.get(block, 0) + 1
                i = f"g{block}.{count[block]}"
                pic = drawing.show(hand, found[block], room, size, look, press, (per - .3) * step, room, self.zoom.get(i, 1))
                if i in self.zoom:
                    self.zoom[i] = round(pic["zoom"], 3)
                w, h, low = pic["w"], pic["h"], step * .34  # its rows end a little below the line, as those of a table
                deep = min(per, int(np.ceil(h / step + .25)))
                if (n + 1) % per + deep > per:
                    n += -(n + 1) % per
                y = self.top + (n + 1) % per * step - step + low + step * .15  # not in the middle: the rest stays in place when a part is moved down
                self.lines[n + deep] = at, 0, up
                x = (W - w) / 2
                for p in pic["parts"]:
                    self.words[f"{i}.{p['id']}"] = dict(id=f"{i}.{p['id']}", word=None, parts=[], text="", bend=p["n"], img=p["img"], base=p["img"].shape[0],
                                                        page=(n + 1) // per, row=n + deep, table=None, rtl=False, x=int(round(x + p["x"])),
                                                        y=int(round(y + p["y"])), drawing=i, kind=p["kind"])
                self.pics[i] = dict(n=block, k=pic["k"], frame=pic["frame"], x=x, y=y, page=(n + 1) // per, room=((per - .3) * step * .94) / pic["k"], data=found[block])
                self.rows.append(dict(key=n + deep, at=n + deep, top=n + 1, end=n + deep, line=at, cell=None, last=at, first=0, start=0, count=0,
                                      left=margin, right=W - margin, rtl=rtl, side=None, spot=None, held=True))
                n += deep
                continue
            if isinstance(block, list):
                self.lines[f"t{tables}"] = at, 0, up
                begin = len(self.rows)
                n, tables = grid(block, n, tables), tables + 1
                marks = [k for k in range(at, len(lines)) if not re.fullmatch(r"[\s|:-]*-[\s|:-]*", lines[k])]
                last = at
                while last + 1 < len(lines) and re.fullmatch(r"\s*\|.*\|\s*", lines[last + 1]):
                    last += 1
                for one in self.rows[begin:]:
                    q, c = one["line"]
                    one.update(line=marks[q], cell=c, last=last)
                continue
            line = block[0]
            left, right = margin, W - margin
            if line.strip():
                rtl = S.goes_left(line)
            spot = margin + room * own / 100 if isinstance(own, int) else None  # [at 40]: the words start here
            if spot is not None:
                left, right = (left, max(spot, left + room * .15)) if rtl else (min(spot, right - room * .15), right)
                own = None
            side = own or ("middle" if re.fullmatch(r"\s*(\$\$.+\$\$|\\\[.+\\\])\s*", line)
                    else align if align != "auto" else "right" if rtl else "left")
            for start, spaces, above, below in wrap(block, right - left):
                n += 1 + above
                if above + below and n % per + below >= per:  # a tall formula does not hang over the edge
                    n += per - n % per + above
                self.rows.append(dict(key=n, at=n, top=n - above, end=n + below, line=at, cell=None, last=at, first=block[3] + start, start=start,
                                      count=len(spaces), left=left, right=right, rtl=rtl, side=side, spot=spot))
                if spaces:
                    self.lines[n] = at, start, up and not start
                    write(block, start, spaces, n, side, left, right, n, exact=spot is not None)
                n += below
        self.pages = max(0, n) // per + 1
        self.end = n, rtl
        r.setstate(after)

    def places(self, raw):
        """Where the pen can stand on the page: every row with its places in the text the user typed, and where the parts
        of the words are in that text (self.spots). The places count as in the browser."""
        text, at = S.origin(raw)
        self.spots = {}
        if text.rstrip() != self.text:
            return []
        if any(ord(c) > 0xFFFF for c in raw):
            wide = np.cumsum([0] + [1 + (ord(c) > 0xFFFF) for c in raw]).tolist()
            at = [wide[i] for i in at]
        lines, begin = text.split("\n"), [0]
        for x in lines:
            begin.append(begin[-1] + len(x) + 1)
        out = []
        more, (n, rtl) = [], self.end
        for k in range(self.text.count("\n") + 1, len(lines)):  # empty lines at the end, which the layout leaves out
            n += 1
            more.append(dict(key=n, at=n, top=n, end=n, line=k, cell=None, last=k, first=0, start=0, count=0, left=self.margin,
                             right=self.W - self.margin, rtl=rtl, side=None, spot=None))
        for r in self.rows + more:
            a, z, words = S.stands(lines[r["line"]], r["cell"])
            if a is None:
                continue
            b = begin[r["line"]]
            a, z = a + b, z + b
            for k in range(r["start"], r["start"] + r["count"]):
                n, i, one = r["first"] + k - r["start"], 0, []
                for _, kind, run in self.flat[n]:
                    size = 1 if kind == "formula" else len(run)
                    one.append((at[b + words[k][i][0]], at[b + words[k][i + size - 1][1]], [at[b + x] for x, _ in words[k][i + 1:i + size]]))
                    i += size
                self.spots[n] = one
            if r["start"]:
                a = b + words[r["start"]][0][0]
                if out:
                    out[-1]["hi"] = max(out[-1]["lo"], at[a] - 1)
            x = r["spot"] if r.get("spot") is not None else ((r["left"] + r["right"]) / 2 if r["side"] == "middle" else r["right"] if r["rtl"] else r["left"])
            page = int(r["at"] // self.per)
            out.append(dict(key=r["key"], page=page, y=round(self.top + r["at"] % self.per * self.step - self.size * (.06 if self.kind != "white" else 0), 1),
                            left=round(r["left"]), right=round(r["right"]), x=round(x), rtl=r["rtl"], lo=at[a], hi=at[z], top=int(r["top"]),
                            end=int(r["end"]), stop=at[begin[r["last"] + 1] - 1], cell=r["cell"], held=bool(r.get("held"))))
        return out

    def spans(self, w):
        """The parts of a word on the page, from left to right: [left, right, start in the text, end, runs left,
        is a formula, how far along the part, from 0 to 1, every place between start and end is]."""
        n, out, x = w["word"], [], 0
        if n is None or n not in getattr(self, "spots", {}):
            return out
        for k in w["parts"]:
            wide = self.drawn[n][k][0].shape[1]
            a, b, signs = self.spots[n][k]
            cuts = self.cuts[n][k] if self.cuts[n] and len(self.cuts[n][k] or ()) == len(signs) else None
            if cuts and b - a - 1 != len(cuts):  # vowel marks, which are not written, stand in between
                cuts = [next((c for s, c in zip(signs, cuts) if s >= i), 1) for i in range(a + 1, b)]
            out.append([x, x + wide, a, b, self.flat[n][k][0] % 2, self.flat[n][k][1] == "formula", cuts])
            x += wide + max(1, int(self.size * .16))
        k = w["img"].shape[1] / max(1, out[-1][1])
        return [[round(a * k), round(b * k), *more] for a, b, *more in out]

    def worn(self, i, change):
        """(left, top, picture, color, page) of a word after what the user did to it."""
        w, (dx, dy, own, far, thick, dark) = self.words[i], (*change, *(0, 0, None, 0, 0, 0)[len(change):])
        x, y, img = w["x"] + int(round(dx)), w["y"] + int(round(dy)), w["img"]
        if thick or dark:
            img, pad = weigh(img, thick, dark, self.hand.pen * self.size)
            x, y = x - pad, y - pad
        return x, y, img, own, w["page"] + far, 1 - .1 * max(0, dark)

    def scale(self, n):
        return (1 + self.mood[n][0] / 2 * self.big * 1.5) * self.zoom.get(str(n), 1)

    def laid(self, n, ks, angle):
        """These parts of a word as they lie on the page: in their size, along the slope of the line, in ink."""
        k, parts, zoom = self.scale(n), self.drawn[n], self.zoom.get(str(n), 1)
        if n in self.tight:
            parts = self.fit(parts, self.tight[n] / k)
        img, base = join([parts[i] for i in ks], self.size)
        if k != 1 or angle:
            (h, w), drop = img.shape, angle * img.shape[1] * k
            up = int(np.ceil(max(0, -drop)))
            img = cv2.warpAffine(img, np.float32([[k, 0, 0], [angle * k, k, up]]),
                                 (max(1, round(w * k)), int(np.ceil(h * k + abs(drop))) + 1), flags=cv2.INTER_LINEAR)
            base = int(round(base * k)) + up
        if zoom > 1:  # sharp again, and with a line that does not grow as much as the word: it is the same pen
            img = np.clip((img - .5) * min(zoom, 3) ** .8 + .5 - .12 * min(1, zoom - 1), 0, 1)
        elif zoom < 1:
            img = np.clip(img * zoom ** -.5, 0, 1)
        return inked(img, self.mood[n][2] + ks[0] * 104729, self.size * zoom, self.hand.pen * self.size * zoom ** .8, PRESS[self.press]), base

    @classmethod
    def kept(cls, parts, room):
        """The parts as a saved document has them, in 256 steps, so that it opens exactly as it was left."""
        return [(np.clip(i * 255 + .5, 0, 255).astype(np.uint8).astype(np.float32) / 255, b) for i, b in cls.fit(parts, room)]

    @staticmethod
    def fit(parts, room):
        k = room / max(1, sum(i.shape[1] for i, _ in parts) * 1.05)
        if k >= 1:
            return parts
        return [(cv2.resize(i, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), int(b * k)) for i, b in parts]

    def again(self, i):
        """Draw one word with other letter shapes, in the same place."""
        w = self.words[i]
        if w["word"] is None:  # a line of a table, or a part of a drawing: that one changes with its drawing
            return w
        new = self.kept(self.hand.parts(self.flat[w["word"]], self.size), self.room)
        self.drawn[w["word"]], self.cuts[w["word"]] = new, self.hand.cuts
        img, base = self.laid(w["word"], w["parts"], w["bend"][1])
        if w["rtl"]:
            w["x"] += w["img"].shape[1] - img.shape[1]
        w.update(y=w["y"] + w["base"] - base, img=img, base=base)
        return w

    def render(self, color=(24, 42, 120), changes=None, tell=lambda what, done, total: None, only=None):
        """Page pictures. changes: {word id: (moved right, moved down, color or None, pages further, thickness, darkness)}.
        only: the number of the one page to draw."""
        W, H, pages, changes = self.W, self.H, [], changes or {}
        for n in range(self.pages) if only is None else [only]:
            page = paper(self.kind, W, H, self.gap, self.top, self.bottom)
            flow = cv2.resize(self.hand.noise.uniform(.84, 1, (H // 60, W // 60)).astype(np.float32), (W, H),
                              interpolation=cv2.INTER_CUBIC)
            tell("page", n, self.pages)
            for i in self.words:
                x, y, img, own, on, deep = self.worn(i, changes.get(i, ()))
                if on != n:
                    continue
                a, b = max(0, -y), max(0, -x)
                img = img[a:max(a, H - y), b:max(b, W - x)]
                if not img.size:
                    continue
                spot = np.s_[y + a:y + a + img.shape[0], x + b:x + b + img.shape[1]]
                alpha = (np.clip(img * 1.12, 0, 1) * flow[spot])[..., None]
                page[spot] = page[spot] * (1 - alpha) + np.array(own or color, np.float32) * deep * alpha
            pages.append(Image.fromarray(np.clip(page, 0, 255).astype(np.uint8)))
        return pages


def save(pages, out):
    pages[0].save(out, "PDF", resolution=DPI, save_all=True, append_images=pages[1:], quality=93,
                  creator="Unhand", producer="Unhand")


def write(hand, text, out, kind="white", color=(24, 42, 120), spacing_mm=None, size_mm=None, margin_mm=None,
          align="auto", page="a4", look=1, press=2):
    pages = Layout(hand, text, kind, page, spacing_mm, size_mm, margin_mm, align, look=look, press=press).render(color)
    save(pages, out)
    return pages
