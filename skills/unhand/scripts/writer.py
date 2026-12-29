"""Write any text with the saved letter pieces."""
from __future__ import annotations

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
import templates
from reader import STRAY, bare_letters, label_marks, level, odd_ones

DPI = 300
PDF_PRESETS: dict[str, tuple[int, int]] = {"print": (300, 93), "balanced": (200, 85), "compact": (150, 75)}
PAGES = {"a4": (210, 297), "a5": (148, 210), "a3": (297, 420), "letter": (215.9, 279.4)}  # mm
FORMS = {(False, False): "alone", (False, True): "start", (True, True): "middle", (True, False): "end"}
DEFAULT_PEN_RULES: dict[str, dict[str, object]] = {
    "heading": {"color": "#a81c24", "scale": 1.18},
    "question": {"color": "#1c1c20", "scale": 1.0},
    "equation": {"color": "#14613a", "scale": 1.0},
}


def _parse_rgb(color_val) -> tuple[int, int, int] | None:
    if color_val is None:
        return None
    if isinstance(color_val, (tuple, list)) and len(color_val) >= 3:
        return int(color_val[0]), int(color_val[1]), int(color_val[2])
    if isinstance(color_val, str) and color_val.strip():
        s = color_val.strip().lstrip("#")
        if len(s) == 6:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        if len(s) == 3:
            return int(s[0] * 2, 16), int(s[1] * 2, 16), int(s[2] * 2, 16)
    return None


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

    def _diacritic_glyph(self, mark: str, size: float, rng: random.Random) -> np.ndarray:
        """Render a single Arabic diacritic: learned sample if available, else procedural pen stroke."""
        if mark in self.where:
            num, a, _, _ = rng.choice(self.where[mark])
            p = self.pieces[num]
            cut = self.cutting(num, a, 1)
            k = size / max(1.0, p["unit"]) * rng.uniform(.94, 1.06)
            src = cut["full"]
            if src.size and (src > .05).any():
                h, w = max(2, int(round(src.shape[0] * k))), max(2, int(round(src.shape[1] * k)))
                img = cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR).astype(np.float32)
                ys, xs = np.where(img > .05)
                if len(ys):
                    return img[ys.min():ys.max() + 1, xs.min():xs.max() + 1].copy()

        w = formula.Writer(self, False)
        w.k = size * .78
        w.r = rng
        s = float(size)
        j = lambda v: v + rng.uniform(-.02, .02) * s

        if mark in ("\u064e", "\u0650"):  # Fatha / Kasra: short diagonal stroke
            strokes = [[(j(s * .36), j(0.0)), (j(0.0), j(s * .19))]]
        elif mark in ("\u064b", "\u064d"):  # Fathatan / Kasratan: parallel double strokes
            strokes = [
                [(j(s * .36), j(0.0)), (j(0.0), j(s * .18))],
                [(j(s * .38), j(s * .16)), (j(s * .02), j(s * .34))],
            ]
        elif mark == "\u064f":  # Damma: small curled loop/comma
            strokes = [
                formula.arc(j(s * .24), j(s * .12), s * .11, s * .10, -60, 290, 12),
                [(j(s * .34), j(s * .14)), (j(s * .28), j(s * .29)), (j(s * .08), j(s * .34))],
            ]
        elif mark == "\u064c":  # Dammatan: double/looped damma
            strokes = [
                formula.arc(j(s * .22), j(s * .14), s * .10, s * .09, -60, 290, 10),
                [(j(s * .31), j(s * .16)), (j(s * .25), j(s * .30)), (j(s * .07), j(s * .35))],
                formula.arc(j(s * .32), j(s * .09), s * .11, s * .09, -30, 200, 10),
            ]
        elif mark == "\u0652":  # Sukun: small open circle
            strokes = [formula.arc(j(s * .14), j(s * .14), s * .12, s * .12, 15, 345, 14)]
        else:  # Shadda (\u0651): small w-like three-tooth mark
            strokes = [[
                (j(0.0), j(s * .02)),
                (j(s * .04), j(s * .22)),
                (j(s * .14), j(s * .22)),
                (j(s * .19), j(s * .05)),
                (j(s * .24), j(s * .22)),
                (j(s * .34), j(s * .22)),
                (j(s * .39), j(0.0)),
            ]]

        glyph = w.stroke(*strokes).items[0][0].astype(np.float32)
        ys, xs = np.where(glyph > .03)
        if len(ys):
            return glyph[ys.min():ys.max() + 1, xs.min():xs.max() + 1].copy()
        return glyph

    def _apply_diacritics(self, img, up, x0, x1, spots, attached, size, rng):
        """Place above/below diacritics collision-aware on a flipped Arabic run, expanding canvas cleanly."""
        H, W = img.shape
        base_gap = max(2, int(round(.16 * size)))
        stack_gap = max(2, int(round(.12 * size)))
        placements = []

        for t, (_, above, below) in enumerate(attached):
            if not above and not below:
                continue
            col0 = int(max(0, np.floor(x1 - spots[t][1])))
            col1 = int(min(W, np.ceil(x1 - spots[t][0])))
            if col1 <= col0:
                col0, col1 = max(0, col0 - 2), min(W, col0 + 2)
            cx = .5 * (col0 + col1)

            # Actual vertical ink bounds in this token's horizontal slice (includes dots like ش or ب)
            s0, s1 = max(0, col0 - 2), min(W, col1 + 2)
            rows = np.where((img[:, s0:s1] > .08).any(1))[0]
            if not len(rows):
                rows = np.where((img > .08).any(1))[0]
            if len(rows):
                top_ink_y, bottom_ink_y = int(rows[0]), int(rows[-1])
            else:
                top_ink_y = max(0, up - int(size * .8))
                bottom_ink_y = min(H - 1, up + int(size * .2))

            cur_top = top_ink_y
            for idx, mark in enumerate(above):
                glyph = self._diacritic_glyph(mark, size, rng)
                mh, mw = glyph.shape
                gap = base_gap if idx == 0 else stack_gap
                y0 = cur_top - gap - mh
                mx = int(round(cx + rng.uniform(-.04, .04) * size - mw / 2))
                placements.append((glyph, mx, y0))
                cur_top = y0

            cur_bot = bottom_ink_y
            for idx, mark in enumerate(below):
                glyph = self._diacritic_glyph(mark, size, rng)
                mh, mw = glyph.shape
                gap = base_gap if idx == 0 else stack_gap
                y0 = cur_bot + gap + 1
                mx = int(round(cx + rng.uniform(-.04, .04) * size - mw / 2))
                placements.append((glyph, mx, y0))
                cur_bot = y0 + mh - 1

        if not placements:
            return img, up, 0, 0

        min_y = min(y0 for _, _, y0 in placements)
        max_y = max(y0 + g.shape[0] for g, _, y0 in placements)
        min_x = min(mx for _, mx, _ in placements)
        max_x = max(mx + g.shape[1] for g, mx, _ in placements)

        pad_top = max(0, 2 - min_y)
        pad_bottom = max(0, max_y + 2 - H)
        pad_left = max(0, 1 - min_x)
        pad_right = max(0, max_x + 1 - W)

        if pad_top or pad_bottom or pad_left or pad_right:
            img = np.pad(img, ((pad_top, pad_bottom), (pad_left, pad_right)))
            up += pad_top

        for glyph, mx, y0 in placements:
            yy, xx = y0 + pad_top, mx + pad_left
            view = img[yy:yy + glyph.shape[0], xx:xx + glyph.shape[1]]
            np.maximum(view, glyph, out=view)

        return img, up, pad_left, pad_right

    def run(self, arabic, text, size, diacritics=False):
        """Draw one Arabic or non-Arabic run. Returns image and baseline row."""
        has_diac = bool(arabic and diacritics and any(c in S.DIACRITICS for c in text))
        attached = S.attach_diacritics(text) if has_diac else None
        base_text = "".join(b for b, _, _ in attached) if attached is not None else text
        toks, links = self.split(arabic, base_text)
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
        if attached is not None:
            for t, (one, above, below) in enumerate(attached):
                a = (spots[t][0] + spots[t - 1][1]) / 2 if t else x0
                b = (spots[t][1] + spots[t + 1][0]) / 2 if t + 1 < len(spots) else x1
                span_len = len(one) + len(above) + len(below)
                at += [a + (b - a) * q / span_len for q in range(span_len)]
        else:
            for t, one in enumerate(S.tokens(base_text) if arabic else base_text):  # letters meet in the middle of the gap
                a = (spots[t][0] + spots[t - 1][1]) / 2 if t else x0
                b = (spots[t][1] + spots[t + 1][0]) / 2 if t + 1 < len(spots) else x1
                at += [a + (b - a) * q / len(one) for q in range(len(one))]
        self.cut = [round(min(1, max(0, (v - x0) / (x1 - x0))), 3) for v in at[1:]]
        if not arabic:
            return canvas, up
        out_img = canvas[:, ::-1]
        if attached is not None:
            diac_rng = random.Random(f"{self.steady} diac" if self.steady is not None else self.rng.randrange(2 ** 32))
            old_w = out_img.shape[1]
            out_img, up, pad_left, pad_right = self._apply_diacritics(out_img.copy(), up, x0, x1, spots, attached, size, diac_rng)
            if pad_left or pad_right:
                new_w = old_w + pad_left + pad_right
                self.cut = [round(min(1, max(0, (v * old_w + pad_right) / new_w)), 3) for v in self.cut]
        return out_img, up

    def parts(self, atoms, size, diacritics=False):
        """Draw every part of one word: [(image, baseline row)]. self.cuts then tells for every part where its letters
        begin, from 0 to 1 along the part, without the first one; None for a formula."""
        out, bad, self.cuts, self.eq_fracs = [], [], [], []
        for _, arabic, run in atoms:
            try:
                if arabic == "formula":
                    img, base, eq_frac = formula.draw_info(self, run, size)
                    out.append((img, base))
                    self.cuts.append(None)
                    self.eq_fracs.append(eq_frac)
                else:
                    out.append(self.run(arabic, run, size, diacritics=diacritics))
                    self.cuts.append(self.cut)
                    self.eq_fracs.append(None)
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


