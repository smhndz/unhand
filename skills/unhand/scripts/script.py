"""What the tool knows about letters: joining, dots, widths and writing direction."""
import functools
import re
import unicodedata

NON_JOIN = set("اأإآٱدذرزوؤةىءژ") | {"لا", "لأ", "لإ", "لآ"}
TOKEN = re.compile("لا|لأ|لإ|لآ|.", re.S)

# token -> (body it is drawn on, where the marks go, how many; "h" hamza, "m" madda)
MARKS = {
    "ب": ("ٮ", "below", 1), "ت": ("ٮ", "above", 2), "ث": ("ٮ", "above", 3), "پ": ("ٮ", "below", 3),
    "ن": ("ں", "above", 1), "ي": ("ى", "below", 2), "ئ": ("ى", "above", "h"),
    "ج": ("ح", "below", 1), "خ": ("ح", "above", 1), "چ": ("ح", "below", 3),
    "ذ": ("د", "above", 1), "ز": ("ر", "above", 1), "ژ": ("ر", "above", 3), "ش": ("س", "above", 3),
    "ض": ("ص", "above", 1), "ظ": ("ط", "above", 1), "غ": ("ع", "above", 1),
    "ف": ("ڡ", "above", 1), "ڤ": ("ڡ", "above", 3), "ق": ("ٯ", "above", 2), "ة": ("ه", "above", 2),
    "أ": ("ا", "above", "h"), "إ": ("ا", "below", "h"), "آ": ("ا", "above", "m"), "ؤ": ("و", "above", "h"),
    "لأ": ("لا", "above", "h"), "لإ": ("لا", "below", "h"), "لآ": ("لا", "above", "m"),
    "i": ("i", "above", 1), "j": ("j", "above", 1),
}
# may carry a loose stroke, so neither having one nor missing one is an error
LOOSE = set("كگ!?؟؛;:=\"%÷") | {"ک", "لا", "ط", "ظ"}

WIDE = {"س": 1.7, "ش": 1.7, "ص": 1.6, "ض": 1.6, "ط": 1.2, "ظ": 1.2, "m": 1.4, "w": 1.4, "M": 1.6, "W": 1.8,
        "ا": .25, "أ": .3, "إ": .3, "آ": .6, "i": .3, "l": .3, "j": .5, "I": .4, "1": .35, "١": .3, "t": .6, "f": .6,
        "r": .6, ".": .2, ",": .25, "،": .3, "!": .25, ":": .2, "'": .2, "لا": .9, "لأ": .9, "لإ": .9, "لآ": 1.0,
        "ء": .6, "٠": .25, "-": .7, "(": .4, ")": .4}
TALL = set("اأإطظلbdfhklABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
MID = set("دهوaceimnorsuvwxz")
SITS = set("ادذطظهةabcdehiklmnorstuvwxzABCDEFGHIKLMNOPRSTUVWXYZ")


SAME = str.maketrans({"\t": " ", "\u00a0": " ", "ـ": None, "−": "-", "–": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "...",
                      "∑": "Σ", "∏": "Π", "∆": "Δ", "µ": "μ", "ϕ": "φ", "ϵ": "ε", "∗": "×", "⋅": "·"})
FORMULA = re.compile(r"\$\$(.+?)\$\$|\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)|\\\((.+?)\\\)|\\\[(.+?)\\\]"
                     r"|([^\s،؛؟]*[⁰¹²³⁴-⁹⁺⁻ⁿ₀-₉½¼¾⅓⅔√](?:(?<=√)\([^()]*\))?[^\s،؛؟]*)")


def clean(text):
    """Drop vowel marks, tatweel and invisible characters, and use one sign for signs that look alike."""
    text = unicodedata.normalize("NFC", text).translate(SAME)
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in ("Mn", "Cf", "Cc"))


def tokens(text):
    return TOKEN.findall(text)


def is_arabic(tok):
    return "ARABIC LETTER" in unicodedata.name(tok[0], "")


def joins_next(tok):
    return is_arabic(tok) and tok not in NON_JOIN


def body(tok, joined_next):
    """The dotless shape. ب ن ي share one tooth when they join the next letter; ف ق share one loop."""
    base = MARKS[tok][0] if tok in MARKS else tok
    if joined_next:
        base = {"ں": "ٮ", "ى": "ٮ", "ٯ": "ڡ"}.get(base, base)
    return base


def width(tok, joined_next):
    if tok in WIDE:
        return WIDE[tok] * (.8 if joined_next else 1)
    if is_arabic(tok):
        return .55 if joined_next else (1.5 if body(tok, False) in "ٮڡكى" else .95)
    return .85


