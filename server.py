"""Birdlist POC: folder of bird photos -> reviewed eBird checklist + media sorted for upload."""
import csv
import io
import json
import logging
import re
import shutil
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from PIL import Image, UnidentifiedImageError

import camera_clock
import export
import pipeline as P
from album_match import apply_album, match_album, match_items, probe, sync_album

HERE = Path(__file__).parent
log = logging.getLogger("birdlist")
OUTINGS = HERE / "outings"
CAMERAS = P.DATA / "cameras.json"
EXTS = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"}
OUTINGS.mkdir(exist_ok=True)

app = FastAPI()
models = None
models_ready = threading.Event()
lock = threading.Lock()
TAX = P.taxonomy()
TAX_BY_CODE = {r["SPECIES_CODE"]: r for r in TAX.values()}
# How counts may combine across stops (see the count rules in index.html):
# 'once': big or mobile birds that patrol a site, likely the same bird seen again; never summed unless the user says so.
# 'territory': small birds holding fixed territories along a path; summing separate stops is reasonable.
# everything else ('flock') can be summed only when the user confirms the flocks were separate.
ONCE_FAMILIES = {"Accipitridae", "Falconidae", "Pandionidae", "Cathartidae", "Ardeidae", "Laridae", "Pelecanidae",
                 "Phalacrocoracidae", "Threskiornithidae", "Sulidae", "Gaviidae", "Corvidae", "Hirundinidae",
                 "Apodidae", "Tytonidae", "Strigidae", "Ciconiidae", "Gruidae"}
TERRITORY_FAMILIES = {"Passerellidae", "Troglodytidae", "Parulidae", "Tyrannidae", "Mimidae", "Regulidae",
                      "Cisticolidae", "Paridae", "Aegithalidae", "Sittidae", "Certhiidae", "Polioptilidae",
                      "Picidae", "Trochilidae", "Paradoxornithidae", "Cardinalidae", "Vireonidae", "Turdidae"}


def _load_models():
    global models
    models = P.Models()
    models_ready.set()


threading.Thread(target=_load_models, daemon=True).start()


# ---------- persistence ----------

def odir(oid):
    d = OUTINGS / oid
    if not d.exists():
        raise HTTPException(404)
    return d


def read_state(oid):
    return json.loads((odir(oid) / "state.json").read_text())


def write_state(oid, state):
    with lock:
        tmp = odir(oid) / "state.json.tmp"
        tmp.write_text(json.dumps(state))
        tmp.replace(odir(oid) / "state.json")
    schedule_export(oid)


EXPORT_DELAY = 2.0
_export_timers = {}


def schedule_export(oid):
    """Keep export.json current: one rewrite EXPORT_DELAY s after the last save of an outing. Never raises."""
    def run():
        try:
            _export_timers.pop(oid, None)
            export.write_outing(odir(oid))  # the same call as `python -m export`
        except Exception:
            log.exception("background export.json write failed for %s", oid)
    with _timer_lock:
        old = _export_timers.pop(oid, None)
        if old:
            old.cancel()
        t = _export_timers[oid] = threading.Timer(EXPORT_DELAY, run)
        t.daemon = True
        t.start()


_timer_lock = threading.Lock()


def cameras():
    return json.loads(CAMERAS.read_text()) if CAMERAS.exists() else {}


# ---------- location ----------

# Names that say nothing about where, like the "Outing 11/25/2026" given to loose photos.
GENERIC = re.compile(r"^(outing|photos?|pictures?|pics|images?|birds?|birding|untitled( folder)?|new folder|"
                     r"img|dscf?|dcim|camera|export(ed)?|downloads?|google photos album)\b", re.I)


def past_place(q):
    """A location from an earlier outing whose name starts the same way, e.g. "Bedwell" -> Bedwell Bayfront Park.
    Earlier outings' locations have usually been checked, which a geocoder lookup of one word hasn't."""
    word = q.split()[0].lower() if q.split() else ""
    for d in sorted(OUTINGS.iterdir(), reverse=True):
        f = d / "state.json"
        if not word or not f.exists():
            continue
        s = json.loads(f.read_text())
        m = s["meta"]
        first = lambda t: (t.split() or [""])[0].lower()
        if m.get("lat") is not None and word in (first(s["name"]), first(m["location"])):
            return dict(name=m["location"], lat=m["lat"], lng=m["lng"], state=m["state"], country=m["country"])
    return None


