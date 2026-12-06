"""ph["sha1"]: the original file's sha1, taken at import so the export's identity never depends on a preview."""
import hashlib
import json

import pytest
from PIL import Image

import export
import server
import taxonomy
from test_add_from_album import FILES, album, item, outing, run  # noqa: F401  (fixture)
from test_change_album import NFILES, NEW, change


def sha(f):
    return hashlib.sha1(f.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def no_taxonomy_io(monkeypatch):
    monkeypatch.setattr(taxonomy, "taxonomy_version", lambda: ("2026", False))


def test_sha1_file_matches_hashlib(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"abc" * 1000)
    assert export.sha1_file(f) == sha(f)


def test_new_outing_hashes_originals(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OUTINGS", tmp_path / "outings")
    monkeypatch.setattr(server, "start_processing", lambda oid: None)
    monkeypatch.setattr(server, "guess_place", lambda name: dict(name="", lat=None, lng=None, state="", country=""))
    files = []
    for n, c in (("a.jpg", "red"), ("b.jpg", "blue")):
        Image.new("RGB", (8, 8), c).save(tmp_path / n)
        files.append(tmp_path / n)
    oid = server.new_outing("T", files)
    s = json.loads((server.OUTINGS / oid / "state.json").read_text())
    assert [p["sha1"] for p in s["photos"]] == [sha(f) for f in files]


def test_add_from_album_hashes_new_photos(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item(k) for k in FILES], FILES)
    assert run()["added"] == 2
    s = server.read_state("o1")
    assert "sha1" not in s["photos"][0] and "sha1" not in s["photos"][1]  # existing photos untouched
    for p in s["photos"][2:]:
        assert p["sha1"] == sha(tmp_path / p["src"].split(str(tmp_path) + "/")[1])


def test_change_album_add_missing_hashes_new_photos(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item(k) for k in NFILES], NFILES)
    assert change({"album": NEW, "add_missing": True})["added"] == 1
    p = server.read_state("o1")["photos"][2]
    assert p["sha1"] == sha(server.Path(p["src"]))


def exp_state(tmp_path, src_exists=True, stored=None):
    od = tmp_path / "o"
    (od / "preview").mkdir(parents=True)
    src = tmp_path / "a.jpg"
    Image.new("RGB", (40, 20), "red").save(src)
    Image.new("RGB", (10, 5)).save(od / "preview" / "p1.jpg")
    ph = dict(id="p1", name="a.jpg", src=str(src), time=None, dets=[])
    if stored:
        ph["sha1"] = stored
    if not src_exists:
        ph["src"] = str(tmp_path / "gone.jpg")
    return dict(id="o", name="N", photos=[ph], meta={}), od, src


def test_export_uses_stored_sha1_when_original_gone(tmp_path):
    state, od, _ = exp_state(tmp_path, src_exists=False, stored="f" * 40)
    ph = export.build(state, od, {})["photos"][0]
    assert ph["sha1"] == "f" * 40 and ph["file"] == str(od / "preview" / "p1.jpg") and ph["file_w"] == 10


def test_export_with_stored_sha1_reads_no_bytes_to_hash(tmp_path, monkeypatch):
    state, od, src = exp_state(tmp_path, stored="e" * 40)
    monkeypatch.setattr(export.hashlib, "sha1", lambda *a: pytest.fail("hashed a file"))
    monkeypatch.setattr(export, "sha1_file", lambda *a: pytest.fail("hashed a file"))
    assert export.build(state, od, {})["photos"][0]["sha1"] == "e" * 40


def test_export_without_stored_sha1_hashes_the_original(tmp_path):
    state, od, src = exp_state(tmp_path)
    assert export.build(state, od, {})["photos"][0]["sha1"] == sha(src)


# ---------- backfill ----------

import sys  # noqa: E402
sys.path.insert(0, str(server.HERE / "tools"))
import backfill_sha1 as B  # noqa: E402


def bf_outing(root, oid, srcs, processing=False):
    d = root / oid
    (d / "preview").mkdir(parents=True)
    photos = []
    for i, s in enumerate(srcs):
        Image.new("RGB", (6, 6), "green").save(d / "preview" / f"p{i:04d}.jpg")
        photos.append(dict(id=f"p{i:04d}", name=f"{i}.jpg", src=str(s), dets=[], done=True))
    state = dict(id=oid, name=oid, photos=photos, processing=processing, final=None, meta={})
    (d / "state.json").write_text(json.dumps(state))
    return d


@pytest.fixture
def free_port(monkeypatch):
    monkeypatch.setattr(B, "server_running", lambda: False)


def test_backfill_hashes_originals_lists_preview_only(tmp_path, free_port, capsys):
    orig = tmp_path / "orig.jpg"
    Image.new("RGB", (6, 6), "red").save(orig)
    d = bf_outing(tmp_path / "outings", "o1", [orig, tmp_path / "gone.jpg"])
    before = json.loads((d / "state.json").read_text())
    rep = B.backfill(tmp_path / "outings", backup=tmp_path / "bak")
    s = json.loads((d / "state.json").read_text())
    assert s["photos"][0]["sha1"] == sha(orig) and "sha1" not in s["photos"][1]
    del s["photos"][0]["sha1"]
    assert s == before  # nothing else touched
    assert json.loads((tmp_path / "bak" / "o1" / "state.json").read_text()) == before
    assert rep["o1"] == dict(hashed=1, already=0, preview_only=["p0001 1.jpg"])
    assert B.backfill(tmp_path / "outings", backup=tmp_path / "bak2")["o1"] == dict(hashed=0, already=1,
                                                                                    preview_only=["p0001 1.jpg"])
    assert not (tmp_path / "bak2" / "o1").exists()  # nothing to write: no backup, state untouched


def test_backfill_skips_processing_outing(tmp_path, free_port):
    orig = tmp_path / "orig.jpg"
    Image.new("RGB", (6, 6)).save(orig)
    d = bf_outing(tmp_path / "outings", "o1", [orig], processing=True)
    raw = (d / "state.json").read_text()
    assert B.backfill(tmp_path / "outings", backup=tmp_path / "bak")["o1"] == "skipped: processing"
    assert (d / "state.json").read_text() == raw


def test_backfill_refuses_while_server_listens(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "server_running", lambda: True)
    with pytest.raises(SystemExit):
        B.main(["--outings", str(tmp_path), "--backup", str(tmp_path / "bak")])
