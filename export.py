"""export.json: the versioned contract Birdbook reads. Must not import server, pipeline or torch: it is also a CLI.

    python -m export --all          rewrite export.json for every finished outing
    python -m export <outing id>... just these

Schema history (additive only; readers of an older schema keep working):
  1  first contract
  2  photos[].has_gps, photos[].sha1, birds[].weak (added while still labelled 1). photos[].sha1 is the original file's,
     taken at import (state photos[].sha1), even when only the preview is left; except photos imported before that
     whose original was already gone: those keep the preview's sha1 they had under schema 1.
"""
import argparse
import hashlib
import json
import os
import sys
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image
from pillow_heif import register_heif_opener

import taxonomy

register_heif_opener()  # HEIC originals (pipeline registers it too; this module must not need pipeline)
SCHEMA = 2
OUTINGS = Path(__file__).parent / "outings"


# Birdlist's review page hides 'weak' boxes (static/index.html: MIN_DET, MIN_BIRD, MIN_SHOW_PX, weak()).
# Keep these in step with it: Birdbook skips weak boxes so it never offers a bird the owner never saw.
MIN_DET, MIN_BIRD, MIN_SHOW_PX = 0.3, 0.5, 80


def weak(d):
    """The page's weak() rule. Missing det/bird/px count as passing (user-drawn boxes lack them);
    a box the owner confirmed (user) is never weak."""
    if d.get("user"):
        return False
    return bool(d.get("det", 1) < MIN_DET or d.get("bird", 1) < MIN_BIRD or d.get("px", 999) < MIN_SHOW_PX
                or d.get("reflection"))


def photo_picks(state, counts):
    """code -> (photo ids for eBird, reconstructed). final.photos, else stars, else best box by area x confidence.
    Key presence decides, not truthiness: an owner who removed every photo ([] in final or stars) gets none."""
    best = {}
    for ph in state["photos"]:
        for d in [] if ph.get("ignored") else ph["dets"]:
            if d.get("code") in counts:
                score = d["w"] * d["h"] * (1 if d["user"] else d["guesses"][0]["p"] if d.get("guesses") else 0)
                if score > best.get(d["code"], (-1, None))[0]:
                    best[d["code"]] = (score, ph["id"])
    final = state.get("final") or {}
    stars = state.get("stars") or {}
    picks = {}
    for code in counts:
        if "photos" in final.get(code, {}):
            picks[code] = (final[code]["photos"], False)
        elif code in stars:
            picks[code] = (stars[code], True)
        else:
            picks[code] = ([best[code][1]] if code in best else [], True)
    return picks


def file_facts(f, original):
    """(w, h, has_gps) of a local file. w, h as displayed, after EXIF rotation (orientations 5-8 swap them).
    has_gps: the original carried an EXIF GPS latitude; None when only the preview copy is left (unknown).
    Coordinates themselves are never read out."""
    with Image.open(f) as im:
        w, h = im.size
        ex = im.getexif()
        if ex.get(274) in (5, 6, 7, 8):
            w, h = h, w
        has_gps = 2 in ex.get_ifd(0x8825) if original else None
    return w, h, has_gps


def sha1_file(f):
    """sha1 hex of a file, read in chunks (originals run to tens of MB)."""
    with open(f, "rb") as fh:
        return hashlib.file_digest(fh, "sha1").hexdigest()


def photo_facts(f, original, old, new, sha1=None):
    """(w, h, has_gps, sha1), cached by (path, size, mtime) so repeat exports don't re-read big files.
    sha1: the original's, taken at import (ph["sha1"]); when given, the file is never hashed and it wins."""
    st = f.stat()
    key = f"{f}|{st.st_size}|{st.st_mtime_ns}|{int(original)}"
    hit = old.get(key)
    if hit and (sha1 is None or hit[3] == sha1):
        new[key] = hit
    else:
        new[key] = [*(hit[:3] if hit else file_facts(f, original)), sha1 or hashlib.sha1(f.read_bytes()).hexdigest()]
    return new[key]


def tz_name(lat, lng):
    if lat is None or lng is None:
        return None
    from timezonefinder import TimezoneFinder
    return TimezoneFinder().timezone_at(lat=float(lat), lng=float(lng))


