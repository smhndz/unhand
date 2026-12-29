#!/usr/bin/env python3
"""Learn a handwriting from photos and write new text with it."""
import argparse
import json
import shutil
import sys
from pathlib import Path

try:
    import cv2  # noqa: F401
    import numpy  # noqa: F401
    from PIL import ImageColor
except ImportError as e:
    sys.exit(f"missing package ({e.name}). Run: python -m pip install numpy opencv-python-headless pillow")

import app
import picker
import reader
import templates
import writer
from store import HOME, Store, forms, learn, note, reading, ready_copy, request, sheet, text_of

COLORS = {"blue": "#182a78", "black": "#1c1c20", "red": "#a81c24", "green": "#14613a"}
LOOKS = ("tidy", "natural", "hurried")
PRESS = ("none", "light", "medium", "strong")


def do_read(a):
    text = Path(a.text).read_text("utf-8-sig")
    crop = [int(v) for v in a.crop.split(",")] if a.crop else None
    app.beat()
    store = Store(a.name, create=True)
    note("cut", hand=a.name)
    ids, replaced, problems = learn(store, a.photo, text, crop)
    if replaced:
        print("this photo was read before; its old pieces were replaced")
    note("cutdone", hand=a.name, n=len(ids))
    out = store.dir / "sheet.png"
    sheet(store, ids, out)
    unsure = [i for i in ids if store.data["pieces"][i]["unsure"]]
    print(f"cut {len(ids)} pieces, {sum(len(store.data['pieces'][i]['toks']) for i in ids)} letters")
    print("  ".join(f"{i}:{text_of(store.data['pieces'][i])}" for i in ids))
    for p in problems:
        print("skipped", p)
    print(f"unsure: {' '.join(unsure) or 'none'}")
    odd = [i for i in ids if store.data["pieces"][i].get("odd") and i not in unsure]
    print(f"look different from the other samples: {' '.join(odd) or 'none'}")
    print(f"look at {out} and correct it with fix. After the last photo run: ready --name \"{a.name}\"")


def do_fix(a):
    store = Store(a.name)
    if a.id not in store.data["pieces"]:
        sys.exit(f"there is no piece {a.id}")
    if a.skip:
        store.data["pieces"][a.id]["status"] = "skip"
    else:
        err = store.set_text(a.id, a.text) if a.text else None
        if err:
            sys.exit(err)
        err = store.set_whole(a.id, None if a.whole == "all" else a.whole) if a.whole else None
        if err:
            sys.exit(err)
        store.data["pieces"][a.id].update(status="ok", unsure=False, odd=False)
    store.save()
    if a.skip:
        picker.pick(store)  # a spare sample may take its place
    print("saved")


def do_accept(a):
    store = Store(a.name)
    n = 0
    for i in picker.pick(store):
        p = store.data["pieces"][i]
        if not p["unsure"] and not p.get("odd"):
            p["status"] = "ok"
            n += 1
    store.save()
    states = [p["status"] for p in store.data["pieces"].values()]
    print(f"using {states.count('ok')} pieces ({n} rare ones not checked), {states.count('new')} still need an answer")


def do_look(a):
    store = Store(a.name)
    if a.forms:
        app.beat()
        note("look", hand=a.name)
        files = forms(store, store.dir)
        print("\n".join(map(str, files)) + "\nEach row is one letter form, drawn as it will be written. Where a picture has a bit of "
              "a neighbour or lost a part, run: fix ID --whole LETTER")
        return
    if not a.letter:
        sys.exit("say which letter, or use --forms")
    ids = [i for i, p in store.data["pieces"].items() if p["status"] == "ok" and a.letter in p["toks"]]
    if not ids:
        sys.exit(f"no sample of {a.letter} is in use")
    out = store.dir / "look.png"
    sheet(store, ids, out)
    print(f"{len(ids)} pieces with {a.letter}: {' '.join(ids)}\nlook at {out}, then drop the wrong ones: fix ID --skip")


