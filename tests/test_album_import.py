import json
from pathlib import Path

import httpx
from PIL import Image

import server

FIXTURE = Path(__file__).parent / "fixtures" / "album_page.html"
KEY1 = {"media_key": "KEY1", "base_url": "https://lh3/a", "width": 3628, "height": 2418}


def test_album_items_parses_keys_and_sizes(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: type("R", (), {"text": FIXTURE.read_text()})())
    title, items = server.album_items("https://photos.app.goo.gl/x")
    assert title == "Title"
    assert items == [KEY1, {"media_key": "KEY2", "base_url": "https://lh3/b", "width": 7728, "height": 5152}]


def test_new_outing_stores_album_fields(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OUTINGS", tmp_path / "outings")
    monkeypatch.setattr(server, "start_processing", lambda oid: None)
    monkeypatch.setattr(server, "guess_place", lambda name: dict(name="", lat=None, lng=None, state="", country=""))
    files = []
    for n in ("a.jpg", "b.jpg"):
        f = tmp_path / n
        Image.new("RGB", (8, 8)).save(f)
        files.append(f)
    oid = server.new_outing("T", files, album_url="https://photos.app.goo.gl/x", items_by_file={"a.jpg": KEY1})
    s = json.loads((server.OUTINGS / oid / "state.json").read_text())
    a, b = s["photos"]
    assert (a["media_key"], a["base_url"], a["album_w"], a["album_h"]) == ("KEY1", "https://lh3/a", 3628, 2418)
    assert "media_key" not in b
    assert s["album_url"] == "https://photos.app.goo.gl/x"
