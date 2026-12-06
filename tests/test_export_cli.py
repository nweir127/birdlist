"""python -m export: regenerate export.json without the server, torch or the models."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

import export
import taxonomy

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_taxonomy_io(monkeypatch):
    monkeypatch.setattr(taxonomy, "taxonomy_version", lambda: ("2026", False))


def make_outing(root, oid, final=True, with_src=True):
    d = root / oid
    (d / "preview").mkdir(parents=True)
    src = root / f"{oid}.jpg"
    Image.new("RGB", (40, 20)).save(src)
    Image.new("RGB", (10, 5)).save(d / "preview" / "p0000.jpg")
    det = dict(id="p0000-0", x=1, y=2, w=3, h=4, det=0.9, bird=0.2, px=200, code="cowscj1", user=False,
               guesses=[dict(code="cowscj1", common="x", p=0.9)])
    photos = [dict(id="p0000", name="a.jpg", src=str(src if with_src else root / "gone.jpg"),
                   time="2026-11-29T06:12:03", dets=[det], done=True)]
    state = dict(id=oid, name="Walk", album_url=None, stars={}, extra=[], counts={}, photos=photos,
                 final={"cowscj1": dict(n=2, comment="")} if final else None,
                 meta=dict(location="L", lat=37.44, lng=-122.14, clock_offset_min=0))
    (d / "state.json").write_text(json.dumps(state))
    return d


def test_import_export_pulls_in_no_torch():
    code = ("import sys, export; heavy = {'torch', 'ultralytics', 'open_clip', 'pipeline', 'server'} & set(sys.modules);"
            "assert not heavy, heavy")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_cli_matches_server_write(tmp_path, monkeypatch):
    """Byte-identical to the export.json the server's debounced save writes for the same state."""
    import server
    monkeypatch.setattr(server, "OUTINGS", tmp_path)
    monkeypatch.setattr(server, "EXPORT_DELAY", 0.05)
    d = make_outing(tmp_path, "o1")
    server.write_state("o1", server.read_state("o1"))
    for _ in range(100):
        if (d / "export.json").exists():
            break
        time.sleep(0.05)
    by_server = (d / "export.json").read_bytes()
    (d / "export.json").unlink()
    assert export.main(["--outings", str(tmp_path), "o1"]) == 0
    assert (d / "export.json").read_bytes() == by_server
    assert json.loads(by_server)["checklist"]["cowscj1"]["count"] == 2


def test_all_skips_unfinished_and_uploads(tmp_path):
    make_outing(tmp_path, "a")
    make_outing(tmp_path, "b", final=False)
    (tmp_path / "_uploads" / "x").mkdir(parents=True)
    assert export.main(["--outings", str(tmp_path), "--all"]) == 0
    assert (tmp_path / "a" / "export.json").exists()
    assert not (tmp_path / "b" / "export.json").exists()
    assert not list((tmp_path / "_uploads").rglob("export.json"))


def test_needs_ids_or_all(tmp_path):
    with pytest.raises(SystemExit):
        export.main(["--outings", str(tmp_path)])


def test_schema_is_2(tmp_path):
    d = make_outing(tmp_path, "o1")
    export.main(["--outings", str(tmp_path), "o1"])
    assert json.loads((d / "export.json").read_text())["schema"] == 2


def test_write_leaves_no_tmp(tmp_path):
    d = make_outing(tmp_path, "o1")
    export.main(["--outings", str(tmp_path), "o1"])
    assert sorted(p.name for p in d.iterdir()) == [".export_cache.json", "export.json", "preview", "state.json"]
