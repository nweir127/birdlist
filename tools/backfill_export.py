"""Backfill album fields and export.json for outings imported before the export contract.
Usage: python tools/backfill_export.py <outing_id> [--album URL]"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from album_match import apply_album, match_album, match_items, parse_filename, probe  # noqa: E402,F401  (re-exported)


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
        matches, downloads = match_album(state["photos"], items)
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