def guess_place(name):
    q = re.sub(r"\b\d{1,2}[-_./]\d{1,2}[-_./]\d{2,4}\b", "", name).strip(" -_")
    if not q or GENERIC.match(q):
        return dict(name="" if not q or q.lower().startswith("outing") else q, lat=None, lng=None, state="", country="")
    if hit := past_place(q):
        return hit
    try:
        r = httpx.get("https://nominatim.openstreetmap.org/search",
                      params=dict(q=q, format="json", limit=1, addressdetails=1),
                      headers={"User-Agent": "birdlist-poc"}, timeout=15)
        hit = r.json()[0]
    except Exception:
        return dict(name=q, lat=None, lng=None, state="", country="")
    iso = hit.get("address", {}).get("ISO3166-2-lvl4", "")
    return dict(name=q, lat=float(hit["lat"]), lng=float(hit["lon"]),
                state=iso.split("-")[-1] if iso else "",
                country=hit.get("address", {}).get("country_code", "").upper())


# ---------- processing ----------

def process(oid, only=None):
    """Find and identify the birds in every photo not done yet, so it can pick up where a stopped run left off.
    only: a set of photo ids (photos just added to the outing); every other photo, the species list and the stops
    already worked out are left alone. Whatever goes wrong, the outing ends up not processing, with the reason in
    state["error"]."""
    try:
        _process(oid, only)
    except Exception as e:
        cur = read_state(oid)
        cur["error"] = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
        write_state(oid, cur)
    finally:
        cur = read_state(oid)
        cur["processing"] = False
        write_state(oid, cur)


def _process(oid, only=None):
    d = odir(oid)
    state = read_state(oid)
    models_ready.wait()
    meta = state["meta"]
    month = next((int(p["time"][5:7]) for p in state["photos"] if p.get("time")), None)
    if only and state.get("species"):  # photos added later: identify them against the list the rest used
        species = list(state["species"].values())
    else:
        try:
            species = P.regional_species(meta["lat"], meta["lng"], month=month)
        except Exception as e:
            raise RuntimeError(f"Couldn't get the species list from iNaturalist ({type(e).__name__}). "
                               "Check the internet connection and resume.") from e
        cur = read_state(oid)
        cur["species"] = {s["code"]: s for s in species}
        cur["species_at"] = [meta["lat"], meta["lng"]]
        write_state(oid, cur)
    frames = [None] * len(state["photos"])
    for i, ph in enumerate(state["photos"]):
        if only is not None and ph["id"] not in only:
            continue
        if ph["done"]:  # from an earlier run; its embedding is only needed for the stops
            f = d / "preview" / f"{ph['id']}.jpg"
            if f.exists():
                frames[i] = models.frame_embedding(Image.open(f).convert("RGB"))
            continue
        src = Path(ph["src"])
        try:
            img, _, _ = P.load(src)
            prev = img.copy()
            prev.thumbnail((2400, 2400))
            prev.save(d / "preview" / f"{ph['id']}.jpg", quality=85)
            prev.thumbnail((320, 320))
            prev.save(d / "thumb" / f"{ph['id']}.jpg", quality=75)
            frames[i] = models.frame_embedding(prev)
            dets = models.classify(img, models.detect(img), species)
            for k, det in enumerate(dets):
                det["id"] = f"{ph['id']}-{k}"
                det["user"] = False
            ph["dets"] = dets
            ph["done"] = True
        except Exception as e:  # keep going; show the error on that photo
            ph["error"] = str(e)
            ph["done"] = True
        cur = read_state(oid)  # merge: user may have edited earlier photos meanwhile
        cur["photos"][i].update({k: ph[k] for k in ("dets", "done", "error") if k in ph})
        write_state(oid, cur)
    cur = read_state(oid)
    if only is None:
        cur["auto_breaks"] = P.stop_breaks([p["time"] for p in cur["photos"]], frames)
    else:  # added photos sit at the end: keep the earlier photos' stops, work out stops among the new ones
        new = [i for i, p in enumerate(cur["photos"]) if p["id"] in only]
        if new:
            old = ((cur.get("auto_breaks") or []) + [True] * new[0])[:new[0]]
            cur["auto_breaks"] = old + P.stop_breaks([cur["photos"][i]["time"] for i in new], [frames[i] for i in new])
    cur["processing"] = False
    write_state(oid, cur)


def start_processing(oid):
    threading.Thread(target=process, args=(oid,), daemon=True).start()


def resume_stuck():
    """An outing still marked busy when the server starts was cut off by a restart: carry on with it."""
    for d in OUTINGS.iterdir():
        f = d / "state.json"
        if not f.exists():
            continue
        s = json.loads(f.read_text())
        if s.get("processing"):
            start_processing(s["id"])
        elif s.get("relabel"):
            threading.Thread(target=relabel, args=(s["id"],), daemon=True).start()


def load_photo(oid, ph):
    """The original if it's still where it was imported from, else the app's 2400px copy (fine for species ID)."""
    src = Path(ph["src"])
    return P.load(src if src.exists() else odir(oid) / "preview" / f"{ph['id']}.jpg")