def fatigue_factor(
    page_index: int,
    line_index: int,
    lines_per_page: int,
    total_lines: int | None = None,
) -> float:
    """Smooth monotonic progression from 0.0 at (0, 0).
    When total_lines is None, plateaus at 1.0 around page 4 (page_index >= 3).
    When total_lines is given, progresses relative to document length so 1-page and multi-page docs show natural fatigue."""
    lpp = max(1, int(lines_per_page))
    pos = max(0, int(page_index)) * lpp + max(0, int(line_index))
    if pos <= 0:
        return 0.0
    if total_lines is not None:
        tot = int(total_lines)
        if tot <= 1:
            return 0.0
        span = max(5.0, min(float(tot - 1), 3.0 * lpp))
        cap = min(1.0, 0.72 + 0.28 * min(1.0, tot / max(1.0, 1.5 * lpp)))
        t = min(1.0, pos / span)
        return float(cap * (t ** 0.85))
    max_pos = max(1.0, 4.0 * lpp - 1.0)
    t = min(1.0, pos / max_pos)
    return float(t * t * (3.0 - 2.0 * t))


def crossout_overlay(img: np.ndarray, pen: float, seed: int, way: int | None = None) -> np.ndarray:
    """Strike the word in img (0..1 float ink) out, the way a hand does it in a hurry: never twice the same and never neat.
    way: which kind of strike, chosen by the seed if None. The words of one crossed out phrase share it."""
    h, w = img.shape[:2]
    if h < 2 or w < 2:
        return img.copy().astype(np.float32)
    ys, xs = np.where(img > 0.08)
    x0, x1, y0, y1 = (int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())) if len(ys) else (0, w - 1, 0, h - 1)
    wide, high = max(4.0, x1 - x0 + 1.0), max(4.0, y1 - y0 + 1.0)
    r = random.Random(int(seed))
    kind = random.Random(int(seed if way is None else way)).choice(STRIKES)
    sheet = drawing.Paper(w, h, max(1.0, float(pen) * r.uniform(.72, .95)), r, shake=1.7)
    out = max(2.0, high * .12)  # how far the pen runs past the word

    def at(x, y):
        return float(np.clip(x, .5, max(.5, w - 1.5))), float(np.clip(y, .5, max(.5, h - 1.5)))

    def across(y, tilt=.10, bow=.012):
        """One quick line over the word: it starts early or late, leans and sags."""
        a, b = x0 - out * r.uniform(-.5, 1), x1 + out * r.uniform(-.5, 1)
        ya, yb = y + r.uniform(-tilt, tilt) * high, y + r.uniform(-tilt, tilt) * high
        mid = r.uniform(.3, .7)
        sheet.stroke([at(a, ya), at(a + (b - a) * mid, (ya + yb) / 2 + r.uniform(-.09, .09) * high), at(b, yb)], bow=bow, end=out * .4)

    mass = np.cumsum(img[y0:y1 + 1].sum(1))
    middle = float(np.searchsorted(mass, mass[-1] / 2)) if len(ys) else high / 2  # where most of the ink is: a tail or a tall letter does not count much

    def level(lo=.36, hi=.64):
        return y0 + min(max(middle + high * r.uniform(lo - .5, hi - .5), high * .15), high * .85)

    def zigzag(low, top, step):
        """Up and down without lifting the pen; every swing has its own height and width."""
        x, down, pts = x0 - out * r.uniform(-.3, .8), r.random() < .5, []
        while x < x1 + out * r.uniform(-.4, .8) and len(pts) < 60:
            y = y0 + high * ((low if down else top) + r.uniform(-.15, .15))
            pts.append(at(x, y))
            x += step * r.uniform(.45, 1.6)
            if r.random() < .12:  # the hand goes back a little
                x -= step * r.uniform(.5, 1.1)
            down = not down
        if len(pts) > 1:
            sheet.stroke(pts, bow=.004, end=out * .4)

    if kind == "lines":
        for _ in range(r.choice((2, 2, 3))):
            across(level(.28, .74))
    elif kind == "scribble":
        zigzag(.86, .14, high * r.uniform(.17, .28))
        if r.random() < .6:
            across(level())
    elif kind == "waves":
        zigzag(.68, .32, high * r.uniform(.26, .42))
        across(level())
    elif kind == "loops":
        turn, pts, step = r.uniform(0, 6), [], high * r.uniform(.020, .034)
        ry, rx = high * r.uniform(.28, .40), high * r.uniform(.16, .26)
        x = x0 + rx * .6
        while x < max(x0 + rx, x1 - rx * .5) and len(pts) < 700:
            grow = 1 + .22 * np.sin(x / high * 1.7 + turn)
            pts.append(at(x + rx * np.cos(turn), (y0 + y1) / 2 + ry * grow * np.sin(turn)))
            turn += r.uniform(.42, .66)
            x += step * r.uniform(.4, 1.6)
        if len(pts) > 1:
            sheet.stroke(pts, bow=.001)
    elif kind == "back":  # there and back again with the pen on the paper
        ya, n = level(.3, .7), r.choice((3, 3, 4, 5))
        sheet.stroke([at((x0 - out * r.uniform(-.8, .9)) if k % 2 == 0 else (x1 + out * r.uniform(-.8, .9)), ya + r.uniform(-.2, .2) * high)
                      for k in range(n + 1)], bow=.012, end=out * .4)
    elif kind == "cross":  # one large cross, sometimes gone over twice
        for _ in range(r.choice((1, 1, 2))):
            for a, b in ((.02, .98), (.98, .02)):
                sheet.stroke([at(x0 - out * r.uniform(-.6, 1), y0 + high * (a + r.uniform(-.1, .1))),
                              at(x1 + out * r.uniform(-.6, 1), y0 + high * (b + r.uniform(-.1, .1)))], bow=.012, end=out * .4)
    elif kind == "blot":  # so many short strokes that little of the word is left
        for _ in range(r.choice((2, 2, 3))):
            zigzag(r.uniform(.78, .95), r.uniform(.05, .25), high * r.uniform(.09, .15))
    elif kind == "mesh":  # slanted strokes one way, then the other
        for turn in (1, -1):
            x, step = x0 + high * r.uniform(0, .25), high * r.uniform(.30, .46)
            while x < x1 + high * .1:
                lean = turn * high * r.uniform(.22, .45)
                sheet.stroke([at(x + lean / 2, y0 + high * r.uniform(-.02, .2)), at(x - lean / 2, y0 + high * r.uniform(.78, 1.02))], bow=.012, end=out * .4)
                x += step * r.uniform(.6, 1.4)
    elif kind == "rings":  # round and round over the whole word
        cy, turn, pts, n = (y0 + y1) / 2, r.uniform(0, 6), [], r.uniform(2.2, 3.8)
        side = 1 if r.random() < .5 else -1
        while len(pts) < n * 14:
            grow = r.uniform(.72, 1.02)
            pts.append(at((x0 + x1) / 2 + (wide / 2 + out * .4) * grow * np.cos(turn), cy + high * .40 * grow * np.sin(turn) * side))
            turn += 2 * np.pi / 14
        sheet.stroke(pts, bow=.001)
        if r.random() < .5:
            across(level())
    elif kind == "tail":  # one firm line that curls back at its end
        y = level(.4, .6)
        a, b = x0 - out * r.uniform(0, .9), x1 + out * r.uniform(.1, .9)
        back = x1 - wide * r.uniform(.3, .75)
        sheet.stroke([at(a, y + r.uniform(-.1, .1) * high), at((a + b) / 2, y + r.uniform(-.08, .08) * high), at(b, y - r.uniform(.02, .14) * high),
                      at(b, y + r.uniform(.08, .22) * high), at(back, y + r.uniform(.10, .30) * high)], bow=.008)
    elif kind == "waver":  # two slow waves that cross each other
        for turn in (0, np.pi):
            turn += r.uniform(-.5, .5)
            long, tall_ = high * r.uniform(1.0, 1.7), high * r.uniform(.16, .30)
            xs_ = np.linspace(x0 - out * r.uniform(-.4, .8), x1 + out * r.uniform(-.4, .8), max(6, int(wide / high * 9)))
            sheet.stroke([at(x, (y0 + y1) / 2 + tall_ * np.sin(turn + (x - x0) / long * 2 * np.pi)) for x in xs_], bow=.002)
    else:  # slashes
        x, step = x0 + high * r.uniform(0, .2), high * r.uniform(.26, .42)
        while x < x1 + high * .15:
            lean, a, b = high * r.uniform(.22, .5), r.uniform(-.02, .22), r.uniform(.76, 1.04)
            sheet.stroke([at(x + lean / 2, y0 + high * a), at(x - lean / 2, y0 + high * b)], bow=.012, end=out * .4)
            x += step * r.uniform(.6, 1.5)
        across(level())
    return np.clip(np.maximum(img.astype(np.float32), sheet.ink()[:h, :w]), 0.0, 1.0).astype(np.float32)


STRIKES = ("lines", "lines", "scribble", "scribble", "waves", "loops", "back", "slashes",
           "cross", "blot", "mesh", "rings", "tail", "waver")


def struck(img, base, pen, seed, way):
    """A word that is crossed out, with room around it for the ends of the strike: (picture, baseline row)."""
    room = max(3, int(img.shape[0] * .14))
    return crossout_overlay(np.pad(img, room), pen, seed, way), base + room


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


def zoomed(img, base, k):
    """A drawn part in another size of writing."""
    if abs(k - 1) < 1e-4:
        return img, base
    h, w = (max(2, round(v * k)) for v in img.shape)
    return np.clip(cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC), 0, 1), int(round(base * k))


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
    tid = templates.parse_kind(kind)
    if tid is not None:
        _, bg = templates.load(tid)
        if bg.size != (W, H):
            bg = bg.resize((W, H), Image.LANCZOS)
        return np.asarray(bg, dtype=np.float32)
    img = np.full((H, W, 3), 255, np.float32)
    if kind in ("lined", "grid"):
        for y in np.arange(top, H - bottom + 1, gap):
            img[int(y):int(y) + 2] = (178, 200, 224)
    if kind == "grid":
        for x in np.arange(gap / 2, W, gap):
            img[:, int(x):int(x) + 2] = (205, 219, 234)
    return img


