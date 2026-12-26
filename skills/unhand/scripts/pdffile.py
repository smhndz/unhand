"""Text of a PDF that was typed, not scanned. It takes a moment, while an agent needs half a minute to read the pages.
Needs PyMuPDF. text() gives None for what a program reads wrong: scans, equations, columns, letters without a code."""
import io
import re
import statistics
import threading
import unicodedata

from PIL import Image, ImageOps

import script as S
from textfile import breaks, row

try:
    import pymupdf
    getattr(pymupdf, "no_recommend_layout", int)()  # else it prints an advertisement
except ImportError:
    pymupdf = None

ONE = threading.Lock()  # PyMuPDF works for one thread at a time
AR, LAT, NUM = "\u0600-\u065f\u066e-\u06ef\u0750-\u077f", "A-Za-z\u00c0-\u024f\u0370-\u03ff", "0-9\u0660-\u0669\u06f0-\u06f9"
MATHS = re.compile(r"cambria ?math|cmmi|cmsy|cmex|msam|msbm|math|stix|mt ?extra|symbol", re.I)
BULLETS = "•▪●○◦‣∙·\uf0b7\uf0a7\uf0d8"
ITEM = re.compile(rf"\s*(?:[-–*{BULLETS}]\s|[({{]?(?:[{NUM}]{{1,3}}|[A-Za-z]|[أ-ي])\s?[.)\-:](?:\s|$))")


class Agent(Exception):
    """A page for the agent to read."""


def turned(run):
    """Letters from left to right as they stand on the page -> the order they are read in, for a run of Arabic."""
    run = run[::-1]
    back = rf"[{LAT}{NUM}][^{AR}]*[{LAT}][{NUM}]*|[{LAT}][{NUM}]*|[%٪]?[{NUM}](?:[{NUM}]|[.,/:٫٬-](?=[{NUM}]))*"
    return re.sub(back, lambda m: m.group()[::-1], run)


def order(run, rtl):
    if rtl:
        return turned(run)
    return re.sub(rf"[{AR}](?:[^{LAT}]*[{AR}])?", lambda m: turned(m.group()), run)


def placed(chars):
    """Letters from left to right. Boxes of joined letters overlap, so near ones stay in the order they are stored in."""
    chars = [c for c in chars if not unicodedata.combining(c["c"]) and c["c"] != "ـ"]
    ink, runs = [c for c in chars if c["c"].strip()], []
    for i, c in enumerate(chars):
        if c["c"] == " ":
            near = [q for q in chars[max(0, i - 1):i + 2] if q is not c and q["x0"] < c["x1"] + 2 and q["x1"] > c["x0"] - 2]
            under = [min(k["x1"], c["x1"]) - max(k["x0"], c["x0"]) for k in ink]
            if not near and max(under, default=0) > .5 * (c["x1"] - c["x0"]) or any(
                    k["x0"] - .35 <= c["x0"] and c["x1"] <= k["x1"] + .35 and k["x1"] - k["x0"] > c["x1"] - c["x0"] + .3 for k in ink):
                continue  # a blank drawn under a letter
        kind = c["part"], "b" if not c["c"].strip() else "a" if S.is_arabic(c["c"]) else "x"
        if not runs or runs[-1][0] != kind:
            runs.append((kind, []))
        runs[-1][1].append(c)
    out = []
    for _, p in sorted(runs, key=lambda r: min(c["x0"] for c in r[1]) + max(c["x1"] for c in r[1])):
        steps = [b["x0"] - a["x0"] for a, b in zip(p, p[1:])]
        out += p[::-1] if sum(d < 0 for d in steps) > sum(d > 0 for d in steps) else p
    for i in range(1, len(out)):
        while i and out[i - 1]["x0"] > out[i]["x0"] + 1:
            out[i - 1:i + 1] = out[i], out[i - 1]
            i -= 1
    for i in range(1, len(out)):  # the alef of a joined لا has no width of its own
        a, b = out[i - 1], out[i]
        if b["x1"] - b["x0"] < .1 and b["c"] in "اأإآ" and a["c"] == "ل":
            out[i - 1], out[i] = dict(b, x0=a["x0"], x1=a["x0"]), a
    return out


def written(chars):
    """One line of letters as text."""
    chars = placed(chars)
    out, end = "", None
    for c in chars:
        s = unicodedata.normalize("NFKC", c["c"])
        if end is not None and c["x0"] - end > .22 * c["size"] and not out.endswith(" "):
            out += " "
        out += s[::-1] if S.is_arabic(s[:1]) else s
        end = max(end or c["x1"], c["x1"])
    letters = re.findall(rf"[{AR}{LAT}]", out)
    rtl = 2 * sum(bool(re.match(f"[{AR}]", x)) for x in letters) > len(letters)
    out = re.sub(r"\s+", " ", order(out, rtl)).strip()
    if rtl:
        out = re.sub(r"\s+([،؛؟:.!])", r"\1", out)
        if out.count("(") == out.count(")") and 0 <= out.find(")") < out.find("("):
            out = out.translate(str.maketrans("()", ")("))
    return out, rtl


