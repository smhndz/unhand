"""Handwritten formulas from LaTeX or plain signs. A formula with Arabic letters and no Latin ones runs right to left."""
import re

import cv2
import numpy as np

import script as S

GREEK = dict(alpha="α", beta="β", gamma="γ", delta="δ", epsilon="ε", varepsilon="ε", zeta="ζ", eta="η", theta="θ",
             vartheta="θ", iota="ι", kappa="κ", lambda_="λ", mu="μ", nu="ν", xi="ξ", pi="π", rho="ρ", sigma="σ", tau="τ",
             upsilon="υ", phi="φ", varphi="φ", chi="χ", psi="ψ", omega="ω", Gamma="Γ", Delta="Δ", Theta="Θ", Lambda="Λ",
             Xi="Ξ", Pi="Π", Sigma="Σ", Phi="Φ", Psi="Ψ", Omega="Ω", infty="∞", partial="∂", nabla="∇", emptyset="∅",
             varnothing="∅", forall="∀", exists="∃", angle="∠", degree="°", hbar="ħ", ell="l", prime="'", percent="%")
BIN = dict(times="×", div="÷", pm="±", mp="∓", cdot="·", ast="×", cup="∪", cap="∩", circ="∘", setminus="\\", wedge="∧",
           vee="∨", oplus="⊕", otimes="⊗")
REL = dict(neq="≠", ne="≠", leq="≤", le="≤", geq="≥", ge="≥", approx="≈", equiv="≡", sim="~", simeq="≈", propto="∝",
           notin="∉", subset="⊂", supset="⊃", subseteq="⊆", supseteq="⊇", to="→", rightarrow="→", longrightarrow="→",
           leftarrow="←", gets="←", Rightarrow="⇒", implies="⇒", Leftrightarrow="⇔", iff="⇔", leftrightarrow="↔",
           perp="⊥", parallel="∥", mid="|", lt="<", gt=">", therefore="∴", because="∵", cong="≅", in_="∈")
BIG = dict(sum="Σ", prod="Π", int="∫", iint="∫∫", iiint="∫∫∫", oint="∮", bigcup="∪", bigcap="∩")
NAMES = set("sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln exp det dim gcd lim max min sup inf "
            "arg ker deg mod Pr".split())
LIMITS = {"lim", "max", "min", "sup", "inf", "Σ", "Π", "∪", "∩"}
SPACES = {",": .2, ":": .3, ";": .35, "!": 0, " ": .4, "quad": 1.2, "qquad": 2.4}
ACCENTS = dict(bar="bar", overline="bar", vec="vec", overrightarrow="vec", hat="hat", widehat="hat", dot="dot", ddot="ddot",
               tilde="tilde", widetilde="tilde", underline="under")
WRAPS = {"mathrm", "mathbf", "mathit", "mathbb", "mathcal", "boldsymbol", "operatorname", "displaystyle", "limits",
         "nolimits", "textstyle", "left.", "right."}
GRIDS = {"matrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": ("{", "}"), "vmatrix": ("|", "|"),
         "Vmatrix": ("|", "|"), "cases": ("{", ""), "aligned": ("", ""), "align": ("", ""), "array": ("", ""),
         "smallmatrix": ("", ""), "align*": ("", ""), "gathered": ("", "")}
SUP = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣ", "0123456789+-=()nix"))
SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₙᵢⱼ", "0123456789+-=()aeoxnij"))
HALVES = {"½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5", "⅛": "1/8"}
# signs made from other samples when the person never wrote them: base sign and what is added
MADE = {"≠": ("=", "slash"), "≤": ("<", "under"), "≥": (">", "under"), "±": ("+", "under"), "∉": ("∈", "slash"),
        "≡": ("=", "under")}
DRAWN = set("()[]{}|/\\-·'→←↔⇒⇔") | {""}  # simple strokes, drawn with the width of the pen
BINS, RELS = set("+-×÷·") | set(BIN.values()), set("=<>") | set(REL.values())
CLOSE = {"(": ")]", "[": ")]", "{": "}", "|": "|"}


class FormulaError(ValueError):
    pass


def tidy(src):
    """Plain signs to LaTeX: x² √(a+b) ½ <= ."""
    for table, mark in ((SUP, "^"), (SUB, "_")):
        src = re.sub("[" + "".join(map(re.escape, table)) + "]+",
                     lambda m: mark + "{" + "".join(table[c] for c in m.group()) + "}", src)
    for a, b in HALVES.items():
        src = src.replace(a, r"\frac{%s}{%s}" % tuple(b.split("/")))
    src = re.sub(r"√\s*\(([^()]*)\)", r"\\sqrt{\1}", src)
    src = re.sub(r"√\s*(\d+(?:\.\d+)?|\w)", r"\\sqrt{\1}", src)
    for a, b in (("<=", "≤"), (">=", "≥"), ("!=", "≠"), ("->", "→"), ("*", "×")):
        src = src.replace(a, b)
    return src


