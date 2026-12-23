import json
from pathlib import Path

import httpx
import pytest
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


def _paged(monkeypatch, pages, total):
    """An album whose page embeds pages[0]; tokens t1, t2... fetch the rest. pages: lists of media keys."""
    raw = lambda ks: [[k, ["https://lh3/" + k, 40, 30]] for k in ks]
    tok = lambda i: f"t{i}" if i < len(pages) else ""
    info = ["ALBUM", "Title"] + [None] * 19 + [total]
    html = ("AF_initDataCallback({key: 'ds:1', hash: '1', data:"
            + json.dumps([None, raw(pages[0]), tok(1), info]) + ", sideChannel: {}});")
    asked = []

    def post(url, data=None, **k):
        args = json.loads(json.loads(data["f.req"])[0][0][1])
        asked.append(args)
        i = int(args[1][1:])
        body = json.dumps([["wrb.fr", "snAcKc", json.dumps([None, raw(pages[i]), tok(i + 1)])]])
        return httpx.Response(200, text=")]}'\n\n" + body + "\n", request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "get", lambda u, **k: httpx.Response(
        200, text=html, request=httpx.Request("GET", "https://photos.google.com/share/ALBUM?key=AUTH")))
    monkeypatch.setattr(httpx, "post", post)
    return asked


def test_every_page_of_a_big_album(monkeypatch):
    asked = _paged(monkeypatch, [["a", "b"], ["c", "d"], ["e"]], 5)
    assert [it["media_key"] for it in server.album_items("https://photos.app.goo.gl/x")[1]] == list("abcde")
    assert asked == [["ALBUM", "t1", None, "AUTH"], ["ALBUM", "t2", None, "AUTH"]]


def test_a_short_album_is_an_error(monkeypatch):
    _paged(monkeypatch, [["a", "b"], ["c"]], 5)
    with pytest.raises(ValueError, match="only 3 of that album's 5"):
        server.album_items("https://photos.app.goo.gl/x")
