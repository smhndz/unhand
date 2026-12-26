"""Text from a .txt, .md, web page or Word file. Word equations become LaTeX between $ signs. Centered lines, lists and
page breaks are kept, as [center], numbers and "--- new page ---"."""
import html
import io
import re
import xml.etree.ElementTree as ET
import zipfile

import script as S

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
KINDS = {"txt", "md", "docx", "html", "htm"}
NARY = {"∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∬": r"\iint", "∮": r"\oint", "⋃": r"\bigcup", "⋂": r"\bigcap"}
MARKS = {"̂": "hat", "̅": "bar", "⃗": "vec", "̇": "dot", "̈": "ddot", "̃": "tilde"}


def value(e, path, default):
    v = e.find("/".join(M + p for p in path.split("/")))
    return default if v is None else v.get(M + "val", "")


def math(e):
    if e is None:
        return ""
    t = e.tag.removeprefix(M)

    def kid(name):
        return math(e.find(M + name))
    if t == "t":
        return e.text or ""
    if t == "f":
        return r"\frac{%s}{%s}" % (kid("num"), kid("den"))
    if t == "rad":
        n = kid("deg")
        return r"\sqrt" + (f"[{n}]" if n else "") + "{%s}" % kid("e")
    if t in ("sSup", "sSub", "sSubSup"):
        return "{%s}" % kid("e") + ("_{%s}" % kid("sub") if "Sub" in t else "") + ("^{%s}" % kid("sup") if "Sup" in t else "")
    if t == "nary":
        sub, sup = kid("sub"), kid("sup")
        return NARY.get(value(e, "naryPr/chr", "∫"), r"\int") + (f"_{{{sub}}}" if sub else "") + (
            f"^{{{sup}}}" if sup else "") + " " + kid("e")
    if t == "d":
        a, b = value(e, "dPr/begChr", "("), value(e, "dPr/endChr", ")")
        esc = {"{": r"\{", "}": r"\}", "": "."}
        return r"\left%s %s \right%s" % (esc.get(a, a), " , ".join(math(k) for k in e.findall(M + "e")), esc.get(b, b))
    if t == "m":
        rows = [" & ".join(math(c) for c in r.findall(M + "e")) for r in e.findall(M + "mr")]
        return r"\begin{matrix}%s\end{matrix}" % r" \\ ".join(rows)
    if t == "eqArr":
        return r"\begin{aligned}%s\end{aligned}" % r" \\ ".join(math(r) for r in e.findall(M + "e"))
    if t == "limLow":
        return "%s_{%s}" % (kid("e"), kid("lim"))
    if t == "func":
        name = kid("fName")
        head = name.split("_")[0].strip()
        return (("\\" + name) if head in ("sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "lim", "max", "min", "exp")
                else name) + " " + kid("e")
    if t == "acc":
        return r"\%s{%s}" % (MARKS.get(value(e, "accPr/chr", "̂"), "hat"), kid("e"))
    if t == "bar":
        return r"\bar{%s}" % kid("e")
    return "".join(math(k) for k in e if not k.tag.endswith("Pr"))


def row(cells):
    """One table row as | a | b |, the way the writer reads it."""
    out = []
    for c in cells:
        c = " ".join(c.replace("$$", "$").split())
        out.append("".join(p if n % 2 else p.replace("|", r"\|") for n, p in enumerate(re.split(r"(\$[^$]+\$)", c))))
    return "| " + " | ".join(out) + " |"


class Styles:
    """What Word keeps outside the text: the sides of paragraphs and the numbers of lists."""

    def __init__(self, z):
        names = set(z.namelist())

        def load(name):
            return ET.fromstring(z.read(name)) if name in names else ET.Element("none")
        self.styles = {s.get(W + "styleId"): s for s in load("word/styles.xml").iter(W + "style")}
        self.first = next((k for k, s in self.styles.items() if s.get(W + "type") == "paragraph" and s.get(W + "default")), None)
        lists = load("word/numbering.xml")
        kinds = {a.get(W + "abstractNumId"): a for a in lists.findall(W + "abstractNum")}
        self.lists = {n.get(W + "numId"): kinds.get(self.val(n, "abstractNumId")) for n in lists.findall(W + "num")}
        self.counts = {}

    @staticmethod
    def val(e, name):
        v = None if e is None else e.find(W + name)
        return None if v is None else v.get(W + "val", "1")

    def find(self, p, name):
        """A setting of a paragraph, or of its style, or of the style that one is based on."""
        own = p.find(W + "pPr")
        v = self.val(own, name) if name != "numPr" else None if own is None else own.find(W + "numPr")
        style, seen = self.styles.get(self.val(own, "pStyle") or self.first), 0
        while v is None and style is not None and seen < 20:
            props, seen = style.find(W + "pPr"), seen + 1
            v = self.val(props, name) if name != "numPr" else None if props is None else props.find(W + "numPr")
            style = self.styles.get(self.val(style, "basedOn"))
        return v

    def side(self, p):
        """middle, left or right. In a right-to-left paragraph Word's "left" means where the line starts."""
        jc = self.find(p, "jc")
        if jc == "center":
            return "middle"
        flip = self.find(p, "bidi") not in (None, "0", "false", "off")
        if jc in ("end", "right"):
            return "left" if flip else "right"
        return None  # the usual side of its language

    def number(self, p):
        """What Word writes before a list item, such as "2. "."""
        num = self.find(p, "numPr")
        kind = self.lists.get(self.val(num, "numId"))
        if kind is None:
            return ""
        deep = int(self.val(num, "ilvl") or 0)
        levels = {int(v.get(W + "ilvl")): v for v in kind.findall(W + "lvl")}
        if deep not in levels:
            return ""
        counts = self.counts.setdefault(kind.get(W + "abstractNumId"), {})
        counts[deep] = counts.get(deep, int(self.val(levels[deep], "start") or 1) - 1) + 1
        for k in [k for k in counts if k > deep]:
            del counts[k]
        style = self.val(levels[deep], "numFmt")
        if style == "none":
            return ""
        if style == "bullet":
            return "- "

        def shown(m):
            k = int(m[1]) - 1
            n = counts.get(k, 1)
            f = self.val(levels.get(k), "numFmt")
            return chr(96 + n) if f == "lowerLetter" and n < 27 else chr(64 + n) if f == "upperLetter" and n < 27 else str(n)
        return re.sub(r"%(\d)", shown, self.val(levels[deep], "lvlText") or "").strip() + " "


def docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        body = ET.fromstring(z.read("word/document.xml"))
        styles = Styles(z)

    def para(p):
        out = []

        def walk(e):
            for k in e:
                if k.tag == M + "oMathPara":
                    out.extend("$$%s$$" % math(q).strip() for q in k.findall(M + "oMath"))
                elif k.tag == M + "oMath":
                    out.append(" $%s$ " % math(k).strip())
                elif k.tag == W + "t":
                    out.append(k.text or "")
                elif k.tag in (W + "tab",):
                    out.append(" ")
                elif k.tag in (W + "br", W + "cr"):
                    out.append("\n\f\n" if k.get(W + "type") == "page" else "\n")
                elif k.tag not in (W + "p", W + "pPr", W + "rPr", W + "del"):
                    walk(k)
        walk(p)
        text = "".join(out).strip(" \t\n")
        if text.strip():
            text, side = styles.number(p) + text, styles.side(p)
            text = "\n".join(S.on_side(x, side) if x.strip("\f ") and not x.startswith("$$") else x for x in text.split("\n"))
        if styles.val(p.find(W + "pPr"), "pageBreakBefore") not in (None, "0", "false", "off"):
            text = "\f\n" + text
        part = p.find(f"{W}pPr/{W}sectPr")
        if part is not None and styles.val(part, "type") != "continuous":
            text += "\n\f"
        return text

    def read_all(e):
        lines = []
        for k in e:
            if k.tag == W + "p":
                lines.append(para(k))
                for box in k.iter(W + "txbxContent"):  # text boxes
                    lines += read_all(box)
            elif k.tag == W + "tbl":
                rows = [row(" ".join(S.side_of(x)[1] for x in read_all(c)).replace("\f", " ") for c in r.iter(W + "tc")) for r in k.findall(W + "tr")]
                lines += [""] + rows[:1] + (["|" + "---|" * rows[0].count(" | ") + "---|"] if rows else []) + rows[1:] + [""]
            elif k.tag not in (W + "pPr", W + "rPr", W + "del", W + "sectPr"):
                lines += read_all(k)
        return lines
    return breaks("\n".join(read_all(body)))


def breaks(text):
    """Page breaks as a line the writer knows. No break at the start or the end."""
    text = re.sub(r"\s*\f\s*", "\f", re.sub(r"\n{3,}", "\n\n", text)).strip("\f\n\t ")
    return text.replace("\f", "\n--- %s ---\n" % ("صفحة جديدة" if S.is_rtl(S.clean(text)[:400]) else "new page"))


def is_html(data):
    """Some files called .pdf or .doc are really web pages."""
    return bool(re.match(rb"\s*(\xef\xbb\xbf)?\s*(<!doctype html|<html)", data[:300], re.I))


def table(m):
    """A web page's table as | a | b | rows. A table of one row or one column is only there for the layout."""
    rows = [re.findall(r"(?i)<t[dh]\b[^>]*>(.*?)(?=<t[dh]\b|</t[dh]\s*>|$)", r) for r in re.findall(r"(?i)<tr\b[^>]*>(.*?)(?=<tr\b|</tr\s*>|</table)", m.group())]
    rows = [[re.sub(r"<[^>]+>", " ", c) for c in r] for r in rows if r]
    if len(rows) < 2 or max(map(len, rows)) < 2:
        return m.group()
    rows = [row(r) for r in rows]
    return "<br>" + "<br>".join(rows[:1] + ["|" + "---|" * (rows[0].count(" | ") + 1)] + rows[1:]) + "<br>"


def page(text):
    """The words of a web page, one line for each block."""
    text = re.sub(r"(?is)<!--.*?-->|<(script|style|head|svg|template)\b.*?</\1\s*>", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?i)<table\b((?!<table\b).)*?</table\s*>", table, text)
    # \x01 to \x03 stand for the side of a line until the marks of the page are gone
    text = re.sub(r"(?i)(<(?:p|div|h[1-6])\b[^>]*?(?:text-align:\s*|\balign=[\"']?)(center|right|left)\b[^>]*>)|(<center\b[^>]*>)",
                  lambda m: (m[1] or m[3]) + "\x01\x02\x03"[["center", "right", "left"].index((m[2] or "center").lower())], text)
    text = re.sub(r"(?i)<br\b[^>]*>|</?(p|div|h[1-6]|li|ul|ol|tr|table|section|article|header|footer|main|blockquote|title|hr|pre)"
                  r"\b[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"</t[dh]\s*>", " ", re.sub(r"<(?!/t[dh])[^>]+>", "", text)))
    lines = []
    for x in text.split("\n"):
        side = re.findall(r"[\1-\3]", x)
        x = " ".join(re.sub(r"[\1-\3]", "", x).split())
        lines.append(S.on_side(x, ["middle", "right", "left"][ord(side[-1]) - 1]) if side else x)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"\n\n(?=\S)", "\n", "\n".join(lines))).strip()


def read(data, kind):
    text = plain(data, kind)
    return page(text) if kind in ("html", "htm") or is_html(data) else text


def plain(data, kind):
    if kind == "docx" and not is_html(data):
        try:
            return docx(data)
        except (zipfile.BadZipFile, KeyError, ET.ParseError):
            raise ValueError("bad file")
    for code in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1256"):
        try:
            return data.decode(code)
        except UnicodeDecodeError:
            pass
    raise ValueError("bad file")
