"""Turn a photo of handwriting plus its text into labelled letter pieces."""
import re

import cv2
import numpy as np
from PIL import Image, ImageOps

import script as S


STRAY = 255


class ReadError(Exception):
    pass


def load(path, crop=None):
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    if crop:
        x, y, w, h = crop
        img = img.crop((x, y, x + w, y + h))
    img.thumbnail((3200, 3200))
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)


def ink_of(gray):
    """Ink strength 0..1 without shadows, and a yes/no ink mask."""
    k = max(31, min(gray.shape) // 25) | 1
    small = cv2.resize(gray, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)
    bg = cv2.morphologyEx(small, cv2.MORPH_CLOSE, np.ones((max(9, k // 2),) * 2, np.uint8))
    bg = cv2.GaussianBlur(bg, (0, 0), 6)
    bg = cv2.resize(bg, gray.shape[::-1]).astype(np.float32)
    ink = np.clip(1 - gray / np.maximum(bg, 1), 0, 1)
    ink = cv2.GaussianBlur(ink, (0, 0), .7)
    seen = (ink[ink > .06] * 255).astype(np.uint8)
    if seen.size < 50:
        raise ReadError("no writing found in this photo")
    thr = cv2.threshold(seen.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[0] / 255
    thr = float(np.clip(thr, .13, .4))
    # follow each stroke into its faint parts, but do not start a stroke there
    _, lab = cv2.connectedComponents((ink > max(.07, thr * .55)).astype(np.uint8), connectivity=8)
    real = np.zeros(lab.max() + 1, bool)
    real[np.unique(lab[ink > thr])] = True
    real[0] = False
    return ink, real[lab].astype(np.uint8), thr


def rotate(img, angle, border):
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=border)


def skew(mask):
    small = cv2.resize(mask * 255, None, fx=.3, fy=.3, interpolation=cv2.INTER_AREA)

    def score(a):
        return float(np.var(np.diff(rotate(small, a, 0).sum(1, dtype=np.float64))))
    best = max(np.arange(-8, 8.1, 1), key=score)
    return float(max(np.arange(best - .8, best + .81, .2), key=score))


def drop_rules(ink, mask):
    """Remove printed notebook lines and mend the strokes that crossed them."""
    h, w = mask.shape
    found = np.zeros_like(mask)
    high = cv2.connectedComponentsWithStats(mask, connectivity=8)[2][1:, cv2.CC_STAT_HEIGHT]
    letter = int(np.median(high[high > 8])) if (high > 8).any() else 12
    # a rule is far longer than any letter
    for shape, mend in (((max(60, w // 6, letter * 5), 1), (1, 7)), ((1, max(60, h // 2, letter * 6)), (7, 1))):
        joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        line = cv2.morphologyEx(joined, cv2.MORPH_OPEN, np.ones(shape[::-1], np.uint8))
        if not line.any():
            continue
        line = cv2.dilate(line, np.ones(mend[::-1] if mend[0] > 1 else (3, 1), np.uint8)) if mend[0] == 1 \
            else cv2.dilate(line, np.ones((1, 3), np.uint8))
        rest = mask & (1 - line)
        mended = cv2.morphologyEx(rest, cv2.MORPH_CLOSE, np.ones(mend[::-1], np.uint8))
        found |= line & (1 - mended)
        mask = rest | (mended & line)
    return np.where(found > 0, 0, ink), mask


def split_lines(blobs, height, n):
    """Centre row of each of the n written lines."""
    prof = np.zeros(height)
    for b in blobs:
        prof[b["y"]:b["y"] + b["h"]] += b["rows"]
    for sigma in np.arange(2, height / 4 + 3, 1.0):
        s = cv2.GaussianBlur(prof.reshape(-1, 1), (1, int(sigma * 6) | 1), sigmaX=1, sigmaY=sigma).ravel()
        s = np.concatenate([[0], s, [0]])
        peaks = np.where((s[1:-1] > s[:-2]) & (s[1:-1] >= s[2:]) & (s[1:-1] > s.max() * .04))[0]
        if len(peaks) == n:
            return peaks
        if len(peaks) < n:
            raise ReadError(f"the text has {n} lines but the photo looks like {len(peaks)}. "
                            "Write one text line for each written line, or crop the photo")
    raise ReadError("could not separate the written lines")


def find_blobs(mask):
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask, connectivity=8)
    H, W = mask.shape
    out = []
    for i in range(1, n):
        x, y, w, h, a = (int(v) for v in st[i])
        if a < 6 or (x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1):
            continue
        own = lab[y:y + h, x:x + w] == i
        out.append(dict(id=i, x=x, y=y, w=w, h=h, a=a, cx=float(cen[i][0]), cy=float(cen[i][1]),
                        rows=own.sum(1), own=own))
    return out, lab


def wanted(tok, side):
    m = S.MARKS.get(tok)
    return bool(m and m[1] == side)


def mark_cost(toks, above, below):
    cost = 0
    for side, have in (("above", above), ("below", below)):
        need = any(wanted(t, side) for t in toks)
        if need != bool(have) and not (have and any(t in S.LOOSE for t in toks)):
            cost += .5
    return cost


def align(bodies, pieces, unit):
    """Match blobs to the pieces the text says are there, both left to right."""
    nb, np_ = len(bodies), len(pieces)
    want = [sum(S.width(t, i < len(p) - 1) for i, t in enumerate(p)) for _, p in pieces]
    left = [b["x"] for b in bodies]
    right = np.maximum.accumulate([b["x"] + b["w"] for b in bodies])
    gaps = [left[i] - right[i - 1] for i in range(1, nb)]
    words = pieces[-1][0]
    ranked = sorted(gaps, reverse=True)
    mid = max(unit * .3, (ranked[words - 1] + ranked[min(words, len(ranked) - 1)]) / 2) if 0 < words <= len(ranked) \
        else unit
    ratio = sum(b["w"] for b in bodies) / max(sum(want), .1)
    inf = 1e9
    f = np.full((nb + 1, np_ + 1), inf)
    f[0, 0], back = 0, {}
    moves = [(1, k) for k in range(1, 13)] + [(m, 1) for m in range(2, 5)]
    for i in range(nb + 1):
        for j in range(np_ + 1):
            if f[i, j] >= inf:
                continue
            for m, k in moves:
                if i + m > nb or j + k > np_:
                    continue
                grp, ps = bodies[i:i + m], pieces[j:j + k]
                w = max(b["x"] + b["w"] for b in grp) - grp[0]["x"]
                c = abs(np.log((w / ratio + .3) / (sum(want[j:j + k]) + .3))) + .4 * (m + k - 2)
                c += 2 * (ps[-1][0] - ps[0][0])
                c += mark_cost([t for _, p in ps for t in p], sum(b["above"] for b in grp),
                               sum(b["below"] for b in grp))
                if m > 1:
                    c += sum(max(0, gaps[q - 1]) / mid for q in range(i + 1, i + m))
                if i:
                    short = (mid - gaps[i - 1]) / mid
                    new_word = pieces[j][0] != pieces[j - 1][0]
                    c += min(2, max(0, short if new_word else -short)) * 1.2
                if f[i, j] + c < f[i + m, j + k]:
                    f[i + m, j + k] = f[i, j] + c
                    back[i + m, j + k] = (i, j, c)
    if f[nb, np_] >= inf:
        return None
    out, at = [], (nb, np_)
    while at != (0, 0):
        i, j, c = back[at]
        out.append((list(range(i, at[0])), list(range(j, at[1])), c))
        at = (i, j)
    return out[::-1]


def one_by_one(blobs, toks, unit):
    """A line of separate signs: the widest gaps are between them, so a sign may have several parts (= ÷ ≥)."""
    blobs = sorted(blobs, key=lambda b: b["x"])
    ends = np.maximum.accumulate([b["x"] + b["w"] for b in blobs])
    gaps = [blobs[i]["x"] - ends[i - 1] for i in range(1, len(blobs))]
    n = len(toks) - 1
    if len(gaps) < n:
        return None
    order = np.argsort(gaps)[::-1]
    split = sorted(order[:n] + 1)
    # as many blobs as signs leaves no doubt; otherwise the gaps between signs must be clearly wider
    close = len(gaps) > n and gaps[order[n - 1]] < max(unit * .2, 1.3 * gaps[order[n]])
    out = []
    for k, (a, b) in enumerate(zip([0, *split], [*split, len(blobs)])):
        some = blobs[a:b]
        big = max(some, key=lambda q: q["a"])
        marks = [q for q in some if q is not big] if toks[k] in S.MARKS else []
        out.append(dict(blobs=[q for q in some if q not in marks], toks=[toks[k]], words=(k, k), cost=9 if close else 0,
                        marks=marks, stuck=False))
    return out


def stroke_width(mask):
    d = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    ridge = d[(d > 0) & (d >= cv2.dilate(d, np.ones((3, 3), np.uint8)))]
    return max(1.5, float(np.median(ridge)) * 2 - .5) if ridge.size else 2.0


def find_cuts(body, marks, toks, base, unit, pen):
    """Columns where one letter ends and the next starts. toks are left to right."""
    n = len(toks)
    cols = np.where(body.any(0))[0]
    x0, x1 = int(cols[0]), int(cols[-1]) + 1
    if n == 1:
        return [], 0.0
    if x1 - x0 < n * 3:
        return [x0 + (x1 - x0) * i // n for i in range(1, n)], 9.0
    arabic = S.is_arabic(toks[0])
    up = np.diff(np.pad(body.astype(np.int8), ((1, 0), (0, 0))), axis=0) == 1
    runs, thick = up.sum(0), body.sum(0)
    ys = (body * np.arange(body.shape[0])[:, None]).sum(0) / np.maximum(thick, 1)
    cost = np.abs(thick / pen - 1).clip(0, 3) * .6 + 1.2 * np.maximum(runs - 1, 0)
    if arabic:
        cost += np.abs(ys - (base - pen / 2)) / unit
    cost = np.where(thick == 0, .1, cost)
    # an Arabic letter joins the one on its left; toks run left to right
    exp = np.array([S.width(t, arabic and i > 0) for i, t in enumerate(toks)])
    exp *= (x1 - x0) / exp.sum()
    grid = np.arange(x0, x1 + 1, max(1, (x1 - x0) // 160))
    if grid[-1] != x1:
        grid = np.append(grid, x1)
    G, inf = len(grid), 1e9
    f, back = np.full((n + 1, G), inf), np.zeros((n + 1, G), int)
    f[0, 0] = 0
    for i in range(1, n + 1):
        t = toks[i - 1]
        for b in (range(1, G) if i < n else [G - 1]):
            w = grid[b] - grid[:b]
            c = f[i - 1, :b] + 1.1 * np.log((w + 2) / (exp[i - 1] + 2)) ** 2
            for side in ("above", "below"):
                hit = np.zeros(b, bool)
                for cx, s in marks:
                    if s == side:
                        hit |= (grid[:b] <= cx) & (cx < grid[b])
                need = wanted(t, side)
                if t not in S.LOOSE:
                    c = c + .7 * (hit != need)
            if b < G - 1:
                c = c + cost[grid[b]]
            back[i, b] = int(np.argmin(c))
            f[i, b] = c[back[i, b]]
    cuts, b = [], G - 1
    for i in range(n, 0, -1):
        b = back[i, b]
        cuts.append(int(grid[b]))
    return cuts[::-1][1:], float(f[n, G - 1]) / n


def label_marks(piece):
    """Say which letter each loose mark belongs to. Returns the owner map (0 = letter body)."""
    toks, lab, unit = piece["toks"], piece["loose"], piece["unit"]
    edges = [piece["span"][0]] + list(piece["cuts"]) + [piece["span"][1]]
    owner = np.zeros_like(lab)
    sides = {"above": [], "below": []}
    for i in range(1, int(lab.max()) + 1):
        ys, xs = np.where(lab == i)
        if len(xs):
            cx = float(xs.mean())
            at = int(np.clip(cx, *piece["span"]))  # a hamza may stand a little beside its letter
            near = np.where(piece["body"][:, max(0, at - 3):at + 4].any(1))[0]
            sides["below" if len(near) and ys.mean() > near.mean() else "above"].append((cx, i))
    for side, found in sides.items():
        found.sort()
        # share the marks out in reading order: (letters used, marks used) -> cost, choices
        best = {0: (0, [])}
        for k, t in enumerate(toks):
            need = S.MARKS[t][2] if wanted(t, side) else 0
            most = need if isinstance(need, int) else 2
            step = {}
            for used, (cost, picks) in best.items():
                for take in range(min(4, len(found) - used) + 1):
                    c = cost
                    for cx, _ in found[used:used + take]:
                        c += max(edges[k] - cx, cx - edges[k + 1], 0) / unit
                    if need and not take:
                        c += 1.5
                    if take > most:
                        c += (take - most) * (.1 if t in S.LOOSE else .8)
                    if most > 1 and take and isinstance(need, int):
                        c += .12 * (most - take)
                    if used + take not in step or c < step[used + take][0]:
                        step[used + take] = (c, picks + [k + 1] * take)
            best = step
        if len(found) in best:
            for (_, i), k in zip(found, best[len(found)][1]):
                t = toks[k - 1]
                # a mark over a letter that has none is a vowel sign or dust
                owner[lab == i] = k if wanted(t, side) or t in S.LOOSE else STRAY
    return owner


def bare_letters(piece, owner):
    """Letters that should have dots but have none, for example because a dot touches the next letter."""
    return [i for i, t in enumerate(piece["toks"]) if t in S.MARKS and not (owner == i + 1).any()]


def portraits(piece):
    """A small picture of each letter, placed by its size and baseline: [(letter, 1-D picture)]."""
    owner, u, out = label_marks(piece), piece["unit"], []
    edges = [piece["span"][0]] + list(piece["cuts"]) + [piece["span"][1]]
    for i, t in enumerate(piece["toks"]):
        part = np.where(owner == i + 1, piece["ink"], 0).astype(np.float32)
        part[:, edges[i]:edges[i + 1]] += np.where(piece["body"] > 0, piece["ink"], 0)[:, edges[i]:edges[i + 1]]
        k = 9 / u
        m = np.float32([[k, 0, 14 - (edges[i] + edges[i + 1]) / 2 * k], [0, k, 22 - piece["base"] * k]])
        v = cv2.warpAffine(cv2.GaussianBlur(part, (0, 0), .5 / k), m, (28, 34), flags=cv2.INTER_LINEAR)
        v = cv2.GaussianBlur(v, (0, 0), 1.1).ravel()
        out.append((t, v / max(float(np.linalg.norm(v)), 1e-6)))
    return out


def odd_ones(pieces):
    """Letters that do not look like the others of their name: {(piece number, letter number)}."""
    names, pics, who = [], [], []
    for n, p in enumerate(pieces):
        kinds = S.keys(p)[::-1] if S.is_arabic(p["toks"][0]) else S.keys(p)
        for k, (t, (_, v)) in enumerate(zip(kinds, portraits(p))):
            names.append(str(t))
            pics.append(v)
            who.append((n, k))
    names, pics = np.array(names), np.array(pics)
    near = pics @ pics.T
    np.fill_diagonal(near, -1)
    odd = set()
    for i, t in enumerate(names):
        if (names == t).sum() >= 5 and (names[np.argsort(-near[i])[:7]] == t).sum() < 2:
            odd.add(who[i])
    return odd


def level(pieces):
    """Lift or lower Latin pieces that sit far from where the same letters usually sit."""
    seen, all_ = [], {}
    for p in pieces:
        edges, here = [p["span"][0]] + list(p["cuts"]) + [p["span"][1]], []
        if not S.is_arabic(p["toks"][0]):
            for t, a, b in zip(p["toks"], edges, edges[1:]):
                rows = np.where(p["body"][:, a:b].any(1))[0]
                if len(rows):
                    here.append((t, ((rows[0] + rows[-1]) / 2 - p["base"]) / p["unit"]))
                    all_.setdefault(t, []).append(here[-1][1])
        seen.append(here)
    usual = {t: float(np.median(v)) for t, v in all_.items() if len(v) >= 5}
    for p, here in zip(pieces, seen):
        off = [y - usual[t] for t, y in here if t in usual]
        if off:
            d = float(np.median(off))
            p["base"] += (d - float(np.clip(d, -.2, .2))) * p["unit"]


def fit_baseline(points, fallback):
    if len(points) < 3:
        y = float(np.median([p[1] for p in points])) if points else fallback
        return lambda x: y
    p = np.array(points, float)
    dx = p[:, None, 0] - p[None, :, 0]
    dy = p[:, None, 1] - p[None, :, 1]
    far = dx > np.ptp(p[:, 0]) * .25
    k = float(np.clip(np.median(dy[far] / dx[far]), -.12, .12)) if far.any() else 0.0
    c = float(np.median(p[:, 1] - k * p[:, 0]))
    return lambda x: k * x + c


def parse(text):
    """Text lines, each with an optional path in front: [x,y x,y ...] through the middle of the small letters."""
    lines, paths = [], []
    for raw in text.splitlines():
        m = re.match(r"\s*\[([\d,. ]+)\]", raw)
        line = S.clean(raw[m.end():] if m else raw).strip()
        if not line:
            continue
        lines.append(line)
        if m:
            pts = sorted(tuple(float(v) for v in p.split(",")) for p in m.group(1).split())
            if len(pts) < 2 or any(len(p) != 2 for p in pts):
                raise ReadError(f"a path needs at least two x,y points: {raw.strip()[:60]}")
            paths.append(np.array(pts))
    if not lines:
        raise ReadError("the text is empty")
    if paths and len(paths) != len(lines):
        raise ReadError("give a path to every line or to none")
    return lines, paths


def shear(gray, s):
    """Slide the rows so that slanted letters stand up. Returns the image and how far a point (x, y) moves."""
    h, w = gray.shape
    pad = int(abs(s) * h / 2) + 4
    m = np.float32([[1, s, pad - s * h / 2], [0, 1, 0]])
    out = cv2.warpAffine(gray, m, (w + 2 * pad, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return out, lambda y: s * (y - h / 2) + pad


def find_slant(blobs, latin, pen):
    """How much the tall strokes lean to the right, as a tangent. Arabic is judged by its free alefs."""
    mid = np.median([b["h"] for b in blobs])
    found = []
    for b in blobs:
        if not mid * 1.5 < b["h"] < mid * 5 or b["w"] > b["h"] * 1.2:
            continue
        ys, xs = np.nonzero(b["own"])
        best = max(np.arange(-.3, .71, .05), key=lambda s: float(
            (np.bincount((xs + s * ys - min(0, s * b["h"])).astype(int)).astype(float) ** 2).sum()))
        if latin or np.ptp(xs + best * ys) < max(pen * 3, b["h"] * .2):
            found.append(best)
    return float(np.median(found)) if len(found) >= 5 else 0.0


def letter_size(blobs, pen, least=9):
    big = [b["h"] for b in blobs if max(b["w"], b["h"]) > pen * 3.5]
    unit = float(np.median(big)) / 1.2 if big else 0
    if unit < least:
        raise ReadError("the writing is too small in this photo, take it closer")
    return unit


def read(path, text, crop=None):
    """Returns (pieces, spacing, problems). Each piece: ink, body, loose, toks, cuts, span, base, unit, slant, unsure."""
    lines, paths = parse(text)
    gray = load(path, crop)
    if crop:
        paths = [p - np.array(crop[:2]) for p in paths]
    first = ink_of(gray)[1]
    if letter_size(find_blobs(first)[0], stroke_width(first), 5) < 30:
        gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        paths = [p * 2 for p in paths]
    if not paths:
        angle = skew(ink_of(gray)[1])
        if abs(angle) >= .2:
            gray = rotate(gray, angle, int(np.median(gray)))
    arabic = [S.is_rtl(t) for t in lines]
    if not paths:
        return cut_page(gray, lines, paths, range(len(lines)), not any(arabic))
    # lines that lean alike are straightened together; Latin and Arabic letters also lean differently
    groups = {}
    for i, p in enumerate(paths):
        tilt = np.degrees(np.arctan(np.polyfit(p[:, 0], p[:, 1], 1)[0]))
        groups.setdefault((arabic[i], 4 * round(tilt / 4) if len(p) > 2 or np.ptp(p[:, 0]) > 400 else 0), []).append(i)
    raw, gaps, problems = [], {}, []
    for (script, tilt), some in groups.items():
        page, moved = level_page(gray, paths, tilt) if tilt else (gray, paths)
        try:
            p, g, bad = cut_page(page, lines, moved, some, not script)
        except ReadError as e:
            problems.append(str(e))
            continue
        raw += p
        problems += bad
        for k, v in g.items():
            gaps.setdefault(k, []).extend(v)
    if not raw:
        raise ReadError("\n".join(problems))
    for script in (False, True):
        some = [p for p in raw if S.is_arabic(p["toks"][0]) == script]
        for p in some:
            p["common"] = float(np.median([q["unit"] for q in some]))
    for p in raw:
        p["unit"] = p.pop("common")
    return raw, gaps, problems


def level_page(gray, paths, tilt):
    """Turn the page so that lines rising or falling by this many degrees lie flat."""
    h, w = gray.shape
    pad = int(np.sin(np.radians(abs(tilt))) * max(h, w) / 2) + 4
    gray = cv2.copyMakeBorder(gray, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    m = cv2.getRotationMatrix2D((w / 2 + pad, h / 2 + pad), tilt, 1)
    out = cv2.warpAffine(gray, m, gray.shape[::-1], flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return out, [np.c_[p + pad, np.ones(len(p))] @ m.T for p in paths]


def cut_page(gray, lines, paths, wanted_lines, latin):
    ink, mask, _ = ink_of(gray)
    ink, mask = drop_rules(ink, mask)
    pen = stroke_width(mask)
    slant = find_slant([b for b in find_blobs(mask)[0] if b["a"] >= pen * pen * 2], latin, pen)
    if abs(slant) < .06:
        slant = 0.0
    if slant or paths:
        gray, move = shear(gray, slant)
        paths = [np.array([(x + move(y), y) for x, y in p]) for p in paths]
        ink, mask, _ = ink_of(gray)
        ink, mask = drop_rules(ink, mask)
    thr = float(ink[mask > 0].min()) if mask.any() else .2
    blobs, lab = find_blobs(mask)
    if not blobs:
        raise ReadError("no writing found in this photo")
    pen = stroke_width(mask)
    blobs = [b for b in blobs if b["a"] >= max(6, pen * pen * .6)]
    if paths:
        def off(b, p):
            out = max(p[0][0] - b["cx"], b["cx"] - p[-1][0], 0)
            return abs(b["cy"] - np.interp(b["cx"], p[:, 0], p[:, 1])) + 1.5 * out
        rough = letter_size(blobs, pen)
        for b in blobs:
            d = [off(b, p) for p in paths]
            b["line"] = int(np.argmin(d)) if min(d) < rough * 1.9 else -1
        blobs = [b for b in blobs if b["line"] in wanted_lines]
        unit = letter_size(blobs, pen)
        mids = [lambda x, p=p: float(np.interp(x, p[:, 0], p[:, 1])) for p in paths]
    else:
        unit = letter_size(blobs, pen)
        peaks = split_lines(blobs, mask.shape[0], len(lines))
        for b in blobs:
            b["line"] = int(np.argmin(np.abs(peaks - b["cy"])))
        mids = [lambda x, y=float(y): y for y in peaks]
    for b in blobs:
        b["small"] = max(b["w"], b["h"]) < max(unit * .75, pen * 3) and b["h"] < unit * .65
    strong = float(np.percentile(ink[mask > 0], 75))
    raw, gaps = [], {"arabic": [], "latin": [], "word": []}
    problems = []
    for n in wanted_lines:
        line, mid_at = lines[n], mids[n]
        here = [b for b in blobs if b["line"] == n]
        for b in here:  # two or three dots are often written as one dash
            if b["h"] < unit * .6 and b["w"] < unit * 1.5 and b["w"] > b["h"] * 1.3:
                for o in here:
                    over = min(b["x"] + b["w"], o["x"] + o["w"]) - max(b["x"], o["x"])
                    if o is not b and o["h"] > b["h"] * 1.8 and over > b["w"] * .5 \
                            and (b["cy"] < o["y"] + o["h"] * .3 or b["cy"] > o["y"] + o["h"] * .7):
                        b["small"] = b["dash"] = True
        full = [b for b in here if not b["small"]]
        if not full:
            problems.append(f"line {n + 1} looks empty in the photo: {line}")
            continue
        pieces = S.line_pieces(line)
        if S.is_rtl(line):
            prof, half = np.zeros(int(unit * 8)), int(unit * 4)
            for b in full:
                top = int(b["y"] - mid_at(b["cx"])) + half
                for r, v in enumerate(b["rows"]):
                    if 0 <= top + r < len(prof):
                        prof[top + r] += v
            low = float(np.argmax(cv2.GaussianBlur(prof.reshape(-1, 1), (1, 9), 1, sigmaY=2))) - half + pen / 2
        else:
            low = float(np.median([b["y"] + b["h"] - mid_at(b["cx"]) for b in full]))
        groups = one_by_one(here, line.split(), unit) if S.singles(line) else None
        bodies, loose = list(full), []
        for b in here:
            if not b["small"]:
                continue
            over = any(o["x"] - unit * .1 <= b["cx"] <= o["x"] + o["w"] + unit * .1 for o in full)
            if not over and not b.get("dash") and abs(b["cy"] - mid_at(b["cx"]) - low) < unit * .6:
                bodies.append(b)
            else:
                loose.append(b)
        bodies.sort(key=lambda b: b["cx"])
        for b in bodies:
            b["above"] = b["below"] = 0

        def place(m, group):
            o = min(group, key=lambda o: max(o["x"] - m["cx"], m["cx"] - o["x"] - o["w"], 0)
                    + .15 * max(o["y"] - m["cy"], m["cy"] - o["y"] - o["h"], 0))
            cols = o["own"][:, int(np.clip(m["cx"] - o["x"], 0, o["w"] - 1))]
            mid = o["y"] + (np.where(cols)[0].mean() if cols.any() else o["h"] / 2)
            return o, "below" if m["cy"] > mid else "above"
        for m in loose:
            o, side = place(m, bodies)
            o[side] += 1
        plan = [] if groups else align(bodies, pieces, unit)
        if groups:
            loose = []
        if plan is None:
            problems.append(f"line {n + 1} does not match its text: {line}")
            continue
        groups = groups or []
        for bi, pi, c in plan:
            # joined pieces share one blob; write them down left to right
            toks = [t for q in pi for t in (pieces[q][1][::-1])]
            groups.append(dict(blobs=[bodies[i] for i in bi], toks=toks, words=(pieces[pi[0]][0], pieces[pi[-1]][0]),
                               cost=c, marks=[], stuck=len(pi) > 1 and S.is_arabic(toks[0])))
        for g in groups:  # a big hamza or dash that was taken for a stroke of the letter
            tall = max(g["blobs"], key=lambda b: b["h"])
            for b in list(g["blobs"]) if plan else []:
                if b is not tall and b["h"] < tall["h"] * .6:
                    side = "above" if b["cy"] < tall["y"] + tall["h"] / 2 else "below"
                    if any(wanted(t, side) for t in g["toks"]):
                        g["blobs"].remove(b)
                        g["marks"].append(b)
        for m in loose:
            def far(g):
                o, side = place(m, g["blobs"])
                d = max(o["x"] - m["cx"], m["cx"] - o["x"] - o["w"], 0)
                ok = any(wanted(t, side) or t in S.LOOSE for t in g["toks"])
                return d + (0 if ok else unit * .7)
            min(groups, key=far)["marks"].append(m)
        prev = None
        for g in groups:
            every = g["blobs"] + g["marks"]
            pad = int(pen) + 2
            x0, y0 = min(b["x"] for b in every) - pad, min(b["y"] for b in every) - pad
            x1 = max(b["x"] + b["w"] for b in every) + pad
            y1 = max(b["y"] + b["h"] for b in every) + pad
            x0, y0 = max(x0, 0), max(y0, 0)
            box = lab[y0:y1, x0:x1]
            base0 = mid_at((x0 + x1) / 2) + low
            bod = np.isin(box, [b["id"] for b in g["blobs"]]).astype(np.uint8)
            loo = np.zeros(box.shape, np.uint8)
            for i, m in enumerate(g["marks"][:250]):
                loo[box == m["id"]] = i + 1
            keep = cv2.dilate(((bod > 0) | (loo > 0)).astype(np.uint8), np.ones((3, 3), np.uint8))
            other = (box > 0) & (bod == 0) & (loo == 0)
            soft = np.clip((ink[y0:y1, x0:x1] - thr * .35) / max(strong - thr * .35, .05), 0, 1)
            soft = np.where((keep > 0) & ~other, soft, 0)
            sides = [(m["cx"] - x0, place(m, g["blobs"])[1]) for m in g["marks"]]
            cuts, cc = find_cuts(bod, sides, g["toks"], base0 - y0, unit, pen)
            cols = np.where(bod.any(0))[0]
            raw.append(dict(ink=soft, body=bod, loose=loo, toks=g["toks"], cuts=cuts, unit=unit, pen=pen, line=n,
                            span=[int(cols[0]), int(cols[-1]) + 1], x=x0, y=y0, base=base0 - y0, slant=slant, mid=mid_at, alone=not plan,
                            unsure=bool(g["cost"] > .95 or cc > .75 or g["stuck"])))
            l, r = x0 + int(cols[0]), x0 + int(cols[-1]) + 1
            if prev:
                key = "word" if prev[1] != g["words"][0] else "arabic" if S.is_arabic(g["toks"][0]) else "latin"
                gaps[key].append(l - prev[0])
            prev = (r, g["words"][1])
    if not raw or (problems and not paths):
        raise ReadError("the text and the photo do not match\n" + "\n".join(problems))
    settle(raw)
    for p in raw:
        p["unsure"] = p["unsure"] or bool(bare_letters(p, label_marks(p)))
    unit = raw[0]["unit"]
    return raw, {k: [round(v / unit, 3) for v in g] for k, g in gaps.items()}, problems


def settle(raw):
    """With the letters known, measure size and baseline again."""
    sizes = []
    for p in raw:
        edges = [p["span"][0]] + p["cuts"] + [p["span"][1]]
        p["_sit"] = []
        for t, a, b in zip(p["toks"], edges, edges[1:]):
            rows = np.where(p["body"][:, a:b].any(1))[0]
            if not len(rows):
                continue
            if t in S.TALL or t in S.MID:
                sizes.append(np.ptp(rows) / (1.8 if t in S.TALL else 1))
            if t in S.SITS or t in "012568" and p["alone"]:
                x = p["x"] + (a + b) / 2
                p["_sit"].append((x, p["y"] + rows[-1] + 1 - p["mid"](x)))
    unit = float(np.median(sizes)) if len(sizes) >= 4 else raw[0]["unit"]
    for n in {p["line"] for p in raw}:
        row = [p for p in raw if p["line"] == n]
        fit = fit_baseline([q for p in row for q in p["_sit"]], float(np.median([p["y"] + p["base"] - p["mid"](p["x"]) for p in row])))
        for p in row:
            x = p["x"] + sum(p["span"]) / 2
            p["base"] = float(fit(x) + p["mid"](x) - p["y"])
            p["unit"] = unit
            del p["_sit"], p["mid"], p["alone"]