def pieces_of(run):
    """Split an Arabic run where the pen has to lift."""
    out, cur = [], []
    for t in tokens(run):
        if t == "ء" and cur:
            out.append(cur)
            cur = []
        cur.append(t)
        if not joins_next(t):
            out.append(cur)
            cur = []
    return out + ([cur] if cur else [])


def is_rtl(text):
    for ch in text:
        if ch.isalpha():
            return is_arabic(ch)
    return any("ARABIC" in unicodedata.name(c, "") for c in text)


PAIRS = {"(": ")", "[": "]", "{": "}", "«": "»"}
FLIP = {**PAIRS, **{b: a for a, b in PAIRS.items()}, "<": ">", ">": "<"}


HOLDERS = "".join(chr(0xE000 + i) for i in range(1000))  # each stands for one formula of a line


def levels(line, rtl):
    """Unicode bidi levels, except that signs stuck to a Latin word or a number (C++, 50%, -5) stay with it."""
    base, n = "R" if rtl else "L", len(line)
    t = ["R" if is_arabic(c) else "L" if c.isalpha() else "n" if c.isdigit() or c in HOLDERS else "" for c in line]
    for i, c in enumerate(line):
        if t[i] or c == " ":
            continue
        before, after = t[i - 1] if i else "", t[i + 1] if i < n - 1 else ""
        if before in ("L", "n") and c in "+#%°$€":
            t[i] = before
        elif after == "n" and ((c in "-+$€" and (i == 0 or line[i - 1] == " ")) or (before == "n" and c in ".,:/-٫٬")):
            t[i] = "n"
    last = base
    for i in range(n):
        if t[i] in ("L", "R"):
            last = t[i]
        elif t[i] == "n" and last == "L":
            t[i] = "L"
    strong = {"R": "R", "n": "R", "L": "L"}
    stack, pairs = [], []
    for i, c in enumerate(line):
        if c in PAIRS:
            stack.append(i)
        elif c in PAIRS.values():
            k = next((k for k in range(len(stack) - 1, -1, -1) if PAIRS[line[stack[k]]] == c), None)
            if k is not None:
                pairs.append((stack[k], i))
                del stack[k:]
    for a, b in sorted(pairs):
        inside = {strong[x] for x in t[a + 1:b] if x}
        if inside:
            side = base
            if base not in inside:
                side = next((strong[x] for x in reversed(t[:a]) if x), base)
            t[a] = t[b] = side
    i = 0
    while i < n:
        j = i
        while j < n and not t[j]:
            j += 1
        if j > i:
            left, right = strong[t[i - 1]] if i else base, strong[t[j]] if j < n else base
            t[i:j] = [left if left == right else base] * (j - i)
        i = j + 1
    return [{"R": 1, "n": 2, "L": 2 if rtl else 0}[x] for x in t]


def hold(line):
    """Replace every formula by one character. Returns the line and the formulas."""
    found = []

    def one(m):
        found.append(next(g for g in m.groups() if g))
        return HOLDERS[len(found) - 1]
    return " ".join(FORMULA.sub(one, line).split()), found


@functools.lru_cache(4096)
def goes_left(line):
    """Whether a line with formulas starts on the right."""
    text, found = hold(line)
    return is_rtl(text) if any(c.isalpha() for c in text) or not found else is_rtl(found[0].replace("\\", " "))


@functools.lru_cache(4096)  # a key pressed in a long text asks for all its lines again
def split_words(line, formulas=False):
    """Returns (words, gaps). A word is a list of (level, is_arabic, text); a gap is the level of the space after it.
    With formulas, the second value of a formula is "formula"."""
    rtl = goes_left(line) if formulas else is_rtl(line)
    line, found = hold(line) if formulas else (" ".join(line.split()), [])
    words, gaps = [[]], []
    for c, lv in zip(line, levels(line, rtl)):
        w, ar = words[-1], is_arabic(c)
        if c in HOLDERS and found:
            w.append((lv, "formula", found[HOLDERS.index(c)]))
            continue
        if c == " ":
            gaps.append(lv)
            words.append([])
        elif w and w[-1][:2] == (lv, ar) and (ar or lv % 2 == 0):
            w[-1] = (lv, ar, w[-1][2] + c)
        else:
            w.append((lv, ar, FLIP.get(c, c) if lv % 2 else c))
    return words, gaps


@functools.lru_cache(4096)
def spaces(line):
    """How many spaces stand before each word of split_words(line, True)."""
    return [len(x) for x in re.findall(r"(\s*)\S+", FORMULA.sub(HOLDERS[0], line))]


