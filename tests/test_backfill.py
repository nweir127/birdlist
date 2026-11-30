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
