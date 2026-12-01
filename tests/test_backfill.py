import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from backfill_export import match_items


def item(k):
    return dict(media_key=k, base_url="u" + k, width=1, height=1)


def test_match_requires_time_when_names_repeat():
    photos = [dict(id="p0", name="DSCF0001.JPG", time="2026-01-01T10:00:00"),
              dict(id="p1", name="DSCF0001.JPG", time="2026-01-01T11:00:00")]
    downloads = [(item("a"), "DSCF0001.JPG", "2026-01-01T11:00:00"), (item("b"), "DSCF0001.JPG", "2026-01-01T10:00:00")]
    m = match_items(photos, downloads)
    assert m["p0"]["media_key"] == "b" and m["p1"]["media_key"] == "a"


def test_unique_name_without_time_matches():
    m = match_items([dict(id="p0", name="A.JPG", time=None)], [(item("a"), "A.JPG", None)])
    assert m["p0"]["media_key"] == "a"


def test_no_match_left_unmatched():
    photos = [dict(id="p0", name="A.JPG", time=None), dict(id="p1", name="B.JPG", time="2026-01-01T10:00:00")]
    m = match_items(photos, [(item("a"), "Z.JPG", None), (item("b"), "B.JPG", "2026-01-01T12:00:00")])
    assert m == {}


def test_parse_filename_prefers_rfc5987():
    from backfill_export import parse_filename
    assert parse_filename('attachment; filename="a.jpg"; filename*=UTF-8\'\'caf%C3%A9.jpg') == "café.jpg"
    assert parse_filename('attachment; filename="DSCF1.JPG"') == "DSCF1.JPG"
    assert parse_filename(None) is None


def test_apply_album_changes_only_album_fields():
    from backfill_export import apply_album
    st = {"photos": [dict(id="p0", name="A", ignored=True), dict(id="p1", name="B")], "extra": 1}
    out = apply_album(st, "U", {"p0": dict(media_key="k", base_url="b", width=3, height=4)})
    assert out["photos"][0] == dict(id="p0", name="A", ignored=True, media_key="k", base_url="b", album_w=3, album_h=4)
    assert out["photos"][1] == dict(id="p1", name="B") and out["album_url"] == "U" and out["extra"] == 1