class Parser:
    def __init__(self, src):
        self.t = re.findall(r"\\[A-Za-z]+\*?|\\.|\d+(?:[.,٫]\d+)*|[ء-يٱ-ۓ]+|\s+|.", tidy(src), re.S)
        self.i = 0

    def peek(self):
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else None

    def next(self):
        t = self.peek()
        self.i += 1
        return t

    def raw(self):
        """The text of a {group}, not read as a formula."""
        if self.peek() != "{":
            return self.next() or ""
        depth, start = 0, self.i + 1
        while self.i < len(self.t):
            depth += {"{": 1, "}": -1}.get(self.t[self.i], 0)
            self.i += 1
            if not depth:
                return "".join(self.t[start:self.i - 1])
        raise FormulaError("a { has no }")

    def group(self):
        t = self.next()
        if t is None:
            raise FormulaError("the formula ends too early")
        if t == "{":
            return self.row({"}"})
        self.i -= 1
        return self.atom()

    def row(self, stop=()):
        """Everything up to one of the stop signs, which is taken too and kept in self.end."""
        out = []
        while True:
            t = self.peek()
            if t is None:
                if stop:
                    raise FormulaError(f"missing {' or '.join(sorted(stop))}")
                return ("row", out)
            if t in stop:
                self.end = self.next()
                return ("row", out)
            if t in ("^", "_"):
                self.next()
                base = out.pop() if out else ("row", [])
                part = self.group()
                if base[0] != "script":
                    base = ("script", base, None, None)
                out.append(base[:2] + ((part, base[3]) if t == "^" else (base[2], part)))
                continue
            if t in ("}", "&", r"\\"):
                raise FormulaError(f"unexpected {t}")
            out.append(self.atom())

    def atom(self):
        t = self.next()
        if t == "{":
            return self.row({"}"})
        if t in ("(", "[", "|", r"\{"):
            start, left = self.i, t[-1]
            try:
                inner = self.row({"\\" + c if c == "}" else c for c in CLOSE[left]})
                return ("fence", left, self.end[-1], inner)
            except FormulaError:  # no partner, so it is only a sign
                self.i = start
                return ("sym", left, "ord")
        if t[0] != "\\":
            if S.is_arabic(t[0]):
                return ("sym", t, "arabic")
            return ("sym", t, "bin" if t in BINS else "rel" if t in RELS else "punct" if t in ",;،؛" else
                    "big" if t in "∫∮Σ" and t != "Σ" else "ord")
        c = t[1:]
        if c in SPACES:
            return ("space", SPACES[c])
        for table, kind in ((GREEK, "ord"), (BIN, "bin"), (REL, "rel"), (BIG, "big")):
            if c in table or c + "_" in table:
                return ("sym", table.get(c) or table[c + "_"], kind)
        if c in NAMES:
            return ("sym", c, "name")
        if c in ("frac", "dfrac", "tfrac", "cfrac"):
            return ("frac", self.group(), self.group())
        if c == "binom":
            return ("fence", "(", ")", ("grid", [[self.group()], [self.group()]], "c"))
        if c == "sqrt":
            n = None
            if self.peek() == "[":
                self.next()
                n = self.row({"]"})
            return ("sqrt", self.group(), n)
        if c in ("text", "textbf", "textit", "mbox"):
            return ("text", self.raw())
        if c in ACCENTS:
            return ("accent", ACCENTS[c], self.group())
        if c in ("left", "right"):
            if c == "right":
                raise FormulaError(r"\right without \left")
            left = (self.next() or "")[-1:]
            parts, depth, start = None, 1, self.i
            while self.i < len(self.t):
                w = self.next()
                depth += {r"\left": 1, r"\right": -1}.get(w, 0)
                if not depth:
                    parts = self.t[start:self.i - 1]
                    break
            if parts is None:
                raise FormulaError(r"\left without \right")
            right = (self.next() or "")[-1:]
            return ("fence", left.strip("."), right.strip("."), parse("".join(parts)))
        if c == "begin":
            return self.grid(self.raw())
        if c in ("cdots", "ldots", "dots", "vdots", "ddots"):
            return ("dots", c)
        if c in WRAPS:
            return self.atom() if self.peek() not in (None, "}", "^", "_") else ("row", [])
        if c in "{}%$#&_|":
            return ("sym", c, "ord")
        raise FormulaError(f"unknown formula command {t}")

    def grid(self, name):
        if name not in GRIDS:
            raise FormulaError(f"unknown formula block {name}")
        if name == "array":
            self.raw()
        rows, row = [], []
        while True:
            cell = self.row({"&", r"\\", r"\end"})
            row.append(cell)
            if self.end == "&":
                continue
            rows.append(row)
            row = []
            if self.end == r"\end":
                self.raw()
                break
        if len(rows) > 1 and all(c == ("row", []) for c in rows[-1]):
            rows.pop()
        left, right = GRIDS[name]
        body = ("grid", rows, "l" if name == "cases" else "rl" if name.startswith("align") else "c")
        return ("fence", left, right, body) if left or right else body


