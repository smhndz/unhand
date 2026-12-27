"""Saved handwritings: a folder for each one, with its letter pieces."""
import functools
import hashlib
import io
import json
import os
import pickle
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import reader
import script as S
import writer

HOME = Path(os.environ.get("UNHAND_HOME", Path.home() / ".unhand"))
# blue-green-red order: red, blue, green, orange, purple, teal
INKS = [(0, 0, 200), (220, 90, 0), (0, 140, 0), (0, 120, 220), (180, 0, 140), (150, 150, 0)]
READY = Path(__file__).resolve().parents[1] / "hands"  # handwritings that come with the skill, see hands/CREDITS.md
KEEPING = threading.Lock()
RESERVED = r"con|prn|aux|nul|com\d|lpt\d"  # names Windows does not allow


def swap(tmp, to):
    """Put a finished file in its place. Windows refuses while the page or the agent is reading the old one, so wait."""
    for left in range(40, -1, -1):
        try:
            return tmp.replace(to)
        except PermissionError:
            if not left:
                raise
            time.sleep(.05)


def note(what, **more):
    """Add a line to the list of steps at the bottom of the page. Only the last ones are kept."""
    HOME.mkdir(parents=True, exist_ok=True)
    f = HOME / "steps.jsonl"
    old = f.read_text("utf-8").splitlines()[-60:] if f.exists() else []
    old.append(json.dumps(dict(at=time.time(), what=what, **more), ensure_ascii=False))
    tmp = f.with_suffix(f".{os.getpid()}")
    tmp.write_text("\n".join(old) + "\n", "utf-8")
    swap(tmp, f)