def do_show(a):
    store = Store(a.name)
    count, new, spare = {}, 0, 0
    for p in store.data["pieces"].values():
        new += p["status"] == "new"
        spare += p["status"] == "spare"
        if p["status"] == "ok":
            for t in p["toks"]:
                count[t] = count.get(t, 0) + 1
    print("shapes per letter:", " ".join(f"{t}={count[t]}" for t in sorted(count)) or "none")
    if new:
        print(f"{new} pieces are not confirmed yet and are not used")
    if spare:
        print(f"{spare} pieces were set aside because their letters have enough samples ")
    if count:
        hand = store.hand(0)
        for label, chars in (("Arabic", "ابتثجحخدذرزسشصضطظعغفقكلمنهويةىءأإآؤئ"), ("English", "abcdefghijklmnopqrstuvwxyz")):
            print(f"{label} letters it cannot write yet:", " ".join(hand.missing(" ".join(chars))) or "none")


def do_write(a):
    text = Path(a.text).read_text("utf-8-sig")
    try:
        color = ImageColor.getrgb(COLORS.get(a.color, a.color))[:3]
    except ValueError:
        sys.exit(f"unknown color {a.color}. Use {', '.join(COLORS)} or #rrggbb")
    store = Store(a.name)
    hand = store.hand(a.seed)
    spacing, size, margin, base = a.spacing, a.size, a.margin, None
    pen_rules = writer.DEFAULT_PEN_RULES if a.pen_rules else None
    if a.fit_pages is not None:
        try:
            fit = writer.fit_pages(
                hand, text, a.fit_pages, kind=a.paper, page=a.page,
                spacing_mm=spacing, size_mm=size, margin_mm=margin,
                align=a.align, look=LOOKS.index(a.look), press=PRESS.index(a.press),
                diacritics=a.diacritics, fatigue=a.fatigue, pen_rules=pen_rules,
            )
        except writer.MissingLetters as e:
            sys.exit(f"nothing was written. No sample of: {' '.join(e.items)}\n"
                     "Add a photo that has them, or change the text")
        if fit is None:
            sys.exit(f"could not fit text into {a.fit_pages} page(s) within readable bounds")
        spacing, size, margin = fit["spacing_mm"], fit["size_mm"], fit["margin_mm"]
        base = fit["base"]
    try:
        pages = writer.write(hand, text, a.out, a.paper, color, spacing, size, margin, a.align, a.page,
                             LOOKS.index(a.look), PRESS.index(a.press), diacritics=a.diacritics, fatigue=a.fatigue,
                             quality=a.quality, pen_rules=pen_rules, old=base)
    except writer.MissingLetters as e:
        sys.exit(f"nothing was written. No sample of: {' '.join(e.items)}\n"
                 "Add a photo that has them, or change the text")
    if a.preview:
        pages[0].reduce(2).save(a.preview)
    if a.photo:
        out = Path(a.photo)
        for n, p in enumerate(pages):
            f = out.with_stem(f"{out.stem}-{n + 1}") if len(pages) > 1 else out
            writer.photo(p, n + 1).save(f, quality=90)
            print(f"wrote {f}")
    print(f"wrote {a.out} ({len(pages)} page{'s' if len(pages) > 1 else ''})")


def do_app(a):
    app.serve(a.lang, not a.no_open)


def do_wait(a):
    app.wait(a.seconds)


def do_ready(a):
    store = Store(a.name)
    ask = picker.pick(store)
    job = store.job()
    note("ready", hand=a.name)
    if job:
        store.set_job(dict(job, state="check") if ask else None)
    print(f"the page now asks the user about {len(ask)} pieces" if ask else "nothing to ask, the handwriting is saved")


def do_text(a):
    text = sys.stdin.buffer.read().decode("utf-8-sig") if a.file == "-" else Path(a.file).read_text("utf-8-sig")
    d = request()
    if d.get("state") != "reading":
        sys.exit("the user stopped this, so the page does not take the text. Run wait again")
    if not text.strip():
        sys.exit("the text is empty")
    request(dict(d, state="done", text=text))
    if d.get("key"):
        reading(d["key"], text)
    note("textdone")
    print("the page shows the text")


def do_problem(a):
    store = Store(a.name, create=True)
    store.set_job(dict(store.job() or {"photos": []}, state="error", error=a.message))
    print("the page shows it")


def do_delete(a):
    store = Store(a.name)
    if not a.yes:
        sys.exit(f"this deletes {store.dir}. Add --yes if the user asked for it")
    shutil.rmtree(store.dir)
    ready_copy(a.name).unlink(missing_ok=True)
    print("deleted")