def visual(words, gaps, start=0, which=False):
    """The parts of some words as they sit on the paper, left to right: (word number, part number), None for a space.
    which: a space is the number of the word it stands before, as in the text."""
    row = []
    for n, w in enumerate(words):
        if n:
            row.append((gaps[start + n - 1], start + n if which else None))
        row += [(lv, (start + n, k)) for k, (lv, _, _) in enumerate(w)]
    for lv in range(max((lv for lv, _ in row), default=0), 0, -1):
        i = 0
        while i < len(row):
            j = i
            while j < len(row) and row[j][0] >= lv:
                j += 1
            row[i:j] = row[i:j][::-1]
            i = j + 1
    return [at for _, at in row]


HELD = re.compile(r"\$\$.+?\$\$|\$[^$\n]+\$|\\\(.+?\\\)|\\\[.+?\\\]")


@functools.lru_cache(4096)
def cells(line):
    """The cells of a table row such as | a | $|x|$ |. A | inside a formula or after a backslash does not split."""
    found = []

    def one(m):
        found.append(m.group())
        return HOLDERS[len(found) - 1]
    parts = re.split(r"(?<!\\)\|", HELD.sub(one, line.strip()))[1:-1]
    return [re.sub(f"[{HOLDERS[0]}-{HOLDERS[-1]}]", lambda m: found[HOLDERS.index(m.group())],
                   re.sub(r"<br ?/?>", " ", p).replace(r"\|", "|")).strip() for p in parts]


# a line of the text that starts a new page
NEW_PAGE = re.compile(r"\s*-{3,}\s*(new page|صفحة جديدة)\s*-{3,}\s*", re.I)


# a line that holds the place of a drawing; what is on it is saved with the document
DRAWING = re.compile(r"\s*\[(?:drawing|رسم) ?(\d{1,6})\]\s*", re.I)


# where a line stands on the page: [center] some words
SIDES = {"center": "middle", "right": "right", "left": "left", "وسط": "middle", "يمين": "right", "يسار": "left"}
# [at 40] some words: they start at 40% of the way from the left margin to the right one
SIDE = re.compile(r"[\s\u200e\u200f\u2066-\u2069]*\[(%s|(?:at|عند) ?\d{1,3})\][ \t]*" % "|".join(SIDES), re.I)


def side_of(line):
    """(the side asked for, a number for [at 40], or None; the line without that note)"""
    m = SIDE.match(line)
    if not m:
        return None, line
    return SIDES.get(m[1].lower()) or min(100, int(re.search(r"\d+", m[1])[0])), line[m.end():]


def on_side(line, side):
    """The line with a note of its side, unless it stands there anyway."""
    if not line.strip() or side not in SIDES.values() or side == ("right" if goes_left(clean(line)) else "left"):
        return line
    names = [k for k, v in SIDES.items() if v == side]
    return f"[{names[goes_left(clean(line))]}] {line}"


def blocks(text, at=None):
    """The lines of a text in order. Two or more rows such as | a | b | under each other are a table: a list of rows.
    at, if given, is filled with the line number where each of them starts."""
    out, rows, at = [], [], [] if at is None else at
    for n, line in enumerate(text.split("\n") + [None]):
        if line is not None and re.fullmatch(r"\s*\|.*\|\s*", line):
            rows.append(line)
            continue
        table = [cells(r) for r in rows if not re.fullmatch(r"[\s|:-]*-[\s|:-]*", r)]  # |---|---| only marks the header
        wide = max(map(len, table), default=0)
        if len(rows) > 1 and wide and any(c for r in table for c in r):
            out.append([r + [""] * (wide - len(r)) for r in table])
            at.append(n - len(rows))
        else:
            out += rows
            at += range(n - len(rows), n)
        rows = []
        if line is not None:
            out.append(line)
            at.append(n)
    return out


def origin(raw):
    """The clean text, and where each of its signs stands in the raw one. One number more tells where the text ends."""
    out, at, start = [], [], 0
    for line in raw.split("\n"):
        text, places = _origin(line + "\n")
        out.append(text)
        at += [start + i for i in places]
        start += len(line) + 1
    return "".join(out)[:-1], at[:-1] + [len(raw)]


@functools.lru_cache(4096)
def _origin(line):
    out, at, i = [], [], 0
    while i < len(line):
        j = i + 1
        while j < len(line) and unicodedata.combining(line[j]):
            j += 1
        for c in clean(line[i:j]):
            out.append(c)
            at.append(i)
        i = j
    return "".join(out), at


def units(line, start=0):
    """The signs of a line with the place of each: [(sign, start, end)]."""
    return [(c, start + i, start + i + 1) for i, c in enumerate(line)]


