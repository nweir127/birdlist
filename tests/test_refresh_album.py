"""Add to Birdbook re-reads the album, so edits made in Google Photos after the import reach the export."""
import json

from PIL import Image

import server
from test_server_export import outing

URL = "https://photos.app.goo.gl/x"


def item(k, w=40, h=30, link=""):
    return dict(media_key=k, base_url=f"https://lh3/{k}{link}", width=w, height=h)


def setup(monkeypatch, tmp_path, items):
    monkeypatch.setattr(server, "EXPORT_DELAY", 60)
    code = next(iter(server.TAX_BY_CODE))
    outing(tmp_path, monkeypatch, {code: dict(n=2, comment="")})
    f = tmp_path / "o1" / "state.json"
    s = json.loads(f.read_text())
    s["album_url"] = URL
    Image.new("RGB", (40, 30)).save(tmp_path / "a.jpg")
    det = dict(x=0, y=0, w=0.4, h=0.4, code=code, user=True)
    s["photos"] = [dict(id=f"p000{i}", name=f"{k}.JPG", src=str(tmp_path / "a.jpg"), dets=[det], media_key=k,
                        base_url=f"https://lh3/{k}", album_w=40, album_h=30) for i, k in enumerate("AB")]
    f.write_text(json.dumps(s))

    def album(url):
        assert url == URL
        if isinstance(items, Exception):
            raise items
        return "T", items
    monkeypatch.setattr(server, "album_items", album)
    out = server.refresh_export("o1")
    ex = json.loads((tmp_path / "o1" / "export.json").read_text())
    return out["album"], {p["media_key"]: p for p in ex["photos"]}, s, json.loads(f.read_text())


def test_new_crop_removed_and_added_photos(monkeypatch, tmp_path):
    album, ex, before, after = setup(monkeypatch, tmp_path, [item("A", 20, 15, "/crop"), item("C")])
    assert album == dict(recropped=["A.JPG"], gone=["B.JPG"], new=1)
    assert (ex["A"]["album_w"], ex["A"]["album_h"], ex["A"]["base_url"]) == (20, 15, "https://lh3/A/crop")
    assert ex["B"]["album_gone"] is True and "album_gone" not in ex["A"]
    for b, a in zip(before["photos"], after["photos"]):  # the review is untouched
        assert (b["dets"], b.get("ignored")) == (a["dets"], a.get("ignored"))


def test_unchanged_album_changes_nothing(monkeypatch, tmp_path):
    album, ex, before, after = setup(monkeypatch, tmp_path, [item("A"), item("B")])
    assert album == dict(recropped=[], gone=[], new=0) and before == after


def test_unreadable_album_still_hands_off(monkeypatch, tmp_path):
    album, ex, before, after = setup(monkeypatch, tmp_path, OSError("offline"))
    assert "Couldn't read" in album["error"] and before == after and set(ex) == {"A", "B"}


def test_photo_back_in_the_album_is_no_longer_gone():
    from album_match import sync_album
    s = dict(album_url=URL, photos=[dict(id="p0", name="A.JPG", media_key="A", album_w=40, album_h=30, album_gone=True)])
    assert sync_album(s, [item("A")])["gone"] == [] and "album_gone" not in s["photos"][0]