SPACE = .9  # how wide a second space is, in letter heights
BREAK_CHARS = set("/-_?&=.:" )


def _split_long_text(text: str, char_widths: list[float], room: float) -> list[tuple[int, int]]:
    """Split an overlong token into (start, end) character slices fitting within room.
    Prefers natural break characters (/, -, _, ?, &, =, ., :), falling back to character breaks."""
    n = len(text)
    if n <= 1:
        return [(0, n)]
    slices: list[tuple[int, int]] = []
    i = 0
    while i < n:
        acc = 0.0
        j = i
        last_break = None
        while j < n:
            if j > i and acc + char_widths[j] > room:
                break
            acc += char_widths[j]
            j += 1
            if text[j - 1] in BREAK_CHARS and j < n:
                last_break = j
        if j == n:
            slices.append((i, n))
            break
        if last_break is not None and last_break > i:
            slices.append((i, last_break))
            i = last_break
        else:
            end = max(i + 1, j)
            slices.append((i, end))
            i = end
    return slices


TOP, BOTTOM = 25, 18  # mm


def measures(kind="white", page="a4", spacing_mm=None, size_mm=None, margin_mm=None):
    """Pixels: width and height of a page, between its rules, between lines of writing, height of the letters, margin."""
    mm = DPI / 25.4
    tid = templates.parse_kind(kind)
    if tid is not None:
        meta = templates.load_meta(tid)
        W, H = (int(float(v) * mm) for v in meta["page_mm"])
        gap = float(meta["line_spacing_mm"]) * mm
        step = gap
        size = (size_mm * mm) if size_mm else step * .27
        margin = float(meta["margins_mm"]["left"]) * mm
        return W, H, gap, step, size, margin
    W, H = (int(v * mm) for v in PAGES[page])
    gap = (spacing_mm or (5 if kind == "grid" else 9)) * mm
    step = gap * (2 if kind == "grid" and not spacing_mm else 1)
    return W, H, gap, step, (size_mm * mm) if size_mm else step * .27, margin_mm * mm if margin_mm else W * .086