def lines_of(chars):
    """Letters grouped by the line they stand on."""
    groups = []
    for c in sorted(chars, key=lambda c: c["y"]):
        if groups and c["y"] - groups[-1][-1]["y"] < .35 * c["size"]:
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for g in groups:
        g.sort(key=lambda c: c["n"])
        ink = [c for c in g if c["c"].strip()]
        if not ink:
            continue
        size = statistics.median(c["size"] for c in ink)
        level = statistics.median(c["y"] for c in ink)
        if any(c["size"] < .8 * size and abs(c["y"] - level) > .12 * size and c["c"].isalnum() for c in ink):
            raise Agent  # a power or an index
        text, rtl = written(g)
        if text:
            out.append(dict(text=text, rtl=rtl, size=size, y=level, x0=min(c["x0"] for c in ink),
                            x1=max(c["x1"] for c in ink), gaps=gaps(ink, size),
                            all=(min(c["x0"] for c in g), max(c["x1"] for c in g))))
    for a, b in zip(out, out[1:]):
        if b["y"] - a["y"] < .75 * max(a["size"], b["size"]) and min(a["x1"], b["x1"]) > max(a["x0"], b["x0"]):
            raise Agent  # a power above its line, or a fraction
    return out


def gaps(ink, size):
    """Where a line has a wide hole: two of them under each other are columns."""
    ink = sorted(ink, key=lambda c: c["x0"])
    out, end = [], ink[0]["x1"]
    for c in ink:
        if c["x0"] - end > 1.6 * size:
            out.append((end, c["x0"]))
        end = max(end, c["x1"])
    return out


def letters(page):
    """Every letter of a page with its place."""
    out, part = [], 0
    for b in page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        for line in b.get("lines", []):
            part += 1
            for s in line["spans"]:
                here = [c for c in s["chars"] if c["c"].strip()]
                if here and (abs(line["dir"][1]) > .02 or line["dir"][0] < 0 or MATHS.search(s["font"])):
                    raise Agent
                for c in s["chars"]:
                    k = c["c"]
                    if k in BULLETS:
                        k = "•"
                    if k in "\ufffd\0" or unicodedata.category(k) in ("Co", "Cn") or k in "∑∏∫√∮²³" \
                            or 0x1D400 <= ord(k) < 0x1D800:
                        raise Agent
                    out.append(dict(c=k, n=len(out), part=part, x0=c["bbox"][0], x1=c["bbox"][2], y=c["origin"][1], size=s["size"]))
    return out


def tables(page, chars):
    """Tables with drawn lines, as rows of text, and the letters that are left."""
    out = []
    if len(page.get_drawings()) < 3:
        return out, chars
    for t in page.find_tables().tables:
        if t.row_count < 2 or t.col_count < 2:
            continue
        rows = []
        for r in t.rows:
            cells = []
            for box in r.cells:
                inside = [c for c in chars if box and box[0] <= (c["x0"] + c["x1"]) / 2 < box[2]
                          and box[1] <= c["y"] - .3 * c["size"] < box[3]]
                cells.append(" ".join(x["text"] for x in lines_of(inside)))
            rows.append(cells)
        x0, y0, x1, y1 = t.bbox
        inside = [c for c in chars if x0 <= (c["x0"] + c["x1"]) / 2 <= x1 and y0 <= c["y"] - .3 * c["size"] <= y1]
        chars = [c for c in chars if not any(c is q for q in inside)] if len(inside) < 50 else \
            [c for c in chars if id(c) not in {id(q) for q in inside}]
        if S.is_rtl(" ".join(c for r in rows for c in r)):
            rows = [r[::-1] for r in rows]
        rows = [row(r) for r in rows]
        out.append(dict(y0=y0, y1=y1, rows=rows[:1] + ["|" + "---|" * t.col_count] + rows[1:]))
    return out, chars


def number(line, height):
    """A page number at the top or the bottom."""
    return not .09 * height < line["y"] < .91 * height and \
        re.fullmatch(rf"(?i)[-–\s]*(page|صفحة)?\s*[{NUM}]+(\s*(/|of|من)\s*[{NUM}]+)?[-–\s]*", line["text"])


