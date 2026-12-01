"""Backfill album fields and export.json for outings imported before the export contract.
Usage: python tools/backfill_export.py <outing_id> [--album URL]"""
import argparse
import io
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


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


def apply_album(state, url, matches):
    """Set only the album fields on a (freshly read) state."""
    for p in state["photos"]:
        it = matches.get(p["id"])
        if it:
            p.update(media_key=it["media_key"], base_url=it["base_url"], album_w=it["width"], album_h=it["height"])
    state["album_url"] = url
    return state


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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("outing_id")
    ap.add_argument("--album")
    a = ap.parse_args(argv)
    import export
    import server
    d = server.OUTINGS / a.outing_id
    sf = d / "state.json"
    state = json.loads(sf.read_text())
    if not state.get("final"):
        sys.exit("finish the checklist in Birdlist first")
    url = a.album or state.get("album_url")
    if url:
        _, items = server.album_items(url)
        with ThreadPoolExecutor(6) as pool:
            downloads = list(pool.map(probe, items))
        matches = match_items(state["photos"], downloads)
        miss = [p["name"] for p in state["photos"] if p["id"] not in matches]
        print(f"matched {len(matches)} of {len(state['photos'])}; unmatched: {miss}")
        print(f"unreadable: {sum(1 for _, n, _ in downloads if not n)} without filename, "
              f"{sum(1 for _, _, t in downloads if not t)} without EXIF time")
        if matches:
            with server.lock:  # the probe took minutes: re-read, change only album fields, replace atomically
                state = apply_album(json.loads(sf.read_text()), url, matches)
                tmp = d / "state.json.tmp"
                tmp.write_text(json.dumps(state))
                os.replace(tmp, sf)
        else:
            print("no photos matched; state.json left untouched")
    _, counts = server.export_counts(state, 0.3)
    print(export.write(state, d, counts))


if __name__ == "__main__":
    main()