def _paper_arg(val: str) -> str:
    if val in ("white", "lined", "grid"):
        return val
    if val.startswith("template:") and templates.is_valid_id(val[len("template:"):]):
        return val
    raise argparse.ArgumentTypeError("choose white, lined, grid, or template:<12-hex-id>")


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(required=True)

    def cmd(name, fn, text):
        c = sub.add_parser(name, help=text)
        c.add_argument("--name", default="me", help="which handwriting (default: me)")
        c.set_defaults(fn=fn)
        return c
    c = cmd("read", do_read, "cut a photo into letters")
    c.add_argument("photo")
    c.add_argument("--text", required=True, help="file with what the photo says, one line per written line")
    c.add_argument("--crop", help="x,y,width,height of the writing in the photo")
    c = cmd("app", do_app, "open the page: add photos, check letters, write, save a PDF")
    c.add_argument("--lang", choices=["ar", "en"], help="change the language of the page (English at first, then what the user chose)")
    c.add_argument("--no-open", action="store_true")
    c = cmd("wait", do_wait, "wait until the page has photos for the agent to read")
    c.add_argument("--seconds", type=int, default=0, help="give up after this long (default: never)")
    cmd("ready", do_ready, "all photos are read: let the page ask about unclear letters")
    c = cmd("text", do_text, "give the page the text of a file the user asked for")
    c.add_argument("file", help="a UTF-8 text file, or - to read the text from the input")
    c = cmd("problem", do_problem, "tell the user on the page why the photos cannot be used")
    c.add_argument("message")
    c = cmd("fix", do_fix, "correct one piece from the chat")
    c.add_argument("id")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--text")
    g.add_argument("--skip", action="store_true")
    c.add_argument("--whole", nargs="?", const="all", metavar="LETTERS",
                   help="these letters are cut wrong (default: all): use them only when the whole piece is written")
    cmd("accept", do_accept, "use every clear piece without asking")
    c = cmd("look", do_look, "show the samples in use for one letter")
    c.add_argument("letter", nargs="?")
    c.add_argument("--forms", action="store_true", help="every Arabic letter form, as it will be written")
    cmd("show", do_show, "list what the handwriting can write")
    c = cmd("write", do_write, "write a text file to PDF")
    c.add_argument("text")
    c.add_argument("--out", default="handwriting.pdf")
    c.add_argument("--paper", type=_paper_arg, default="white", help="white, lined, grid, or template:<id>")
    c.add_argument("--page", choices=list(writer.PAGES), default="a4")
    c.add_argument("--color", default="blue")
    c.add_argument("--spacing", type=float, help="mm between lines")
    c.add_argument("--size", type=float, help="height of a small letter in mm")
    c.add_argument("--margin", type=float, help="side margins in mm")
    c.add_argument("--align", choices=["auto", "left", "right"], default="auto", help="auto: Arabic right, other left")
    c.add_argument("--look", choices=LOOKS, default="natural", help="how far lines and words stray from a tidy page")
    c.add_argument("--press", choices=PRESS, default="medium", help="how much darker some words and letters are, as under a harder pen")
    c.add_argument("--photo", help="also save every page as a photo of the paper, for sending instead of printing")
    c.add_argument("--seed", type=int)
    c.add_argument("--preview", help="also save page 1 as an image")
    c.add_argument("--diacritics", action="store_true", help="render Arabic diacritics (tashkeel)")
    c.add_argument("--fatigue", action="store_true", help="simulate progressive hand fatigue across pages")
    c.add_argument("--quality", choices=list(writer.PDF_PRESETS), default="print",
                   help="PDF quality/DPI preset: print (300 DPI), balanced (200 DPI), compact (150 DPI)")
    c.add_argument("--fit-pages", type=int, metavar="N", help="auto-adjust size, spacing, and margins to fit N pages")
    c.add_argument("--pen-rules", action="store_true", help="color headings, questions, and equations automatically like a notebook")
    c = cmd("delete", do_delete, "delete a saved handwriting")
    c.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except (reader.ReadError, OSError, ValueError) as e:
        sys.exit(str(e))
    return 0


if __name__ == "__main__":
    main()