def photo_entries(files, start, items_by_file=None, sha1s=None):
    """(photos, skipped, camera model) for these files in name order, with ids from p{start:04d} on.
    Each photo gets sha1, its original file's hash (from sha1s {path: hex} if given, else read here): the export's
    identity for the photo, which must not change if the original later goes and only the preview is left."""
    photos, model, skipped = [], None, []
    for f in sorted(files, key=lambda p: p.name):
        try:
            img = Image.open(f)
        except (UnidentifiedImageError, OSError) as e:
            skipped.append(dict(name=f.name, reason=str(e) or type(e).__name__))
            continue
        t = P.exif_time(img)
        gps = P.exif_gps(img)
        model = model or img.getexif().get(272)
        ph = dict(id=f"p{start + len(photos):04d}", name=f.name, src=str(f),
                  sha1=(sha1s or {}).get(f) or export.sha1_file(f),
                  time=t.isoformat() if t else None, gps=gps, dets=[], done=False)
        if t and (zone := camera_clock.exif_zone(img.getexif())) is not None:
            ph["camera_tz"] = zone
        if it := (items_by_file or {}).get(f.name):  # Google Photos identity, for downstream tools
            ph.update(media_key=it["media_key"], base_url=it["base_url"], album_w=it["width"], album_h=it["height"])
        photos.append(ph)
    return photos, skipped, model


def new_outing(name, files, album_url=None, items_by_file=None):
    oid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    d = OUTINGS / oid
    for sub in ("preview", "thumb"):
        (d / sub).mkdir(parents=True)
    photos, skipped, model = photo_entries(files, 0, items_by_file)
    if not photos:
        shutil.rmtree(d)
        raise HTTPException(400, "None of those files could be opened as photos: "
                                 + "; ".join(f"{s['name']} ({s['reason']})" for s in skipped[:5]))
    place = guess_place(name)
    gps = next((p["gps"] for p in photos if p["gps"]), None)
    if gps:
        place["lat"], place["lng"] = gps
    times = [p["time"] for p in photos if p["time"]]
    cam = (model or "unknown").strip()
    meta = dict(location=place["name"], lat=place["lat"], lng=place["lng"], state=place["state"],
                country=place["country"], camera=cam,
                camera_tz=camera_clock.outing_zone([p.get("camera_tz") for p in photos if p["time"]]),
                first=min(times) if times else None, last=max(times) if times else None,
                protocol="Traveling", observers=1, distance_mi="", complete=False, comments="")
    meta["clock_offset_min"] = camera_clock.correction(meta, cameras())
    state = dict(id=oid, name=name, meta=meta, photos=photos, species={}, counts={},
                 extra=[], stars={}, breaks={}, summable={}, via={}, auto_breaks=None, skipped=skipped, album_url=album_url,
                 processing=place["lat"] is not None, needs_place=place["lat"] is None, created=time.time())
    (d / "state.json").write_text(json.dumps(state))
    if state["processing"]:  # without a location there's no species list; wait for one on the Details page
        start_processing(oid)
    return oid


def unique(dest, name):
    """A path in dest for this file name that doesn't overwrite an earlier file of the same name."""
    target, k = dest / Path(name).name, 2
    while target.exists():
        target = dest / f"{Path(name).stem}-{k}{Path(name).suffix}"
        k += 1
    return target


# ---------- API ----------

@app.get("/", response_class=HTMLResponse)
def index():
    return (HERE / "static" / "index.html").read_text()


@app.get("/api/status")
def status():
    return dict(models=models_ready.is_set())


@app.get("/api/outings")
def list_outings():
    out = []
    for d in sorted(OUTINGS.iterdir(), reverse=True):
        if (d / "state.json").exists():
            s = json.loads((d / "state.json").read_text())
            out.append(dict(id=s["id"], name=s["name"], photos=len(s["photos"]),
                            done=sum(p["done"] for p in s["photos"])))
    return out


# ---------- Google Photos shared albums ----------

imports = {}  # job id -> progress, shown on the home page while originals download


