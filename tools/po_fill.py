"""Catching the translations up with messages.pot (a development tool; Babel from requirements-dev.txt).

New text is English-only in development until the next catch-up. Then, after the pybabel extract / update in
babel.cfg:

    python -I tools/po_fill.py check              # per language: missing / empty / fuzzy / obsolete; exit 1 if any
    python -I tools/po_fill.py dump de > todo.json    # what de still needs: empty, partly empty or fuzzy entries
    python -I tools/po_fill.py apply de done.json     # the same list, each with "string" filled in

`string` is a str, or for a plural message a list with one form per plural form of the language. Applying clears
the fuzzy flag. Then: pybabel compile -d app/translations."""
import json
import pathlib
import sys

from babel.messages.pofile import read_po, write_po

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIR = ROOT / "app" / "translations"


def _po(lang):
    return DIR / lang / "LC_MESSAGES" / "messages.po"


def _read(path):
    with open(path, "rb") as f:
        return read_po(f)


def _write(cat, path):
    with open(path, "wb") as f:
        write_po(f, cat, width=76)


def _key(m):
    return m.id if isinstance(m.id, str) else m.id[0]


def _done(m):
    s = m.string if isinstance(m.string, (list, tuple)) else [m.string]
    return all(s) and not m.fuzzy


def langs():
    return sorted(p.name for p in DIR.iterdir() if p.is_dir())


def check():
    pot = {_key(m) for m in _read(DIR / "messages.pot") if m.id}
    behind = False
    for lang in langs():
        cat = _read(_po(lang))
        have = {_key(m): m for m in cat if m.id}
        missing = sum(1 for k in pot if k not in have)
        empty = sum(1 for k in pot if k in have and not have[k].fuzzy and not _done(have[k]))
        fuzzy = sum(1 for k in pot if k in have and have[k].fuzzy)
        row = (missing, empty, fuzzy, len(cat.obsolete))
        behind |= any(row)
        print(f"{lang:11} missing={row[0]:4} empty={row[1]:4} fuzzy={row[2]:4} obsolete={row[3]:4}")
    return 1 if behind else 0


def dump(lang):
    cat = _read(_po(lang))
    todo = [{"id": m.id if isinstance(m.id, str) else list(m.id), "context": m.context,
             "comments": list(m.auto_comments), "flags": sorted(m.flags),
             "old": m.string if isinstance(m.string, str) else list(m.string)}
            for m in cat if m.id and not _done(m)]
    json.dump({"lang": lang, "plural_forms": cat.num_plurals, "todo": todo}, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


def apply(lang, path):
    cat = _read(_po(lang))
    with open(path, encoding="utf-8") as f:
        done = json.load(f)
    done = done["todo"] if isinstance(done, dict) else done
    n = 0
    for d in done:
        mid = d["id"] if isinstance(d["id"], str) else tuple(d["id"])
        m = cat.get(mid, context=d.get("context"))
        if m is None or not d.get("string"):
            continue
        s = d["string"]
        if isinstance(m.id, (list, tuple)):
            s = list(s) if isinstance(s, list) else [s]
            if len(s) != cat.num_plurals:
                sys.exit(f"{lang}: {m.id[0]!r} needs {cat.num_plurals} plural forms, got {len(s)}")
            m.string = tuple(s)
        else:
            m.string = s
        m.flags.discard("fuzzy")
        m.previous_id = []
        n += 1
    cat.obsolete.clear()
    _write(cat, _po(lang))
    print(f"{lang}: {n} applied", file=sys.stderr)
    return 0


if __name__ == "__main__":
    cmd, *args = sys.argv[1:] or ["check"]
    sys.exit({"check": check, "dump": dump, "apply": apply}[cmd](*args))