def settings():
    """What the user chose in the page: its language and the paper."""
    try:
        out = json.loads((HOME / "settings.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def keep(new):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = HOME / f"settings.{os.getpid()}"
    with KEEPING:
        tmp.write_text(json.dumps(dict(settings(), **new)), "utf-8")
        swap(tmp, HOME / "settings.json")


def ready():
    """Names of the handwritings that come with the skill."""
    return sorted(d.name for d in READY.iterdir() if (d / "hand.json").exists()) if READY.exists() else []


def borrow(name):
    """Copy a handwriting that comes with the skill to the saved ones."""
    if name not in ready():
        raise ValueError(f"no ready handwriting called '{name}'")
    to = HOME / name
    if to.exists():
        return
    part = HOME / f".{name}.{os.getpid()}"
    shutil.copytree(READY / name, part)
    with zipfile.ZipFile(part / "pieces.zip") as z:
        for i in z.namelist():
            (part / f"{int(i)}.png").write_bytes(z.read(i))
    part.rename(to)


def refresh():
    """A newer version of the skill can bring a better ready handwriting. The old copy is set aside, not deleted."""
    for name in ready():
        old, new = HOME / name, READY / name
        if (old / "hand.json").exists():
            made = [json.loads((d / "hand.json").read_text("utf-8")).get("made", 1) for d in (old, new)]
            if made[0] < made[1]:
                (HOME / ".replaced").mkdir(exist_ok=True)
                old.rename(HOME / ".replaced" / f"{name}-{int(time.time())}")
                borrow(name)


def reading(key, text=None):
    """The text of a file that was read before, or None. Reading a picture takes time and tokens, so it is done once."""
    d = HOME / ".read"
    f = d / f"{key}.txt"
    if text is None:
        return f.read_text("utf-8") if f.exists() else None
    d.mkdir(parents=True, exist_ok=True)
    f.write_text(text, "utf-8")
    for old in sorted(d.glob("*.txt"), key=lambda f: f.stat().st_mtime)[:-60]:
        old.unlink(missing_ok=True)


def request(new=None):
    """The file whose text the page waits for: id, state, files, text."""
    f = HOME / "document.json"
    if new is None:
        for _ in range(5):
            try:
                return json.loads(f.read_text("utf-8"))
            except FileNotFoundError:
                return {}
            except (OSError, ValueError):
                time.sleep(.03)
        return {}
    tmp = HOME / f"document.{os.getpid()}"
    tmp.write_text(json.dumps(new, ensure_ascii=False), "utf-8")
    swap(tmp, f)
    return new


class Store:
    def __init__(self, name, create=False):
        if not re.fullmatch(r"[\w-]([\w -]{0,38}[\w-])?", name) or re.fullmatch(RESERVED, name, re.I):
            raise ValueError("the name may only have letters, digits, spaces, _ and -")
        self.name, self.dir, self.pack = name, HOME / name, {}
        self.file = self.dir / "hand.json"
        if self.file.exists():
            self.data = json.loads(self.file.read_text("utf-8"))
        elif create:
            self.data = {"next": 1, "pieces": {}, "spacing": {}}
        elif name in ready():
            borrow(name)
            self.data = json.loads(self.file.read_text("utf-8"))
        else:
            raise ValueError(f"no handwriting called '{name}' yet")

    def save(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), "utf-8")
        swap(tmp, self.file)

    # what the page and the agent tell each other: {"state", "photos": [{"file", "done"}], "error"}
    def job(self):
        f = self.dir / "job.json"
        return json.loads(f.read_text("utf-8")) if f.exists() else None

    def set_job(self, job):
        f = self.dir / "job.json"
        if job is None:
            return f.unlink(missing_ok=True)
        tmp = f.with_suffix(".part")
        tmp.write_text(json.dumps(job, ensure_ascii=False), "utf-8")
        swap(tmp, f)

    # what the user chose to write for signs without a sample: {sign: other sign or "draw"}
    def stand(self, new=None):
        f = self.dir / "stand.json"
        now = json.loads(f.read_text("utf-8")) if f.exists() else {}
        if new:
            now = {k: v for k, v in {**now, **new}.items() if v}
            f.write_text(json.dumps(now, ensure_ascii=False), "utf-8")
        return now

    # the last text, from before documents were saved
    def draft(self):
        f = self.dir / "draft.txt"
        return f.read_text("utf-8") if f.exists() else ""

    def drop_photo(self, photo):
        gone = [i for i, p in self.data["pieces"].items() if p["photo"] == photo]
        for i in gone:
            del self.data["pieces"][i]
            (self.dir / f"{i}.png").unlink(missing_ok=True)
        return len(gone)

    def add(self, photo, pieces, spacing):
        self.dir.mkdir(parents=True, exist_ok=True)
        ids = []
        for p in pieces:
            i = str(self.data["next"])
            self.data["next"] += 1
            img = np.dstack([(p["ink"] * 255).astype(np.uint8), p["body"] * 255, p["loose"]])
            Image.fromarray(img).save(self.dir / f"{i}.png")
            self.data["pieces"][i] = dict(
                photo=photo, line=p["line"] + 1, toks=p["toks"], cuts=[int(c) for c in p["cuts"]], span=p["span"],
                base=round(p["base"], 2), unit=round(p["unit"], 2), pen=round(p["pen"], 2),
                slant=round(p["slant"], 3),
                unsure=p["unsure"], status="new")
            ids.append(i)
        self.data["spacing"][photo] = spacing
        self.save()
        return ids

    def unpack(self, ids):
        """Get the pictures from one file. Opening thousands of small ones can take half a minute."""
        f = self.dir / "pieces.zip"
        try:
            with zipfile.ZipFile(f) as z:
                self.pack = {i: z.read(i) for i in z.namelist()}
        except (OSError, zipfile.BadZipFile):
            pass
        new = [i for i in ids if i not in self.pack]
        if new:  # numbers are never used again, so a picture in the file is always the right one
            self.pack = {i: self.pack.get(i) or (self.dir / f"{i}.png").read_bytes() for i in ids}
            tmp = self.dir / f"pieces.{os.getpid()}"
            with zipfile.ZipFile(tmp, "w") as z:
                for i, data in self.pack.items():
                    z.writestr(i, data)
            swap(tmp, f)

    def load(self, i):
        p = dict(self.data["pieces"][i])
        img = np.array(Image.open(io.BytesIO(self.pack[i]) if i in self.pack else self.dir / f"{i}.png"))
        p.update(ink=img[..., 0].astype(np.float32) / 255, body=(img[..., 1] > 0).astype(np.uint8), loose=img[..., 2])
        return p

    def set_text(self, i, text, cuts=None):
        """Change what a piece says. Returns an error message or None."""
        p = self.data["pieces"][i]
        toks = S.tokens(S.clean(text).strip().replace(" ", ""))
        if not toks:
            return "empty text"
        if len({S.is_arabic(t) for t in toks}) > 1:
            return "one piece cannot mix Arabic and other letters"
        if S.is_arabic(toks[0]):
            toks.reverse()
        if cuts is None:
            full = self.load(i)
            cuts, _ = reader.find_cuts(full["body"], [], toks, p["base"], p["unit"], p["pen"])
        a, b = p["span"]
        cuts = sorted(int(c) for c in cuts)
        if len(cuts) != len(toks) - 1 or any(not a < c < b for c in cuts) or len(set(cuts)) != len(cuts):
            return "the cuts do not match the letters"
        p.update(toks=toks, cuts=cuts)
        p.pop("whole", None)  # that was about the old cuts
        return None

    def set_whole(self, i, letters=None):
        """These letters are cut wrong: use them only when the whole piece is written. Returns an error or None."""
        p = self.data["pieces"][i]
        wrong = set(S.tokens(S.clean(letters))) if letters else set(p["toks"])
        if wrong - set(p["toks"]):
            return f"piece {i} has no {' '.join(sorted(wrong - set(p['toks'])))}"
        p["whole"] = [n for n, t in enumerate(p["toks"]) if t in wrong]
        return None

    def used(self):
        return [i for i, p in self.data["pieces"].items() if p["status"] == "ok"]

    def hand(self, seed=None):
        """The letters, ready to write with. Working them out takes seconds, so a finished copy is kept for the next start."""
        f, key = ready_copy(self.name), (str(self.file), self.file.stat().st_mtime_ns, version())
        try:
            with open(f, "rb") as file:
                if pickle.load(file) == key:
                    hand = pickle.load(file)
                    hand.start(seed)
                    hand.replace(self.stand())
                    return hand
        except Exception:  # none yet, or a broken one: it is only a copy
            pass
        hand = self.build(seed)
        # Threads end before the program does, so the copy is complete. It does not touch what the writer changes.
        threading.Thread(target=keep_copy, args=(f, key, pickle.dumps(hand, 5))).start()
        return hand

    def build(self, seed=None):
        self.unpack(self.used())
        ok = [self.load(i) for i in self.used()]
        self.pack = {}
        if not ok:
            raise ValueError("no confirmed letters yet")
        spacing = {k: [v for s in self.data["spacing"].values() for v in s[k]] for k in ("arabic", "latin", "word")}
        hand = writer.Hand(ok, spacing, seed)
        hand.replace(self.stand())
        return hand


def ready_copy(name):
    """Not in the folder of the handwriting, which people may share: opening a copy like this from others is not safe."""
    return HOME / ".ready" / f"{name}.bin"


@functools.lru_cache(1)
def version():
    here = Path(__file__).parent
    return hashlib.sha256(b"".join((here / f"{n}.py").read_bytes() for n in ("reader", "script", "store", "writer"))
                          + f"{np.__version__} {cv2.__version__}".encode()).hexdigest()


def keep_copy(f, key, data):
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f".{os.getpid()}")
        with open(tmp, "wb") as file:
            pickle.dump(key, file)
            file.write(data)
        swap(tmp, f)
    except OSError:
        pass