def album_page(album_key, token, auth_key):
    """The album's next page of items, as the album page itself asks for it: (raw items, token of the page after or None)."""
    r = httpx.post("https://photos.google.com/_/PhotosUi/data/batchexecute", params={"rpcids": "snAcKc"},
                   data={"f.req": json.dumps([[["snAcKc", json.dumps([album_key, token, None, auth_key]), None, "generic"]]])},
                   timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    try:
        line = next(ln for ln in r.text.splitlines() if ln.startswith('[["wrb.fr"'))
        data = json.loads(json.loads(line)[0][2])
        return data[1] or [], data[2] or None
    except (StopIteration, ValueError, IndexError, TypeError) as e:
        raise ValueError("Google Photos didn't return the rest of that album. Try again in a few minutes.") from e


def album_items(url):
    """(title, [AlbumItem dict: media_key, base_url, width, height]) for a public Google Photos share link. Reads the item list the
    album page embeds (the first 300) and asks for the pages after it; an album that comes back short of Google's own
    count is an error, never a silent part. '=d' on a photo URL serves the original file with its EXIF."""
    r = httpx.get(url, follow_redirects=True, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    page = r.text
    m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel", page, re.S)
    if not m:
        raise ValueError("That link didn't open a shared album. In Google Photos, use Share → Create link.")
    data = json.loads(m.group(1))
    raw = {it[0]: it for it in data[1] or []}
    token = data[2] if len(data) > 2 else None
    seen = set()
    while token and token not in seen:
        seen.add(token)
        more, token = album_page(data[3][0], token, r.url.params.get("key"))
        raw.update((it[0], it) for it in more)
    total = data[3][21] if seen and len(data[3]) > 21 else None
    if token or (isinstance(total, int) and len(raw) < total):
        raise ValueError(f"Google Photos returned only {len(raw)} of that album's {total or 'many'} items. "
                         "Try again in a few minutes.")
    items = [dict(media_key=it[0], base_url=it[1][0], width=it[1][1], height=it[1][2]) for it in raw.values()]
    if not items:
        raise ValueError("That album has no photos.")
    return (data[3][1] if len(data) > 3 else None) or "Google Photos album", items


def download_items(job, items):
    """Originals of these album items into _uploads/<job>, in parallel: ([saved photo paths], {file name: item}).
    Counts imports[job]["done"] up as each lands; videos are dropped."""
    dest = OUTINGS / "_uploads" / job
    dest.mkdir(parents=True)
    items_by_file = {}

    def fetch(item):
        src, key = item["base_url"] + "=d", item["media_key"]
        with httpx.stream("GET", src, follow_redirects=True, timeout=120) as r:
            r.raise_for_status()
            fname = re.search(r'filename="([^"]+)"', r.headers.get("content-disposition", ""))
            name = Path(fname.group(1) if fname else f"{key}.jpg").name
            with lock:  # downloads run in parallel; claim the name before another thread does
                target = unique(dest, name)
                target.touch()
                items_by_file[target.name] = item
            with open(target, "wb") as out:
                for chunk in r.iter_bytes(1 << 20):
                    out.write(chunk)
        imports[job]["done"] += 1
        return target

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as pool:
        saved = [t for t in pool.map(fetch, items) if t.suffix.lower() in EXTS]
    return saved, items_by_file


def import_album(job, url):
    try:
        title, items = album_items(url)
        imports[job].update(total=len(items), name=title)
        saved, items_by_file = download_items(job, items)
        if not saved:
            raise ValueError("No photos in that album (videos are skipped).")
        imports[job]["id"] = new_outing(title, saved, album_url=url, items_by_file=items_by_file)
    except Exception as e:
        imports[job]["error"] = str(e)


@app.post("/api/outings/from-album")
def from_album(url: str = Form(...)):
    url = url.strip()
    if not re.match(r"https://(photos\.app\.goo\.gl|photos\.google\.com/share)/", url):
        raise HTTPException(400, "Paste a Google Photos shared album link (photos.app.goo.gl/…)")
    job = uuid.uuid4().hex[:8]
    imports[job] = dict(done=0, total=None, name=None, id=None, error=None)
    threading.Thread(target=import_album, args=(job, url), daemon=True).start()
    return dict(job=job)


def missing_items(photos, items):
    """Album items not yet in the outing: not one of its media keys and, for photos imported before media keys were
    kept, not the same file name and EXIF time (backfill's matching; costs a ranged GET per candidate)."""
    have = {p["media_key"] for p in photos if p.get("media_key")}
    new = [it for it in items if it["media_key"] not in have]
    keyless = [p for p in photos if not p.get("media_key")]
    if new and keyless:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(6) as pool:
            probes = list(pool.map(probe, new))
        known = {it["media_key"] for it in match_items(keyless, probes).values()}
        new = [it for it in new if it["media_key"] not in known]
    return new


def add_album_photos(job, oid, url):
    """Bring album photos the outing doesn't have yet into it, as new photos after the last, and identify just those."""
    try:
        _, items = album_items(url)
        new = missing_items(read_state(oid)["photos"], items)
        added = append_items(job, oid, url, new)
        imports[job].update(added=len(added), names=[p["name"] for p in added], id=oid)
    except Exception as e:
        imports[job]["error"] = str(e)


def append_items(job, oid, url, new):
    """Download these album items, append them to the outing as new photos and identify just those: [added photos]."""
    imports[job].update(phase="downloading", done=0, total=len(new))
    saved, items_by_file = download_items(job, new) if new else ([], {})
    d = odir(oid)
    sha1s = {f: export.sha1_file(f) for f in saved}  # before taking the lock: hashing big originals takes a while
    with lock:  # downloading took a while: re-read, append only, replace atomically
        state = read_state(oid)
        if new and (state.get("processing") or state.get("relabel")):
            raise RuntimeError("The outing started processing meanwhile; try again when it's done")
        have = {p["media_key"] for p in state["photos"] if p.get("media_key")}
        start = max((int(p["id"][1:]) for p in state["photos"]), default=-1) + 1
        fresh = [f for f in saved if items_by_file[f.name]["media_key"] not in have]
        added = photo_entries(fresh, start, items_by_file, sha1s)[0]
        changed = bool(added) or state.get("album_url") != url
        if changed:
            state["photos"] += added
            state["album_url"] = url
            if added:  # without a location nothing is identified yet; setting one does every photo
                state.update(processing=not state.get("needs_place"), error=None)
            tmp = d / "state.json.tmp"
            tmp.write_text(json.dumps(state))
            tmp.replace(d / "state.json")
    if changed:
        schedule_export(oid)
    imports[job].update(phase="identifying", pids=[p["id"] for p in added])
    if added and not state.get("needs_place"):
        process(oid, only={p["id"] for p in added})
        s = read_state(oid)
        if s.get("error") and not all(p["done"] for p in s["photos"] if p["id"] in imports[job]["pids"]):
            raise RuntimeError(f"Added {len(added)} photos, but identifying them stopped: {s['error']}")
    return added


@app.post("/api/outings/{oid}/add-from-album")
def add_from_album(oid: str, body: dict | None = None):
    """Add the album's photos that never made it into this outing. Review work on the existing photos is kept."""
    s = read_state(oid)
    url = ((body or {}).get("album") or "").strip()
    if url and not re.match(r"https://(photos\.app\.goo\.gl|photos\.google\.com/share)/", url):
        raise HTTPException(400, "Paste a Google Photos shared album link (photos.app.goo.gl/…)")
    url = url or s.get("album_url")
    if not url:
        raise HTTPException(400, "This outing has no Google Photos album link. Give one to add photos from.")
    check_outing_free(oid, s)
    job = uuid.uuid4().hex[:8]
    imports[job] = dict(done=0, total=None, name=s["name"], id=None, error=None, outing=oid)
    threading.Thread(target=add_album_photos, args=(job, oid, url), daemon=True).start()
    return dict(job=job)


def refresh_album(oid, url):
    """Re-read the outing's album and update its photos' album fields: sync_album's summary, {error}, or None."""
    if not url:
        return None
    try:
        _, items = album_items(url)
    except Exception as e:
        log.warning("album of %s not re-read: %s", oid, e)
        return dict(error="Couldn't read the Google Photos album, so changes made there since the import may be missing")
    with lock:  # reading the album took a moment: re-read, change only the album fields, replace atomically
        state = read_state(oid)
        if state.get("album_url") != url or state.get("processing") or state.get("relabel"):
            return None  # processing rewrites the state itself
        before = json.dumps(state)
        out = sync_album(state, items)
        if json.dumps(state) != before:
            tmp = odir(oid) / "state.json.tmp"
            tmp.write_text(json.dumps(state))
            tmp.replace(odir(oid) / "state.json")
    return out


ALBUM_LINK = re.compile(r"https://(photos\.app\.goo\.gl|photos\.google\.com/share)/\S+")


def check_outing_free(oid, s):
    if s.get("processing") or s.get("relabel"):
        raise HTTPException(409, "This outing is still being processed")
    if any(j.get("outing") == oid and not (j["id"] or j["error"]) for j in imports.values()):
        raise HTTPException(409, "Already changing this outing's photos; wait for that to finish")


def change_album(job, oid, url, items, add_missing):
    """Re-match the outing's photos to another album, then (add_missing) bring in the album's photos it lacks."""
    try:
        photos = read_state(oid)["photos"]
        imports[job].update(phase="matching", done=0, total=len(items))

        def tick():
            with lock:
                imports[job]["done"] += 1
        matches, _ = match_album(photos, items, probe, on_probe=tick)
        d = odir(oid)
        with lock:  # probing took a while: re-read, change only the album fields, replace atomically
            state = apply_album(read_state(oid), url, matches)
            tmp = d / "state.json.tmp"
            tmp.write_text(json.dumps(state))
            tmp.replace(d / "state.json")
        schedule_export(oid)
        result = dict(matched=len(matches), photos=len(state["photos"]),
                      unmatched=[p["name"] for p in state["photos"] if p["id"] not in matches], added=0, names=[])
        if add_missing:
            claimed = {it["media_key"] for it in matches.values()}
            added = append_items(job, oid, url, [it for it in items if it["media_key"] not in claimed])
            result.update(added=len(added), names=[p["name"] for p in added])
        imports[job].update(**result, id=oid)
    except Exception as e:
        imports[job]["error"] = str(e)


@app.post("/api/outings/{oid}/album")
def set_album(oid: str, body: dict):
    """Point the outing at another Google Photos album: re-match its photos to the album's (album fields only; review
    work is untouched) and, with add_missing, add the album's photos the outing lacks. A job, polled at /api/imports."""
    s = read_state(oid)
    url = str((body or {}).get("album") or "").strip()
    if not ALBUM_LINK.fullmatch(url):
        raise HTTPException(400, "Paste a Google Photos shared album link (photos.app.goo.gl/… or photos.google.com/share/…)")
    check_outing_free(oid, s)
    try:
        _, items = album_items(url)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't open that album ({type(e).__name__}). Check the internet connection.")
    except ValueError as e:
        if isinstance(e, json.JSONDecodeError):
            raise HTTPException(400, "That link didn't open a shared album. In Google Photos, use Share → Create link.")
        raise HTTPException(400, str(e))
    except Exception:  # an album page laid out in a way album_items doesn't know
        raise HTTPException(400, "That link didn't open a shared album. In Google Photos, use Share → Create link.")
    job = uuid.uuid4().hex[:8]
    imports[job] = dict(done=0, total=None, name=s["name"], id=None, error=None, outing=oid, phase="matching")
    threading.Thread(target=change_album, args=(job, oid, url, items, bool(body.get("add_missing"))),
                     daemon=True).start()
    return dict(job=job)


@app.get("/api/imports/{job}")
def import_status(job: str):
    if job not in imports:
        raise HTTPException(404)
    j = imports[job]
    if j.get("pids") and not (j["id"] or j["error"]):  # adding to an outing: how many of the new photos are identified
        j["identified"] = sum(p["done"] for p in read_state(j["outing"])["photos"] if p["id"] in j["pids"])
    return j


@app.post("/api/outings/from-path")
def from_path(path: str = Form(...)):
    p = Path(path.strip().strip("'\"")).expanduser()
    if not p.is_dir():
        raise HTTPException(400, f"Not a folder: {p}")
    files = [f for f in p.iterdir() if f.suffix.lower() in EXTS and not f.name.startswith(".")]
    if not files:
        raise HTTPException(400, "No photos in that folder")
    return dict(id=new_outing(p.name, files))


@app.post("/api/outings/upload")
async def upload(name: str = Form(...), files: list[UploadFile] = File(...)):
    dest = OUTINGS / "_uploads" / uuid.uuid4().hex[:8]
    dest.mkdir(parents=True)
    saved = []
    for uf in files:
        target = unique(dest, uf.filename)
        with open(target, "wb") as out:
            shutil.copyfileobj(uf.file, out)
        if target.suffix.lower() == ".zip":
            with zipfile.ZipFile(target) as z:
                for m in z.infolist():
                    mp = Path(m.filename)
                    if mp.suffix.lower() in EXTS and not mp.name.startswith(".") and "__MACOSX" not in mp.parts:
                        t = unique(dest, mp.name)
                        t.write_bytes(z.read(m))
                        saved.append(t)
            target.unlink()
            if name.lower().endswith(".zip"):
                name = name[:-4]
        elif target.suffix.lower() in EXTS:
            saved.append(target)
    if not saved:
        raise HTTPException(400, "No photos found")
    return dict(id=new_outing(name, saved))


def name_info(code):
    r = TAX_BY_CODE.get(code)
    if not r:
        return None
    band = (r["BANDING_CODES"] or r["COM_NAME_CODES"]).split()
    fam = r["FAMILY_SCI_NAME"]
    return dict(common=r["COMMON_NAME"], sci=r["SCIENTIFIC_NAME"], band=band[0] if band else "",
                order=float(r["TAXON_ORDER"]), family=r["FAMILY_COM_NAME"],
                cls="once" if fam in ONCE_FAMILIES else "territory" if fam in TERRITORY_FAMILIES else "flock")


@app.get("/api/outings/{oid}")
def get_outing(oid: str):
    s = read_state(oid)
    codes = set(s["species"]) | set(s["extra"]) | set(s["counts"])
    for p in s["photos"]:
        for d in p["dets"]:
            codes.add(d.get("code"))
            codes.update(g["code"] for g in d.get("guesses", []))
    s["names"] = {c: name_info(c) for c in codes if c and name_info(c)}
    s["has_export"] = (odir(oid) / "export.json").exists()
    return s


@app.put("/api/outings/{oid}")
def put_outing(oid: str, body: dict):
    cur = read_state(oid)
    was = cur["meta"].get("clock_offset_min")
    for k in ("meta", "counts", "extra", "stars", "breaks", "summable", "via", "final"):
        if k in body:
            cur[k] = body[k]
    if "photos" in body:  # only user-editable fields; never clobber processing results in flight
        by_id = {p["id"]: p for p in body["photos"]}
        for p in cur["photos"]:
            if p["id"] in by_id and p["done"]:
                p["dets"] = by_id[p["id"]]["dets"]
                p["flocks"] = by_id[p["id"]].get("flocks", [])
                p["ignored"] = by_id[p["id"]].get("ignored", False)
    if "meta" in body:
        m, cams = cur["meta"], cameras()
        if m.get("camera_tz") is not None and not m.get("clock_typed"):
            m["clock_offset_min"] = camera_clock.correction(m, cams)  # follows the location
        elif m["clock_offset_min"] != was:  # only what was just typed: saving an old outing must not bring its back
            camera_clock.remember(m, cams)
            CAMERAS.write_text(json.dumps(cams))
    write_state(oid, cur)
    return dict(ok=True, clock_offset_min=cur["meta"].get("clock_offset_min"))


@app.get("/api/outings/{oid}/img/{kind}/{pid}.jpg")
def image(oid: str, kind: str, pid: str):
    if kind not in ("preview", "thumb") or not re.fullmatch(r"p\d{4}", pid):
        raise HTTPException(404)
    f = odir(oid) / kind / f"{pid}.jpg"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "max-age=86400"})


