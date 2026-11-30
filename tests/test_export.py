import hashlib

from PIL import Image

import export

KEYS = {"schema", "outing_id", "name", "album_url", "location", "lat", "lng", "tz", "taxonomy", "checklist", "photos"}


def make(tmp_path, with_src=True):
    od = tmp_path / "o"
    (od / "preview").mkdir(parents=True)
    src = tmp_path / "a.jpg"
    Image.new("RGB", (40, 20)).save(src)
    Image.new("RGB", (10, 5)).save(od / "preview" / "p1.jpg")
    det = dict(x=1, y=2, w=3, h=4, code="cowscj1", guesses=[dict(code="cowscj1", common="x", p=0.9)], user=False)
    state = dict(id="oid", name="N", album_url=None, stars={},
                 meta=dict(location="L", lat=37.44, lng=-122.14, clock_offset_min=480),
                 photos=[dict(id="p1", name="a.jpg", src=str(src if with_src else tmp_path / "gone.jpg"),
                              time="2026-11-29T06:12:03", dets=[det, dict(det, code=None)])])
    return state, od, src


def test_time_corrected_and_zoned(tmp_path):
    state, od, _ = make(tmp_path)
    out = export.build(state, od, {"cowscj1": 1})
    assert out["tz"] == "America/Los_Angeles"
    assert out["photos"][0]["time"] == "2026-11-29T14:12:03-08:00"


def test_picks_final_vs_reconstructed(tmp_path):
    state, _, _ = make(tmp_path)
    state["final"] = {"a": dict(n=1, photos=["p1", "p2"]), "b": dict(n=1)}
    state["stars"] = {"b": ["p3"]}
    state["photos"][0]["dets"][0]["code"] = "c"
    picks = export.photo_picks(state, {"a": 1, "b": 1, "c": 1})
    assert picks["a"] == (["p1", "p2"], False)
    assert picks["b"] == (["p3"], True)
    assert picks["c"] == (["p1"], True)


def test_missing_src_uses_preview(tmp_path):
    state, od, _ = make(tmp_path, with_src=False)
    ph = export.build(state, od, {"cowscj1": 1})["photos"][0]
    assert ph["file"] == str(od / "preview" / "p1.jpg") and (ph["file_w"], ph["file_h"]) == (10, 5)
    assert ph["sha1"] == hashlib.sha1((od / "preview" / "p1.jpg").read_bytes()).hexdigest()
    assert ph["media_key"] is None and ph["birds"] == [dict(box=[1, 2, 3, 4], code="cowscj1", p=0.9, user=False)]


def test_schema_keys(tmp_path):
    state, od, _ = make(tmp_path)
    out = export.write(state, od, {"cowscj1": 1})
    assert set(export.build(state, od, {"cowscj1": 1})) == KEYS
    assert out == od / "export.json" and out.exists()