def parse(src):
    return Parser(src).row()


def leaves(node):
    """Every text a tree needs samples for: [(is_arabic, text)]."""
    if node is None:
        return []
    if node[0] == "sym":
        return [(node[2] == "arabic", node[1])]
    if node[0] == "text":
        return [(a, r) for w in S.split_words(node[1])[0] for _, a, r in w]
    if node[0] == "dots":
        return [(False, ".")]
    if node[0] == "fence":
        return leaves(node[3])
    if node[0] == "grid":
        return [x for r in node[1] for c in r for x in leaves(c)]
    kids = node[1] if node[0] == "row" else [n for n in node[1:] if isinstance(n, tuple)]
    return [x for k in kids for x in leaves(k)]


def is_rtl(src):
    src = re.sub(r"\\(text|mbox)\w*\s*\{[^}]*\}|\\[A-Za-z]+", "", src)
    return any(S.is_arabic(c) for c in src) and not any("a" <= c.lower() <= "z" for c in src)


class Box:
    """Pictures placed around a point on the baseline. up and down are distances from it."""

    def __init__(self, w=0.0, up=0.0, down=0.0, items=()):
        self.w, self.up, self.down, self.items = w, up, down, list(items)
        self.eq_x = None

    def put(self, b, x, y=0.0):
        self.items += [(img, ix + x, iy + y) for img, ix, iy in b.items]
        self.up, self.down = max(self.up, b.up - y), max(self.down, b.down + y)
        self.w = max(self.w, x + b.w)
        if self.eq_x is None and getattr(b, "eq_x", None) is not None:
            self.eq_x = b.eq_x + x
        return self


