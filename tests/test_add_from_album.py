import json
import time

import numpy as np
import pytest
from fastapi import HTTPException
from PIL import Image

import server

URL = "https://photos.app.goo.gl/x"


def item(k):
    return dict(media_key=k, base_url="https://lh3/" + k, width=40, height=30)


class FakeModels:
    def frame_embedding(self, img):
        return np.ones(4) / 2

    def detect(self, img):
        return [dict(x=0.1, y=0.1, w=0.5, h=0.5, det=0.9, px=200)]

    def classify(self, img, dets, species):
        return [dict(d, code="wiltur", guesses=[dict(code="wiltur", p=0.9)]) for d in dets]


def jpg(path, when=None):
    exif = Image.Exif()
    if when:
        exif[306] = when
    Image.new("RGB", (40, 30)).save(path, exif=exif)
    return path


@pytest.fixture
def outing(tmp_path, monkeypatch):
    """Two reviewed photos: p0000 from the album (KEY0), p0001 imported before media keys were kept (A.JPG)."""
    monkeypatch.setattr(server, "OUTINGS", tmp_path)
    monkeypatch.setattr(server, "EXPORT_DELAY", 0.01)
    monkeypatch.setattr(server, "models", FakeModels())
    server.models_ready.set()
    monkeypatch.setattr(server.P, "regional_species", lambda *a, **k: pytest.fail("species list refetched"))
    d = tmp_path / "o1"
    for sub in ("preview", "thumb"):
        (d / sub).mkdir(parents=True)
    det = dict(id="p0000-0", x=0, y=0, w=0.2, h=0.2, code="amecro", user=True, det=0.8, guesses=[])
    photos = [dict(id="p0000", name="Z.JPG", src="/gone/Z.JPG", time="2026-11-14T04:00:00", gps=None, dets=[det],
                   done=True, media_key="KEY0", base_url="https://lh3/KEY0", album_w=40, album_h=30),
              dict(id="p0001", name="A.JPG", src="/gone/A.JPG", time="2026-11-14T04:01:00", gps=None, dets=[],
                   done=True, ignored=True)]
    state = dict(id="o1", name="Walk", photos=photos, species={"wiltur": dict(code="wiltur", count=5)},
                 counts={}, extra=[], stars={"amecro": ["p0000"]}, breaks={}, summable={}, via={},
                 auto_breaks=[True, False], album_url=URL, processing=False, final={"amecro": dict(n=1, comment="")},
                 meta=dict(lat=37.5, lng=-122.1, location="L", first="2026-11-14T04:00:00"))
    (d / "state.json").write_text(json.dumps(state))
    return d


def album(monkeypatch, tmp_path, items, files):
    """Mock the scrape, the ranged probe and the downloads. files: media_key -> (file name, EXIF time)."""
    monkeypatch.setattr(server, "album_items", lambda url: ("T", items))
    monkeypatch.setattr(server, "probe", lambda it: (it, *files[it["media_key"]]))
    got = []

    def download(job, todo):
        dest = tmp_path / "_uploads" / job
        dest.mkdir(parents=True)
        got.append([it["media_key"] for it in todo])
        by_file = {}
        for it in todo:
            name, when = files[it["media_key"]]
            by_file[jpg(dest / name, when and when.replace("-", ":").replace("T", " ")).name] = it
        return list(dest.iterdir()), by_file

    monkeypatch.setattr(server, "download_items", download)
    return got


def run(oid="o1", body=None):
    job = server.add_from_album(oid, body)["job"]
    for _ in range(250):
        j = server.imports[job]
        if j["id"] or j["error"]:
            return j
        time.sleep(0.02)
    raise AssertionError("add job did not finish")


FILES = {"KEY0": ("Z.JPG", "2026-11-14T04:00:00"), "KEYA": ("A.JPG", "2026-11-14T04:01:00"),
         "NEW1": ("DSCF2375.JPG", "2026-11-14T03:50:00"), "NEW2": ("DSCF2376.JPG", "2026-11-14T03:50:30")}


