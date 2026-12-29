"""Sanitize pasted text (e.g. from ChatGPT / Claude / LLMs) into clean unhand syntax."""
from __future__ import annotations

import re

_DISPLAY_MATH_RE = re.compile(r"\\\[(.*?)\\\]", re.S)
_INLINE_MATH_RE = re.compile(r"\\\((.*?)\\\)", re.S)
_PROTECT_MATH_RE = re.compile(r"\$\$.+?\$\$|\$(?!\s)[^$\n]+?(?<!\s)\$(?!\d)")

_NEW_PAGE_RE = re.compile(r"^\s*-{3,}\s*(?:new page|صفحة جديدة)\s*-{3,}\s*$", re.I)
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|[\s|:-]*-[\s|:-]*\|\s*$")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_FENCE_RE = re.compile(r"^\s*```[a-zA-Z0-9_+-]*\s*$")
_BULLET_RE = re.compile(r"^([ \t]*)[•▪●○◦–—][ \t]*")
_HEADING_RE = re.compile(r"^([ \t]*)(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")

# Emojis and pictographic symbols that no pen writes (preserves math operators, Greek, Arabic, Latin, punctuation).
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000231A-\U0000231B"
    "\U000023E9-\U000023F3"
    "\U000023F8-\U000023FA"
    "\U00002B50\U00002B55\U00002934-\U00002935"
    "\U0000200D\U0000FE0E\U0000FE0F\U000020E3"
    "]+"
)

_INLINE_CODE_RE = re.compile(r"`([^`\n]+?)`")
# A star or an underscore between letters, digits or brackets is part of a sum or of code (2*3*4, 2**3, __init__), not a Markdown sign.
_BOLD_STAR_RE = re.compile(r"(?<![A-Za-z0-9_)\]*])\*\*(?![\s*])([^*\n]+?)(?<!\s)\*\*(?![A-Za-z0-9_(*])")
_BOLD_UNDER_RE = re.compile(r"(?<!\w)__(?![\s_]|[a-z0-9]+__)([^\n]+?)(?<![\s_])__(?![\w(])")
_ITALIC_STAR_RE = re.compile(r"(?<![A-Za-z0-9_)\]*])\*(?![\s*])([^*\n]+?)(?<!\s)\*(?![A-Za-z0-9_(*])")
_ITALIC_UNDER_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s(\[\{\"'\u060c]))_(?!\s)([^_\n]+?)(?<!\s)_(?=$|[\s)\]\}\"'.,;:!?\u060c\u061b\u061f])"
)


def _strip_inline_markdown(line: str) -> str:
    """Strip bold, italic, and inline code while preserving ~~crossout~~ and math placeholders."""
    line = _INLINE_CODE_RE.sub(r"\1", line)
    line = _BOLD_STAR_RE.sub(r"\1", line)
    line = _BOLD_UNDER_RE.sub(r"\1", line)
    line = _ITALIC_STAR_RE.sub(r"\1", line)
    line = _ITALIC_UNDER_RE.sub(r"\1", line)
    return line


def _strip_emojis(line: str) -> str:
    cleaned = _EMOJI_RE.sub("", line)
    if cleaned == line:
        return line
    # Preserve leading indentation, collapse extra interior spaces left by removed emojis.
    indent = re.match(r"[ \t]*", line).group()
    rest = cleaned[len(indent):] if cleaned.startswith(indent) else cleaned
    rest = re.sub(r"[ \t]{2,}", " ", rest).strip()
    return indent + rest


def clean_pasted(text: str, keep_headings: bool = True) -> str:
    """Clean LLM/Markdown pasted text into unhand-ready plain text.

    - Converts LaTeX display math ``\\[ ... \\]`` -> ``$$...$$`` on its own line
      and inline math ``\\( ... \\)`` -> ``$...$``.
    - Strips Markdown formatting (``**bold**``, ``__bold__``, ``*italic*``, `` `code` ``)
      outside math while preserving ``~~crossout~~``, tables, and page breaks.
    - Removes standalone horizontal rules (``---``, ``***``, ``___``) that are not page breaks.
    - Strips emojis / pictographic symbols.
    - Normalizes Unicode bullets at line starts to ``- ``.
    - Normalizes headings when ``keep_headings=True``, or converts to ``[center] Title`` when False.
    - Collapses 3+ consecutive newlines into at most 2 newlines.
    """
    if not text:
        return ""

    s = text.replace("\r\n", "\n").replace("\r", "\n")

    # 1. Convert \[ ... \] display math to $$...$$ on its own line.
    def _display_repl(m: re.Match[str]) -> str:
        inner = " ".join(m.group(1).split())
        return f"\n$${inner}$$\n"

    s = _DISPLAY_MATH_RE.sub(_display_repl, s)

    # 2. Convert \( ... \) inline math to $...$ (stripped so unhand's FORMULA regex matches).
    def _inline_repl(m: re.Match[str]) -> str:
        inner = " ".join(m.group(1).split())
        return f"${inner}$"

    s = _INLINE_MATH_RE.sub(_inline_repl, s)

    # 3. Protect math expressions from Markdown & emoji stripping.
    held: list[str] = []

    def _hold_math(m: re.Match[str]) -> str:
        idx = len(held)
        held.append(m.group(0))
        return f"\ue100{idx}\ue101"

    s = _PROTECT_MATH_RE.sub(_hold_math, s)

    # 4. Line-by-line cleanup.
    out_lines: list[str] = []
    for raw_line in s.split("\n"):
        if _FENCE_RE.match(raw_line):
            continue
        if _NEW_PAGE_RE.match(raw_line):
            out_lines.append(raw_line.strip())
            continue
        if _TABLE_SEP_RE.match(raw_line):
            out_lines.append(raw_line.strip())
            continue
        if _TABLE_ROW_RE.match(raw_line):
            line = _strip_emojis(raw_line)
            line = _strip_inline_markdown(line)
            out_lines.append(line.strip())
            continue
        if _HR_RE.match(raw_line):
            continue

        line = _BULLET_RE.sub(r"\1- ", raw_line)
        line = _strip_emojis(line)
        line = _strip_inline_markdown(line)

        hm = _HEADING_RE.match(line)
        if hm:
            hashes, title = hm.group(2), hm.group(3).strip()
            line = f"{hashes} {title}" if keep_headings else f"[center] {title}"
        else:
            line = line.rstrip()

        out_lines.append(line)

    result = "\n".join(out_lines)

    # 5. Restore protected math expressions.
    if held:
        result = re.sub(r"\ue100(\d+)\ue101", lambda m: held[int(m.group(1))], result)

    # 6. Collapse 3+ consecutive newlines to at most 2 and trim outer blank lines.
    result = re.sub(r"\n{3,}", "\n\n", result).strip("\n")
    return result
