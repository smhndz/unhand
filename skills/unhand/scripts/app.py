"""The page: add photos, answer about unclear letters, write a text, move and color words, save a PDF."""
import base64
import collections
import hashlib
import io
import json
import os
import re
import secrets
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import numpy as np
from PIL import Image, ImageColor, ImageOps

import formula
import papers
import pdffile
import picker
import practice
import reader
import script as S
import store as store_
import textfile
import writer
from store import Store, learn, note, text_of

IDLE = 300        # seconds without a sign of the page before the program closes
BIGGEST = 60 << 20
SAMPLES = ("السلام عليكم", "Hello there")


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


def beat():
    """The agent calls this so the page knows somebody is there."""
    store_.HOME.mkdir(parents=True, exist_ok=True)
    (store_.HOME / "agent").touch()


def agent_here():
    try:
        return time.time() - (store_.HOME / "agent").stat().st_mtime < 10
    except OSError:
        return False


def running():
    """The address of a page that is already open, or None."""
    try:
        url = json.loads((store_.HOME / "app.json").read_text("utf-8"))["url"]
        with urllib.request.urlopen(url + "/alive", timeout=3) as r:
            return url if r.status == 200 else None
    except (OSError, ValueError, KeyError):
        return None


class App:
    def __init__(self):
        self.lock = threading.RLock()
        self.hands = {}   # name -> (time of its file, Hand)
        self.layout = None
        self.number = 0
        self.paper, self.made, self.saving = None, None, None  # the open document, how it was laid out, who saves its words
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
            self.hands[store.name] = (at, store.hand())
        hand = self.hands[store.name][1]
        hand.replace(store.stand())
        return hand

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
        """Remember the language and the paper the user chose."""
        store_.keep({k: q[k] for k in ("lang", "sets") if k in q})
        return {}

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
        if not lines:
            s.set_job(dict(state="waiting", photos=job["photos"]))
            return {}
        # a practice page: its text is known, so the agent is only needed if the plain way fails
        job = dict(state="reading", photos=job["photos"], text="\n".join(lines))
        if agent_here() or len(job["photos"]) > 1:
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
            s.set_job(dict(job, state="waiting"))
        return {}

    def practice(self, q):
        """What this handwriting lacks, and lines to copy. items: only these signs; groups: only these groups."""
        lost = practice.lacks(self.hand(Store(q["name"])))
        items = q.get("items") or [i for g in q.get("groups", lost) for i in lost.get(g, [])]
        return dict(groups={g: [practice.label(i) for i in v] for g, v in lost.items()}, lines=practice.page(items))

    def textfile(self, q, data):
        kind = q["file"].rsplit(".", 1)[-1].lower()
        if kind in textfile.KINDS or textfile.is_html(data):
            self.tell("file")
            return dict(text=textfile.read(data, kind))
        self.tell("file")
        got = pdffile.text(data) if data[:1024].find(b"%PDF") >= 0 else None
        if got:
            return dict(text=got[0], left=got[1])
        if not agent_here():
            raise ValueError("no agent")
        for f in store_.HOME.glob("document*.*"):
            if f.suffix != ".json":
                f.unlink(missing_ok=True)
        f = store_.HOME / f"document.{re.sub('[^a-z0-9]', '', kind)[:8]}"
        f.write_bytes(data)
        d = dict(id=time.time_ns() // 1000, state="waiting", files=pdffile.light(data, store_.HOME) or [str(f)])
        store_.request(d)
        return dict(waiting=True, id=d["id"])

    def document(self, q):
        """The text the agent read from a scan or a picture, once it is there. stop: the user does not want it any more."""
        d = store_.request()
        if d.get("id") != q["id"]:
            return dict(agent=False)
        if q.get("stop"):
            store_.request(dict(d, state="stopped"))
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
        papers.renamed(s.name, to.name)
        return {}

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
    def word(w, picture=True):
        return dict(id=w["id"], text=w["text"], page=w["page"], row=w["row"], table=w["table"], x=w["x"], y=w["y"],
                    w=w["img"].shape[1], h=w["img"].shape[0], img=inline(png(w["img"])) if picture else None)

    def preview(self, q):
        hand, i = self.hand(Store(q["name"])), q.get("doc")
        old = self.layout if i == self.paper else None
        new = writer.Layout(hand, q["text"], q["paper"], q["page"], float(q["spacing"]), old=old,
                            blanks=bool(q.get("blanks")), fresh=bool(q.get("again")), tell=self.tell)
        words, has = [], q.get("have") == self.number  # the page keeps the pictures of words that did not change
        for n, w in enumerate(new.words.values()):
            self.tell("pack", n, len(new.words))
            k, part = w["word"], w["id"].split(".")[1]
            known = f"{new.was[k]}.{part}" if k in new.was else None
            same = has and k in new.same and known in old.words and old.tight.get(new.was[k]) == new.tight.get(k)
            line = new.lines[w["row"] if w["table"] is None else f"t{w['table']}"]
            words.append(dict(self.word(w, not same), was=known, up=line[2]))
        self.number += 1
        self.layout, self.paper = new, i
        if i:
            papers.keep(i, hand=q["name"], text=q["text"])
            self.made = dict(laid=q["text"], blanks=bool(q.get("blanks")), kind=q["paper"], page=q["page"], spacing=float(q["spacing"]))
            self.keep_ink()
        return self.shown(new, words)

    def shown(self, new, words):
        return dict(number=self.number, W=new.W, H=new.H, pages=new.pages, paper=new.kind, gap=new.gap, top=new.top,
                    bottom=new.bottom, margin=new.margin, words=words, stand=new.stand,
                    drawn=len(new.flat) - len(new.same), kept=len(new.same))

    def keep_ink(self):
        """Save the drawn words while the user goes on."""
        lay, i, made, before = self.layout, self.paper, self.made, self.saving

        def save():
            if before:
                before.join()
            if lay is self.layout or i != self.paper:  # otherwise a newer one is about to be saved
                papers.keep_ink(i, lay, made)
        self.saving = threading.Thread(target=save)
        self.saving.start()

    def work(self, q):
        """Save the text, and what was moved or colored on the page the user sees."""
        i, lay = q["doc"], self.layout
        new = {k: q[k] for k in ("text", "hand", "ink", "sets")}
        if lay and i == self.paper and q.get("number") == self.number:
            new["changes"] = q["changes"]
            papers.keep(i, **new)
            papers.picture(i, lay, ImageColor.getrgb(q["ink"])[:3], {
                k: (x, y, ImageColor.getrgb(c)[:3] if c else None, int(p)) for k, (x, y, c, p) in q["changes"].items()})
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
        out = {k: p.get(k) for k in ("text", "hand", "ink", "sets")}
        if not old:  # the text was never written on a page
            return dict(out, doc=None)
        new = writer.Layout(hand, old.laid, old.kind, old.page, old.spacing, old=old, blanks=True, tell=self.tell)
        self.made = {k: getattr(old, k) for k in ("laid", "blanks", "kind", "page", "spacing")}
        self.number += 1
        self.layout, self.paper = new, q["doc"]
        words = [dict(self.word(w), was=None, up=new.lines[w["row"] if w["table"] is None else f"t{w['table']}"][2])
                 for w in new.words.values()]
        return dict(out, doc=self.shown(new, words), laid=old.laid, blanks=old.blanks, changes=p.get("changes") or {})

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
        new = self.word(self.current(q).again(q["id"]))
        if self.paper:
            self.keep_ink()
        return new

    def pdf(self, q):
        def rgb(c):
            return ImageColor.getrgb(c)[:3] if c else None
        changes = {i: (float(x), float(y), rgb(c), int(p)) for i, (x, y, c, p) in q["changes"].items()}
        buf = io.BytesIO()
        pages = self.current(q).render(rgb(q["color"]), changes, self.tell)
        self.tell("save", 0, len(pages))
        writer.save(pages, buf)
        return buf.getvalue()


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
    actions = {n: getattr(app, n) for n in ("alive", "keep", "state", "new", "photo", "start", "typed", "nextphoto",
                                            "questions", "answer", "finish", "practice", "textfile", "document",
                                            "rename", "sample", "borrow", "preview", "again", "pdf", "log", "warm", "swaps", "stand", "move", "work", "paper_open",
                                            "paper_drop", "thumb")}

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
            at = urlsplit(self.path)
            parts = at.path.strip("/").split("/")
            if parts[0] != key or len(parts) > 2:
                return self.reply(404, "text/plain", b"not found")
            seen["idle"] = 0
            if len(parts) == 1:
                saved = json.dumps(store_.settings()).replace("<", "\\u003c")
                return self.reply(200, "text/html; charset=utf-8", html.replace("/*SAVED*/{}", saved).encode())
            act, link = parts[1], {k: v[0] for k, v in parse_qs(at.query).items()}
            if act not in actions:
                return self.reply(404, "text/plain", b"not found")

            def work(*a):
                with app.lock:
                    try:
                        return actions[act](*a)
                    finally:
                        app.tell(None)
            try:
                if act == "alive":
                    out = {}
                elif act in ("photo", "textfile"):
                    out = work(link, data)
                else:
                    q = link if q is not None else json.loads(data or b"{}")
                    # these must answer while something slow runs
                    out = actions[act](q) if act in ("state", "log", "warm", "keep", "work", "thumb") else work(q)
            except writer.MissingLetters as e:
                return self.fail("missing", letters=e.items)
            except formula.FormulaError as e:
                return self.fail("formula", detail=str(e))
            except (reader.ReadError, KeyError, TypeError, ValueError, StopIteration, OSError) as e:
                return self.fail(str(e) or type(e).__name__)
            if act == "pdf":
                name = re.sub(r"\s+", "-", q.get("name", "")) or "unhand"
                return self.reply(200, "application/pdf", out,
                                  Content_Disposition=f"attachment; filename*=UTF-8''{quote(name)}.pdf")
            if act in ("sample", "thumb"):
                return self.reply(200 if out else 404, "image/png", out or b"")
            if act == "nextphoto":
                return self.reply(200, "image/jpeg", out)
            self.reply(200, "application/json", json.dumps(out, ensure_ascii=False).encode())

        def fail(self, error, **more):
            self.reply(400, "application/json", json.dumps(dict(error=error, **more), ensure_ascii=False).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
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
                print(f'Run read on each one with --name "{s.name}", check its sheet, then: ready --name "{s.name}"')
                return
        d = store_.request()
        if d.get("state") == "waiting":
            store_.request(dict(d, state="reading"))
            note("document")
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