def text_of(p):
    return "".join(p["toks"][::-1] if S.is_arabic(p["toks"][0]) else p["toks"])


def sheet(store, ids, out):
    """A picture of the cut pieces with their numbers, one color per letter, for the agent to look at."""
    tiles = []
    for i in ids:
        p = store.load(i)
        edges = [p["span"][0]] + list(p["cuts"]) + [p["span"][1]]
        owner = reader.label_marks(p)
        who = np.where(p["body"] > 0, writer.Hand.split_body(p["body"], edges), owner).astype(int)
        if S.is_arabic(p["toks"][0]):  # the first letter as read is always red
            who = np.where((who > 0) & (who != reader.STRAY), len(p["toks"]) + 1 - who, who)
        tint = np.array([(255, 255, 255)] + [INKS[n % len(INKS)] for n in range(254)] + [(190, 190, 190)], np.uint8)
        img = tint[who]
        k = min(110 / img.shape[0], 300 / img.shape[1])
        img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        t = np.full((140, max(img.shape[1], 50) + 14, 3), 255, np.uint8)
        t[26:26 + img.shape[0], 7:7 + img.shape[1]] = img
        cv2.putText(t, i + ("?" if p["unsure"] else ""), (5, 17), cv2.FONT_HERSHEY_SIMPLEX, .5,
                    (0, 0, 200) if p["unsure"] else (90, 90, 90), 1, cv2.LINE_AA)
        tiles.append(cv2.copyMakeBorder(t, 0, 1, 0, 1, cv2.BORDER_CONSTANT, value=(210, 210, 210)))
    rows, cur, w = [], [], 0
    for t in tiles:
        if w + t.shape[1] > 1500 and cur:
            rows.append(np.hstack(cur))
            cur, w = [], 0
        cur.append(t)
        w += t.shape[1]
    rows.append(np.hstack(cur))
    full = max(r.shape[1] for r in rows)
    rows = [cv2.copyMakeBorder(r, 0, 0, 0, full - r.shape[1], cv2.BORDER_CONSTANT, value=(255, 255, 255)) for r in rows]
    Image.fromarray(np.vstack(rows)[..., ::-1]).save(out)


