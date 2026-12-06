import hashlib
import json

import pytest
from PIL import Image

import export
import pipeline


@pytest.fixture(autouse=True)
def no_taxonomy_io(monkeypatch):
    monkeypatch.setattr(pipeline, "taxonomy_version", lambda: ("2026", False))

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
    assert ph["media_key"] is None and ph["birds"] == [dict(box=[1, 2, 3, 4], code="cowscj1", p=0.9, user=False, weak=False)]


def test_schema_keys(tmp_path):
    state, od, _ = make(tmp_path)
    out = export.write(state, od, {"cowscj1": 1})
    assert set(export.build(state, od, {"cowscj1": 1})) == KEYS
    assert out == od / "export.json" and out.exists()


def test_picks_empty_final_photos_kept(tmp_path):
    """An owner who removed every photo: final.photos == [] wins over stars and the best box."""
    state, _, _ = make(tmp_path)
    state["final"] = {"cowscj1": dict(n=1, photos=[])}
    state["stars"] = {"cowscj1": ["p9"]}
    assert export.photo_picks(state, {"cowscj1": 1}) == {"cowscj1": ([], False)}


def test_picks_empty_stars_kept(tmp_path):
    """stars[code] == [] wins over the best box when final has no photos key."""
    state, _, _ = make(tmp_path)
    state["final"] = {"cowscj1": dict(n=1)}
    state["stars"] = {"cowscj1": []}
    assert export.photo_picks(state, {"cowscj1": 1}) == {"cowscj1": ([], True)}
    del state["stars"]["cowscj1"]
    assert export.photo_picks(state, {"cowscj1": 1}) == {"cowscj1": (["p1"], True)}


def _gps_jpeg(path, size=(40, 20), orientation=None, lat=True):
    im = Image.new("RGB", size)
    ex = Image.Exif()
    if orientation:
        ex[274] = orientation
    if lat:
        ex[0x8825] = {1: "N", 2: (37.0, 26.0, 0.0), 3: "W", 4: (122.0, 8.0, 0.0)}
    im.save(path, exif=ex)
    return path


def test_has_gps_true_only_for_original_with_latitude(tmp_path):
    state, od, src = make(tmp_path)
    assert export.build(state, od, {"cowscj1": 1})["photos"][0]["has_gps"] is False
    _gps_jpeg(src)
    ph = export.build(state, od, {"cowscj1": 1})["photos"][0]
    assert ph["has_gps"] is True
    assert "37" not in json.dumps({k: v for k, v in ph.items() if k not in ("file", "sha1")})  # no coordinates


def test_has_gps_unknown_when_original_missing(tmp_path):
    state, od, _ = make(tmp_path, with_src=False)
    assert export.build(state, od, {"cowscj1": 1})["photos"][0]["has_gps"] is None


def test_file_size_after_exif_rotation(tmp_path):
    state, od, src = make(tmp_path)
    _gps_jpeg(src, size=(40, 20), orientation=6, lat=False)
    ph = export.build(state, od, {"cowscj1": 1})["photos"][0]
    assert (ph["file_w"], ph["file_h"]) == (20, 40)


@pytest.mark.parametrize("extra, is_weak", [
    ({}, False),  # no det/bird/px: passes, like the page's ?? defaults
    (dict(det=0.9, bird=0.9, px=200), False),
    (dict(det=0.29), True),
    (dict(bird=0.021), True),  # DSCF3150's blurry-foliage "Western Gull"
    (dict(px=79), True),
    (dict(reflection=True), True),
    (dict(det=0.3, bird=0.5, px=80), False),  # thresholds are inclusive
    (dict(bird=0.021, user=True), False),  # the owner confirmed it: never weak
])
def test_weak_matches_page_rule(tmp_path, extra, is_weak):
    state, od, _ = make(tmp_path)
    state["photos"][0]["dets"][0].update(extra)
    bird = export.build(state, od, {"cowscj1": 1})["photos"][0]["birds"][0]
    assert bird["weak"] is is_weak and export.build(state, od, {})["schema"] == 1