def sides(lines, left, right):
    """Which lines are centered or on the side their language does not start on."""
    wide = right - left
    for x in lines:
        a, b = x["x0"] - left, right - x["x1"]
        x["side"] = None
        if min(a, b) > .06 * wide and abs(a - b) < .06 * wide:
            x["side"] = "middle"
        elif x["rtl"] and b > .45 * wide and a < .3 * b:
            x["side"] = "left"
        elif not x["rtl"] and a > .45 * wide and b < .3 * a:
            x["side"] = "right"
        x["room"] = x["all"][0] - left if x["rtl"] else right - x["all"][1]  # a stretched line can end in blanks


def follows(a, b):
    """Does line b go on with the paragraph of line a? Only if its first word had no room there."""
    if a["side"] or b["side"] or a["rtl"] != b["rtl"] or ITEM.match(b["text"]) or abs(a["size"] - b["size"]) > 1:
        return False
    inside = a["x1"] - b["x1"] if a["rtl"] else b["x0"] - a["x0"]
    if inside > 1.2 * a["size"] and not ITEM.match(a["text"]):
        return False
    first = len(b["text"].split()[0]) / max(len(b["text"]), 1) * (b["x1"] - b["x0"])
    return a["room"] < first + .5 * a["size"]


def light(data, folder):
    """Small pictures of a scan or a photo: an agent opens them faster than the file itself."""
    out = []
    try:
        if data[:1024].find(b"%PDF") >= 0:
            if not pymupdf:
                return out
            with ONE, pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass or len(doc) > 20:
                    return out
                shots = []
                for p in doc:
                    x = p.get_pixmap(matrix=pymupdf.Matrix(1, 1) * (1600 / max(p.rect.width, p.rect.height)), alpha=False)
                    shots.append(Image.frombytes("RGB", (x.width, x.height), x.samples))
        else:
            shots = [ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")]
        for n, s in enumerate(shots, 1):
            s.thumbnail((1600, 1600))
            f = folder / f"document-{n}.jpg"
            s.save(f, quality=85)
            out.append(str(f))
    except (OSError, ValueError, RuntimeError):
        return []
    return out


def text(data):
    """(text, were pictures left out) or None if the agent should read it."""
    if not pymupdf:
        return None
    try:
        with ONE, pymupdf.open(stream=data, filetype="pdf") as doc:
            return None if doc.needs_pass or not len(doc) else read(doc)
    except (Agent, RuntimeError, ValueError):
        return None


def read(doc):
    pages, pictures = [], False
    for p in doc:
        area = abs(p.rect)
        size = [abs(pymupdf.Rect(i["bbox"]) & p.rect) / area for i in p.get_image_info()]
        if p.rotation or sum(size) > .5:
            raise Agent
        pictures |= any(s > .01 for s in size)
        chars = letters(p)
        if not chars and size:
            raise Agent
        found, chars = tables(p, chars)
        lines = [x for x in lines_of(chars) if not number(x, p.rect.height)]
        holes = [g for x in lines for g in x["gaps"]]
        if any(sum(min(g[1], h[1]) - max(g[0], h[0]) > 4 for h in holes) >= 3 for g in holes):
            raise Agent
        pages.append((p.rect, found, lines))
    every = [x for _, _, lines in pages for x in lines]
    if not every and not any(found for _, found, _ in pages):
        raise Agent
    left, right = min((x["x0"] for x in every), default=0), max((x["x1"] for x in every), default=1)
    sides(every, left, right)
    steps = [b["y"] - a["y"] for _, _, lines in pages for a, b in zip(lines, lines[1:]) if follows(a, b)]
    size = statistics.median(x["size"] for x in every) if every else 12
    step = min(max(statistics.median(steps), size), 2.2 * size) if steps else 1.35 * size
    out, last, ended = [], None, False
    for n, (rect, found, lines) in enumerate(pages):
        items = sorted([(x["y"], x) for x in lines] + [((t["y0"] + t["y1"]) / 2, t) for t in found], key=lambda i: i[0])
        if n and items:
            early = ended < .72 * rect.height or "rows" in items[0][1]
            if early:
                out.append("\f")
            last = None if early else dict(last, y=None) if last else None
        for _, x in items:
            if "rows" in x:
                out += ([""] if out and out[-1] not in ("", "\f") else []) + x["rows"] + [""]
                last, ended = None, x["y1"]
                continue
            gap = 0 if not last or last["y"] is None else x["y"] - last["y"]
            if last and gap < 1.45 * step and follows(last, x):
                out[-1] += " " + x["text"]
            else:
                out += [""] * min(4, max(0, int(gap / step - .45)))
                out.append(S.on_side(re.sub(r"^•\s*", "- ", x["text"]), x["side"]) if x["side"] else
                           re.sub(r"^•\s*", "- ", x["text"]))
            last, ended = x, x["y"]
    return breaks("\n".join(out)), pictures
