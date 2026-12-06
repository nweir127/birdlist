"""Backfill photos[].sha1 (the original file's hash) into existing outings' state.json.

New imports hash originals as they come in; this does the same for photos imported before that, where the original
is still on disk. Photos whose original is gone are left without sha1 and listed: the export keeps giving them the
preview's hash it gave before, so their identity in Birdbook doesn't change.

Run with the server stopped (it would otherwise race these writes): it refuses while something listens on :8765.
Usage: python tools/backfill_sha1.py --backup DIR [--outings DIR]
Each state.json it changes is first copied to DIR/<outing id>/state.json. Only the sha1 key is added."""
import argparse
import json
import os
import shutil
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from export import OUTINGS, sha1_file  # noqa: E402


def server_running(port=8765):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def backfill(root, backup):
    """{outing id: dict(hashed, already, preview_only=[\"pNNNN name\"]) or 'skipped: <why>'}."""
    report = {}
    for d in sorted(p for p in Path(root).iterdir() if p.name != "_uploads" and (p / "state.json").exists()):
        sf = d / "state.json"
        raw = sf.read_bytes()
        state = json.loads(raw)
        if state.get("processing") or state.get("relabel"):
            report[d.name] = "skipped: processing"
            continue
        hashes, already, preview_only = {}, 0, []
        for ph in state["photos"]:
            if ph.get("sha1"):
                already += 1
            elif Path(ph["src"]).exists():
                hashes[ph["id"]] = sha1_file(ph["src"])
            else:
                preview_only.append(f"{ph['id']} {ph['name']}")
        report[d.name] = dict(hashed=len(hashes), already=already, preview_only=preview_only)
        if not hashes:
            continue
        if sf.read_bytes() != raw:  # changed while we hashed: leave it for a rerun
            report[d.name] = "skipped: state.json changed during the run; rerun"
            continue
        (Path(backup) / d.name).mkdir(parents=True, exist_ok=True)
        shutil.copy2(sf, Path(backup) / d.name / "state.json")
        for ph in state["photos"]:
            if ph["id"] in hashes:
                ph["sha1"] = hashes[ph["id"]]
        check = json.loads(raw)  # only the sha1 keys may differ
        assert [{k: v for k, v in p.items() if k != "sha1"} for p in state["photos"]] == check["photos"]
        assert {k: v for k, v in state.items() if k != "photos"} == {k: v for k, v in check.items() if k != "photos"}
        tmp = d / "state.json.tmp"
        tmp.write_text(json.dumps(state))
        os.replace(tmp, sf)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backup", required=True, help="copy each state.json here before changing it")
    ap.add_argument("--outings", default=str(OUTINGS))
    a = ap.parse_args(argv)
    if server_running():
        sys.exit("The Birdlist server is running on :8765. Stop it first (it would race these writes).")
    report = backfill(a.outings, a.backup)
    for oid, r in report.items():
        if isinstance(r, str):
            print(f"{oid}: {r}")
        else:
            print(f"{oid}: hashed {r['hashed']}, already {r['already']}, preview only {len(r['preview_only'])}")
            for p in r["preview_only"]:
                print(f"    preview only: {p}")
    return report


if __name__ == "__main__":
    main()
