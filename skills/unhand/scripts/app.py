"""The page: add photos, answer about unclear letters, write a text, move and color words, save a PDF."""
from __future__ import annotations

import base64
import collections
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import numpy as np
from PIL import Image, ImageColor, ImageOps

import drawing
import formula
import papers
import pdffile
import picker
import practice
import reader
import sanitize
import script as S
import store as store_
import templates
import textfile
import vision
import writer
from store import Store, learn, note, text_of

IDLE = 300        # seconds without a sign of the page before the program closes
BIGGEST = 60 << 20
SAMPLES = ("السلام عليكم", "Hello there")
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_MIMES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".json": "application/json",
}


def resolve_static(rel_path: str) -> tuple[bytes, str] | None:
    """Resolve a static asset path strictly inside STATIC_DIR, or return None."""
    if not rel_path or not isinstance(rel_path, str):
        return None
    if "\x00" in rel_path or rel_path.startswith(("/", "\\")):
        return None
    cleaned = rel_path.replace("\\", "/")
    if any(part in ("", ".", "..") for part in cleaned.split("/")):
        return None
    if Path(cleaned).is_absolute():
        return None
    try:
        base = STATIC_DIR.resolve()
        target = (base / cleaned).resolve()
        target.relative_to(base)
    except (OSError, ValueError):
        return None
    if not target.is_file():
        return None
    mime = STATIC_MIMES.get(target.suffix.lower(), "application/octet-stream")
    try:
        return target.read_bytes(), mime
    except OSError:
        return None


def png(ink):
    """Ink strength as a picture with only transparency, so the page can give it any color."""
    a = (np.clip(ink * 1.12, 0, 1) * 235).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(np.dstack([a * 0, a]), "LA").save(buf, "PNG", compress_level=4)
    return buf.getvalue()


def inline(data):
    return "data:image/png;base64," + base64.b64encode(data).decode()


def card(store, i):
    p = store.data["pieces"][i]
    img = np.array(Image.open(store.dir / f"{i}.png"))[..., 0]
    buf = io.BytesIO()
    Image.fromarray(255 - img).save(buf, "PNG")
    return dict(id=i, w=img.shape[1], h=img.shape[0], cuts=p["cuts"], span=p["span"], text=text_of(p),
                rtl=S.is_arabic(p["toks"][0]), unsure=p["unsure"], odd=p.get("odd", False), img=inline(buf.getvalue()))


def _piece_raw_bytes(store, pid: str) -> bytes | None:
    p_file = store.dir / f"{pid}.png"
    if p_file.is_file():
        return p_file.read_bytes()
    z_file = store.dir / "pieces.zip"
    if z_file.is_file():
        try:
            with zipfile.ZipFile(z_file) as z:
                if pid in z.namelist():
                    return z.read(pid)
        except (OSError, zipfile.BadZipFile, KeyError):
            return None
    return None


def _piece_dims(store, pid: str) -> tuple[int, int]:
    p_file = store.dir / f"{pid}.png"
    if p_file.is_file():
        with Image.open(p_file) as im:
            return im.width, im.height
    raw = _piece_raw_bytes(store, pid)
    if raw is None:
        return 0, 0
    with Image.open(io.BytesIO(raw)) as im:
        return im.width, im.height


_ARABIC_ALPHA = (
    "ا", "أ", "إ", "آ", "ٱ", "ء",
    "ب", "پ", "ت", "ث",
    "ج", "چ", "ح", "خ",
    "د", "ذ", "ر", "ز", "ژ",
    "س", "ش", "ص", "ض", "ط", "ظ", "ع", "غ",
    "ف", "ڤ", "ق", "ك", "ک", "گ", "ل",
    "م", "ن", "ه", "ة", "و", "ؤ", "ى", "ي", "ئ",
    "لا", "لأ", "لإ", "لآ",
)
_ARABIC_RANK = {ch: idx for idx, ch in enumerate(_ARABIC_ALPHA)}


def _letter_sort_key(tok: str) -> tuple:
    if tok and S.is_arabic(tok):
        return (0, _ARABIC_RANK.get(tok, 1000), 0, tok)
    if len(tok) == 1 and tok.isascii() and tok.isalpha():
        return (1, ord(tok.lower()), 0 if tok.islower() else 1, tok)
    if tok and tok.isdigit():
        return (2, 0 if tok.isascii() else 1, 0, tok)
    return (3, 0, 0, tok)


class FitPagesError(Exception):
    def __init__(self, report: dict):
        self.report = report
        super().__init__(str(report.get("reason") or "cannot_fit"))


def _piece_summary(store, pid: str) -> dict:
    p = store.data["pieces"][pid]
    w, h = _piece_dims(store, pid)
    toks = list(p.get("toks") or [])
    cuts = [int(c) for c in (p.get("cuts") or [])]
    span = [int(x) for x in (p.get("span") or [0, w])]
    ar = bool(toks) and S.is_arabic(toks[0])
    edges = [span[0], *cuts, span[1]]
    if ar:
        forms = [writer.FORMS[(into, leaves)] for _, into, leaves in S.keys(p)[::-1]]
    else:
        forms = ["alone" for _ in toks]
    return {
        "id": pid,
        "text": text_of(p) if toks else "",
        "toks": toks,
        "cuts": cuts,
        "span": span,
        "edges": edges,
        "forms": forms,
        "whole": [int(x) for x in (p.get("whole") or [])],
        "status": p.get("status", "new"),
        "unsure": bool(p.get("unsure")),
        "odd": bool(p.get("odd")),
        "width": w,
        "height": h,
        "arabic": ar,
    }


def beat():
    """The agent calls this so the page knows somebody is there."""
    store_.HOME.mkdir(parents=True, exist_ok=True)
    (store_.HOME / "agent").touch()


def agent_here():
    try:
        return time.time() - (store_.HOME / "agent").stat().st_mtime < 10
    except OSError:
        return False


def use_standalone() -> bool:
    """Return True when standalone vision should handle photos, scans, and diagram labels."""
    mode = store_.settings().get("vision_mode") or "auto"
    if mode == "standalone":
        return True
    if mode == "agent":
        return False
    return not agent_here() and vision.from_store() is not None


def running():
    """The address of a page that is already open, or None."""
    try:
        url = json.loads((store_.HOME / "app.json").read_text("utf-8"))["url"]
        with urllib.request.urlopen(url + "/alive", timeout=3) as r:
            return url if r.status == 200 else None
    except (OSError, ValueError, KeyError):
        return None

IMAGES = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "heic", "heif", "tif", "tiff"}