def relabel(oid):
    """Re-run species ID on every box for the outing's current location. Detection is kept; so is any box the
    user confirmed or corrected, apart from refreshed guesses."""
    models_ready.wait()
    state = read_state(oid)
    meta = state["meta"]
    month = next((int(p["time"][5:7]) for p in state["photos"] if p.get("time")), None)
    species = P.regional_species(meta["lat"], meta["lng"], month=month)
    state["species"] = {s["code"]: s for s in species}
    state["species_at"] = [meta["lat"], meta["lng"]]
    write_state(oid, state)
    todo = [ph for ph in state["photos"] if ph["dets"] and not ph.get("error")]
    try:
        _relabel_photos(oid, todo, species)
    finally:  # never leave the outing marked busy
        cur = read_state(oid)
        cur["relabel"] = None
        write_state(oid, cur)


def _relabel_photos(oid, todo, species):
    for i, ph in enumerate(todo):
        img, _, _ = load_photo(oid, ph)
        dets = models.classify(img, [dict(d) for d in ph["dets"]], species)
        fresh = {d["id"]: d for d in dets}
        cur = read_state(oid)  # merge into the latest state so edits made meanwhile survive
        cp = next(p for p in cur["photos"] if p["id"] == ph["id"])
        for d in cp["dets"]:
            f = fresh.get(d["id"])
            if f:
                d["guesses"] = f["guesses"]
                if not d.get("user"):
                    d["code"] = f["code"]
        cur["relabel"] = dict(done=i + 1, total=len(todo))
        write_state(oid, cur)


