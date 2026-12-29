"""Custom paper templates: reusable background images/PDFs with calibrated margins and line guides."""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from PIL import Image, ImageOps

import store

DPI = 300
TID_RE = re.compile(r"^[0-9a-f]{12}$")
DEFAULT_MARGINS: dict[str, float] = {"top": 25.0, "right": 20.0, "bottom": 25.0, "left": 20.0}


def ROOT() -> Path:
    """Directory holding saved custom paper templates."""
    return store.HOME / ".templates"


def is_valid_id(tid: str) -> bool:
    return isinstance(tid, str) and bool(TID_RE.fullmatch(tid))


def _validate_id(tid: str) -> str:
    if not is_valid_id(tid):
        raise ValueError("invalid template id")
    return tid


def parse_kind(kind: str | None) -> str | None:
    """If kind is 'template:<id>', validate and return <id>; otherwise return None."""
    if isinstance(kind, str) and kind.startswith("template:"):
        return _validate_id(kind[len("template:"):])
    return None


def _decode_background(data: bytes) -> Image.Image:
    if not data:
        raise ValueError("empty template file")
    if data[:16].lstrip().startswith(b"%PDF"):
        try:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz  # type: ignore[no-redef]
        except ImportError:
            raise ValueError("pymupdf is required for PDF templates")
        try:
            doc = fitz.open(stream=data, filetype="pdf")
        except Exception as err:
            raise ValueError(f"invalid PDF template: {err}") from err
        try:
            if len(doc) < 1:
                raise ValueError("PDF template has no pages")
            pix = doc[0].get_pixmap(dpi=DPI, alpha=False)
            return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        finally:
            doc.close()
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            return ImageOps.exif_transpose(im).convert("RGB")
    except Exception as err:
        raise ValueError("invalid image file") from err


def _normalize_margins(margins_mm: dict | None, page_w: float, page_h: float) -> dict[str, float]:
    merged = dict(DEFAULT_MARGINS)
    if margins_mm is not None:
        if not isinstance(margins_mm, dict):
            raise ValueError("margins_mm must be a dict")
        for k in ("top", "right", "bottom", "left"):
            if k in margins_mm and margins_mm[k] is not None:
                merged[k] = float(margins_mm[k])
    for k, v in merged.items():
        if v < 0:
            raise ValueError(f"margin '{k}' must be non-negative")
    if merged["left"] + merged["right"] >= page_w - 5.0:
        raise ValueError("horizontal margins exceed page width")
    if merged["top"] + merged["bottom"] >= page_h - 5.0:
        raise ValueError("vertical margins exceed page height")
    return {k: round(float(v), 2) for k, v in merged.items()}


def list_all() -> list[dict]:
    """Return saved template metadata dicts sorted newest-first."""
    root = ROOT()
    if not root.exists():
        return []
    out: list[dict] = []
    for d in root.iterdir():
        if not d.is_dir() or not is_valid_id(d.name):
            continue
        meta_file = d / "template.json"
        bg_file = d / "bg.png"
        if not meta_file.is_file() or not bg_file.is_file():
            continue
        try:
            meta = json.loads(meta_file.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict):
            meta["id"] = d.name
            out.append(meta)
    out.sort(key=lambda m: float(m.get("created_at") or 0.0), reverse=True)
    return out


def create(
    name: str,
    data: bytes,
    page_mm: tuple[float, float] = (210.0, 297.0),
    margins_mm: dict | None = None,
    first_line_mm: float = 25.0,
    line_spacing_mm: float = 9.0,
    tid: str | None = None,
) -> dict:
    """Create or update a custom paper template under store.HOME / '.templates' / <id>/."""
    clean_name = str(name or "").strip()[:80]
    if not clean_name:
        raise ValueError("template name is required")

    if not isinstance(page_mm, (tuple, list)) or len(page_mm) != 2:
        raise ValueError("page_mm must be a 2-element (width, height) pair")
    pw, ph = float(page_mm[0]), float(page_mm[1])
    if not (20.0 <= pw <= 1000.0 and 20.0 <= ph <= 1000.0):
        raise ValueError("page_mm dimensions out of range")

    margins = _normalize_margins(margins_mm, pw, ph)
    first_line = float(first_line_mm)
    line_spacing = float(line_spacing_mm)
    if not (0.0 < first_line < ph):
        raise ValueError("first_line_mm must be within page height")
    if not (2.0 <= line_spacing <= ph):
        raise ValueError("line_spacing_mm out of range")

    created_at = time.time()
    if tid is not None:
        tid = _validate_id(tid)
        folder = ROOT() / tid
        meta_file = folder / "template.json"
        if meta_file.is_file():
            try:
                old_meta = json.loads(meta_file.read_text("utf-8"))
                if isinstance(old_meta, dict) and old_meta.get("created_at"):
                    created_at = float(old_meta["created_at"])
            except (OSError, ValueError):
                pass
        if not data and not (folder / "bg.png").is_file():
            raise ValueError("template background image is required")
    else:
        if not data:
            raise ValueError("template background image is required")
        tid = secrets.token_hex(6)
        folder = ROOT() / tid

    bg_img = _decode_background(data) if data else None

    folder.mkdir(parents=True, exist_ok=True)
    if bg_img is not None:
        tmp_bg = folder / f"bg.{os.getpid()}.png"
        bg_img.save(tmp_bg, format="PNG")
        store.swap(tmp_bg, folder / "bg.png")

    meta = {
        "id": tid,
        "name": clean_name,
        "page_mm": [round(pw, 2), round(ph, 2)],
        "margins_mm": margins,
        "first_line_mm": round(first_line, 2),
        "line_spacing_mm": round(line_spacing, 2),
        "ink_blend": "multiply",
        "created_at": created_at,
    }
    tmp_meta = folder / f"template.{os.getpid()}.tmp"
    tmp_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    store.swap(tmp_meta, folder / "template.json")
    return meta


def load_meta(tid: str) -> dict:
    """Validate tid and load template metadata dict."""
    tid = _validate_id(tid)
    meta_file = ROOT() / tid / "template.json"
    if not meta_file.is_file():
        raise FileNotFoundError(f"template not found: {tid}")
    meta = json.loads(meta_file.read_text("utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("corrupt template metadata")
    meta["id"] = tid
    return meta


def load(tid: str) -> tuple[dict, Image.Image]:
    """Validate tid and return (meta, bg_rgb_image)."""
    meta = load_meta(tid)
    bg_file = ROOT() / tid / "bg.png"
    if not bg_file.is_file():
        raise FileNotFoundError(f"template background not found: {tid}")
    with Image.open(bg_file) as im:
        bg = im.convert("RGB")
        bg.load()
    return meta, bg


def bg_bytes(tid: str) -> bytes | None:
    """Validate tid and return raw bg.png bytes, or None if missing."""
    tid = _validate_id(tid)
    bg_file = ROOT() / tid / "bg.png"
    if not bg_file.is_file():
        return None
    return bg_file.read_bytes()


def delete(tid: str) -> None:
    """Validate tid and remove its template folder cleanly."""
    tid = _validate_id(tid)
    folder = ROOT() / tid
    if not folder.exists():
        raise FileNotFoundError(f"template not found: {tid}")
    shutil.rmtree(folder)