def spans(signs):
    """The words of split_words(line, True), each as the places of its signs. A formula counts as one sign."""
    line, one, last = "".join(c for c, _, _ in signs), [], 0
    for m in FORMULA.finditer(line):
        one += signs[last:m.start()] + [("$", signs[m.start()][1], signs[m.end() - 1][2])]
        last = m.end()
    words = [[]]
    for c, a, b in one + signs[last:]:
        if not c.isspace():
            words[-1].append((a, b))
        elif words[-1]:
            words.append([])
    return words if words[-1] else words[:-1]


@functools.lru_cache(4096)
def stands(line, cell=None):
    """(first place for the pen, last one, places of the signs of every word) of a line without its note, or of a cell."""
    if cell is None:
        k = len(line) - len(side_of(line)[1])
        return k, len(line), spans(units(line[k:], k))
    every = cell_spots(line)
    if cell >= len(every):
        return None, None, []
    a, z, signs = every[cell]
    return a, z, spans(signs)


@functools.lru_cache(1024)
def cell_spots(line, start=0):
    """Where the cells of a table row stand: [(first place for the pen, last one, signs of the cell)]."""
    held, out, cell, i = [m.span() for m in HELD.finditer(line)], [], None, 0
    while i < len(line):
        k = next((b for a, b in held if a == i), None)
        if k:
            if cell:
                cell[1] += units(line[i:k], start + i)
            i = k
            continue
        m = re.compile(r"<br ?/?>|\\\||.", re.S).match(line, i)
        if m[0] == "|":
            if cell:
                a, b, signs = cell[0], i, cell[1]
                while signs and signs[0][0].isspace():
                    signs = signs[1:]
                while signs and signs[-1][0].isspace():
                    signs = signs[:-1]
                first = signs[0][1] - start if signs else a + (b - a > 1)
                full = signs[-1][2] - start if signs else first
                out.append((start + first, start + max(full, b - (line[b - 1].isspace() and b > a)), signs))
            cell = [i + 1, []]
        elif cell:
            cell[1].append((" " if m[0][0] == "<" and len(m[0]) > 1 else m[0][-1], start + i, start + m.end()))
        i = m.end()
    return out


def move(text, line, word, how, mark="--- new page ---"):
    """Change where a line of the written page stands: "down" one line, "up" one line, or on a new "page".
    It starts with this word of this line of the text. What is below moves along."""
    lines = text.split("\n")
    if how == "up":
        if not word and line and (not clean(lines[line - 1]).strip() or NEW_PAGE.fullmatch(clean(lines[line - 1]))):
            del lines[line - 1]
        return "\n".join(lines)
    if word:  # the paragraph is cut here
        raw = lines[line]
        note = SIDE.match(raw)
        note = note[0] if note else ""  # both parts stay on their side of the page
        raw = raw[len(note):]
        flat = FORMULA.sub(lambda m: "x" * len(m[0]), raw)
        cut = [m.start() for m in re.finditer(r"\S+", flat) if clean(m[0]).strip()][word]
        lines[line:line + 1] = [note + raw[:cut].rstrip(), note + raw[cut:]]
        line += 1
    lines.insert(line, mark if how == "page" else "")
    return "\n".join(lines)


def loose(text):
    """Every line and every table cell."""
    return [x for b in blocks(text) for x in ([side_of(b)[1]] if isinstance(b, str) else [c for r in b for c in r])
            if not NEW_PAGE.fullmatch(x) and not DRAWING.fullmatch(x)]


def singles(line):
    """Whether a line is only separate signs, such as: 2 + 5 = 7"""
    words = line.split()
    return len(words) > 2 and all(len(w) == 1 and not is_arabic(w) for w in words)


def line_pieces(line):
    """Every pen-connected piece of a line, left to right: [(word number, tokens)]."""
    words, gaps = split_words(line)
    out, n = [], 0
    for at in visual(words, gaps):
        if at is None:
            n += 1
            continue
        _, arabic, run = words[at[0]][at[1]]
        out += [(n, p) for p in (pieces_of(run)[::-1] if arabic else [[c] for c in run])]
    return out


def keys(p):
    """What each letter of a piece is a sample of. An Arabic letter counts once for each form."""
    t = p["toks"]
    if not is_arabic(t[0]):
        return list(t)
    t, out = t[::-1], []
    for i, tok in enumerate(t):
        into = i > 0 and joins_next(t[i - 1]) and tok != "ء"
        leaves = i < len(t) - 1 and joins_next(tok) and t[i + 1] != "ء"
        out.append((tok, into, leaves))
    return out
