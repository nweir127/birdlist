"""eBird taxonomy and its version. Light on purpose (no torch): export.py and its CLI import it."""
import csv
from datetime import datetime
from pathlib import Path

import httpx

DATA = Path(__file__).parent / "data"


def taxonomy():
    path = DATA / "ebird_taxonomy.csv"
    if not path.exists():
        DATA.mkdir(exist_ok=True)
        r = httpx.get("https://api.ebird.org/v2/ref/taxonomy/ebird?fmt=csv&cat=species", timeout=60)
        path.write_bytes(r.content)
        (DATA / "ebird_taxonomy.version").write_text(next(v for v, latest in _taxonomy_versions() if latest))
    with open(path) as f:
        return {row["SCIENTIFIC_NAME"]: row for row in csv.DictReader(f)}


def _taxonomy_versions():
    """[(version string, is_latest)] from eBird, e.g. ("2026", True), ("2021.01", False)."""
    r = httpx.get("https://api.ebird.org/v2/ref/taxonomy/versions", timeout=60)
    r.raise_for_status()
    return [(f"{v['authorityVer']:g}" if v["authorityVer"] % 1 == 0 else f"{v['authorityVer']:.2f}", v["latest"])
            for v in r.json()]


def taxonomy_version():
    """(version, inferred): from data/ebird_taxonomy.version, else a cached inference, else the latest eBird version
    not newer than the CSV's mtime, else (offline or eBird erroring) the CSV's mtime year. Inferences are cached in
    data/ebird_taxonomy.version.inferred so the network is asked at most once."""
    vf, inf = DATA / "ebird_taxonomy.version", DATA / "ebird_taxonomy.version.inferred"
    if vf.exists():
        return vf.read_text().strip(), False
    if inf.exists():
        return inf.read_text().strip(), True
    year = datetime.fromtimestamp((DATA / "ebird_taxonomy.csv").stat().st_mtime).year
    try:
        versions = [v for v, _ in _taxonomy_versions()]
        version = max((v for v in versions if int(float(v)) <= year), key=float, default=min(versions, key=float))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"taxonomy version: eBird unavailable ({e!r}); using the CSV's year {year}")
        version = str(year)
    inf.write_text(version)
    return version, True