def build(state, outing_dir, counts):
    outing_dir = Path(outing_dir)
    m = state["meta"]
    tz = tz_name(m.get("lat"), m.get("lng"))
    shift = timedelta(minutes=m.get("clock_offset_min") or 0)
    photos = []
    cf = outing_dir / ".export_cache.json"
    try:
        old = json.loads(cf.read_text())
    except Exception:
        old = {}
    cache = {}  # only entries for the photos still present
    for ph in state["photos"]:
        f = Path(ph["src"])
        original = f.exists()
        if not original:
            f = outing_dir / "preview" / f"{ph['id']}.jpg"
        # sha1 identifies the original: ph["sha1"] (hashed at import) when present, else the original if it is still
        # there. Only a photo imported before import-time hashing whose original is gone (no ph["sha1"]) still gets
        # its preview's hash, as under schema 1, so the identity Birdbook already holds for it does not change.
        w, h, has_gps, sha1 = photo_facts(f, original, old, cache, ph.get("sha1"))
        t = datetime.fromisoformat(ph["time"]) + shift if ph.get("time") else None
        if t and tz:
            t = t.replace(tzinfo=ZoneInfo(tz))
        birds = [dict(box=[d["x"], d["y"], d["w"], d["h"]], code=d["code"],
                      p=1.0 if d["user"] else d["guesses"][0]["p"] if d.get("guesses") else 0.0, user=bool(d["user"]), weak=weak(d))
                 for d in ph["dets"] if d.get("code")]
        photos.append(dict(id=ph["id"], name=ph["name"], time=t.isoformat() if t else None,
                           media_key=ph.get("media_key"), base_url=ph.get("base_url"),
                           album_w=ph.get("album_w"), album_h=ph.get("album_h"),
                           file=str(f), file_w=w, file_h=h, has_gps=has_gps, sha1=sha1,
                           ignored=bool(ph.get("ignored")), birds=birds,
                           **(dict(album_gone=True) if ph.get("album_gone") else {})))
    if cache != old:
        tmp = _tmp(cf)
        tmp.write_text(json.dumps(cache))
        tmp.replace(cf)
    version, inferred = taxonomy.taxonomy_version()
    picks = photo_picks(state, counts)
    return dict(schema=SCHEMA, outing_id=state["id"], name=state["name"], album_url=state.get("album_url"),
                location=m.get("location"), lat=m.get("lat"), lng=m.get("lng"), tz=tz,
                taxonomy=dict(version=version, inferred=inferred),
                checklist={c: dict(count=n, ebird_photos=picks[c][0], picks_reconstructed=picks[c][1])
                           for c, n in counts.items()},
                photos=photos)


def _tmp(f):
    """A temp name next to f, unique per process and thread: the server and this CLI may write at the same time."""
    return f.with_name(f".{f.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def write(state, outing_dir, counts):
    out = Path(outing_dir) / "export.json"
    tmp = _tmp(out)  # Birdbook may read while we write: never let it see half a file
    tmp.write_text(json.dumps(build(state, outing_dir, counts), indent=1))
    tmp.replace(out)
    return out


def checklist(state, min_det):
    """Fallback for an export the page didn't prepare: max per photo of confident boxes, no flocks or stops."""
    per_photo = defaultdict(Counter)
    for ph in state["photos"]:
        for d in [] if ph.get("ignored") else ph["dets"]:
            if d.get("code") and (d["user"] or (d["det"] >= max(min_det, 0.4) and d["guesses"][0]["p"] >= 0.6
                                                and d.get("px", 999) >= 120 and d.get("bird", 1) >= 0.5
                                                and not d.get("reflection"))):
                per_photo[ph["id"]][d["code"]] += 1
    auto = Counter()
    for c in per_photo.values():
        for code, n in c.items():
            auto[code] = max(auto[code], n)
    for code in state["extra"]:
        auto.setdefault(code, 1)
    counts = {code: state["counts"].get(code, n) for code, n in auto.items()}
    return {c: n for c, n in counts.items() if n}


def export_counts(state, min_det):
    final = state.get("final") or {c: dict(n=n, comment="") for c, n in checklist(state, min_det).items()}
    return final, {c: f["n"] for c, f in final.items() if f["n"]}


def write_outing(outing_dir):
    """What the server does after each save: rewrite export.json from state.json if the checklist is finished.
    Returns the path written, or None for an outing not finished yet."""
    outing_dir = Path(outing_dir)
    state = json.loads((outing_dir / "state.json").read_text())
    if not state.get("final"):
        return None
    return write(state, outing_dir, export_counts(state, 0.3)[1])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m export", description="Rewrite export.json from state.json.")
    ap.add_argument("ids", nargs="*", help="outing ids (folder names under outings/)")
    ap.add_argument("--all", action="store_true", help="every outing with a state.json")
    ap.add_argument("--outings", default=str(OUTINGS), help="outings folder (default: %(default)s)")
    a = ap.parse_args(argv)
    root = Path(a.outings)
    if a.all == bool(a.ids):
        ap.error("give outing ids or --all")
    dirs = sorted(d for d in root.iterdir() if d.name != "_uploads" and (d / "state.json").exists()) if a.all \
        else [root / i for i in a.ids]
    failed = 0
    for d in dirs:
        try:
            out = write_outing(d)
            print(f"{d.name}: {'wrote ' + str(out) if out else 'skipped (checklist not finished)'}")
        except Exception as e:
            failed += 1
            print(f"{d.name}: FAILED {type(e).__name__}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
