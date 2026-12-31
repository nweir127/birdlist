import json

import pytest
from PIL import Image

import camera_clock as cc
import server
from test_server_export import outing

PT, ET = dict(lat=37.45, lng=-122.12), dict(lat=38.76, lng=-77.05)


def meta(tz, place, first="2026-12-30T16:26:01", **kw):
    return dict(camera="X-T50", camera_tz=tz, first=first, **place, **kw)


def test_zone_and_location_give_the_correction():
    assert cc.correction(meta(-300, PT), {"X-T50": 180}) == -180  # on Eastern, back in California; the old memory is unused
    assert cc.correction(meta(-480, ET), {}) == 180
    assert cc.correction(meta(-300, ET), {}) == 0
    assert cc.correction(meta(-480, PT, "2026-10-25T10:00:00"), {}) == 60  # left on standard time in summer
    assert cc.correction(meta(330, PT), {}) == -810


def test_without_a_zone_or_a_place_the_remembered_one_applies():
    assert cc.correction(meta(None, PT), {"X-T50": 7}) == 7
    assert cc.correction(meta(-300, dict(lat=None, lng=None)), {"X-T50": 7}) == 7


def test_typed_error_is_remembered_beyond_the_zone():
    cams = {}
    cc.remember(meta(-300, PT, clock_offset_min=-197), cams)  # on Eastern and 17 minutes fast
    assert cams == {"X-T50" + cc.BEYOND: -17}
    assert cc.correction(meta(-300, ET), cams) == -17


def test_exif_zone_and_majority(tmp_path):
    ex = Image.Exif()
    ex.get_ifd(0x8769)[36881] = "-05:00"
    Image.new("RGB", (8, 8)).save(tmp_path / "a.jpg", exif=ex)
    assert cc.exif_zone(Image.open(tmp_path / "a.jpg").getexif()) == -300
    assert cc.exif_zone(Image.Exif()) is None
    assert cc.outing_zone([-300, -300, None]) == -300 and cc.outing_zone([-300, None]) is None and cc.outing_zone([]) is None


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "EXPORT_DELAY", 60)
    monkeypatch.setattr(server, "CAMERAS", tmp_path / "cameras.json")
    outing(tmp_path, monkeypatch, None)
    f = tmp_path / "o1" / "state.json"

    def put(**kw):
        m = dict(json.loads(f.read_text())["meta"], **kw)
        out = server.put_outing("o1", dict(meta=m))
        return out["clock_offset_min"], json.loads((tmp_path / "cameras.json").read_text()) if (tmp_path / "cameras.json").exists() else {}
    return put


def test_saving_follows_the_location_until_a_time_is_typed(saved):
    base = meta(-300, ET)
    assert saved(**base) == (0, {})
    assert saved(**PT) == (-180, {})  # the location moved
    assert saved(clock_offset_min=-197, clock_typed=True) == (-197, {"X-T50" + cc.BEYOND: -17})
    assert saved(**ET)[0] == -197  # typed: stands


def test_saving_an_old_outing_does_not_change_the_memory(saved):
    assert saved(camera="Canon", clock_offset_min=0) == (0, {})
    assert saved(clock_offset_min=-17) == (-17, {"Canon": -17})
    server.CAMERAS.write_text('{"Canon": 5}')
    assert saved(observers=3) == (-17, {"Canon": 5})


def test_new_outing_is_corrected_at_import(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "OUTINGS", tmp_path)
    monkeypatch.setattr(server, "CAMERAS", tmp_path / "cameras.json")
    monkeypatch.setattr(server, "start_processing", lambda oid: None)
    monkeypatch.setattr(server, "guess_place", lambda name: dict(name="Creek", state="CA", country="US", **PT))
    ex = Image.Exif()
    ex[272] = "X-T50"
    ex.get_ifd(0x8769).update({36867: "2026:12:30 16:26:01", 36881: "-05:00"})
    Image.new("RGB", (40, 30)).save(tmp_path / "a.jpg", exif=ex)
    m = server.read_state(server.new_outing("Creek", [tmp_path / "a.jpg"]))["meta"]
    assert (m["camera_tz"], m["clock_offset_min"]) == (-300, -180)