@app.post("/api/outings/{oid}/process")
def resume_processing(oid: str):
    """Start (no location at import) or resume (stopped by an error or a restart) finding and identifying birds."""
    s = read_state(oid)
    if s.get("processing") or s.get("relabel"):
        raise HTTPException(409, "This outing is already being processed")
    if s["meta"]["lat"] is None:
        raise HTTPException(400, "Set a latitude and longitude first")
    s.update(processing=True, needs_place=False, error=None)
    write_state(oid, s)
    start_processing(oid)
    return dict(ok=True)


@app.post("/api/outings/{oid}/relabel")
def start_relabel(oid: str):
    s = read_state(oid)
    if s.get("processing") or s.get("relabel"):
        raise HTTPException(409, "This outing is still being processed")
    if s["meta"]["lat"] is None:
        raise HTTPException(400, "Set a latitude and longitude first")
    s["relabel"] = dict(done=0, total=sum(bool(p["dets"]) for p in s["photos"]))
    write_state(oid, s)
    threading.Thread(target=relabel, args=(oid,), daemon=True).start()
    return dict(ok=True)


@app.post("/api/outings/{oid}/classify")
def classify_box(oid: str, body: dict):
    models_ready.wait()
    s = read_state(oid)
    ph = next(p for p in s["photos"] if p["id"] == body["pid"])
    img, _, _ = load_photo(oid, ph)
    species = list(s["species"].values())
    box = body["box"]
    det = models.classify(img, [dict(box, det=1.0, px=round(max(box["w"] * img.width, box["h"] * img.height)))], species)[0]
    return dict(guesses=det["guesses"], names={g["code"]: name_info(g["code"]) for g in det["guesses"]})


