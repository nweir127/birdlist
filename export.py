"""export.json: the versioned contract Birdbook reads. Pure functions; must not import server."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

import pipeline as P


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


def photo_facts(f, original, old, new):
    """(w, h, has_gps, sha1), cached by (path, size, mtime) so repeat exports don't re-read big files."""
    st = f.stat()
    key = f"{f}|{st.st_size}|{st.st_mtime_ns}|{int(original)}"
    new[key] = old.get(key) or [*file_facts(f, original), hashlib.sha1(f.read_bytes()).hexdigest()]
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
        w, h, has_gps, sha1 = photo_facts(f, original, old, cache)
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
                           ignored=bool(ph.get("ignored")), birds=birds))
    if cache != old:
        tmp = cf.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache))
        tmp.replace(cf)
    version, inferred = P.taxonomy_version()
    picks = photo_picks(state, counts)
    return dict(schema=1, outing_id=state["id"], name=state["name"], album_url=state.get("album_url"),
                location=m.get("location"), lat=m.get("lat"), lng=m.get("lng"), tz=tz,
                taxonomy=dict(version=version, inferred=inferred),
                checklist={c: dict(count=n, ebird_photos=picks[c][0], picks_reconstructed=picks[c][1])
                           for c, n in counts.items()},
                photos=photos)


def write(state, outing_dir, counts):
    out = Path(outing_dir) / "export.json"
    tmp = out.with_suffix(".json.tmp")  # Birdbook may read while we write: never let it see half a file
    tmp.write_text(json.dumps(build(state, outing_dir, counts), indent=1))
    tmp.replace(out)
    return out
