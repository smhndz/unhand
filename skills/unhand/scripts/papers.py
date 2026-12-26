"""Saved documents: the text, the drawn words and what the user moved or colored, so a page opens as it was left."""
import json
import re
import shutil
import threading
import time
from types import SimpleNamespace

import cv2
import numpy as np

import script as S
import store
import writer

LOCK = threading.RLock()


def folder(i):
    if not re.fullmatch(r"[0-9a-f]{12}", i):
        raise ValueError("no such document")
    return store.HOME / ".papers" / i  # no handwriting can have a name that starts with a dot


def put(f, data):
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(data)
    store.swap(tmp, f)


def read(i):
    try:
        return json.loads((folder(i) / "paper.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def keep(i, **new):
    """Save what changed."""
    with LOCK:
        d = folder(i)
        d.mkdir(parents=True, exist_ok=True)
        data = {**read(i), **new, "at": time.time()}
        put(d / "paper.json", json.dumps(data, ensure_ascii=False).encode())
        return data


def title(text):
    """The first line with words in it."""
    lines = [S.side_of(x)[1] for x in S.clean(text).split("\n") if not S.NEW_PAGE.fullmatch(x)]
    return next((" ".join(re.sub(r"[|$]", " ", x).split())[:60] for x in lines if re.search(r"\w", x)), "")


def every():
    """The saved documents, last one first."""
    out = []
    for f in store.HOME.glob(".papers/*/paper.json"):
        try:
            p = json.loads(f.read_text("utf-8"))
            out.append(dict(id=f.parent.name, title=title(p["text"]), hand=p["hand"], at=p["at"],
                            seen=(f.parent / "page.png").exists()))
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda p: -p["at"])


def drop(i):
    with LOCK:
        shutil.rmtree(folder(i), ignore_errors=True)


def renamed(old, new):
    for p in every():
        if p["hand"] == old:
            keep(p["id"], hand=new)


def keep_ink(i, lay, made):
    """Save the drawn words of a layout. made: its text, paper, page and spacing."""
    drawn = [list(parts) for parts in lay.drawn]
    shapes = [[(*img.shape, int(base)) for img, base in parts] for parts in drawn]
    ink = [np.clip(img * 255 + .5, 0, 255).astype(np.uint8).ravel() for parts in drawn for img, _ in parts]
    data = dict(made, seed=lay.seed, size=lay.size, room=lay.room, stand=lay.stand, flat=lay.flat, shapes=shapes)
    with LOCK:
        if not (folder(i) / "paper.json").exists():
            return  # deleted meanwhile
        with open(folder(i) / "ink.tmp", "wb") as f:
            np.savez_compressed(f, ink=np.concatenate(ink) if ink else np.zeros(0, np.uint8),
                                about=np.frombuffer(json.dumps(data, ensure_ascii=False).encode(), np.uint8))
        store.swap(folder(i) / "ink.tmp", folder(i) / "ink.npz")


def ink(i, hand):
    """What keep_ink saved, as the layout before a change; None if there is nothing."""
    try:
        with np.load(folder(i) / "ink.npz") as z:
            data, flat = json.loads(z["about"].tobytes()), z["ink"].astype(np.float32) / 255
    except (OSError, ValueError, KeyError):
        return None
    drawn, at = [], 0
    for parts in data["shapes"]:
        drawn.append([])
        for h, w, base in parts:
            drawn[-1].append((flat[at:at + h * w].reshape(h, w).copy(), base))
            at += h * w
    return SimpleNamespace(hand=hand, drawn=drawn, flat=[[tuple(a) for a in w] for w in data["flat"]], words={}, tight={},
                           **{k: data[k] for k in ("laid", "blanks", "kind", "page", "spacing", "seed", "size", "room", "stand")})


def picture(i, lay, color, changes):
    """A small picture of the first page for the list of documents."""
    page = writer.paper(lay.kind, lay.W, lay.H, lay.gap, lay.top, lay.bottom)[:int(lay.W * .62)]
    for k, w in list(lay.words.items()):
        dx, dy, own, far = changes.get(k, (0, 0, None, 0))
        x, y, img = w["x"] + int(dx), w["y"] + int(dy), w["img"]
        if w["page"] + far or min(x, y) < 0 or x + img.shape[1] > lay.W or y + img.shape[0] > len(page):
            continue
        a = np.minimum(1, img * 1.3)[..., None]
        spot = page[y:y + img.shape[0], x:x + img.shape[1]]
        spot[:] = spot * (1 - a) + np.array(own or color, np.float32) * a
    small = cv2.resize(page, (640, int(640 * len(page) / lay.W)), interpolation=cv2.INTER_AREA)
    with LOCK:
        if (folder(i) / "paper.json").exists():
            put(folder(i) / "page.png", cv2.imencode(".png", small[..., ::-1].astype(np.uint8))[1].tobytes())