@app.get("/api/species")
def species_search(q: str, oid: str | None = None, limit: int = 12):
    q = q.lower().strip()
    regional = read_state(oid)["species"] if oid else {}
    hits = []
    for r in TAX.values():
        com, sci, codes = r["COMMON_NAME"].lower(), r["SCIENTIFIC_NAME"].lower(), r["BANDING_CODES"].lower()
        if q in com or q in sci or (q and q == codes) or q == r["SPECIES_CODE"]:
            rank = (0 if r["SPECIES_CODE"] in regional else 1, 0 if com.startswith(q) or q == codes else 1, com)
            hits.append((rank, r))
    hits.sort(key=lambda h: h[0])
    return [dict(code=r["SPECIES_CODE"], local=r["SPECIES_CODE"] in regional, **name_info(r["SPECIES_CODE"]))
            for _, r in hits[:limit]]


# ---------- export ----------

checklist, export_counts = export.checklist, export.export_counts  # moved to export.py (torch-free CLI)


def safe_name(state):
    return re.sub(r"[^\w -]", " ", state["name"]).strip() or "outing"


@app.get("/api/outings/{oid}/export.csv")
def export_csv(oid: str, min_det: float = 0.3):
    """The checklist alone, in eBird Record Format (Extended), for eBird's Import data page."""
    state = read_state(oid)
    m = state["meta"]
    if m["protocol"] == "Traveling" and not float(m.get("distance_mi") or 0) > 0:
        raise HTTPException(400, "eBird needs a distance for a Traveling checklist. Add it on the Send to eBird page.")
    final, counts = export_counts(state, min_det)
    start = datetime.fromisoformat(m["first"]) + timedelta(minutes=m["clock_offset_min"]) if m["first"] else None
    dur = round((datetime.fromisoformat(m["last"]) - datetime.fromisoformat(m["first"])).total_seconds() / 60) if m["first"] and m.get("last") else ""
    rows = []
    for code, n in sorted(counts.items(), key=lambda kv: float(TAX_BY_CODE[kv[0]]["TAXON_ORDER"])):
        r = TAX_BY_CODE[code]
        genus, _, sp = r["SCIENTIFIC_NAME"].partition(" ")
        rows.append([r["COMMON_NAME"], genus, sp, n, "", m["location"], m["lat"] or "", m["lng"] or "",
                     start.strftime("%m/%d/%Y") if start else "", start.strftime("%H:%M") if start else "",
                     m["state"], m["country"], m["protocol"], m["observers"], m.get("duration", dur),
                     "Y" if m["complete"] else "N",
                     m["distance_mi"] if m["protocol"] == "Traveling" else "", "", m["comments"]])
    s = io.StringIO()
    csv.writer(s).writerows(rows)
    try:  # export.json is for Birdbook; never let it cost the user their eBird CSV
        export.write(state, odir(oid), counts)
    except Exception:
        log.exception("export.json write failed for %s", oid)
    return Response(s.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{safe_name(state)} ebird.csv"'})


@app.post("/api/outings/{oid}/export.json")
def refresh_export(oid: str, min_det: float = 0.3):
    """Rewrite export.json from the current state, so Birdbook sees corrections made after the eBird download, and
    the album as it is now: crops made in Google Photos since the import, photos taken out of it.
    Uses the checklist prepared on the Send to eBird page (final); without one there is nothing to hand off.
    `album` says what changed there; {error} when it couldn't be read, which never stops the hand-off."""
    state = read_state(oid)
    if not state.get("final"):
        raise HTTPException(400, "No checklist yet. Download the checklist on the Send to eBird page first.")
    album = refresh_album(oid, state.get("album_url"))
    state = read_state(oid)
    _, counts = export_counts(state, min_det)
    export.write(state, odir(oid), counts)
    return dict(ok=True, album=album)


@app.get("/api/outings/{oid}/photos.zip")
def export_photos(oid: str, min_det: float = 0.3):
    """Photos to attach after importing, one folder per species. Kept out of the CSV download: eBird's importer
    takes only the checklist file."""
    state = read_state(oid)
    _, counts = export_counts(state, min_det)
    out = odir(oid) / "photos.zip"
    with zipfile.ZipFile(out, "w") as z:  # stored, not deflated: JPEGs don't compress
        src = {p["id"]: p["src"] for p in state["photos"]}
        for code, (pids, _) in export.photo_picks(state, counts).items():
            name = re.sub(r"[^\w' -]", "", TAX_BY_CODE[code]["COMMON_NAME"])
            for pid in pids:
                orig = Path(src[pid])  # originals moved since import: the 2400px copy still works for eBird
                z.write(orig if orig.exists() else odir(oid) / "preview" / f"{pid}.jpg", f"media/{name}/{orig.name}")
    return FileResponse(out, media_type="application/zip", filename=f"{safe_name(state)} photos.zip")


if __name__ == "__main__":
    import uvicorn
    resume_stuck()
    uvicorn.run(app, host="127.0.0.1", port=8765)