def learn(store, path, text, crop=None):
    """Cut a photo into letters and add them. Returns (new piece ids, how many old ones were replaced, problems)."""
    pieces, spacing, problems = reader.read(path, text, crop)
    photo = hashlib.sha256(Path(path).read_bytes() + repr(crop).encode()).hexdigest()[:12]
    replaced = store.drop_photo(photo)
    ids = store.add(photo, pieces, spacing)
    every = [i for i, p in store.data["pieces"].items() if p["status"] != "skip"]
    store.unpack(every)
    known, store.pack = [store.load(i) for i in every], {}
    for n, _ in reader.odd_ones(known):
        if store.data["pieces"][every[n]]["status"] == "new":
            store.data["pieces"][every[n]]["odd"] = True
    store.save()
    job = store.job()
    if job:
        for p in job["photos"]:
            if Path(p["file"]).name == Path(path).name:
                p["done"] = True
        store.set_job(job)
    return ids, replaced, problems


def forms(store, out, size=20):
    """Pictures of every Arabic letter in each of its forms, cut out as the writer will use it. Returns the files."""
    hand, ids, rows = store.hand(0), store.used(), {}
    for tok, spots in hand.where.items():
        for num, a, into, leaves in spots if S.is_arabic(tok) else []:
            if a not in hand.pieces[num]["whole"]:
                rows.setdefault((tok, into, leaves), []).append((num, a))
    strips = []
    for (tok, into, leaves), spots in sorted(rows.items(), key=str):
        strip, x = np.full((92, 1500), 255, np.uint8), 90
        name = {(0, 0): "alone", (0, 1): "start", (1, 1): "middle", (1, 0): "end"}[int(into), int(leaves)]
        cv2.putText(strip, f"U+{ord(tok[-1]):04X}", (4, 40), cv2.FONT_HERSHEY_SIMPLEX, .5, 0, 1, cv2.LINE_AA)
        cv2.putText(strip, name + (" lam" if len(tok) > 1 else ""), (4, 60), cv2.FONT_HERSHEY_SIMPLEX, .45, 0, 1, cv2.LINE_AA)
        for num, a in spots:
            img, base, *_ = hand.draw(num, a, 1, None, size, None)
            img = 255 - (img[:, ::-1] * 255).astype(np.uint8)
            if x + max(img.shape[1], 44) > 1490:
                break
            top = 66 - int(base)
            part = img[max(0, 18 - top):92 - top]
            y = max(18, top)
            strip[y:y + len(part), x:x + img.shape[1]] = part
            cv2.putText(strip, ids[num], (x, 13), cv2.FONT_HERSHEY_SIMPLEX, .42, 90, 1, cv2.LINE_AA)
            x += max(img.shape[1], 40) + 10
        strip[-1] = 170
        strips.append(strip)
    files = []
    for n in range(0, len(strips), 17):
        files.append(out / f"forms{n // 17 + 1}.png")
        Image.fromarray(np.vstack(strips[n:n + 17])).save(files[-1])
    return files