class Writer:
    def __init__(self, hand, rtl):
        self.hand, self.rtl, self.r = hand, rtl, hand.rng

    # ---- strokes

    def pen(self, size):
        return max(1.5, self.hand.pen * self.k)

    def stroke(self, *lines):
        """Lines through points, slightly unsteady, as wide as the person's pen."""
        z, pen = 4, self.pen(0)
        pts = [np.array(p, float) for p in lines]
        full = np.vstack(pts)
        lo, hi = full.min(0) - pen * 2, full.max(0) + pen * 2
        img = np.zeros((int((hi[1] - lo[1]) * z) + 2, int((hi[0] - lo[0]) * z) + 2), np.uint8)
        for p in pts:
            fine = [p[0]]
            for a, b in zip(p, p[1:]):
                n = max(2, int(np.hypot(*(b - a)) / (pen * 1.5)))
                fine += [a + (b - a) * q / n for q in range(1, n + 1)]
            fine = np.array(fine)
            n = len(fine)
            bend = np.interp(np.arange(n), np.linspace(0, n - 1, 5), [self.r.gauss(0, 1) for _ in range(5)])
            calm = min(1, np.hypot(*(p[-1] - p[0])) / (pen * 12)) if len(p) == 2 else 1  # a short straight stroke hardly bends
            shift = np.stack([bend * .25, bend], 1) * pen * .35 * calm
            q = np.round((fine + shift - lo) * z * 8).astype(np.int32)
            for a, b in zip(q, q[1:]):
                cv2.line(img, [int(v) for v in a], [int(v) for v in b], 255, max(1, int(pen * z * self.r.uniform(.88, 1.06))),
                         cv2.LINE_AA, 3)
        h, w = max(1, img.shape[0] // z), max(1, img.shape[1] // z)
        out = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255 * .93
        return Box(full[:, 0].max(), max(0, -full[:, 1].min()), max(0, full[:, 1].max()), [(out, lo[0], lo[1])])

    def delim(self, c, up, down, size):
        """A bracket from up above the baseline to down below it."""
        h, w = up + down, min(.45 * size, .12 * (up + down) + .15 * size)
        t = np.linspace(0, 1, 13)
        y = -up + h * t
        if c in "()":
            x = w * (1 - np.sin(np.pi * t)) if c == "(" else w * np.sin(np.pi * t)
        elif c in "[]":
            a, b = (w * .7, 0) if c == "[" else (0, w * .7)
            return self.stroke([(a, -up), (b, -up), (b, down), (a, down)])
        elif c in "{}":
            x = w * (.5 + .5 * np.cos(2 * np.pi * t) * np.where(abs(t - .5) > .25, 1, 1))
            x = np.interp(t, [0, .08, .4, .5, .6, .92, 1], [w, w * .55, w * .5, 0, w * .5, w * .55, w])
            x = x if c == "{" else w - x
        else:
            x = t * 0
        return self.stroke(list(zip(x, y)))

    def glyph(self, text, size, arabic=False):
        img, base = self.hand.run(arabic, text, float(size))
        ys, xs = np.where(img > .05)
        if not len(ys):
            return Box(img.shape[1])
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        up = base - ys.min()
        return Box(img.shape[1], max(up, 0), max(img.shape[0] - up, 0), [(img, 0, -up)])

    def has(self, c):
        return self.hand.can(c)

    def sign(self, c, size):
        """An operator, centered where a fraction bar would be."""
        axis = size * .5
        if self.rtl:
            c = S.FLIP.get(c, {"→": "←", "≤": "≥", "≥": "≤", "⇒": "⇐"}.get(c, c))
        w = size * .9
        if self.has(c):
            b = self.glyph(c, size)
        elif c in MADE:
            base, how = MADE[c]
            b = self.sign(base, size)
            top, low = -b.up, b.down
            if how == "slash":
                return b.put(self.stroke([(b.w * .72, top - size * .22), (b.w * .28, low + size * .22)]), 0)
            b.put(self.stroke([(0, low + size * .2), (b.w, low + size * .16)]), 0)
        elif c == "-":
            b = self.stroke([(0, 0), (w * .75, 0)])
        elif c == "·":
            b = self.glyph(".", size) if self.has(".") else self.stroke([(0, 0), (1, 1)])
        elif c in "→←↔⇒⇔⇐":
            thin = c in "→←↔"
            q, e, lines = w * (1.5 if thin else 1.9), w * (.3 if thin else .5), []
            for dy in [0] if thin else [-e * .5, e * .5]:  # the two strokes stop where the head begins
                a, b = (0 if c in "→⇒" else abs(dy)), (0 if c in "←⇐" else abs(dy))
                lines.append([(a, dy), (q - b, dy)])
            if c in "→↔⇒⇔":
                lines.append([(q - e, -e), (q, 0), (q - e, e)])
            if c in "←↔⇔⇐":
                lines.append([(e, -e), (0, 0), (e, e)])
            b = self.stroke(*lines)
        else:
            b = self.glyph(c, size)  # says which sample is missing
        return Box().put(b, 0, (b.up - b.down) / 2 - axis)

    # ---- structures

    def many(self, parts, size):
        """Boxes in reading order with the space after each."""
        out, x = Box(), 0.0
        parts = [p for p in parts if p]
        for n, (b, gap) in enumerate(parts[::-1] if self.rtl else parts):
            if self.rtl and n:
                x += parts[::-1][n][1]
            out.put(b, x)
            x += b.w + (gap if not self.rtl else 0)
        return out

    def row(self, nodes, size):
        merged = []
        for n in nodes:  # letters and digits that stand together are written together
            last = merged[-1] if merged else None
            if n[0] == "sym" and n[2] == "ord" and last and last[0] == "sym" and last[2] == "ord" \
                    and all(c.isalnum() for c in n[1] + last[1]) and n[1][0].isdigit() == last[1][-1].isdigit():
                merged[-1] = ("sym", last[1] + n[1], "ord")
            else:
                merged.append(n)
        parts, before = [], "open"
        for n in merged:
            core = n[1] if n[0] == "script" else n
            kind = core[2] if core[0] == "sym" else core[0]
            if kind == "bin" and before in ("open", "bin", "rel", "punct"):
                kind = "sign"
            gap = {"bin": .32, "rel": .42, "punct": .35, "name": .3, "big": .28, "space": 0, "sign": .1,
                   "text": .25}.get(kind, .14) * size
            if kind in ("bin", "rel", "text") and parts:
                parts[-1] = (parts[-1][0], max(parts[-1][1], gap))
            parts.append((self.lay(n, size), gap))
            before = kind
        return self.many(parts, size)

    def lay(self, n, size):
        kind = n[0]
        if kind == "row":
            return self.row(n[1], size)
        if kind == "sym":
            return self.symbol(n[1], n[2], size)
        if kind == "space":
            return Box(n[1] * size)
        if kind == "text":
            rtl, self.rtl = self.rtl, S.is_rtl(n[1])
            words, gaps = S.split_words(n[1])
            out, x = Box(), .1 * size
            for at in S.visual(words, gaps) if n[1].strip() else []:
                if at is None:
                    x += size
                    continue
                _, arabic, run = words[at[0]][at[1]]
                b = self.glyph(run, size, arabic)
                out.put(b, x)
                x += b.w + .12 * size
            self.rtl = rtl
            return out
        if kind == "frac":
            small = max(size * .86, self.least)
            a, b = self.lay(n[1], small), self.lay(n[2], small)
            w, axis = max(a.w, b.w) + size * .5, size * .5
            out = self.stroke([(0, -axis + self.r.uniform(-.03, .03) * w), (w, -axis)])
            out.put(a, (w - a.w) / 2, -axis - size * .32 - a.down)
            out.put(b, (w - b.w) / 2, -axis + size * .32 + b.up)
            out.w = w
            return out
        if kind == "sqrt":
            b = self.lay(n[1], size)
            up, down = max(b.up, size) + size * .3, max(b.down, 0) + size * .05
            h, s = up + down, size * .75
            hook = [(0, down - h * .42), (s * .25, down - h * .5), (s * .5, down), (s, -up), (s + b.w + size * .35, -up)]
            flip = s + b.w + size * .35
            out = self.stroke([(flip - x, y) for x, y in hook] if self.rtl else hook)
            out.put(b, size * .2 if self.rtl else s + size * .12)
            if n[2]:
                i = self.lay(n[2], max(size * .55, self.least * .8))
                x = flip + size * .1 - i.w * .3 if self.rtl else 0
                wide = Box().put(out, 0 if self.rtl else max(0, i.w - s * .45))
                return wide.put(i, x, down - h * .55 - i.down)
            return out
        if kind == "script":
            return self.scripts(*n[1:], size)
        if kind == "fence":
            b, axis = self.lay(n[3], size), size * .5
            half = max(b.up - axis, b.down + axis, size * .9) + size * .12
            left, right = (S.FLIP.get(n[2], n[2]), S.FLIP.get(n[1], n[1])) if self.rtl else n[1:3]
            out, x = Box(), 0.0
            for c in (left, None, right):
                if c is None:
                    out.put(b, x)
                    x += b.w + size * .12
                elif c:
                    if half < size * 1.15 and self.has(c) and c != "|":
                        d = self.glyph(c, size)
                        d = Box().put(d, 0, (d.up - d.down) / 2 - axis)
                    else:
                        d = self.delim(c, half + axis, half - axis, size)
                    out.put(d, x)
                    x += d.w + size * .12
            return out
        if kind == "grid":
            return self.grid(n[1], n[2], size)
        if kind == "accent":
            b = self.lay(n[2], size)
            y, w, e = -b.up - size * .22, max(b.w, size * .5), size * .16
            if n[1] == "under":
                mark = self.stroke([(0, b.down + size * .2), (w, b.down + size * .2)])
            elif n[1] == "bar":
                mark = self.stroke([(0, y), (w, y)])
            elif n[1] == "vec":
                mark = self.stroke([(0, y), (w, y)], [(w - e, y - e), (w, y), (w - e, y + e)])
            elif n[1] == "hat":
                mark = self.stroke([(w * .15, y), (w * .5, y - e * 1.6), (w * .85, y)])
            elif n[1] == "tilde":
                mark = self.stroke([(w * .1, y), (w * .3, y - e), (w * .6, y), (w * .85, y - e)])
            else:
                spots = [.5] if n[1] == "dot" else [.3, .7]
                mark = self.stroke(*[[(w * s, y), (w * s + 1, y + 1)] for s in spots])
            return b.put(mark, 0)
        if kind == "dots":
            out = Box()
            for q in range(3):
                d = self.sign("·", size)
                x, y = (0, (1 - q) * size * .6) if n[1] == "vdots" else (q * size * .5, 0)
                if n[1] == "ddots":
                    y = (q - 1) * size * .5
                if n[1] == "ldots":
                    y = size * .5
                out.put(d, x, y)
            return out
        raise FormulaError(kind)

    def symbol(self, t, kind, size):
        if kind == "arabic":
            return self.glyph(t, size, True)
        if kind == "big":
            out, x = Box(), 0.0
            for c in t:
                b = self.glyph(c, size)
                b = self.glyph(c, size * min(3, size * 2.5 / max(b.up + b.down, 1)))
                out.put(b, x, (b.up - b.down) / 2 - size * .5)
                x += b.w * .7
            return out
        if t in "'":
            return self.stroke([(size * .2, -size * 1.9), (0, -size * 1.4)])
        if t in ("/", "\\") and not self.has(t):
            a, b = (size * .7, 0) if t == "/" else (0, size * .7)
            return self.stroke([(a, -size * 1.6), (b, size * .3)])
        if t in "()[]{}|" and not self.has(t):
            return self.delim(t, size * 1.6, size * .3, size)
        if kind in ("bin", "rel"):
            b = self.sign(t, size)
            if t == "=":
                b.eq_x = b.w / 2.0
            return b
        return self.glyph(t, size)

    def scripts(self, base, sup, sub, size):
        b = self.lay(base, size)
        small = max(size * .66, self.least * .9)
        a, c = (self.lay(x, small) if x else None for x in (sup, sub))
        name = base[1] if base[0] == "sym" else ""
        if name in LIMITS and (base[2] in ("big", "name")):
            w = max(x.w for x in (a, b, c) if x)
            out = Box().put(b, (w - b.w) / 2)
            up, down = out.up, out.down
            if a:
                out.put(a, (w - a.w) / 2, -up - size * .25 - a.down)
            if c:
                out.put(c, (w - c.w) / 2, down + size * .25 + c.up)
            return out
        side = max(x.w for x in (a, c) if x)
        gap = size * .08
        out = Box().put(b, side + gap if self.rtl else 0)
        for x, y in ((a, a and -max(b.up - small * .55, size * .8) - a.down),
                     (c, c and max(b.down - small * .2, 0) + small * .85)):
            if x:
                out.put(x, side - x.w if self.rtl else b.w + gap, y)
        return out

    def grid(self, rows, how, size):
        cells = [[self.lay(c, size) for c in r] for r in rows]
        n = max(len(r) for r in cells)
        wide = [max([r[k].w for r in cells if k < len(r)] or [0]) for k in range(n)]
        out, y = Box(), 0.0
        space = size * (.25 if how == "rl" else .8)
        for r in cells:
            up, down = max([c.up for c in r] + [size]), max([c.down for c in r] + [0])
            y += up
            x = 0.0
            order = list(range(n))[::-1] if self.rtl else range(n)
            for k in order:
                if k < len(r):
                    side = how if how in "cl" else ("r" if k % 2 == 0 else "l")
                    if self.rtl:
                        side = {"l": "r", "r": "l"}.get(side, side)
                    free = wide[k] - r[k].w
                    out.put(r[k], x + {"c": free / 2, "l": 0, "r": free}[side], y)
                x += wide[k] + space
            y += down + size * .5
        total = y - size * .5
        # lift the block so that its middle sits on the fraction bar height
        done = Box().put(out, 0, -total / 2 - size * .5)
        done.up, done.down = total / 2 + size * .5, total / 2 - size * .5
        return done


def arc(x, y, a, b, start, end, n=14):
    """Points on an ellipse, angles in degrees counted from the right and upwards."""
    t = np.radians(np.linspace(start, end, n))
    return list(zip(x + a * np.cos(t), y + b * np.sin(t)))


def spot(x, y):
    return [(x, y), (x + .03, y - .05)]


# signs as plain pen strokes, for people who never wrote them. 1 is the height of a small letter, y points up
SKETCH = {
    ".": [spot(0, .05)], ",": [[(.1, .1), (.08, -.1), (0, -.25)]], "،": [[(0, .35), (.02, .12), (.14, 0)]],
    ":": [spot(0, .1), spot(0, .7)], ";": [spot(.1, .7), [(.1, .1), (.08, -.1), (0, -.25)]],
    "؛": [spot(.05, 0), [(0, .75), (.02, .5), (.14, .4)]], "!": [[(0, 1.6), (0, .5)], spot(0, .05)],
    "'": [[(.05, 1.7), (0, 1.3)]], '"': [[(.05, 1.7), (0, 1.3)], [(.3, 1.7), (.25, 1.3)]],
    "-": [[(0, .5), (.6, .5)]], "_": [[(0, -.1), (.9, -.1)]], "·": [spot(0, .5)], "=": [[(0, .78), (.75, .78)], [(0, .32), (.75, .32)]],
    "+": [[(0, .55), (.8, .55)], [(.4, .95), (.4, .15)]], "×": [[(0, .9), (.6, .2)], [(.6, .9), (0, .2)]],
    "÷": [[(0, .55), (.75, .55)], spot(.36, .95), spot(.36, .18)], "*": [[(0, 1.4), (.4, .95)], [(.4, 1.4), (0, .95)], [(-.05, 1.17), (.45, 1.17)]],
    "/": [[(.7, 1.6), (0, -.2)]], "\\": [[(0, 1.6), (.7, -.2)]], "|": [[(0, 1.7), (0, -.3)]],
    "(": [arc(.55, .65, .5, 1.05, 115, 245)], ")": [arc(0, .65, .5, 1.05, 65, -65)],
    "[": [[(.35, 1.7), (0, 1.7), (0, -.35), (.35, -.35)]], "]": [[(0, 1.7), (.35, 1.7), (.35, -.35), (0, -.35)]],
    "{": [[(.4, 1.7), (.22, 1.6), (.2, .9), (0, .67), (.2, .45), (.22, -.25), (.4, -.35)]],
    "}": [[(0, 1.7), (.18, 1.6), (.2, .9), (.4, .67), (.2, .45), (.18, -.25), (0, -.35)]],
    "<": [[(.65, 1), (0, .55), (.65, .1)]], ">": [[(0, 1), (.65, .55), (0, .1)]],
    "«": [[(.3, .9), (0, .55), (.3, .2)], [(.6, .9), (.3, .55), (.6, .2)]], "»": [[(0, .9), (.3, .55), (0, .2)], [(.3, .9), (.6, .55), (.3, .2)]],
    "~": [[(0, .5), (.15, .65), (.35, .58), (.55, .45), (.75, .6)]], "≈": [[(0, .72), (.2, .86), (.5, .7), (.75, .84)], [(0, .35), (.2, .49), (.5, .33), (.75, .47)]],
    "^": [[(0, 1.2), (.25, 1.6), (.5, 1.2)]], "°": [arc(.15, 1.5, .15, .17, 90, 450)],
    "%": [[(.8, 1.5), (.1, 0)], arc(.17, 1.25, .16, .22, 90, 450), arc(.77, .27, .16, .22, 90, 450)],
    "→": [[(0, .5), (1.2, .5)], [(.95, .75), (1.2, .5), (.95, .25)]], "←": [[(1.2, .5), (0, .5)], [(.25, .75), (0, .5), (.25, .25)]],
    "Σ": [[(.95, 1.6), (0, 1.6), (.55, .8), (0, 0), (1, 0)]], "Π": [[(0, 1.6), (1.1, 1.6)], [(.2, 1.6), (.18, 0)], [(.88, 1.6), (.9, 0)]],
    "∫": [arc(.62, 1.6, .2, .25, 20, 180, 8) + [(.4, 1.2), (.3, .1)] + arc(.1, -.3, .2, .25, 0, -160, 8)],
    "∞": [[(.55 + .55 * np.cos(v) / (1 + np.sin(v) ** 2) * 1.0, .5 + .75 * np.sin(v) * np.cos(v) / (1 + np.sin(v) ** 2))
           for v in np.linspace(0, 2 * np.pi, 33)]],
    "∈": [arc(.6, .55, .6, .55, 80, 280), [(.02, .55), (.65, .55)]], "⊂": [[(.9, 1.1)] + arc(.5, .55, .5, .55, 90, 270) + [(.9, 0)]],
    "∪": [[(0, 1.2)] + arc(.45, .45, .45, .45, 180, 360) + [(.9, 1.2)]], "∩": [[(0, 0)] + arc(.45, .75, .45, .45, 180, 0) + [(.9, 0)]],
    "∅": [arc(.45, .7, .42, .65, 90, 450), [(.95, 1.5), (0, -.1)]], "∀": [[(0, 1.6), (.5, 0), (1, 1.6)], [(.2, .95), (.8, .95)]],
    "∃": [[(0, 1.6), (.75, 1.6), (.75, 0), (0, 0)], [(.1, .8), (.75, .8)]], "Δ": [[(.55, 1.6), (0, 0), (1.1, 0), (.55, 1.6)]],
    "∇": [[(0, 1.6), (1.1, 1.6), (.55, 0), (0, 1.6)]], "π": [[(0, .95), (.95, .95)], [(.27, .95), (.2, 0)], [(.68, .95), (.68, .15), (.85, 0)]],
    "∠": [[(.85, 1.2), (0, 0), (.95, 0)]], "⊥": [[(0, 0), (1, 0)], [(.5, 0), (.5, 1.3)]],
    "?": [arc(.4, 1.2, .38, .42, 165, -60) + [(.4, .62), (.4, .42)], spot(.4, .05)],
    "؟": [arc(.4, 1.2, .38, .42, 15, 240) + [(.4, .62), (.4, .42)], spot(.4, .05)],
    "&": [[(1, 0), (.2, 1.15), (.35, 1.55), (.6, 1.3), (.1, .5), (.15, .1), (.5, 0), (.95, .55)]],
    "α": [[(.95, 1), (.6, .15), (.3, 0), (.02, .3), (.05, .75), (.35, 1), (.65, .75), (.95, 0)]],
    "β": [[(.05, -.5), (.15, 1.2), (.4, 1.6), (.7, 1.3), (.35, .85), (.8, .5), (.6, .03), (.12, .15)]],
    "γ": [[(0, 1), (.25, .85), (.45, .1), (.4, -.45), (.28, -.3), (.45, .1), (.85, 1)]],
    "θ": [arc(.4, .8, .36, .8, 90, 450), [(.06, .8), (.74, .8)]],
    "λ": [[(.05, 1.6), (.25, 1.5), (.85, 0)], [(.45, .95), (0, 0)]],
    "μ": [[(.15, 1), (0, -.5)], [(.12, .4), (.2, .05), (.5, .05), (.7, .4), (.75, 1)], [(.73, .4), (.78, .05), (.95, .05)]],
    "σ": [arc(.4, .45, .38, .45, 60, 420), [(.55, .88), (1, .92)]],
    "φ": [arc(.45, .5, .42, .45, 90, 450), [(.5, 1.5), (.4, -.5)]],
    "ω": [[(.12, 1), (0, .4), (.2, 0), (.5, .3), (.5, .6), (.52, .3), (.8, 0), (1.02, .4), (.9, 1)]],
    "Ω": [[(0, 0), (.35, 0), (.05, .7), (.2, 1.4), (.6, 1.6), (1, 1.4), (1.15, .7), (.85, 0), (1.2, 0)]],
    "٠": [spot(.1, .55)], "١": [[(0, 1.4), (.15, 0)]], "٢": [[(0, 1.45), (.1, 1.15), (.5, 1.2), (.55, 1.45)], [(.02, 1.4), (.2, 0)]],
    "٣": [[(0, 1.45), (.08, 1.15), (.3, 1.2), (.33, 1.42), (.38, 1.15), (.65, 1.2), (.7, 1.5)], [(.02, 1.4), (.2, 0)]],
    "٤": [[(.55, 1.45), (.1, 1.2), (.45, .85), (.05, .4), (.2, .05), (.6, .1)]], "٥": [arc(.4, .6, .36, .5, 90, 450)],
    "٦": [[(0, 1.4), (.55, 1.4), (.65, 0)]], "٧": [[(0, 1.45), (.35, 0), (.75, 1.45)]], "٨": [[(0, 0), (.38, 1.45), (.75, 0)]],
    "٩": [arc(.3, 1.1, .27, .32, 0, 360) + [(.62, 0)]],
}


def sketch(hand, sign, size):
    """One sign made of plain strokes as wide as the person's pen: (ink image, baseline row)."""
    w = Writer(hand, False)
    w.k, w.least = size, size * .5
    return flat(w.stroke(*[[(x * size, -y * size) for x, y in line] for line in SKETCH[sign]]))


def draw_info(hand, src, size):
    """Returns (ink image, baseline row, eq_x_fraction_or_None)."""
    w = Writer(hand, is_rtl(src))
    w.k, w.least = size, size * .5
    box = w.lay(parse(src), size)
    img, base, x0 = _flat_with_x0(box)
    eq_frac = None
    if box.eq_x is not None and img.shape[1] > 0:
        eq_frac = float((box.eq_x - x0) / img.shape[1])
    return img, base, eq_frac


def draw(hand, src, size):
    """Returns (ink image, baseline row)."""
    return draw_info(hand, src, size)[:2]


def _flat_with_x0(box):
    if not box.items:
        raise FormulaError("the formula is empty")
    x0 = min(x for _, x, _ in box.items)
    y0 = min(y for _, _, y in box.items)
    x1 = max(x + i.shape[1] for i, x, _ in box.items)
    y1 = max(y + i.shape[0] for i, _, y in box.items)
    out = np.zeros((int(y1 - y0) + 3, int(x1 - x0) + 3), np.float32)
    for img, x, y in box.items:
        r, c = int(round(y - y0)), int(round(x - x0))
        spot = out[r:r + img.shape[0], c:c + img.shape[1]]
        np.maximum(spot, img[:spot.shape[0], :spot.shape[1]], out=spot)
    return out, int(round(-y0)), x0


def flat(box):
    img, base, _ = _flat_with_x0(box)
    return img, base