class App:
    def __init__(self):
        self.lock = threading.RLock()
        self.hands = {}   # name -> (time of its file, Hand)
        self.layout = None
        self.number = 0
        self.traced = None, None  # the last picture of a diagram: its key and the picture
        self.paper, self.made, self.saving, self.unsaved = None, None, None, False  # the open document, how it was laid out, who saves its words
        self.now, self.steps, self.born = None, collections.deque(maxlen=80), time.time()

    def tell(self, what, done=0, total=0):
        """What happens right now, for the line at the bottom of the page. A finished step goes to the list."""
        t, last = time.time(), self.now
        if last and last["what"] == what:
            last.update(done=done, total=total)
            return
        if last:
            self.steps.append(dict(at=last["since"], what=last["what"], sec=round(t - last["since"], 1), n=last["total"]))
        self.now = dict(what=what, since=t, done=done, total=total) if what else None

    def log(self, _):
        """The steps of the program and of the agent, oldest first."""
        steps = list(self.steps)
        try:
            for line in (store_.HOME / "steps.jsonl").read_text("utf-8").splitlines():
                step = json.loads(line)
                if step["at"] > self.born - 60:
                    steps.append(dict(step, agent=True))
        except (OSError, ValueError):
            pass
        now = dict(self.now) if self.now else None
        if now:
            now["sec"] = round(time.time() - now.pop("since"), 1)
        return dict(now=now, steps=sorted(steps, key=lambda s: s["at"])[-60:], agent=agent_here())

    def hand(self, store):
        at = store.file.stat().st_mtime_ns
        if self.hands.get(store.name, (0,))[0] != at:
            self.tell("load")
            self.hands[store.name] = (at, store.hand(), store)
        hand = self.hands[store.name][1]
        hand.replace(store.stand())
        return hand

    def store(self, name):
        """A handwriting for reading only. Its file is large, so it is not read again while it stays the same."""
        old = self.hands.get(name)
        return old[2] if old and old[2].file.exists() and old[2].file.stat().st_mtime_ns == old[0] else Store(name)

    def warm(self, q):
        """Load the letters before they are needed."""
        def load():
            with self.lock:
                try:
                    self.hand(Store(q["name"]))
                except (OSError, ValueError):
                    pass
                self.tell(None)
        threading.Thread(target=load, daemon=True).start()
        known = any(p["hand"] == q["name"] for p in papers.every())
        return dict(draft="" if known else Store(q["name"]).draft())

    # ---- what the page can ask for; every method gets the request's JSON

    def alive(self, _):
        return {}

    def keep(self, q):
        """Remember the language and the paper the user chose, and whether the printing tips are off."""
        store_.keep({k: q[k] for k in ("lang", "sets", "notips") if k in q})
        return {}

    def vision_config_get(self, _):
        """Return public vision config (never raw API keys)."""
        return dict(store_.public_vision_config(), default_models=dict(vision.DEFAULT_MODELS))

    def vision_config_set(self, q):
        """Update standalone vision provider settings and isolated secrets."""
        settings_update = {}
        if "vision_mode" in q:
            mode = (q["vision_mode"] or "auto").strip().lower()
            if mode not in ("auto", "agent", "standalone"):
                raise ValueError("invalid vision_mode")
            settings_update["vision_mode"] = mode
        prov_val = q.get("vision_provider") if "vision_provider" in q else q.get("provider")
        if prov_val is not None:
            prov = str(prov_val).strip().lower()
            if prov and prov not in vision.SUPPORTED_PROVIDERS:
                raise ValueError("invalid vision_provider")
            settings_update["vision_provider"] = prov
        model_val = q.get("vision_model") if "vision_model" in q else q.get("model")
        if model_val is not None:
            settings_update["vision_model"] = str(model_val).strip()
        if "openai_base_url" in q:
            settings_update["openai_base_url"] = str(q["openai_base_url"] or "").strip()
        if settings_update:
            store_.keep(settings_update)

        secret_updates = {}
        for key_name in ("gemini_api_key", "openai_api_key", "claude_api_key", "ollama_url"):
            if key_name in q:
                secret_updates[key_name] = q[key_name]
        active_prov = (
            settings_update.get("vision_provider")
            or store_.settings().get("vision_provider")
            or ""
        ).strip().lower()
        if active_prov in ("gemini", "openai", "claude"):
            if q.get("clear_key") is True:
                secret_updates[f"{active_prov}_api_key"] = None
            elif "api_key" in q and f"{active_prov}_api_key" not in secret_updates:
                secret_updates[f"{active_prov}_api_key"] = q["api_key"]
        if secret_updates:
            store_.save_secrets(secret_updates)
        return self.vision_config_get({})

    def vision_test(self, q):
        """Test active or supplied vision provider credentials."""
        cfg = store_.settings()
        sec = store_.secrets()
        provider = (q.get("provider") or q.get("vision_provider") or cfg.get("vision_provider") or "").strip().lower()
        if not provider:
            raise vision.VisionError("no vision provider selected")
        model = (q.get("model") or q.get("vision_model") or cfg.get("vision_model") or "").strip() or None
        api_key = q.get("api_key")
        if not api_key and provider in ("gemini", "openai", "claude"):
            api_key = sec.get(f"{provider}_api_key")
        base_url = q.get("base_url")
        if not base_url:
            if provider == "ollama":
                base_url = q.get("ollama_url") or sec.get("ollama_url")
            elif provider == "openai":
                base_url = q.get("openai_base_url") or cfg.get("openai_base_url") or sec.get("openai_base_url")
        client = vision.VisionClient(provider, model=model, api_key=api_key, base_url=base_url, timeout=30)
        return client.test_connection()

    def ollama_models(self, q):
        """List locally installed Ollama models."""
        base_url = (q.get("base_url") or q.get("ollama_url") or store_.secrets().get("ollama_url") or "http://127.0.0.1:11434").strip()
        return {"models": vision.ollama_models(base_url)}

    # ---- custom paper templates

    def templates_list(self, _):
        return {"templates": templates.list_all()}

    def template_upload(self, q, data):
        tid = q.get("id") or None
        name = q.get("name") or "Custom paper"
        page_w = float(q.get("page_w") or 210.0)
        page_h = float(q.get("page_h") or 297.0)
        margins = {
            "top": float(q.get("top") or 25.0),
            "right": float(q.get("right") or 20.0),
            "bottom": float(q.get("bottom") or 25.0),
            "left": float(q.get("left") or 20.0),
        }
        first_line = float(q.get("first_line") or margins["top"])
        line_spacing = float(q.get("line_spacing") or 9.0)
        return templates.create(
            name=name,
            data=data,
            page_mm=(page_w, page_h),
            margins_mm=margins,
            first_line_mm=first_line,
            line_spacing_mm=line_spacing,
            tid=tid,
        )

    def template_save(self, q):
        tid = q["id"]
        old = templates.load_meta(tid)
        name = q.get("name", old["name"])
        if "page_mm" in q and q["page_mm"] is not None:
            page_mm = tuple(float(v) for v in q["page_mm"])
        else:
            page_mm = (
                float(q.get("page_w", old["page_mm"][0])),
                float(q.get("page_h", old["page_mm"][1])),
            )
        if "margins_mm" in q and isinstance(q["margins_mm"], dict):
            margins = {**old["margins_mm"], **q["margins_mm"]}
        else:
            margins = {
                k: float(q.get(k, old["margins_mm"][k]))
                for k in ("top", "right", "bottom", "left")
            }
        first_line = float(q.get("first_line_mm", q.get("first_line", old["first_line_mm"])))
        line_spacing = float(q.get("line_spacing_mm", q.get("line_spacing", old["line_spacing_mm"])))
        return templates.create(
            name=name,
            data=b"",
            page_mm=page_mm,
            margins_mm=margins,
            first_line_mm=first_line,
            line_spacing_mm=line_spacing,
            tid=tid,
        )

    def template_delete(self, q):
        templates.delete(q["id"])
        return {}

    def template_bg(self, q):
        return templates.bg_bytes(q["id"])

    def _launch_standalone_photos(self, name: str):
        def worker():
            s = Store(name, create=True)
            client = vision.from_store()
            if client is None:
                job = s.job() or {"photos": []}
                s.set_job(dict(job, state="error", error="no vision provider configured"))
                return
            try:
                while True:
                    job = s.job()
                    if not job:
                        return
                    pending = [p for p in job.get("photos", []) if not p.get("done")]
                    if not pending:
                        break
                    photo = pending[0]
                    photo_file = photo["file"]
                    practice_text = job.get("text")
                    self.tell("cut")
                    note("cut", hand=s.name)
                    draft = client.transcribe_handwriting(Path(photo_file), practice_text=practice_text)
                    try:
                        with self.lock:
                            learn(s, photo_file, draft)
                    except reader.ReadError as err1:
                        # Automatic retry at most 1 time with the alignment error hint
                        draft = client.transcribe_handwriting(
                            Path(photo_file),
                            practice_text=practice_text,
                            retry_hint=str(err1),
                        )
                        try:
                            with self.lock:
                                learn(s, photo_file, draft)
                        except reader.ReadError as err2:
                            cur = s.job() or job
                            s.set_job(
                                dict(
                                    cur,
                                    state="manual_fallback",
                                    draft_text=draft,
                                    failed_file=photo_file,
                                    error=str(err2),
                                )
                            )
                            return
                    note("cutdone", hand=s.name)
                with self.lock:
                    picker.pick(s)
                    cur = s.job() or {"photos": []}
                    cur = {k: v for k, v in cur.items() if k not in ("error", "draft_text", "failed_file")}
                    cur["state"] = "ready"
                    s.set_job(cur)
                note("ready", hand=s.name)
            except Exception as err:
                cur = s.job() or {"photos": []}
                s.set_job(dict(cur, state="error", error=str(err) or type(err).__name__))
            finally:
                self.tell(None)

        threading.Thread(target=worker, daemon=True).start()

    def _launch_standalone_document(self, req_id: int, key: str, files: list[str]):
        def worker():
            client = vision.from_store()
            if client is None:
                cur = store_.request()
                if cur.get("id") == req_id:
                    store_.request(dict(cur, state="error", error="no vision provider configured"))
                return
            try:
                note("document")
                text = client.transcribe_document([Path(f) for f in files])
                cur = store_.request()
                if cur.get("id") != req_id or cur.get("state") == "stopped":
                    return
                store_.request(dict(cur, state="done", text=text))
                if key:
                    store_.reading(key, text)
                note("textdone")
            except Exception as err:
                cur = store_.request()
                if cur.get("id") == req_id and cur.get("state") != "stopped":
                    store_.request(dict(cur, state="error", error=str(err) or type(err).__name__))

        threading.Thread(target=worker, daemon=True).start()

    def _launch_standalone_diagram(self, req_id: int, key: str, image_file: str, size: tuple[int, int]):
        def worker():
            client = vision.from_store()
            if client is None:
                cur = store_.request()
                if cur.get("id") == req_id:
                    store_.request(dict(cur, state="error", error="no vision provider configured"))
                return
            try:
                note("document")
                labels = client.detect_diagram_labels(Path(image_file), int(size[0]), int(size[1]))
                formatted = (
                    "\n".join(f"{x0},{y0},{x1},{y1} {lbl}" for x0, y0, x1, y1, lbl in labels)
                    if labels
                    else "-"
                )
                cur = store_.request()
                if cur.get("id") != req_id or cur.get("state") == "stopped":
                    return
                store_.request(dict(cur, state="done", text=formatted))
                if key:
                    store_.reading(key, formatted)
                note("textdone")
            except Exception as err:
                cur = store_.request()
                if cur.get("id") == req_id and cur.get("state") != "stopped":
                    store_.request(dict(cur, state="error", error=str(err) or type(err).__name__))

        threading.Thread(target=worker, daemon=True).start()

    def photo_manual_text(self, q):
        """Accept user-corrected transcription after VLM fallback and advance job."""
        self.tell("cut")
        s = Store(q["name"], create=True)
        job = s.job()
        if not job or not job.get("photos"):
            raise ValueError("no photos")
        target_name = Path(q["file"]).name if q.get("file") else None
        photo = None
        if target_name:
            for p in job["photos"]:
                if p["file"] == q.get("file") or Path(p["file"]).name == target_name:
                    photo = p
                    break
        if photo is None:
            photo = next(p for p in job["photos"] if not p.get("done"))
        _, _, problems = learn(s, photo["file"], q["text"])
        job = s.job() or job
        cleaned = {k: v for k, v in job.items() if k not in ("error", "draft_text", "failed_file")}
        if all(p.get("done") for p in cleaned.get("photos", [])):
            picker.pick(s)
            cleaned["state"] = "ready"
            s.set_job(cleaned)
            note("ready", hand=s.name)
            return dict(state="ready", problems=problems)
        if use_standalone():
            cleaned["state"] = "reading"
            s.set_job(cleaned)
            self._launch_standalone_photos(s.name)
            return dict(state="reading", problems=problems)
        cleaned["state"] = "waiting"
        s.set_job(cleaned)
        return dict(state="waiting", problems=problems)

    def state(self, _):
        out = []
        folders = store_.HOME.iterdir() if store_.HOME.exists() else []
        for d in sorted((d for d in folders if d.is_dir()), key=lambda d: -d.stat().st_mtime):
            if not (d / "hand.json").exists() and not (d / "job.json").exists():
                continue
            try:
                s = Store(d.name, create=True)
            except ValueError:
                continue
            states = [p["status"] for p in s.data["pieces"].values()]
            out.append(dict(name=d.name, job=s.job(), ready="ok" in states, ask=states.count("new"),
                            version=s.file.stat().st_mtime_ns // 10 ** 6 if s.file.exists() else 0))
        names = {h["name"] for h in out}
        return dict(hands=out, papers=papers.every(), agent=agent_here(), ready=[n for n in store_.ready() if n not in names])

    def borrow(self, q):
        store_.borrow(q["name"])
        return {}

    def new(self, q):
        s = Store(q["name"], create=True)
        if s.dir.exists():
            raise ValueError("exists")
        s.dir.mkdir(parents=True)
        s.set_job(dict(state="adding", photos=[]))
        return {}

    def photo(self, q, data):
        s = Store(q["name"], create=True)
        job = s.job() or dict(state="adding", photos=[])
        if job["state"] in ("waiting", "reading"):
            raise ValueError("busy")
        if job["state"] != "adding":
            job = dict(state="adding", photos=[])
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:
            raise ValueError("not a photo")
        folder = s.dir / "photos"
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / f"{hashlib.sha256(data).hexdigest()[:12]}.{img.format.lower()}"
        f.write_bytes(data)
        if all(p["file"] != str(f) for p in job["photos"]):
            job["photos"].append(dict(file=str(f), done=False))
        s.set_job(job)
        return {}

    def start(self, q):
        s = Store(q["name"], create=True)
        job = s.job()
        if not job or not job["photos"]:
            raise ValueError("no photos")
        lines = q.get("lines")
        standalone = use_standalone()
        if not lines:
            if standalone:
                s.set_job(dict(state="reading", photos=job["photos"]))
                self._launch_standalone_photos(s.name)
                return {}
            s.set_job(dict(state="waiting", photos=job["photos"]))
            return {}
        # a practice page: its text is known, so the agent is only needed if the plain way fails
        job = dict(state="reading", photos=job["photos"], text="\n".join(lines))
        if standalone and len(job["photos"]) > 1:
            s.set_job(job)
            self._launch_standalone_photos(s.name)
            return {}
        if (agent_here() or len(job["photos"]) > 1) and not standalone:
            s.set_job(dict(job, state="waiting"))
            return {}
        s.set_job(job)
        self.tell("cut")
        ids, good = [], False
        try:
            ids, _, problems = learn(s, job["photos"][0]["file"], job["text"])
            doubts = sum(s.data["pieces"][i]["unsure"] for i in ids)
            good = not problems and doubts <= .3 * len(ids)
        except (reader.ReadError, ValueError):
            pass
        if good:
            s.set_job(dict(s.job(), state="check") if picker.pick(s) else None)
        else:
            for i in ids:
                del s.data["pieces"][i]
                (s.dir / f"{i}.png").unlink(missing_ok=True)
            s.save()
            if standalone:
                s.set_job(dict(job, state="reading"))
                self._launch_standalone_photos(s.name)
            else:
                s.set_job(dict(job, state="waiting"))
        return {}

    def practice(self, q):
        """What this handwriting lacks, and lines to copy. items: only these signs; groups: only these groups."""
        hand = self.hand(Store(q["name"]))
        lost = practice.lacks(hand)
        items = q.get("items") or [i for g in q.get("groups", lost) for i in lost.get(g, [])]
        return dict(groups={g: [practice.label(i) for i in v] for g, v in lost.items()}, lines=practice.page(items), letters=practice.letters(hand))

    def textfile(self, q, data):
        kind = q["file"].rsplit(".", 1)[-1].lower()
        if not data.strip():
            raise ValueError("empty file")
        broken = False
        if kind not in textfile.KINDS and data[:1024].find(b"%PDF") < 0 and not textfile.is_html(data):
            try:
                drawing.picture(data)
            except ValueError:
                broken = kind in IMAGES
                try:  # any other file that is only text, such as code
                    text = b"\0" not in data and bool(data.decode("utf-8-sig"))
                except UnicodeDecodeError:
                    text = False
                if not broken and not text:
                    raise ValueError("other file")
                kind = kind if broken else "txt"
        if kind in textfile.KINDS or textfile.is_html(data):
            self.tell("file")
            return dict(text=textfile.read(data, kind))
        self.tell("file")
        got = pdffile.text(data) if data[:1024].find(b"%PDF") >= 0 else None
        if got:
            return dict(text=got[0], left=got[1])
        key = hashlib.sha256(data).hexdigest()[:32]
        known = None if q.get("fresh") else store_.reading(key)
        if known:
            return dict(text=known, again=True)
        if broken:
            raise ValueError("not a picture")
        standalone = use_standalone()
        if not standalone and not agent_here():
            raise ValueError("no agent")
        for f in store_.HOME.glob("document*.*"):
            if f.suffix != ".json":
                f.unlink(missing_ok=True)
        f = store_.HOME / f"document.{re.sub('[^a-z0-9]', '', kind)[:8]}"
        f.write_bytes(data)
        files = pdffile.light(data, store_.HOME) or [str(f)]
        d = dict(id=time.time_ns() // 1000, state="reading" if standalone else "waiting", key=key, files=files)
        store_.request(d)
        if standalone:
            self._launch_standalone_document(d["id"], key, files)
        return dict(waiting=True, id=d["id"])

    def document(self, q):
        """The text the agent read from a scan or a picture, once it is there. stop: the user does not want it any more."""
        d = store_.request()
        if d.get("id") != q["id"]:
            return dict(agent=False)
        if q.get("stop"):
            store_.request(dict(d, state="stopped"))
            return dict(text=None, agent=False)
        if d.get("state") == "error":
            raise vision.VisionError(d.get("error") or "vision error")
        return dict(text=d.get("text"), agent=agent_here() or d["state"] == "reading")

    def typed(self, q):
        """No agent: the user typed what one photo says."""
        self.tell("cut")
        s = Store(q["name"], create=True)
        job = s.job()
        photo = next(p for p in job["photos"] if not p["done"])
        _, _, problems = learn(s, photo["file"], q["text"])
        job = s.job()
        if all(p["done"] for p in job["photos"]):
            s.set_job(dict(job, state="check") if picker.pick(s) else None)
        return dict(problems=problems)

    def nextphoto(self, q):
        job = Store(q["name"], create=True).job()
        img = ImageOps.exif_transpose(Image.open(next(p for p in job["photos"] if not p["done"])["file"])).convert("RGB")
        img.thumbnail((1400, 1400))
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        return buf.getvalue()

    def questions(self, q):
        s = Store(q["name"])
        return dict(cards=[card(s, i) for i in picker.pick(s)])

    def letter_shapes(self, q):
        """Grouped letter summary across all pieces in a handwriting."""
        s = Store(q["name"])
        grouped: dict[str, dict] = {}
        for p in s.data["pieces"].values():
            toks = p.get("toks") or []
            if not toks:
                continue
            st = p.get("status", "new")
            is_unsure = bool(p.get("unsure"))
            for tok in toks:
                if not tok:
                    continue
                entry = grouped.get(tok)
                if entry is None:
                    entry = {
                        "char": tok,
                        "arabic": bool(S.is_arabic(tok)),
                        "active": 0,
                        "skipped": 0,
                        "unsure": 0,
                    }
                    grouped[tok] = entry
                if st == "skip":
                    entry["skipped"] += 1
                elif st == "ok":
                    entry["active"] += 1
                if is_unsure:
                    entry["unsure"] += 1
        letters = [grouped[k] for k in sorted(grouped.keys(), key=_letter_sort_key)]
        return {"letters": letters}

    def pieces(self, q):
        """Paginated list of pieces in a handwriting with optional filtering."""
        s = Store(q["name"])
        flt = (q.get("filter") or "all").strip().lower()
        query = (q.get("q") or "").strip()
        offset = max(0, int(q.get("offset") or 0))
        limit = max(1, min(200, int(q.get("limit") or 50)))
        all_pieces = s.data["pieces"]

        if flt == "unsure":
            matched = [i for i, p in all_pieces.items() if p.get("unsure")]
        elif flt == "odd":
            matched = [i for i, p in all_pieces.items() if p.get("odd")]
        elif flt == "arabic":
            matched = [i for i, p in all_pieces.items() if p.get("toks") and S.is_arabic(p["toks"][0])]
        elif flt == "letter":
            if query:
                q_toks = set(S.tokens(S.clean(query))) | {query}
                matched = [i for i, p in all_pieces.items() if any(t in (p.get("toks") or []) for t in q_toks)]
            else:
                matched = list(all_pieces.keys())
        else:
            matched = list(all_pieces.keys())

        total = len(matched)
        page_ids = matched[offset : offset + limit]
        items = [_piece_summary(s, i) for i in page_ids]
        return {"total": total, "offset": offset, "limit": limit, "items": items}

    def piece_img(self, q):
        """Return grayscale PNG bytes (black ink on white) of a single piece, or None if missing."""
        s = Store(q["name"])
        pid = str(q.get("id") or "")
        if not pid or pid not in s.data["pieces"]:
            return None
        raw = _piece_raw_bytes(s, pid)
        if raw is None:
            return None
        img = np.array(Image.open(io.BytesIO(raw)))[..., 0]
        buf = io.BytesIO()
        Image.fromarray(255 - img).save(buf, "PNG")
        return buf.getvalue()

    def piece_update(self, q):
        """Update piece text, cuts, whole flags, or status; save and invalidate cached Hand."""
        s = Store(q["name"])
        pid = str(q["id"])
        if pid not in s.data["pieces"]:
            raise ValueError("no such piece")
        p = s.data["pieces"][pid]
        w, _ = _piece_dims(s, pid)

        has_text = "text" in q and q["text"] is not None
        has_cuts = "cuts" in q and q["cuts"] is not None
        if has_text or has_cuts:
            new_text = str(q["text"]) if has_text else text_of(p)
            toks = S.tokens(S.clean(new_text).strip().replace(" ", ""))
            if not toks:
                raise ValueError("empty text")
            if len({S.is_arabic(t) for t in toks}) > 1:
                raise ValueError("one piece cannot mix Arabic and other letters")
            cuts_arg = None
            if has_cuts:
                raw_cuts = q["cuts"]
                if not isinstance(raw_cuts, (list, tuple)):
                    raise ValueError("cuts must be a list of integers")
                cuts_list: list[int] = []
                for c in raw_cuts:
                    if isinstance(c, bool) or not isinstance(c, int):
                        raise ValueError("cuts must be integers")
                    cuts_list.append(c)
                if len(cuts_list) != len(toks) - 1:
                    raise ValueError("the cuts do not match the letters")
                if any(cuts_list[k] >= cuts_list[k + 1] for k in range(len(cuts_list) - 1)):
                    raise ValueError("cuts must be strictly ascending")
                if any(not (0 < c < w) for c in cuts_list):
                    raise ValueError("cuts out of bounds")
                cuts_arg = cuts_list
            err = s.set_text(pid, new_text, cuts=cuts_arg)
            if err:
                raise ValueError(err)

        if "whole" in q:
            whole_val = q["whole"]
            if whole_val == "all":
                err = s.set_whole(pid, None)
                if err:
                    raise ValueError(err)
            elif isinstance(whole_val, str):
                if whole_val.strip() == "":
                    p.pop("whole", None)
                else:
                    err = s.set_whole(pid, whole_val)
                    if err:
                        raise ValueError(err)
            elif isinstance(whole_val, list):
                if len(whole_val) == 0:
                    p.pop("whole", None)
                else:
                    n_toks = len(p["toks"])
                    cleaned_idx: list[int] = []
                    for idx in whole_val:
                        if isinstance(idx, bool) or not isinstance(idx, int) or not (0 <= idx < n_toks):
                            raise ValueError("invalid whole index")
                        cleaned_idx.append(idx)
                    p["whole"] = sorted(set(cleaned_idx))
            elif whole_val is None:
                p.pop("whole", None)
            else:
                raise ValueError("invalid whole value")

        if "status" in q and q["status"] is not None:
            st = str(q["status"])
            if st not in ("ok", "skip"):
                raise ValueError("invalid status")
            p["status"] = st

        p["unsure"] = False
        p["odd"] = False
        p["auto"] = False
        s.save()
        if p.get("status") == "skip":
            picker.pick(s)
        self.hands.pop(s.name, None)
        store_.ready_copy(s.name).unlink(missing_ok=True)
        return _piece_summary(s, pid)

    def answer(self, q):
        s = Store(q["name"])
        pieces = s.data["pieces"]
        if "good" in q:
            for i in q["good"]:
                pieces[i].update(status="ok", unsure=False, odd=False, auto=False)
            for i in q["back"]:
                pieces[i]["status"] = "skip"
        elif q["skip"]:
            pieces[q["id"]]["status"] = "skip"
        else:
            err = s.set_text(q["id"], q["text"], q["cuts"])
            if err:
                raise ValueError(err)
            pieces[q["id"]].update(status="ok", unsure=False, odd=False, auto=False)
        s.save()
        return {}

    def finish(self, q):
        s = Store(q["name"])
        for p in s.data["pieces"].values():  # not answered: set aside, asked again after the next photos
            if p["status"] == "new":
                p["status"] = "spare"
        s.save()
        s.set_job(None)
        return {}

    def rename(self, q):
        s, to = Store(q["name"]), Store(q["to"], create=True)
        if s.job():
            raise ValueError("busy")
        if to.dir.exists():
            raise ValueError("exists")
        s.dir.rename(to.dir)
        store_.ready_copy(s.name).unlink(missing_ok=True)
        papers.renamed(s.name, to.name)
        return {}

    def hand_drop(self, q):
        """Delete a handwriting with its photos, because the user asked for it on the page."""
        s = Store(q["name"], create=True)
        if not s.dir.is_dir():
            raise ValueError("no handwriting")
        away = store_.HOME / f".gone-{time.time_ns()}"
        s.dir.rename(away)  # at once or not at all, also when a file of it is open
        shutil.rmtree(away, ignore_errors=True)
        store_.ready_copy(s.name).unlink(missing_ok=True)
        self.hands.pop(s.name, None)
        return {}

    def hand_export(self, q):
        """Export a handwriting as a portable .unhand ZIP archive."""
        return store_.export_hand(q["name"])

    def hand_import(self, q, data):
        """Import a portable .unhand ZIP archive into store.HOME."""
        imported = store_.import_hand(data, name=q.get("name"))
        self.hands.pop(imported, None)
        return {"name": imported}

    def sample(self, q):
        """A few words in this handwriting, for the list of handwritings."""
        if q["name"] in store_.ready() and not (store_.HOME / q["name"]).exists():
            return (store_.READY / q["name"] / "sample.png").read_bytes()
        s = Store(q["name"])
        f = s.dir / "sample.png"
        if not f.exists() or f.stat().st_mtime < s.file.stat().st_mtime:
            hand = self.hand(s)
            lines = [t for t in SAMPLES if not hand.missing(t)]
            if not lines:
                return None
            pages = writer.Layout(hand, "\n".join(lines), align="left", size_mm=3.4)
            box = np.zeros((pages.H, pages.W), np.float32)
            for w in pages.words.values():
                spot = box[w["y"]:w["y"] + w["img"].shape[0], w["x"]:w["x"] + w["img"].shape[1]]
                np.maximum(spot, w["img"], out=spot)
            ys, xs = np.where(box > .05)
            f.write_bytes(png(box[ys.min():ys.max() + 1, xs.min():xs.max() + 1]))
        return f.read_bytes()

    @staticmethod
    def word(lay, w, picture=True):
        return dict(id=w["id"], text=w["text"], page=w["page"], row=w["row"], table=w["table"], x=w["x"], y=w["y"], base=w["base"],
                    w=w["img"].shape[1], h=w["img"].shape[0], z=lay.zoom.get(w.get("drawing", str(w["word"])), 1), kind=w.get("kind"),
                    color=w.get("color"), spans=lay.spans(w), img=inline(png(w["img"])) if picture else None)

    @staticmethod
    def _resolve_pen_rules(val):
        if val is True:
            return writer.DEFAULT_PEN_RULES
        if isinstance(val, dict) and val:
            return val
        return None

    def preview(self, q):
        hand, i = self.hand(self.store(q["name"])), q.get("doc")
        old, typing = self.layout if i == self.paper else None, bool(q.get("typing"))
        silent = typing and not q.get("loud")  # a long text shows its steps
        pen_rules = self._resolve_pen_rules(q.get("pen_rules"))
        new_size, new_margin = (float(q[k]) if q.get(k) is not None else None for k in ("size", "margin"))
        new = writer.Layout(hand, q["text"], q["paper"], q["page"], float(q["spacing"]), size_mm=new_size, margin_mm=new_margin,
                            old=old,
                            blanks=bool(q.get("blanks")), fresh=bool(q.get("again")), look=int(q.get("look", 1)),
                            press=int(q.get("press", 2)), typing=typing, rtl=bool(q.get("rtl")), moved=q.get("moved"),
                            drawings=lambda n: papers.drawing(i, n) if i else None, sizes=q.get("sizes"),
                            tell=(lambda *_: None) if silent else self.tell, diacritics=bool(q.get("diacritics", False)),
                            fatigue=bool(q.get("fatigue", False)), pen_rules=pen_rules)
        rows = new.places(q["text"])
        words, has = [], q.get("have") == self.number  # the page keeps the pictures of words that did not change
        moved = q.get("moved") or {}
        for n, w in enumerate(new.words.values()):
            if not silent:
                self.tell("pack", n, len(new.words))
            k, part = w["word"], w["id"].split(".")[1]
            known = f"{new.was[k]}.{part}" if k in new.was else None
            if "drawing" in w:  # a part has the number of its drawing, which is a new one after every change
                known = moved.get(w["drawing"], w["drawing"]) + w["id"][len(w["drawing"]):]
                known = known if old and known in old.words else None
            before = known if w["word"] is not None or "drawing" in w else w["id"]  # a line of a table keeps its number
            same = (
                has
                and old
                and (k is None or k in new.same)
                and before in old.words
                and old.words[before]["bend"] == w["bend"]
                and old.words[before].get("color") == w.get("color")
            )
            line = new.lines[w["row"] if w["table"] is None else f"t{w['table']}"]
            near = f"{new.near[k]}.{part}" if k in new.near else None
            words.append(dict(self.word(new, w, not same), was=known, near=near, up=line[2]))
        self.number += 1
        self.layout, self.paper = new, i
        if i:
            if not typing:
                papers.keep(i, hand=q["name"], text=q["text"])
            self.made = dict(laid=q["text"], blanks=bool(q.get("blanks")), kind=q["paper"], page=q["page"], spacing=float(q["spacing"]),
                             size_mm=new_size, margin_mm=new_margin, look=new.look, press=new.press, diacritics=new.diacritics, fatigue=new.fatigue, pen_rules=new.pen_rules)
            if typing:  # saved when the user stops for a moment
                self.unsaved = True
            else:
                self.keep_ink()
        return self.shown(new, words, rows, old.pics if has and old else {})

    def shown(self, new, words, rows, had={}):
        there = {p["n"] for p in had.values()}  # drawings that the page has
        return dict(number=self.number, W=new.W, H=new.H, pages=max([new.pages] + [r["page"] + 1 for r in rows]), real=new.pages, rows=rows,
                    per=new.per, step=new.step, size=new.size, lost=[practice.label(x) for x in new.lost], paper=new.kind, gap=new.gap, top=new.top,
                    bottom=new.bottom, margin=new.margin, margin_left=new.margin_left, margin_right=new.margin_right, words=words, stand=new.stand, sizes=new.zoom,
                    pics={i: dict(p, data=None if p["n"] in there else p["data"]) for i, p in new.pics.items()},
                    drawn=len(new.flat) - len(new.same), kept=len(new.same))

    def keep_ink(self):
        """Save the drawn words while the user goes on."""
        self.unsaved = False
        lay, i, made, before = self.layout, self.paper, self.made, self.saving

        def save():
            if before:
                before.join()
            if lay is self.layout or i != self.paper:  # otherwise a newer one is about to be saved
                papers.keep_ink(i, lay, made)
        self.saving = threading.Thread(target=save)
        self.saving.start()

    @staticmethod
    def change(c):
        """What the page says about one word: moved right and down, color, pages further, thickness, darkness."""
        x, y, color, far, thick, dark = (*c, *(0, 0, None, 0, 0, 0)[len(c):])
        return (float(x), float(y), ImageColor.getrgb(color)[:3] if color else None, int(far),
                *(min(3, max(-3, int(v or 0))) for v in (thick, dark)))

    def weigh(self, q):
        """Pictures of words in another thickness or darkness."""
        lay, out = self.current(q), {}
        for i, (thick, dark) in q["words"].items():
            img, pad = writer.weigh(lay.words[i]["img"], *self.change((0, 0, None, 0, thick, dark))[4:], lay.hand.pen * lay.size)
            out[i] = dict(img=inline(png(img)), pad=pad)
        return out

    def work(self, q):
        """Save the text, and what was moved or colored on the page the user sees."""
        i, lay = q["doc"], self.layout
        new = {k: q[k] for k in ("text", "hand", "ink", "sets")}
        if lay and i == self.paper and q.get("number") == self.number:
            new["changes"] = q["changes"]
            papers.keep(i, **new)
            if self.unsaved:
                self.keep_ink()
            papers.picture(i, lay, ImageColor.getrgb(q["ink"])[:3], {
                k: self.change(c) for k, c in q["changes"].items()})
        else:
            papers.keep(i, **new)
        return {}

    def paper_open(self, q):
        """A saved document as it was left."""
        p = papers.read(q["doc"])
        if not p:
            raise ValueError("no such document")
        if self.saving:
            self.saving.join()
        hand = self.hand(Store(p["hand"]))
        old = papers.ink(q["doc"], hand)
        papers.tidy_drawings(q["doc"], p.get("text"), old and old.laid)
        out = {k: p.get(k) for k in ("text", "hand", "ink", "sets")}
        out["sets"] = {"look": "0", "press": "2", "diacritics": bool(old.diacritics if old else False),
                       "fatigue": bool(old.fatigue if old else False),
                       "pen_rules": bool(old.pen_rules if old else False), **(out["sets"] or {})}  # a document from before there was a choice stays as it was
        if not old:  # the text was never written on a page
            return dict(out, doc=None)
        pen_rules = self._resolve_pen_rules(old.pen_rules if old.pen_rules is not None else out["sets"].get("pen_rules"))
        new = writer.Layout(hand, old.laid, old.kind, old.page, old.spacing, old.size_mm, old.margin_mm, old=old, blanks=True, look=old.look,
                            press=old.press, drawings=lambda n: papers.drawing(q["doc"], n), tell=self.tell,
                            diacritics=bool(old.diacritics), fatigue=bool(old.fatigue), pen_rules=pen_rules)
        self.made = {k: getattr(old, k) for k in ("laid", "blanks", "kind", "page", "spacing", "size_mm", "margin_mm", "look", "press", "diacritics", "fatigue", "pen_rules")}
        self.number += 1
        self.layout, self.paper = new, q["doc"]
        rows = new.places(old.laid)
        words = [dict(self.word(new, w), was=None, up=new.lines[w["row"] if w["table"] is None else f"t{w['table']}"][2])
                 for w in new.words.values()]
        return dict(out, doc=self.shown(new, words, rows), laid=old.laid, blanks=old.blanks, changes=p.get("changes") or {})

    # ---- drawings: see drawing.py

    def drawing_put(self, q):
        return dict(id=papers.add_drawing(q["doc"], drawing.check(q["data"])))

    def drawing_show(self, q):
        """How a drawing that is being made will look: its parts as on the page, in units of its sheet. have: pictures the page has."""
        hand = self.hand(self.store(q["name"]))
        W, H, _, step, size, margin = writer.measures(q["paper"], q["page"], float(q["spacing"]))
        data, had, old = drawing.check(q["data"]), set(q.get("have", [])), hand.blanks
        hand.blanks = True
        try:
            pic = drawing.show(hand, data, W - 2 * margin, size, int(q["look"]), int(q["press"]), (writer.lines_on(H, step) - .3) * step, W - 2 * margin)
        finally:
            hand.blanks = old
        k, (x0, y0, *_) = pic["k"], pic["frame"]
        return dict(k=k, size=size / k, lost=[practice.label(x) for x in hand.missing("\n".join(drawing.labels(data)))], parts=[
            dict(id=p["id"], n=p["n"], x=round(x0 + p["x"] / k, 2), y=round(y0 + p["y"] / k, 2), w=p["img"].shape[1] / k, h=p["img"].shape[0] / k,
                 need=p.get("need"), size=p.get("size", 0) / k,
                 rows=[[y / k, [[round(a / k, 2), round(b / k, 2), *more] for a, b, *more in spans]] for y, spans in p.get("rows", ())],
                 img=None if p["n"] in had else inline(png(p["img"]))) for p in pic["parts"]])

    def drawing(self, q):
        data = papers.drawing(q["doc"], q["id"])
        if not data:
            raise ValueError("no such drawing")
        return data

    def trace(self, q, data):
        """A picture of a diagram as strokes of the pen. Its printed words are strokes too, until trace_words."""
        self.tell("trace")
        self.traced = hashlib.sha256(data).hexdigest()[:32], drawing.picture(data)
        return dict(key=self.traced[0], data=drawing.trace(self.traced[1]))

    def picture_of(self, q):
        key, img = self.traced
        if key != q["key"]:
            raise ValueError("no such picture")
        return img

    def trace_words(self, q):
        """Ask the agent or standalone vision which words are in the picture, so that they can be written instead of traced."""
        img, key = self.picture_of(q), q["key"] + "-words"
        known = store_.reading(key)
        if known:
            return dict(text=known)
        standalone = use_standalone()
        if not standalone and not agent_here():
            raise ValueError("no agent")
        f = store_.HOME / "document-1.jpg"
        img.save(f, quality=88)
        d = dict(id=time.time_ns() // 1000, state="reading" if standalone else "waiting", key=key, files=[str(f)], want="words", size=img.size)
        store_.request(d)
        if standalone:
            self._launch_standalone_diagram(d["id"], key, str(f), img.size)
        return dict(waiting=True, id=d["id"])

    def trace_write(self, q):
        self.tell("trace")
        words = drawing.places(q["text"])
        return dict(words=len(words), data=drawing.trace(self.picture_of(q), words))

    def paper_drop(self, q):
        papers.drop(q["doc"])
        return {}

    def thumb(self, q):
        try:
            return (papers.folder(q["doc"]) / "page.png").read_bytes()
        except OSError:
            return None

    def move(self, q):
        """The text after a line of the page went down or up, or started a new page."""
        at = self.current(q).lines
        w = self.layout.words[q["id"]]
        line, word, _ = at[w["row"] if w["table"] is None else f"t{w['table']}"]
        return dict(text=S.move(q["text"], line, word, q["how"], q.get("mark") or "--- new page ---"))

    def swaps(self, q):
        """What could stand in for signs without a sample, with a picture of each."""
        hand, out = self.hand(Store(q["name"])), {}
        for sign in q["signs"]:
            out[sign] = []
            for to in practice.alike(hand, sign):
                if to == writer.DRAW:
                    img = formula.sketch(hand, sign, 34)[0]
                else:
                    img = writer.join([hand.run(S.is_arabic(to), to, 34)], 34)[0]
                out[sign].append(dict(to=to, img=inline(png(img)), w=img.shape[1], h=img.shape[0]))
        return out

    def stand(self, q):
        return Store(q["name"]).stand(q["signs"])

    def current(self, q):
        if not self.layout or q["number"] != self.number:
            raise ValueError("old preview")
        return self.layout

    def again(self, q):
        lay = self.current(q)
        new = [self.word(lay, w) for w in lay.again(q["id"])]
        if self.paper:
            self.keep_ink()
        return dict(words=new)

    def pages(self, q, only=None):
        changes = {i: self.change(c) for i, c in q["changes"].items()}
        return self.current(q).render(ImageColor.getrgb(q["color"])[:3], changes, self.tell, only)

    def picture(self, q):
        """One page as a photo of the paper, to send instead of printing."""
        n, buf = min(max(0, int(q["at"])), self.current(q).pages - 1), io.BytesIO()
        writer.photo(self.pages(q, n)[0], self.layout.seed + n).save(buf, "JPEG", quality=90, dpi=(200, 200), comment=b"Made with Unhand")
        return buf.getvalue()

    def pdf(self, q):
        quality = q.get("quality") or "print"
        if quality not in writer.PDF_PRESETS:
            raise ValueError(f"unknown PDF quality preset: {quality}")
        buf, pages = io.BytesIO(), self.pages(q)
        self.tell("save", 0, len(pages))
        writer.save(pages, buf, quality=quality)
        return buf.getvalue()

    def sanitize_text(self, q):
        """Clean pasted LLM/Markdown text into unhand syntax."""
        raw = q.get("text", "")
        if not isinstance(raw, str):
            raise ValueError("text must be a string")
        keep_headings = bool(q.get("keep_headings", True))
        return {"text": sanitize.clean_pasted(raw, keep_headings=keep_headings)}

    def fit_pages(self, q):
        """Find bounded readable size/spacing/margin to fit text into target_pages."""
        hand = self.hand(self.store(q["name"]))
        text = q.get("text", "")
        target = int(q["target_pages"])
        paper = q.get("paper") or "white"
        page = q.get("page") or "a4"
        spacing = float(q["spacing"]) if q.get("spacing") is not None else None
        size = float(q["size"]) if q.get("size") is not None else None
        margin = float(q["margin"]) if q.get("margin") is not None else None
        diacritics = bool(q.get("diacritics", False))
        blanks = bool(q.get("blanks", False))
        look = int(q.get("look", 1))
        fatigue = bool(q.get("fatigue", False))
        pen_rules, doc = self._resolve_pen_rules(q.get("pen_rules")), q.get("doc")
        rep = writer.fit_pages_report(
            hand, text, target, kind=paper, page=page,
            spacing_mm=spacing, size_mm=size, margin_mm=margin,
            blanks=blanks, diacritics=diacritics,
            look=look, fatigue=fatigue, pen_rules=pen_rules, press=int(q.get("press", 2)), rtl=bool(q.get("rtl")),
            old=self.layout if doc and doc == self.paper else None, drawings=lambda n: papers.drawing(doc, n) if doc else None,
        )
        if not rep.get("ok"):
            raise FitPagesError(rep)
        return {
            k: rep[k]
            for k in ("size_mm", "spacing_mm", "margin_mm", "pages", "current_pages", "min_pages")
            if k in rep
        }


def valid_request_headers(host: str | None, origin: str | None, referer: str | None, port: int, method: str) -> bool:
    """Reject DNS-rebinding Host headers and cross-origin POST requests."""
    if not host:
        return False
    allowed_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
    if host.strip().lower() not in allowed_hosts:
        return False
    if (method or "").strip().upper() == "POST":
        allowed_origins = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
        if origin is not None:
            orig = origin.strip().lower()
            if orig == "null" or orig not in allowed_origins:
                return False
        elif referer is not None:
            ref = referer.strip().lower()
            if not (ref.startswith(f"http://127.0.0.1:{port}/") or ref.startswith(f"http://localhost:{port}/")):
                return False
    return True


def make_handler(app, key, html, seen):
    actions = {n: getattr(app, n) for n in ("alive", "keep", "state", "new", "photo", "start", "typed", "nextphoto",
                                            "questions", "answer", "finish", "practice", "textfile", "document",
                                            "rename", "hand_drop", "sample", "borrow", "preview", "again", "pdf", "picture", "log", "warm", "swaps", "stand", "move", "weigh", "work", "paper_open",
                                            "paper_drop", "thumb", "drawing", "drawing_put", "drawing_show", "trace", "trace_words", "trace_write")}
    actions.update({
        "vision-config": None,  # dispatched by HTTP method below
        "vision-test": app.vision_test,
        "ollama-models": app.ollama_models,
        "photo-manual-text": app.photo_manual_text,
        "letter-shapes": app.letter_shapes,
        "pieces": app.pieces,
        "piece-img": app.piece_img,
        "piece-update": app.piece_update,
        "templates": app.templates_list,
        "template-upload": app.template_upload,
        "template-save": app.template_save,
        "template-delete": app.template_delete,
        "template-bg": app.template_bg,
        "hand-export": app.hand_export,
        "hand-import": app.hand_import,
        "sanitize": app.sanitize_text,
        "fit-pages": app.fit_pages,
    })

    class Page(BaseHTTPRequestHandler):
        def reply(self, code, kind, body, **more):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in more.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.answer({})

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if size > BIGGEST:
                self.close_connection = True
                return self.reply(413, "application/json", b'{"error": "too big"}')
            self.answer(None, self.rfile.read(size))

        def answer(self, q, data=b""):
            if not valid_request_headers(
                self.headers.get("Host"),
                self.headers.get("Origin"),
                self.headers.get("Referer"),
                self.server.server_port,
                self.command,
            ):
                return self.reply(403, "text/plain", b"forbidden")
            at = urlsplit(self.path)
            parts = at.path.strip("/").split("/")
            if not parts or parts[0] != key:
                return self.reply(404, "text/plain", b"not found")
            seen["idle"] = 0
            if len(parts) == 1:
                saved = json.dumps(store_.settings()).replace("<", "\\u003c")
                page_html = html.replace("/*SAVED*/{}", saved).replace("__UNHAND_BASE__", f"/{quote(key, safe='')}/")
                return self.reply(200, "text/html; charset=utf-8", page_html.encode())
            if len(parts) >= 3 and parts[1] == "static" and self.command == "GET":
                rel = unquote("/".join(parts[2:]))
                found = resolve_static(rel)
                if not found:
                    return self.reply(404, "text/plain", b"not found")
                body, mime = found
                return self.reply(200, mime, body)
            if len(parts) > 2:
                return self.reply(404, "text/plain", b"not found")
            act, link = parts[1], {k: v[0] for k, v in parse_qs(at.query).items()}
            if act not in actions:
                return self.reply(404, "text/plain", b"not found")

            def work(*a):
                with app.lock:
                    try:
                        return fn(*a)
                    finally:
                        app.tell(None)
            fn = actions[act]
            if act == "vision-config":
                fn = app.vision_config_get if self.command == "GET" else app.vision_config_set
            try:
                if act == "alive":
                    out = {}
                elif act in ("photo", "textfile", "trace", "template-upload", "hand-import"):
                    out = work(link, data)
                else:
                    q = link if q is not None else json.loads(data or b"{}")
                    # these must answer while something slow runs
                    out = fn(q) if act in ("state", "log", "warm", "keep", "work", "thumb", "vision-config", "vision-test", "ollama-models", "letter-shapes", "pieces", "piece-img", "templates", "template-bg", "hand-export", "sanitize") else work(q)
            except FitPagesError as e:
                rep = e.report
                more = {
                    k: rep[k]
                    for k in ("target_pages", "min_pages", "max_pages", "current_pages")
                    if rep.get(k) is not None
                }
                return self.fail(rep.get("reason") or "cannot_fit", **more)
            except writer.MissingLetters as e:
                return self.fail("missing", letters=e.items)
            except formula.FormulaError as e:
                return self.fail("formula", detail=str(e))
            except (vision.VisionError, reader.ReadError, KeyError, TypeError, ValueError, StopIteration, OSError) as e:
                return self.fail(str(e) or type(e).__name__)
            if act == "pdf":
                name = re.sub(r"\s+", "-", q.get("name", "")) or "unhand"
                return self.reply(200, "application/pdf", out,
                                  Content_Disposition=f"attachment; filename*=UTF-8''{quote(name)}.pdf")
            if act == "hand-export":
                name = q.get("name", "") or "unhand"
                return self.reply(200, "application/octet-stream", out,
                                  Content_Disposition=f"attachment; filename*=UTF-8''{quote(name)}.unhand")
            if act == "picture":
                return self.reply(200, "image/jpeg", out)
            if act in ("sample", "thumb", "piece-img", "template-bg"):
                return self.reply(200 if out else 404, "image/png", out or b"")
            if act == "nextphoto":
                return self.reply(200, "image/jpeg", out)
            self.reply(200, "application/json", json.dumps(out, ensure_ascii=False).encode())

        def fail(self, error, **more):
            self.reply(400, "application/json", json.dumps(dict(error=error, **more), ensure_ascii=False).encode())

        def log_message(self, *_):
            pass

    return Page


def serve(lang, open_page):
    url = running()
    if url:
        print(f"the page is already open: {url}", flush=True)
        if open_page:
            webbrowser.open(url)
        return
    if lang:
        store_.keep(dict(lang=lang))
    store_.refresh()
    if store_.request().get("state") in ("waiting", "reading"):  # asked for by a page that is gone
        store_.request(dict(store_.request(), state="stopped"))
    app, key, seen = App(), secrets.token_urlsafe(12), {"idle": 0}
    html = (Path(__file__).parent / "app.html").read_text("utf-8")
    Page = make_handler(app, key, html, seen)

    class Server(ThreadingHTTPServer):
        def handle_error(self, request, address):
            if not isinstance(sys.exc_info()[1], ConnectionError):  # the page was closed or loaded again before its answer
                super().handle_error(request, address)

    server = Server(("127.0.0.1", 0), Page)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_port}/{key}"
    store_.HOME.mkdir(parents=True, exist_ok=True)
    note = store_.HOME / "app.json"
    note.write_text(json.dumps(dict(url=url, pid=os.getpid())), "utf-8")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"page: {url}", flush=True)
    if open_page:
        webbrowser.open(url)
    try:
        while seen["idle"] < IDLE:  # counted in steps, so a sleeping computer does not close it
            time.sleep(5)
            seen["idle"] += 5
    except KeyboardInterrupt:
        pass
    if app.saving:
        app.saving.join()
    note.unlink(missing_ok=True)
    print("the page was closed")


def wait(seconds):
    """Return when a handwriting has photos to read, or when the page is gone."""
    end, lost, asked = time.monotonic() + (seconds or float("inf")), 0, 0
    while time.monotonic() < end:
        beat()
        for f in store_.HOME.glob("*/job.json"):
            try:
                s = Store(f.parent.name, create=True)
                job = s.job()
            except ValueError:
                continue
            if job and job["state"] == "waiting":
                s.set_job(dict(job, state="reading"))
                note("got", hand=s.name, n=sum(not p["done"] for p in job["photos"]))
                print(f'photos of the handwriting "{s.name}" to read:')
                if job.get("text"):
                    f = s.dir / "practice.txt"
                    f.write_text(job["text"], "utf-8")
                    print(f"(the user copied this text by hand, line by line: {f})")
                for p in job["photos"]:
                    if not p["done"]:
                        print(" ", p["file"])
                print(f'Follow photos.md of the skill. Run read on each one with --name "{s.name}", check its sheet, then: ready --name "{s.name}"')
                return
        d = store_.request()
        if d.get("state") == "waiting":
            store_.request(dict(d, state="reading"))
            note("document")
            if d.get("want") == "words":
                w, h = d["size"]
                print(f"the user is waiting for the words in this picture of a diagram, {w} x {h} pixels:", *d["files"], sep="\n  ")
                print("Open it, then send one line for every word or label straight away: left,top,right,bottom in pixels of this picture,\n"
                      "close around the letters, a space, and what is written there. Leave out the lines and shapes. If there are no words, send only -\n"
                      "text - <<'END'\n120,80,260,115 Memory\n...\nEND")
                return
            print("the user is waiting at a locked page for the text of this file:", *d["files"], sep="\n  ")
            print("Open all of it at once, then send the text straight away, with no test page and no other step before it:\n"
                  "text - <<'END'\n...\nEND\n"
                  "(or write it to a UTF-8 file, then: text FILE)\n"
                  "Equations as LaTeX between $ signs, tables as | a | b | rows, [center] before a centered line,\n"
                  "--- new page --- where a page ends on purpose")
            return
        if time.monotonic() - asked > 2:
            asked = time.monotonic()
            lost = 0 if running() else lost + 1
            if lost > 5:
                print("the page was closed")
                return
        time.sleep(.25)
    print("no photos yet. Run wait again")
