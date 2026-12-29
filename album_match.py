"""Match a Google Photos album's items to an outing's photos, and write the album fields.
Shared by the server (change an outing's album, add missing photos) and tools/backfill_export.py."""
import io
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

ALBUM_FIELDS = ("media_key", "base_url", "album_w", "album_h")


def match_items(photos, downloads):
    """photo id -> AlbumItem. Filename and EXIF time must both match; a filename alone counts only if unique in both lists and a time is missing on either side."""
    pn, dn = Counter(p["name"] for p in photos), Counter(n for _, n, _ in downloads)
    # ruling: a unique name matches when either side lacks a time
    out, used = {}, set()
    for p in photos:
        for i, (item, name, t) in enumerate(downloads):
            if i in used or name != p["name"]:
                continue
            if (t and p.get("time") and t == p["time"]) or (not (t and p.get("time")) and pn[name] == 1 and dn[name] == 1):
                out[p["id"]] = item
                used.add(i)
                break
    return out


def parse_filename(header):
    """Filename from a content-disposition header; RFC 5987 filename*= (URL-decoded) wins over filename=."""
    m = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", header or "", re.I)
    if m:
        return Path(unquote(m.group(1).strip().strip('"'))).name
    m = re.search(r'filename="([^"]+)"', header or "")
    return Path(m.group(1)).name if m else None


def probe(item):
    """(item, filename, exif_time ISO or None): one ranged GET of the first 256 KB, read no further (covers a 200 or a 206)."""
    import httpx
    from PIL import Image
    import pipeline as P
    name, t = None, None
    try:
        with httpx.stream("GET", item["base_url"] + "=d", follow_redirects=True, timeout=60,
                          headers={"Range": "bytes=0-262143"}) as r:
            name = parse_filename(r.headers.get("content-disposition"))
            b = b""
            for chunk in r.iter_bytes(65536):
                b += chunk
                if len(b) >= 262144:
                    break
        b = b[:262144]
        with Image.open(io.BytesIO(b)) as im:
            t = P.exif_time(im)
        t = t.isoformat() if t else None
    except Exception:
        t = None
    return item, name, t


def match_album(photos, items, probe_fn=probe, on_probe=None, workers=6):
    """(photo id -> AlbumItem, probes) for an album's items. A photo whose media key is in the album matches that
    item outright; the other photos are matched by file name and EXIF time (match_items) against the items left,
    which costs one ranged GET (probe_fn) each. on_probe() is called after each probe, for progress."""
    by_key = {it["media_key"]: it for it in items}
    matches = {p["id"]: by_key[p["media_key"]] for p in photos if p.get("media_key") in by_key}
    claimed = {it["media_key"] for it in matches.values()}
    rest = [p for p in photos if p["id"] not in matches]
    todo = [it for it in items if it["media_key"] not in claimed]
    probes = []
    if rest and todo:
        def one(it):
            r = probe_fn(it)
            if on_probe:
                on_probe()
            return r
        with ThreadPoolExecutor(workers) as pool:
            probes = list(pool.map(one, todo))
        matches.update(match_items(rest, probes))
    return matches, probes


def apply_album(state, url, matches):
    """Set only the album fields on a (freshly read) state. Matched photos take their item's fields; an unmatched
    photo keeps its old ones only if they came from this same album, otherwise they are cleared."""
    same = state.get("album_url") == url
    for p in state["photos"]:
        it = matches.get(p["id"])
        if it:
            p.update(media_key=it["media_key"], base_url=it["base_url"], album_w=it["width"], album_h=it["height"])
            p.pop("album_gone", None)
        elif not same:
            for k in (*ALBUM_FIELDS, "album_gone"):
                p.pop(k, None)
    state["album_url"] = url
    return state


def sync_album(state, items):
    """Bring a (freshly read) state's album fields up to date with its own album's items, by media key: new sizes and
    links for photos edited in Google Photos, album_gone on photos no longer there.
    Returns {recropped: [names], gone: [names], new: album items the outing lacks}."""
    by_key = {it["media_key"]: it for it in items}
    keyed = [p for p in state["photos"] if p.get("media_key")]
    recropped = [p["name"] for p in keyed if (it := by_key.get(p["media_key"]))
                 and (it["width"], it["height"]) != (p.get("album_w"), p.get("album_h"))]
    apply_album(state, state["album_url"], {p["id"]: by_key[p["media_key"]] for p in keyed if p["media_key"] in by_key})
    gone = [p for p in keyed if p["media_key"] not in by_key]
    for p in gone:
        p["album_gone"] = True
    # a photo without a key may be any of the items, so then there is no telling which are new
    new = len(by_key.keys() - {p["media_key"] for p in keyed}) if len(keyed) == len(state["photos"]) else 0
    return dict(recropped=recropped, gone=[p["name"] for p in gone if not p.get("ignored")], new=new)