def lines_on(H, step, top_px=None, bottom_px=None):
    mm = DPI / 25.4
    t = TOP * mm if top_px is None else top_px
    b = BOTTOM * mm if bottom_px is None else bottom_px
    return max(1, int((H - t - b) // step) + 1)


class Layout:
    """A text placed on pages. Every word is a picture of its own, so it can be moved, recolored or drawn again."""

    def __init__(self, hand, text, kind="white", page="a4", spacing_mm=None, size_mm=None, margin_mm=None,
                 align="auto", old=None, blanks=False, fresh=False, look=1, press=2, typing=False, rtl=False, drawings=lambda n: None, sizes=None, moved=None,
                 tell=lambda what, done, total: None, diacritics: bool = False, fatigue: bool = False, pen_rules: dict | bool | None = None, measure=False):
        """old: the layout before a change, so that only changed words are drawn. fresh: draw all of them anyway.
        look: 0 tidy, 1 natural, 2 hurried. press: darker words and letters, 0 none to 3 strong.
        typing: the user writes on the page; an empty text is fine, and an edited word keeps its shapes as far as possible.
        rtl: where an empty page starts. drawings: gives the drawing with this number, or None, see drawing.py.
        sizes: {word number or drawing id: how many times larger than usual}; if None, words keep the size they had.
        moved: {drawing id: the id it had before the user changed it}, so that it keeps its size.
        tell is called with what happens now, how much is done and how much there is.
        diacritics: when True, render Arabic diacritics (tashkeel) above and below letters.
        fatigue: when True, progressively increase handwriting drift across multi-page documents.
        measure: only count the pages, see fit_pages_report().
        pen_rules: optional dict mapping heading/question/equation/body to {color, scale}, or True for DEFAULT_PEN_RULES."""
        self.diacritics = bool(diacritics)
        self.fatigue = bool(fatigue)
        if pen_rules is True:
            self.pen_rules = {k: dict(v) for k, v in DEFAULT_PEN_RULES.items()}
        elif isinstance(pen_rules, dict) and pen_rules:
            self.pen_rules = {k: dict(v) for k, v in pen_rules.items()}
        else:
            self.pen_rules = None
        self.crossed: dict[int, int] = {}  # crossed out word -> the first word of its phrase
        self.word_scale: dict[int, float] = {}
        self.word_color_rgb: dict[int, tuple[int, int, int]] = {}
        self.word_color_hex: dict[int, str] = {}
        self.align_eq_x: dict[int, float] = {}
        text = S.clean(text, keep_diacritics=self.diacritics).rstrip()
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
        tid = templates.parse_kind(kind)
        if tid is not None:
            tpl_meta = templates.load_meta(tid)
            self.margin_left = float(tpl_meta["margins_mm"]["left"]) * mm
            self.margin_right = float(tpl_meta["margins_mm"]["right"]) * mm
            self.top = max(float(tpl_meta["first_line_mm"]), float(tpl_meta["margins_mm"]["top"])) * mm
            self.bottom = float(tpl_meta["margins_mm"]["bottom"]) * mm
        else:
            self.margin_left = self.margin_right = margin
            self.top, self.bottom = TOP * mm, BOTTOM * mm
        room = W - self.margin_left - self.margin_right
        r = hand.rng

        blocks, flat = [], []  # a line is (text, words, gaps, number of its first word); a table is a list of rows of lines

        def take(line):
            clean_line, crossed_set = S.parse_crossouts(line)
            words, gaps = S.split_words(clean_line, True) if clean_line.strip() else ([], [])
            base_idx = len(flat)
            flat.extend(words)
            for ci in sorted(crossed_set):
                if ci < len(words):
                    self.crossed[base_idx + ci] = self.crossed.get(base_idx + ci - 1, base_idx + ci)
            return clean_line, words, gaps, base_idx
        at, sides, block_meta = [], [], []
        in_align, align_gid = False, 0
        raw_blocks = S.blocks(text, at)
        total_prose_blocks = 0
        for rb in raw_blocks:
            if isinstance(rb, list):
                total_prose_blocks += 1
            elif isinstance(rb, str):
                if (
                    S.ALIGN_START.fullmatch(rb)
                    or S.ALIGN_END.fullmatch(rb)
                    or S.NEW_PAGE.fullmatch(rb)
                    or S.DRAWING.fullmatch(rb)
                ):
                    continue
                _, s_tmp = S.parse_line_modifiers(rb)
                _, s_tmp = S.side_of(s_tmp)
                if s_tmp.strip():
                    total_prose_blocks += 1
        seen_nonempty_prose = False
        for b in raw_blocks:
            if isinstance(b, str) and S.ALIGN_START.fullmatch(b):
                in_align = True
                align_gid += 1
                sides.append(None)
                blocks.append("align_skip")
                block_meta.append({})
                continue
            if isinstance(b, str) and S.ALIGN_END.fullmatch(b):
                in_align = False
                sides.append(None)
                blocks.append("align_skip")
                block_meta.append({})
                continue
            new, pic = (isinstance(b, str) and sign.fullmatch(b) for sign in (S.NEW_PAGE, S.DRAWING))
            if isinstance(b, str):
                mods, b = S.parse_line_modifiers(b)
                side, b = S.side_of(b)
            else:
                mods, side = {"box": False}, None
            sides.append(side)
            if pic:  # one that is not there leaves its line empty
                seen_nonempty_prose = True
                blocks.append(int(pic[1]) if found[int(pic[1])] else take(""))
                block_meta.append({})
                continue
            if isinstance(b, list):
                seen_nonempty_prose = True
                tspans, tcovered = S.table_spans(b)
                rows_taken = [[take("" if (r_i, c_i) in tcovered else S.unescape_cell(c)) for c_i, c in enumerate(r)] for r_i, r in enumerate(b)]
                blocks.append({"rows": rows_taken, "spans": tspans, "covered": tcovered})
                block_meta.append({})
            elif new:
                blocks.append(None)
                block_meta.append({})
            else:
                has_text = bool(b.strip())
                is_first = has_text and (not seen_nonempty_prose) and (not in_align) and (total_prose_blocks > 1)
                if has_text:
                    seen_nonempty_prose = True
                line_cls, b_clean = S.classify_line(b, side=side, is_first_nonempty=is_first)
                item = take(b_clean)
                r_rgb, r_hex = None, None
                if self.pen_rules and line_cls in self.pen_rules:
                    rule = self.pen_rules[line_cls]
                    r_scale = float(rule.get("scale", 1.0))
                    r_hex = rule.get("color") if isinstance(rule.get("color"), str) else None
                    r_rgb = _parse_rgb(rule.get("color"))
                    for w_idx in range(item[3], item[3] + len(item[1])):
                        if abs(r_scale - 1.0) > 1e-3:
                            self.word_scale[w_idx] = r_scale
                        if r_rgb is not None:
                            self.word_color_rgb[w_idx] = r_rgb
                        if r_hex:
                            self.word_color_hex[w_idx] = r_hex
                if self.pen_rules and "equation" in self.pen_rules and line_cls in ("body", "question"):
                    eq_rule = self.pen_rules["equation"]
                    eq_scale = float(eq_rule.get("scale", 1.0))
                    eq_hex = eq_rule.get("color") if isinstance(eq_rule.get("color"), str) else None
                    eq_rgb = _parse_rgb(eq_rule.get("color"))
                    for w_idx in range(item[3], item[3] + len(item[1])):
                        w_atoms = flat[w_idx]
                        if w_atoms and all(akind == "formula" for _, akind, _ in w_atoms):
                            if abs(eq_scale - 1.0) > 1e-3:
                                self.word_scale[w_idx] = eq_scale
                            if eq_rgb is not None:
                                self.word_color_rgb[w_idx] = eq_rgb
                            if eq_hex:
                                self.word_color_hex[w_idx] = eq_hex
                blocks.append(item)
                block_meta.append({
                    "box": bool(mods.get("box")),
                    "align_group": align_gid if in_align else None,
                    "color_rgb": r_rgb,
                    "color_hex": r_hex,
                })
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
        if self.was and not fresh and old.size == size and old.room == room and getattr(old, "diacritics", False) == self.diacritics:
            other = {k for k in {**old.stand, **self.stand} if old.stand.get(k) != self.stand.get(k)}
            same = {n for n in self.was if not any(c in part for _, _, part in flat[n] for c in other)}
        # In another size of writing the same letters are kept and only made smaller or larger, always from the size they were drawn in.
        # So a text keeps its lines and pages when its size is tried out, and nothing has to be drawn again.
        first = (getattr(old, "master", None) or {}) if old else {}
        self.master = {n: first[k] for n, k in self.was.items() if n in same and k in first}
        resized = {}
        if self.was and not fresh and not same and getattr(old, "diacritics", False) == self.diacritics and getattr(old, "cuts", None):
            other = {k for k in {**old.stand, **self.stand} if old.stand.get(k) != self.stand.get(k)}
            for n, k in self.was.items():
                drawn_in, parts = first.get(k) or (old.size, old.drawn[k])
                if .5 <= size / drawn_in <= 1.5 and not any(c in part for _, _, part in flat[n] for c in other):
                    resized[n] = k, drawn_in, parts
        self.same, self.drawn, todo, made = same, [], len(flat) - len(same) - len(resized), 0
        # Every word has a mood of its own (size, slope, part of the ink) and keeps it when it or the text around it changes.
        moods = getattr(old, "mood", None) if old and old.hand is hand and not fresh else None
        self.mood = []
        self.cuts, cuts = [], getattr(old, "cuts", None)  # where the letters of every word are, see Hand.parts
        self.eq_fracs, old_eq = [], getattr(old, "eq_fracs", None)
        for n, w in enumerate(flat):
            k = self.was[n] if n in same or n in resized else self.near.get(n)
            self.mood.append(moods[k] if moods and k is not None else
                             (*(float(v) for v in np.clip(hand.noise.normal(size=2), -2, 2)), int(hand.noise.integers(988027))))
            if n in same and (old_eq is not None or not any(kind == "formula" for _, kind, _ in w)):
                self.drawn.append(old.drawn[self.was[n]])
                self.cuts.append(cuts[self.was[n]] if cuts else None)
                self.eq_fracs.append(old_eq[self.was[n]] if old_eq else [None] * len(w))
                continue
            if n in resized:
                k, drawn_in, parts = resized[n]
                self.master[n] = drawn_in, parts
                self.drawn.append(self.kept([zoomed(i, b, size / drawn_in) for i, b in parts], room if any(kind == "formula" for _, kind, _ in w) else 1e9))
                self.cuts.append(cuts[k])
                self.eq_fracs.append(old_eq[k] if old_eq else [None] * len(w))
                continue
            with hand.steadily(self.mood[n][2] if typing else None):
                has_formula = any(kind == "formula" for _, kind, _ in w)
                self.drawn.append(self.kept(hand.parts(w, size, diacritics=self.diacritics), room if has_formula else 1e9))
                self.cuts.append(hand.cuts)
                self.eq_fracs.append(list(hand.eq_fracs))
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
            elif self.zoom.get(str(at + k), 1) * self.word_scale.get(at + k, 1.0) > 1:
                up, down = up or .95, down or .62  # a little into the next line, as other words
            else:
                return 0, 0
            img, base = join(self.drawn[at + k], size)
            k = self.scale(at + k)
            return (max(0, int(np.ceil((v * k - step * f) / step - .05))) for v, f in ((base, up), (img.shape[0] - base, down)))

        def width(at, words, k, fat=0.0):
            return (sum(i.shape[1] for i, _ in self.drawn[at + k]) + (len(words[k]) - 1) * int(size * .16)) * self.scale(at + k, fat)

        per = lines_on(H, step, self.top, self.bottom)
        self.per, self.step = per, step
        est_lines = 0
        non_skip_blocks = 0
        for blk in blocks:
            if blk == "align_skip":
                continue
            non_skip_blocks += 1
            if blk is None:
                est_lines += max(1, per // 2)
            elif isinstance(blk, int):
                est_lines += max(3, per // 3)
            elif isinstance(blk, dict):
                est_lines += max(1, len(blk["rows"]))
            else:
                _, b_words, _, b_at = blk
                if not b_words:
                    est_lines += 1
                else:
                    est_px = sum(
                        sum(i.shape[1] for i, _ in self.drawn[b_at + k]) + size * 1.1
                        for k in range(len(b_words))
                    )
                    est_lines += max(1, int(np.ceil(est_px / max(1.0, room))))
        est_total_lines = max(1, non_skip_blocks, est_lines)

        def wrap(item, room, start_line=0, **roof):
            """Break a line into rows: [(first word, the space before each word, free lines above, free lines below, seg)]."""
            line, words, _, at = item
            out, cur, used, start = [], [], 0.0, 0
            typed = S.spaces(line)
            for k in range(len(words)):
                est_row = start_line + len(out)
                fat = fatigue_factor(est_row // per, est_row % per, per, total_lines=est_total_lines) if self.fatigue else 0.0
                r.seed(self.mood[at + k][2] * 2)  # the gap belongs to the word, so typing elsewhere does not change it
                raw_wide = width(at, words, k, fat)
                wide, space = min(room, raw_wide), hand.gap("word", .8, 1.8, 1.1) * size
                loose_eff = loose + fat * .38
                if loose_eff:
                    space *= r.uniform(1 - loose_eff, 1 + loose_eff)
                space = max(space, size * r.uniform(.92, 1.08))  # however loose the hand, two words never look like one
                space *= 1 + (min(self.zoom.get(str(at + j), 1) for j in (max(0, k - 1), k)) - 1) * .6
                if not k:  # spaces before the first word move it in
                    space = min(typed[0] * size * SPACE, max(0.0, room - wide))
                else:  # every space more than one makes the gap wider
                    space += (typed[k] - 1) * size * SPACE
                if raw_wide > room and all(kind != "formula" for _, kind, _ in words[k]):
                    full_text, char_widths = self._word_char_layout(at + k, fat)
                    if len(full_text) > 1:
                        slices = _split_long_text(full_text, char_widths, max(size, room))
                        if len(slices) > 1:
                            if cur:
                                out.append((start, cur, None))
                                cur, used, space = [], 0.0, 0
                            for idx, seg in enumerate(slices):
                                out.append((k, [space if idx == 0 else 0], seg))
                            start = k + 1
                            continue
                if cur and used + space + wide > room:
                    out.append((start, cur, None))
                    cur, used, start, space = [], 0.0, k, 0
                used += wide + space
                cur.append(space)
            if cur or not out:
                out.append((start, cur, None))
            free = [[tuple(tall(at, s + k, **roof)) for k in range(len(c))] for s, c, _ in out]
            return [(s, c, *(max([v[q] for v in f] + [0]) for q in (0, 1)), seg) for (s, c, seg), f in zip(out, free)]

        self.rows = []  # every row of the page, also the empty ones, for the pen of the user: see places()
        self.cells = {}  # word number -> the room of its rows, for words that go on in the next row
        self.words, self.tight = {}, {}  # tight: word number -> the width of its cell, for words wider than that

        def write(item, start, spaces, here, side, left, right, row, table=None, exact=False, seg=None):
            """Put one row of words between left and right. side is "left", "right" or "middle". exact: right at that side."""
            if measure:
                return
            line, words, gaps, at = item
            fat = fatigue_factor(int(here // per), int(here % per), per, total_lines=est_total_lines) if self.fatigue else 0.0
            lean_eff = lean + fat * .038
            slope_eff = slope + fat * (.022 if kind != "white" else .036)
            high_eff = high + fat * .085
            bend_eff = bend + fat * .38
            made, count, lead = [], {}, spaces[0]
            lift, lifts = 0.0, []  # up or down, a little like the word before it
            for k in range(len(spaces)):
                r.seed(self.mood[at + start + k][2] * 2 + 1)
                lift = lift * .6 + r.gauss(0, size * high_eff)
                lifts.append(lift)
            own = int(here) % 600
            if at + start in same:
                own = before.get(self.was[at + start], own)
            if table is None:
                self.lean[at + start] = own
            lean_, edge, bow = [v[own] if table is None else 0 for v in rows]
            fat_key = round(fat, 3)
            if seg is not None:
                w = start
                c0, c1 = seg
                sliced_parts, text_ = self._slice_word(at + w, c0, c1)
                angle = round((self.mood[at + w][1] * lean_eff + lean_ * slope_eff) / .002) * .002
                is_crossed = self.strike(at + w)
                bent = self.scale(at + w, fat), angle, seg, self.mood[at + w][2], press, fat_key, is_crossed
                img, base = self.laid_parts(at + w, sliced_parts, angle, seed_offset=c0 * 104729, limit=right - left, fat=fat, crossed=is_crossed)
                self.cells[at + w] = right - left
                made.append((f"{at + w}.s{c0}", at + w, [0], text_, img, base, bent))
            else:
                chunks = [[]]  # parts of one word that sit together; a number is the space before that word
                for spot in S.visual(words[start:start + len(spaces)], gaps, start, True):
                    if isinstance(spot, int):
                        chunks += [spot, []]
                    elif chunks[-1] and chunks[-1][-1][0] != spot[0]:
                        chunks.append([spot])
                    else:
                        chunks[-1].append(spot)
                for c in [c for c in chunks if c != []]:
                    if isinstance(c, int):
                        made.append(float(spaces[c - start]))
                        continue
                    if made and not isinstance(made[-1], float):
                        made.append(size * .16)
                    w = c[0][0]
                    if width(at, words, w, fat) > right - left:
                        self.tight[at + w] = right - left
                    count[w] = count.get(w, 0) + 1
                    ks, was = [k for _, k in c], seen.get(f"{self.was[at + w]}.{count[w]}") if at + w in same else None
                    angle = round((self.mood[at + w][1] * lean_eff + lean_ * slope_eff) / .002) * .002
                    is_crossed = self.strike(at + w)
                    bent = self.scale(at + w, fat), angle, self.tight.get(at + w), self.mood[at + w][2], press, fat_key, is_crossed
                    if was and was["bend"] == bent and was["parts"] == ks:
                        img, base = was["img"], was["base"]
                    else:
                        img, base = self.laid(at + w, ks, angle, fat=fat, crossed=is_crossed)
                    text_ = "".join(words[w][k][2] for _, k in sorted(c))
                    made.append((f"{at + w}.{count[w]}", at + w, ks, text_, img, base, bent))
            r.seed(f"{self.seed} {row if table is not None else own}")
            total = lead + sum(m if isinstance(m, float) else m[4].shape[1] for m in made)
            indent = 0 if table is not None or exact else r.uniform(0, 1) * min(size * .5, max(right - left - total, 0))
            if table is None and not exact:
                indent = min(indent + (edge + 1) / 2 * edge_ * size, max(right - left - total, 0))
            x = (left + right - total) / 2 if side == "middle" else right - total - indent if side == "right" else left + indent + lead
            tilt = r.uniform(-1, 1) * ((.0012 if kind != "white" else .004) * (1 + fat * 2.5))
            y0 = self.top + here % per * step - size * (.06 if kind != "white" else 0)
            for m in made:
                if isinstance(m, float):
                    x += m
                    continue
                i, word, ks, text_, img, base, bent = m
                lift = lifts[word - at - start]
                way = (x - left) / max(1, right - left)
                bow_ = lean_ * slope_eff * (x - left) + bow * bend_eff * size * np.sin(np.pi * way) - (bent[1] - lean_ * slope_eff) * img.shape[1] / 2
                self.words[i] = dict(id=i, word=word, parts=ks, text=text_, img=img, base=base, page=int(here // per), row=row, line=here,
                                     table=table, rtl=S.goes_left(line), x=int(round(x)), bend=bent,
                                     color_rgb=self.word_color_rgb.get(word), color=self.word_color_hex.get(word),
                                     y=int(round(y0 + tilt * (x - left) + lift + (bow_ if (look or fat > 0) else 0))) - base)
                x += img.shape[1]

        def rule(table, page, x0, y0, x1, y1):
            """One line of a table, drawn along a ruler with the person's pen."""
            if measure:
                return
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

        def grid(rows, n, table, tspans, tcovered):
            """Write a table under line n with colspan/rowspan support and internal border suppression.
            Returns the last line it uses."""
            pad = size * .6
            nrows, ncols = len(rows), len(rows[0])
            owner = {}
            for (ar, ac), (rs, cs) in tspans.items():
                for dr in range(rs):
                    for dc in range(cs):
                        if ar + dr < nrows and ac + dc < ncols:
                            owner[(ar + dr, ac + dc)] = (ar, ac)
            for rr in range(nrows):
                for cc in range(ncols):
                    owner.setdefault((rr, cc), (rr, cc))

            sides = [S.is_rtl(w) for r_i, row in enumerate(rows) for c_i, c in enumerate(row)
                     if (r_i, c_i) not in tcovered for w in [S.hold(c[0])[0]] if any(ch.isalpha() for ch in w)]
            rtl = bool(sides) and 2 * sum(sides) >= len(sides)  # the first column of a mostly Arabic table is on the right

            def cell_widths(item):
                _, words, _, at = item
                one = [width(at, words, k) for k in range(len(words))]
                more = size * SPACE * (sum(S.spaces(item[0])) - len(words) + 1) if words else 0
                c_most = sum(one) + 1.6 * size * max(0, len(one) - 1) + more + 2 * pad + size * .3
                c_least = min(max([size] + one) + 2 * pad + size * .3, room / 2)
                return c_most, c_least

            base_min = size + 2 * pad + size * .3
            most = [base_min] * ncols
            least = [base_min] * ncols
            for r_i in range(nrows):
                for c_i in range(ncols):
                    if (r_i, c_i) in tcovered:
                        continue
                    _, cspan = tspans.get((r_i, c_i), (1, 1))
                    if cspan == 1:
                        cm, cl = cell_widths(rows[r_i][c_i])
                        most[c_i] = max(most[c_i], cm)
                        least[c_i] = max(least[c_i], cl)
            for (r_i, c_i), (_, cspan) in tspans.items():
                if cspan > 1:
                    cm, cl = cell_widths(rows[r_i][c_i])
                    cur_m = sum(most[c_i:c_i + cspan])
                    if cm > cur_m:
                        add = (cm - cur_m) / cspan
                        for cc in range(c_i, c_i + cspan):
                            most[cc] += add
                    cur_l = sum(least[c_i:c_i + cspan])
                    if cl > cur_l:
                        add = (cl - cur_l) / cspan
                        for cc in range(c_i, c_i + cspan):
                            least[cc] += add

            if sum(most) <= room:
                k = max(1, min(1.5, .7 * room / sum(most)))
                wide = [w * k for w in most]
            elif sum(least) < room:
                wide, left_w, todo = [0] * len(most), room, len(most)
                for c in sorted(range(len(most)), key=lambda c: most[c]):  # narrow columns stay on one line
                    others = sum(least[d] for d in range(len(most)) if not wide[d] and d != c)
                    wide[c] = min(most[c], max(least[c], min(left_w / todo, left_w - others)))
                    left_w, todo = left_w - wide[c], todo - 1
            else:
                wide = [w * room / sum(least) for w in least]

            edge = np.cumsum([self.margin_left + (room - sum(wide)) / 2] + (wide[::-1] if rtl else wide))
            col_spans = list(zip(edge, edge[1:]))[::-1 if rtl else 1]

            def span_x(c, cspan):
                a1, b1 = col_spans[c]
                a2, b2 = col_spans[c + cspan - 1]
                return min(a1, a2), max(b1, b2)

            low = step * .34  # a border runs this far below the line the letters stand on
            folds_map = {}
            for r_i in range(nrows):
                for c_i in range(ncols):
                    if (r_i, c_i) in tcovered:
                        continue
                    _, cspan = tspans.get((r_i, c_i), (1, 1))
                    a, b = span_x(c_i, cspan)
                    folds_map[(r_i, c_i)] = wrap(rows[r_i][c_i], max(size, b - a - 2 * pad), up=.6, down=.2)

            highs = [1] * nrows
            for (r_i, c_i), fold in folds_map.items():
                rspan, _ = tspans.get((r_i, c_i), (1, 1))
                need = sum(1 + f[2] + f[3] for f in fold)
                if rspan == 1:
                    highs[r_i] = max(highs[r_i], need)
            for (r_i, c_i), fold in sorted(folds_map.items(), key=lambda kv: kv[0][0] + tspans.get(kv[0], (1, 1))[0]):
                rspan, _ = tspans.get((r_i, c_i), (1, 1))
                if rspan > 1:
                    need = sum(1 + f[2] + f[3] for f in fold)
                    avail = sum(highs[r_i:r_i + rspan])
                    if need > avail:
                        highs[r_i + rspan - 1] += need - avail

            if sum(highs) <= per < (n + 1) % per + sum(highs):  # a table that fits on one page is not split
                n += per - (n + 1) % per

            # Assign line ranges and pages to every row first
            row_top, row_bot, row_page = [0] * nrows, [0] * nrows, [0] * nrows
            page_groups: list[tuple[int, int, int]] = []  # (page, q_start, q_end)
            cur_page, g_start = None, 0
            for q in range(nrows):
                high = highs[q]
                over = (n + 1) % per + high > per and (n + 1) % per
                if over:
                    n += per - (n + 1) % per
                p = (n + 1) // per
                if cur_page is not None and p != cur_page:
                    page_groups.append((cur_page, g_start, q - 1))
                    g_start = q
                cur_page = p
                row_top[q], row_bot[q], row_page[q] = n + 1, n + high, p
                n += high
            if cur_page is not None:
                page_groups.append((cur_page, g_start, nrows - 1))

            def y_top_of(q):
                return self.top + row_top[q] % per * step - step + low

            def y_bot_of(q):
                return self.top + row_bot[q] % per * step + low

            def log_col(v):
                return (ncols - 1 - v) if rtl else v

            # Draw borders per page group, suppressing internal lines inside merged rectangles
            for p, q_start, q_end in page_groups:
                # Top outer border
                yt = y_top_of(q_start)
                rule(table, p, edge[0], yt, edge[-1], yt)
                # Horizontal borders below each row q in q_start..q_end
                for q in range(q_start, q_end + 1):
                    yb = y_bot_of(q)
                    if q == q_end:
                        rule(table, p, edge[0], yb, edge[-1], yb)
                    else:
                        v = 0
                        while v < ncols:
                            if owner[(q, log_col(v))] != owner[(q + 1, log_col(v))]:
                                v0 = v
                                while v < ncols and owner[(q, log_col(v))] != owner[(q + 1, log_col(v))]:
                                    v += 1
                                rule(table, p, edge[v0], yb, edge[v], yb)
                            else:
                                v += 1
                # Vertical borders for each visual grid line vx in 0..ncols
                for vx in range(ncols + 1):
                    x = edge[vx]
                    if vx == 0 or vx == ncols:
                        rule(table, p, x, y_top_of(q_start), x, y_bot_of(q_end))
                    else:
                        c_l, c_r = log_col(vx - 1), log_col(vx)
                        q = q_start
                        while q <= q_end:
                            if owner[(q, c_l)] != owner[(q, c_r)]:
                                qa = q
                                while q <= q_end and owner[(q, c_l)] != owner[(q, c_r)]:
                                    q += 1
                                rule(table, p, x, y_top_of(qa), x, y_bot_of(q - 1))
                            else:
                                q += 1

            # Place anchor cell contents
            for q in range(nrows):
                for c in range(ncols):
                    if (q, c) in tcovered:
                        continue
                    rspan, cspan = tspans.get((q, c), (1, 1))
                    item = rows[q][c]
                    fold = folds_map[(q, c)]
                    a, b = span_x(c, cspan)
                    q_end = q
                    while q_end + 1 < min(nrows, q + rspan) and row_page[q_end + 1] == row_page[q]:
                        q_end += 1
                    span_high = row_bot[q_end] - row_top[q] + 1
                    need = sum(1 + f[2] + f[3] for f in fold)
                    spare = max(0, span_high - need)
                    here = (row_top[q] - 1) + (spare / 2 if kind == "white" else spare // 2)
                    for start, spaces, above, below, seg in fold:
                        here += 1 + above
                        self.rows.append(dict(key=f"t{table}.{q}.{c}", at=here, top=row_top[q], end=row_bot[q_end], line=(q, c),
                                              first=item[3] + start, start=start, count=len(spaces), left=a + pad, right=b - pad,
                                              rtl=S.goes_left(item[0]) if item[0] else rtl, side="middle" if len(fold) == 1 else None))
                        if spaces:
                            side = "middle" if len(fold) == 1 else "right" if S.goes_left(item[0]) else "left"
                            write(item, start, spaces, here, side, a + pad, b - pad, f"t{table}.{q}.{c}", table, seg=seg)
                        here += below
            return n

        # drawings: every shape, line and label is a word of its own, see drawing.py
        self.pics, count = {}, {}

        n, tables = -1, 0
        align_rows: dict[int, list[int]] = {}
        boxed_lines: list[tuple[list[int], tuple[int, int, int] | None, str | None]] = []
        for block, at, own, meta in zip(blocks, at, sides, block_meta):
            if block == "align_skip":
                continue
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
                x = self.margin_left + (room - w) / 2
                for p in pic["parts"]:
                    self.words[f"{i}.{p['id']}"] = dict(id=f"{i}.{p['id']}", word=None, parts=[], text="", bend=p["n"], img=p["img"], base=p["img"].shape[0],
                                                        page=(n + 1) // per, row=n + deep, table=None, rtl=False, x=int(round(x + p["x"])),
                                                        y=int(round(y + p["y"])), drawing=i, kind=p["kind"])
                self.pics[i] = dict(n=block, k=pic["k"], frame=pic["frame"], x=x, y=y, page=(n + 1) // per, room=((per - .3) * step * .94) / pic["k"], data=found[block])
                self.rows.append(dict(key=n + deep, at=n + deep, top=n + 1, end=n + deep, line=at, cell=None, last=at, first=0, start=0, count=0,
                                      left=self.margin_left, right=W - self.margin_right, rtl=rtl, side=None, spot=None, held=True))
                n += deep
                continue
            if isinstance(block, dict):
                self.lines[f"t{tables}"] = at, 0, up
                begin = len(self.rows)
                n, tables = grid(block["rows"], n, tables, block["spans"], block["covered"]), tables + 1
                marks = [k for k in range(at, len(lines)) if not re.fullmatch(r"[\s|:-]*-[\s|:-]*", lines[k])]
                last = at
                while last + 1 < len(lines) and re.fullmatch(r"\s*\|.*\|\s*", lines[last + 1]):
                    last += 1
                for one in self.rows[begin:]:
                    q, c = one["line"]
                    one.update(line=marks[q], cell=c, last=last)
                continue
            line = block[0]
            left, right = self.margin_left, W - self.margin_right
            if line.strip():
                rtl = S.goes_left(line)
            spot = self.margin_left + room * own / 100 if isinstance(own, int) else None  # [at 40]: the words start here
            if spot is not None:
                left, right = (left, max(spot, left + room * .15)) if rtl else (min(spot, right - room * .15), right)
                own = None
            side = own or ("middle" if re.fullmatch(r"\s*(\$\$.+\$\$|\\\[.+\\\])\s*", line)
                    else align if align != "auto" else "right" if rtl else "left")
            block_row_keys: list[int] = []
            folds = wrap(block, right - left, start_line=n + 1)
            if meta.get("box"):  # a free line between the frame and the text next to it
                if n >= 0 and (n + 1) % per and at and lines[at - 1].strip() and not S.parse_line_modifiers(lines[at - 1])[0]["box"]:
                    folds[0] = (*folds[0][:2], max(1, folds[0][2]), *folds[0][3:])
                if at + 1 < len(lines) and lines[at + 1].strip():
                    folds[-1] = (*folds[-1][:3], max(1, folds[-1][3]), folds[-1][4])
            for start, spaces, above, below, seg in folds:
                n += 1 + above
                if above + below and n % per + below >= per:  # a tall formula does not hang over the edge
                    n += per - n % per + above
                self.rows.append(dict(key=n, at=n, top=n - above, end=n + below, line=at, cell=None, last=at, first=block[3] + start, start=start,
                                      count=len(spaces), left=left, right=right, rtl=rtl, side=side, spot=spot))
                if spaces:
                    self.lines[n] = at, start, up and not start
                    write(block, start, spaces, n, side, left, right, n, exact=spot is not None, seg=seg)
                    block_row_keys.append(n)
                n += below
            if block_row_keys:
                if meta.get("align_group") is not None:
                    align_rows.setdefault(meta["align_group"], []).extend(block_row_keys)
                if meta.get("box"):
                    boxed_lines.append((block_row_keys, meta.get("color_rgb"), meta.get("color_hex")))

        # Align '=' vertically within each [align]...[/align] block
        for _, rkeys in align_rows.items():
            entries = []
            for rk in rkeys:
                ws = sorted([w for w in self.words.values() if w["row"] == rk and w["word"] is not None], key=lambda q: q["x"])
                if not ws:
                    continue
                eq_x = self._row_equals_x(ws)
                if eq_x is not None:
                    min_x = min(w["x"] for w in ws)
                    max_x = max(w["x"] + w["img"].shape[1] for w in ws)
                    entries.append((rk, ws, eq_x, min_x, max_x))
            if not entries:
                continue
            lo = max(self.margin_left + (eq_x - min_x) for _, _, eq_x, min_x, _ in entries)
            hi = min((W - self.margin_right) - (max_x - eq_x) for _, _, eq_x, _, max_x in entries)
            target_x = max(eq_x for _, _, eq_x, _, _ in entries)
            if lo <= hi:
                target_x = min(hi, max(lo, target_x))
            for rk, ws, eq_x, min_x, max_x in entries:
                dx = int(round(target_x - eq_x))
                if min_x + dx < self.margin_left:
                    dx = int(round(self.margin_left - min_x))
                if max_x + dx > W - self.margin_right:
                    dx = int(round(W - self.margin_right - max_x))
                for w in ws:
                    w["x"] += dx
                self.align_eq_x[rk] = eq_x + dx

        self.settle(step, size)

        # Draw organic hand-sketched answer boxes around [box]-prefixed lines
        for rkeys, c_rgb, c_hex in boxed_lines:
            by_page: dict[int, list[dict]] = {}
            for w in self.words.values():
                if w["row"] in rkeys and w["word"] is not None:
                    by_page.setdefault(w["page"], []).append(w)
            for page_idx, ws in by_page.items():
                x0 = min(w["x"] for w in ws)
                y0 = min(w["y"] for w in ws)
                x1 = max(w["x"] + w["img"].shape[1] for w in ws)
                y1 = max(w["y"] + w["img"].shape[0] for w in ws)
                pad = max(6.0, 0.25 * size)
                pen_px = max(1.2, hand.pen * size)
                sp = max(6, int(round(pen_px * 2.5)))
                rx0 = max(sp, int(round(x0 - pad)))
                ry0 = max(sp, int(round(y0 - pad)))
                rx1 = min(W - sp, int(round(x1 + pad)))
                ry1 = min(H - sp, int(round(y1 + pad)))
                cx0, cy0 = rx0 - sp, ry0 - sp
                cw, ch = max(4, (rx1 - rx0) + 2 * sp), max(4, (ry1 - ry0) + 2 * sp)
                bid = f"b{rkeys[0]}.{page_idx + 1}"
                bseed = zlib.crc32(f"{self.seed} {bid}".encode())
                brng = random.Random(bseed)
                sheet = drawing.Paper(cw, ch, pen_px, brng, shake=0.95)
                j = lambda: brng.uniform(-pen_px * 0.35, pen_px * 0.35)
                lx, ty, rx, by = float(sp), float(sp), float(cw - sp), float(ch - sp)
                sheet.stroke([(lx + j(), ty + j()), (rx + j(), ty + j())], bow=0.008, end=pen_px * 0.45)
                sheet.stroke([(rx + j(), ty + j()), (rx + j(), by + j())], bow=0.008, end=pen_px * 0.45)
                sheet.stroke([(rx + j(), by + j()), (lx + j(), by + j())], bow=0.008, end=pen_px * 0.45)
                sheet.stroke([(lx + j(), by + j()), (lx + j(), ty + j())], bow=0.008, end=pen_px * 0.45)
                bimg = inked(sheet.ink()[:ch, :cw], bseed, size, pen_px, PRESS[press])
                self.words[bid] = dict(
                    id=bid, word=None, parts=[], text="",
                    bend=(self.seed, bid, cw, ch, size, press, c_hex),
                    img=bimg, base=0, page=page_idx, row=rkeys[0], table=None, rtl=False,
                    x=cx0, y=cy0, color_rgb=c_rgb, color=c_hex,
                )

        self.pages = max(0, n) // per + 1
        self.end = n, rtl
        r.setstate(after)

    def settle(self, step, size):
        """Keep the lines apart: every line follows the slope of the one above it, and no word lies on a word of that line.
        Only the lower line moves, so that a change does not move what is above it."""
        columns = {}
        for w in self.words.values():
            if w["word"] is not None:
                columns.setdefault((w["page"], w["row"] if w["table"] is not None else None), {}).setdefault(w["line"], []).append(w)
        for lines in columns.values():
            above = None  # number of the line, its words, where they are, how far each is from the line it should stand on
            for n in sorted(lines):
                ws = sorted(lines[n], key=lambda w: w["x"])
                stand = self.top + n % self.per * step - size * (.06 if self.kind != "white" else 0)
                xs = [w["x"] + w["img"].shape[1] / 2 for w in ws]
                off = [w["y"] + w["base"] - stand for w in ws]
                if above and n - above[0] < 3:
                    far = step * .09 * (n - above[0])
                    off = [min(max(v, o - far), o + far) for v, o in zip(off, np.interp(xs, above[2], above[3]))]
                    for w, v in zip(ws, off):
                        w["y"] = int(round(stand + v)) - w["base"]
                    down = [self.clear(w, above[1], int(step * .22)) for w in ws]
                    for k, w in enumerate(ws):  # the words beside it go along a little, so that none jumps out of its line
                        d = max(down[k], *(int(down[j] * .5) for j in (k - 1, k + 1) if 0 <= j < len(ws)), 0)
                        w["y"] += d
                        off[k] += d
                above = n, ws, xs, off

    @staticmethod
    def clear(w, others, most):
        """How many pixels a word has to go down until its ink is free of these words, at most so many."""
        img, x, y = w["img"], w["x"], w["y"]
        near = []
        for o in others:
            a, b = max(x, o["x"]), min(x + img.shape[1], o["x"] + o["img"].shape[1])
            if a < b and o["y"] + o["img"].shape[0] > y - 2:
                near.append((img[:, a - x:b - x] > .2, o["img"][:, a - o["x"]:b - o["x"]] > .2, o["y"]))
        need = 0
        for mine, its, top in near:
            # in every column: the lowest ink of the word above, and the highest of this one
            both = mine.any(0) & its.any(0)
            if both.any():
                low = top + its.shape[0] - 1 - its[::-1].argmax(0)
                need = max(need, int((low - (y + mine.argmax(0)))[both].max()) + 3)
        if need <= most:
            return max(0, need)

        def touch(d):
            n = 0
            for mine, its, top in near:
                a, b = max(y + d, top), min(y + d + mine.shape[0], top + its.shape[0])
                if a < b:
                    n += int((mine[a - y - d:b - y - d] & its[a - top:b - top]).sum())
            return n
        return min(range(0, most + 1, 2), key=lambda d: (touch(d), d))

    def _row_equals_x(self, ws: list[dict]) -> float | None:
        """Locate the horizontal x-coordinate of the first '=' glyph across the placed words of a row."""
        gap_px = max(1, int(self.size * .16))
        for w in ws:
            w_idx = w["word"]
            if w_idx is None:
                continue
            parts = w["parts"]
            drawn = self.drawn[w_idx]
            fracs = self.eq_fracs[w_idx] if w_idx < len(self.eq_fracs) else None
            # Check formula parts first using exact recorded eq_frac
            if fracs:
                total_raw = sum(drawn[k][0].shape[1] for k in parts) + max(0, len(parts) - 1) * gap_px
                offset = 0.0
                for p_i, k in enumerate(parts):
                    pw = drawn[k][0].shape[1]
                    if k < len(fracs) and fracs[k] is not None:
                        part_frac = (offset + fracs[k] * pw) / max(1.0, total_raw)
                        return float(w["x"] + part_frac * w["img"].shape[1])
                    offset += pw + gap_px
            # Fallback: plain text '=' inside a non-formula word
            txt = w["text"]
            if "=" in txt:
                idx = txt.index("=")
                frac = (idx + 0.5) / max(1, len(txt))
                return float(w["x"] + frac * w["img"].shape[1])
        return None

    def places(self, raw):
        """Where the pen can stand on the page: every row with its places in the text the user typed, and where the parts
        of the words are in that text (self.spots). The places count as in the browser."""
        text, at = S.origin(raw, keep_diacritics=self.diacritics)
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
            more.append(dict(key=n, at=n, top=n, end=n, line=k, cell=None, last=k, first=0, start=0, count=0, left=self.margin_left,
                             right=self.W - self.margin_right, rtl=rtl, side=None, spot=None))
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
        return x, y, img, own or w.get("color_rgb"), w["page"] + far, 1 - .1 * max(0, dark)

    def strike(self, n):
        """How a word is crossed out, as a number; 0 if it is not."""
        return self.mood[self.crossed[n]][2] + 1 if n in self.crossed else 0

    def scale(self, n, fat: float = 0.0):
        eff_big = self.big + fat * .11
        return (1 + self.mood[n][0] / 2 * eff_big * 1.5) * (1 + .055 * fat) * self.zoom.get(str(n), 1) * self.word_scale.get(n, 1.0)

    def _word_char_layout(self, word_idx: int, fat: float = 0.0) -> tuple[str, list[float]]:
        """Return (concatenated_text, per_char_scaled_widths) for a non-formula word."""
        k = self.scale(word_idx, fat)
        parts_meta = self.flat[word_idx]
        drawn_parts = self.drawn[word_idx]
        cuts_parts = self.cuts[word_idx]
        text_out: list[str] = []
        widths_out: list[float] = []
        for p_idx, (_, _, run) in enumerate(parts_meta):
            img, _ = drawn_parts[p_idx]
            w_px = img.shape[1] * k
            cuts = cuts_parts[p_idx] if cuts_parts and p_idx < len(cuts_parts) else None
            if cuts is not None and len(cuts) == len(run) - 1:
                bounds = [0.0] + list(cuts) + [1.0]
            else:
                bounds = [i / max(1, len(run)) for i in range(len(run) + 1)]
            for i, ch in enumerate(run):
                text_out.append(ch)
                widths_out.append(max(1.0, (bounds[i + 1] - bounds[i]) * w_px))
        return "".join(text_out), widths_out

    def _slice_word(self, word_idx: int, c0: int, c1: int) -> tuple[list[tuple[np.ndarray, int]], str]:
        """Slice drawn parts of word_idx for character range [c0:c1]."""
        parts_meta = self.flat[word_idx]
        drawn_parts = self.drawn[word_idx]
        cuts_parts = self.cuts[word_idx]
        sliced: list[tuple[np.ndarray, int]] = []
        sub_text: list[str] = []
        offset = 0
        for p_idx, (_, ar, run) in enumerate(parts_meta):
            p_len = len(run)
            lo = max(0, c0 - offset)
            hi = min(p_len, c1 - offset)
            offset += p_len
            if hi <= lo:
                continue
            sub_text.append(run[lo:hi])
            img, base = drawn_parts[p_idx]
            W = img.shape[1]
            cuts = cuts_parts[p_idx] if cuts_parts and p_idx < len(cuts_parts) else None
            if cuts is not None and len(cuts) == p_len - 1:
                bounds = [0.0] + list(cuts) + [1.0]
            else:
                bounds = [i / max(1, p_len) for i in range(p_len + 1)]
            if ar:
                x0 = int(round((1.0 - bounds[hi]) * W))
                x1 = int(round((1.0 - bounds[lo]) * W))
            else:
                x0 = int(round(bounds[lo] * W))
                x1 = int(round(bounds[hi] * W))
            x0 = max(0, min(W - 1, x0))
            x1 = max(x0 + 1, min(W, x1))
            sliced.append((img[:, x0:x1].copy(), base))
        return sliced, "".join(sub_text)

    def laid_parts(self, n, parts, angle, seed_offset=0, limit=None, fat: float = 0.0, crossed: int = 0):
        """Lay out explicit parts (used for long-word wrapped slices) with scale, slope, and ink."""
        k, zoom = self.scale(n, fat), self.zoom.get(str(n), 1)
        if limit is not None and sum(i.shape[1] for i, _ in parts) * k > limit:
            parts = self.fit(parts, limit / k)
        img, base = join(parts, self.size)
        if k != 1 or angle:
            (h, w), drop = img.shape, angle * img.shape[1] * k
            up = int(np.ceil(max(0, -drop)))
            img = cv2.warpAffine(img, np.float32([[k, 0, 0], [angle * k, k, up]]),
                                 (max(1, round(w * k)), int(np.ceil(h * k + abs(drop))) + 1), flags=cv2.INTER_LINEAR)
            base = int(round(base * k)) + up
        if zoom > 1:
            img = np.clip((img - .5) * min(zoom, 3) ** .8 + .5 - .12 * min(1, zoom - 1), 0, 1)
        elif zoom < 1:
            img = np.clip(img * zoom ** -.5, 0, 1)
        pen_px = self.hand.pen * self.size * zoom ** .8
        img = inked(img, self.mood[n][2] + seed_offset, self.size * zoom, pen_px, PRESS[self.press] * (1 + fat * .2))
        if fat > 0:
            img = np.clip(img * (1.0 - .24 * fat), 0.0, 1.0)
        if crossed:
            img, base = struck(img, base, pen_px, self.mood[n][2] + seed_offset + 7919, crossed)
        return img, base

    def laid(self, n, ks, angle, fat: float = 0.0, crossed: int = 0):
        """These parts of a word as they lie on the page: in their size, along the slope of the line, in ink."""
        k, parts, zoom = self.scale(n, fat), self.drawn[n], self.zoom.get(str(n), 1)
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
        pen_px = self.hand.pen * self.size * zoom ** .8
        img = inked(img, self.mood[n][2] + ks[0] * 104729, self.size * zoom, pen_px, PRESS[self.press] * (1 + fat * .2))
        if fat > 0:
            img = np.clip(img * (1.0 - .24 * fat), 0.0, 1.0)
        if crossed:
            img, base = struck(img, base, pen_px, self.mood[n][2] + ks[0] * 104729 + 7919, crossed)
        return img, base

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
        """Draw one word with other letter shapes, in the same place. Returns its pieces: a long word can go over several rows."""
        w = self.words[i]
        n = w["word"]
        if n is None:  # a line of a table, or a part of a drawing: that one changes with its drawing
            return [w]
        formula_ = any(kind == "formula" for _, kind, _ in self.flat[n])
        new = self.kept(self.hand.parts(self.flat[n], self.size, diacritics=self.diacritics), self.room if formula_ else 1e9)
        self.drawn[n], self.cuts[n], self.eq_fracs[n] = new, self.hand.cuts, list(self.hand.eq_fracs)
        self.master.pop(n, None)
        if n in self.crossed:  # another strike too
            self.mood[n] = (*self.mood[n][:2], int(self.hand.noise.integers(988027)))
        crossed, out = self.strike(n), []
        for w in [w for w in self.words.values() if w["word"] == n and (n in self.cells or w["id"] == i)]:
            fat = w["bend"][5] if len(w["bend"]) > 5 else 0.0
            if n in self.cells:
                c0, c1 = w["bend"][2]
                img, base = self.laid_parts(n, self._slice_word(n, c0, c1)[0], w["bend"][1], seed_offset=c0 * 104729, limit=self.cells[n], fat=fat, crossed=crossed)
            else:
                img, base = self.laid(n, w["parts"], w["bend"][1], fat=fat, crossed=crossed)
            if w["rtl"]:
                w["x"] += w["img"].shape[1] - img.shape[1]
            w.update(y=w["y"] + w["base"] - base, img=img, base=base, bend=(*w["bend"][:3], self.mood[n][2], *w["bend"][4:6], crossed))
            out.append(w)
        return out

    def render(self, color=(24, 42, 120), changes=None, tell=lambda what, done, total: None, only=None):
        """Page pictures. changes: {word id: (moved right, moved down, color or None, pages further, thickness, darkness)}.
        only: the number of the one page to draw."""
        W, H, pages, changes = self.W, self.H, [], changes or {}
        is_template = templates.parse_kind(self.kind) is not None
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
                ink_color = np.array(own or color, np.float32) * deep
                if is_template:
                    ink_rgb = np.clip(ink_color / 255.0, 0.0, 1.0)
                    page[spot] = page[spot] * (1.0 - alpha * (1.0 - ink_rgb))
                else:
                    page[spot] = page[spot] * (1 - alpha) + ink_color * alpha
            pages.append(Image.fromarray(np.clip(page, 0, 255).astype(np.uint8)))
        return pages


def fit_pages_report(
    hand,
    text: str,
    target_pages: int,
    kind: str = "white",
    page: str = "a4",
    spacing_mm: float | None = None,
    size_mm: float | None = None,
    margin_mm: float | None = None,
    **layout_kwargs,
) -> dict:
    """Search bounded readable adjustments (±22% size/spacing, margins 10..25 mm) to fit text into target_pages,
    returning a structured feasibility report with current_pages and min_pages/max_pages."""
    if not isinstance(target_pages, int) or isinstance(target_pages, bool) or target_pages < 1:
        raise ValueError("target_pages must be an integer >= 1")

    mm = DPI / 25.4
    _, _, _, step, size, margin = measures(kind, page, spacing_mm, size_mm, margin_mm)
    base_spacing = float(spacing_mm) if spacing_mm is not None else step / mm
    base_size = float(size_mm) if size_mm is not None else size / mm
    base_margin = float(margin_mm) if margin_mm is not None else margin / mm
    mg_start = min(25.0, max(10.0, base_margin))

    # Every try uses the letters of the first layout, made smaller or larger, so the answer holds for the page that is made of them.
    old = layout_kwargs.pop("old", None)

    def _layout(sp: float | None, sz: float | None, mg: float | None) -> Layout:
        return Layout(hand, text, kind=kind, page=page, spacing_mm=sp, size_mm=sz, margin_mm=mg, old=old, measure=True, **layout_kwargs)

    def _min_ext_pages(cur_lay: Layout) -> int:
        if cur_lay.pages <= 1:
            return 1
        min_lay = _layout(round(base_spacing * 0.78, 2), round(base_size * 0.78, 2), 10.0)
        return min_lay.pages

    old = base_lay = _layout(spacing_mm, size_mm, margin_mm)
    if base_lay.pages == target_pages:
        return {
            "ok": True,
            "size_mm": round(base_size, 2),
            "spacing_mm": round(base_spacing, 2),
            "margin_mm": round(base_margin, 2),
            "pages": base_lay.pages,
            "base": base_lay,
            "current_pages": base_lay.pages,
            "min_pages": _min_ext_pages(base_lay),
        }

    shrink = base_lay.pages > target_pages
    sp_ext = round(base_spacing * (0.78 if shrink else 1.22), 2)
    sz_ext = round(base_size * (0.78 if shrink else 1.22), 2)
    mg_ext = 10.0 if shrink else 25.0

    ext_lay = _layout(sp_ext, sz_ext, mg_ext)
    if shrink and ext_lay.pages > target_pages:
        return {
            "ok": False,
            "reason": "too_much_content",
            "target_pages": target_pages,
            "current_pages": base_lay.pages,
            "min_pages": ext_lay.pages,
        }
    if not shrink and ext_lay.pages < target_pages:
        return {
            "ok": False,
            "reason": "too_little_content",
            "target_pages": target_pages,
            "current_pages": base_lay.pages,
            "max_pages": ext_lay.pages,
        }

    min_ext_pages = ext_lay.pages if shrink else _min_ext_pages(base_lay)

    lo, hi = 0.0, 1.0
    best: tuple[float, int, float, float, float, Layout] = (1.0, ext_lay.pages, sp_ext, sz_ext, mg_ext, ext_lay)
    for _ in range(6):
        mid = (lo + hi) / 2.0
        sp = round(base_spacing + mid * (sp_ext - base_spacing), 2)
        sz = round(base_size + mid * (sz_ext - base_size), 2)
        mg = round(mg_start + mid * (mg_ext - mg_start), 2)
        lay = _layout(sp, sz, mg)
        reached = (lay.pages <= target_pages) if shrink else (lay.pages >= target_pages)
        if reached:
            hi = mid
            if lay.pages == target_pages or best[1] != target_pages:
                best = (mid, lay.pages, sp, sz, mg, lay)
        else:
            lo = mid

    if best[1] == target_pages:
        return {
            "ok": True,
            "size_mm": best[3],
            "spacing_mm": best[2],
            "margin_mm": best[4],
            "base": base_lay,
            "pages": best[1],
            "current_pages": base_lay.pages,
            "min_pages": min_ext_pages,
        }

    # Fine-tune spacing/margin at fixed size (fast via old=cache) if a discrete page jump skipped target_pages.
    _, _, best_sp, best_sz, best_mg, best_lay = best
    sp_lo, sp_hi = sorted((round(base_spacing * 0.78, 2), round(base_spacing * 1.22, 2)))
    for frac in (0.15, 0.3, 0.5, 0.7, 0.85):
        sp_try = round(best_sp + frac * (base_spacing - best_sp), 2)
        sp_try = min(sp_hi, max(sp_lo, sp_try))
        mg_try = round(best_mg + frac * (mg_start - best_mg), 2)
        mg_try = min(25.0, max(10.0, mg_try))
        lay = _layout(sp_try, best_sz, mg_try)
        if lay.pages == target_pages:
            return {
                "ok": True,
                "size_mm": best_sz,
                "spacing_mm": sp_try,
                "margin_mm": mg_try,
                "base": base_lay,
                "pages": lay.pages,
                "current_pages": base_lay.pages,
                "min_pages": min_ext_pages,
            }

    if shrink:
        return {
            "ok": False,
            "reason": "too_much_content",
            "target_pages": target_pages,
            "current_pages": base_lay.pages,
            "min_pages": min_ext_pages,
        }
    return {
        "ok": False,
        "reason": "too_little_content",
        "target_pages": target_pages,
        "current_pages": base_lay.pages,
        "max_pages": ext_lay.pages,
    }


def fit_pages(
    hand,
    text: str,
    target_pages: int,
    kind: str = "white",
    page: str = "a4",
    spacing_mm: float | None = None,
    size_mm: float | None = None,
    margin_mm: float | None = None,
    **layout_kwargs,
) -> dict | None:
    """Search bounded readable adjustments (±22% size/spacing, margins 10..25 mm) to fit text into target_pages."""
    rep = fit_pages_report(
        hand,
        text,
        target_pages,
        kind=kind,
        page=page,
        spacing_mm=spacing_mm,
        size_mm=size_mm,
        margin_mm=margin_mm,
        **layout_kwargs,
    )
    if not rep.get("ok"):
        return None
    return {
        "size_mm": rep["size_mm"],
        "spacing_mm": rep["spacing_mm"],
        "margin_mm": rep["margin_mm"],
        "pages": rep["pages"],
        "base": rep["base"],
    }


def save(pages: list[Image.Image], out, quality: str = "print"):
    if quality not in PDF_PRESETS:
        raise ValueError(f"unknown PDF quality preset: {quality!r} (choose {', '.join(PDF_PRESETS)})")
    target_dpi, jpeg_quality = PDF_PRESETS[quality]
    if target_dpi < DPI:
        scale = target_dpi / DPI
        out_pages = [
            p.resize((max(1, round(p.width * scale)), max(1, round(p.height * scale))), Image.LANCZOS)
            for p in pages
        ]
    else:
        out_pages = pages
    out_pages[0].save(
        out, "PDF", resolution=target_dpi, save_all=True, append_images=out_pages[1:],
        quality=jpeg_quality, creator="Unhand", producer="Unhand",
    )


def write(hand, text, out, kind="white", color=(24, 42, 120), spacing_mm=None, size_mm=None, margin_mm=None,
          align="auto", page="a4", look=1, press=2, diacritics: bool = False, fatigue: bool = False, quality: str = "print",
          pen_rules: dict | bool | None = None, old=None):
    if quality not in PDF_PRESETS:
        raise ValueError(f"unknown PDF quality preset: {quality!r} (choose {', '.join(PDF_PRESETS)})")
    pages = Layout(hand, text, kind, page, spacing_mm, size_mm, margin_mm, align, look=look, press=press,
                   diacritics=diacritics, fatigue=fatigue, pen_rules=pen_rules, old=old).render(color)
    save(pages, out, quality=quality)
    return pages