def test_appends_new_photos_and_keeps_existing(outing, monkeypatch, tmp_path):
    before = json.loads((outing / "state.json").read_text())
    got = album(monkeypatch, tmp_path, [item(k) for k in FILES], FILES)
    j = run()
    assert j["error"] is None and j["added"] == 2 and j["names"] == ["DSCF2375.JPG", "DSCF2376.JPG"]
    assert got == [["NEW1", "NEW2"]]  # KEY0 by media key, KEYA by file name + time: neither downloaded
    s = json.loads((outing / "state.json").read_text())
    assert s["photos"][:2] == before["photos"]
    for k in ("final", "meta", "stars", "counts", "extra", "breaks", "species"):
        assert s[k] == before[k]
    new = s["photos"][2:]
    assert [p["id"] for p in new] == ["p0002", "p0003"]
    assert [p["media_key"] for p in new] == ["NEW1", "NEW2"]
    assert new[0]["time"] == "2026-11-14T03:50:00" and new[0]["album_w"] == 40 and new[0]["base_url"] == "https://lh3/NEW1"
    assert all(p["done"] and p["dets"][0]["code"] == "wiltur" for p in new)
    assert new[0]["dets"][0]["id"] == "p0002-0"
    assert s["auto_breaks"] == [True, False, True, False]  # old stops kept; the new burst is one stop
    assert s["processing"] is False and (outing / "thumb" / "p0003.jpg").exists()


def test_second_run_adds_nothing(outing, monkeypatch, tmp_path):
    got = album(monkeypatch, tmp_path, [item(k) for k in FILES], FILES)
    assert run()["added"] == 2
    after = (outing / "state.json").read_text()
    j = run()
    assert j["error"] is None and j["added"] == 0 and len(got) == 1
    assert (outing / "state.json").read_text() == after


def test_filename_match_needs_the_time_too(outing, monkeypatch, tmp_path):
    files = dict(FILES, KEYA=("A.JPG", "2026-11-14T09:00:00"))  # same name, other time: a different photo
    got = album(monkeypatch, tmp_path, [item("KEY0"), item("KEYA")], files)
    assert run()["added"] == 1 and got == [["KEYA"]]


def test_album_given_in_body_is_stored(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item("KEY0")], FILES)
    j = run(body={"album": "https://photos.app.goo.gl/other"})
    assert j["added"] == 0
    assert server.read_state("o1")["album_url"] == "https://photos.app.goo.gl/other"


def test_no_album_link_refused(outing):
    s = server.read_state("o1")
    s["album_url"] = None
    (outing / "state.json").write_text(json.dumps(s))
    with pytest.raises(HTTPException) as e:
        server.add_from_album("o1", None)
    assert e.value.status_code == 400 and "no Google Photos album link" in e.value.detail


def test_refused_while_processing(outing):
    s = server.read_state("o1")
    s["processing"] = True
    (outing / "state.json").write_text(json.dumps(s))
    with pytest.raises(HTTPException) as e:
        server.add_from_album("o1", None)
    assert e.value.status_code == 409


def test_adding_to_an_outing_without_a_location_waits_for_one(outing, tmp_path, monkeypatch):
    f = outing / "state.json"
    s = json.loads(f.read_text())
    f.write_text(json.dumps(dict(s, needs_place=True, species={})))
    album(monkeypatch, tmp_path, [item("KEY0"), item("NEW")], {"KEY0": ("Z.JPG", None), "NEW": ("N.JPG", "2026-11-14T05:00:00")})
    monkeypatch.setattr(server, "process", lambda *a, **k: pytest.fail("identified without a location"))
    server.imports["j"] = dict(done=0, total=None, name="W", id=None, error=None, outing="o1")
    server.add_album_photos("j", "o1", URL)
    assert server.imports["j"]["error"] is None and server.imports["j"]["added"] == 1
    s = json.loads(f.read_text())
    assert not s["processing"] and s["needs_place"] and not s["photos"][-1]["done"]
