"""Decide which samples to use without asking, and which few the user has to check."""
import numpy as np

import reader
import script as S

ENOUGH = 5    # with this many clear samples a letter needs no questions
KEEP = 15     # shapes kept for each letter
SCARCE = 1    # an unclear piece is worth a question only if its letter has no clear one


def typical(store, ids):
    """How much each letter of these pieces looks like the others of its kind: {(piece, position): score}."""
    groups, out = {}, {}
    for i in ids:
        p = store.data["pieces"][i]
        ks = S.keys(p)[::-1] if S.is_arabic(p["toks"][0]) else S.keys(p)
        for n, (k, (_, v)) in enumerate(zip(ks, reader.portraits(store.load(i)))):
            groups.setdefault(k, []).append((i, n, v))
    for k, rows in groups.items():
        near = np.array([v for *_, v in rows])
        near = near @ near.T
        np.fill_diagonal(near, 0)
        top = np.sort(near, 1)[:, -min(5, len(rows)):].mean(1)
        for (i, n, _), s in zip(rows, top):
            out.setdefault(i, []).append((k, float(s)))
    return out


def pick(store):
    """Accept the clearest samples of common letters, set the rest aside. Returns the pieces to ask about."""
    pieces = store.data["pieces"]
    open_ = [i for i, p in pieces.items() if p["status"] in ("new", "spare")]
    clear = [i for i in open_ if not pieces[i]["unsure"] and not pieces[i].get("odd")]
    # joined Latin letters are cut wrongly more often, so they do not count as clear
    clear = [i for i in clear if S.is_arabic(pieces[i]["toks"][0]) or len(pieces[i]["toks"]) == 1]
    have, could = {}, {}
    for i, p in pieces.items():
        if p["status"] == "ok":
            for k in S.keys(p):
                have[k] = have.get(k, 0) + 1
    for i in clear:
        for k in S.keys(pieces[i]):
            could[k] = could.get(k, 0) + 1

    def total(k):
        return have.get(k, 0) + could.get(k, 0)
    common = [i for i in clear if all(total(k) >= ENOUGH for k in S.keys(pieces[i]))]
    if any(have.get(k, 0) < KEEP for i in common for k in S.keys(pieces[i])):
        scores = typical(store, common)
        for i in sorted(common, key=lambda i: -min(s for _, s in scores[i])):
            ks = S.keys(pieces[i])
            if any(have.get(k, 0) < KEEP for k in ks):
                pieces[i].update(status="ok", auto=True)
                for k in ks:
                    have[k] = have.get(k, 0) + 1
    ask = []
    for i in open_:
        p = pieces[i]
        if p["status"] == "ok":
            continue
        least = min(total(k) for k in S.keys(p))
        needed = least < ENOUGH if i in clear or (p.get("odd") and not p["unsure"] and len(p["toks"]) == 1) \
            else least < SCARCE
        p["status"] = "new" if needed else "spare"
        if needed:
            ask.append(i)
    store.save()
    return ask
