import json
import time

import httpx
import pytest
from fastapi import HTTPException

import server
from test_add_from_album import FILES, album, item, outing  # noqa: F401  (fixture)

NEW = "https://photos.app.goo.gl/new"
# the same two photos under the new album's media keys, plus one the outing doesn't have
NFILES = {"N0": ("Z.JPG", "2026-11-14T04:00:00"), "NA": ("A.JPG", "2026-11-14T04:01:00"),
          "N9": ("DSCF2399.JPG", "2026-11-14T03:55:00")}


def change(body, oid="o1"):
    job = server.set_album(oid, body)["job"]
    for _ in range(250):
        j = server.imports[job]
        if j["id"] or j["error"]:
            return j
        time.sleep(0.02)
    raise AssertionError("album job did not finish")


def state():
    return server.read_state("o1")


def test_rematches_existing_photos_to_new_album(outing, monkeypatch, tmp_path):
    before = state()
    got = album(monkeypatch, tmp_path, [item(k) for k in NFILES], NFILES)
    j = change({"album": NEW, "add_missing": False})
    assert j["error"] is None and j["matched"] == 2 and j["photos"] == 2 and j["unmatched"] == [] and j["added"] == 0
    assert got == []  # nothing downloaded
    s = state()
    assert s["album_url"] == NEW
    assert [(p["media_key"], p["base_url"], p["album_w"]) for p in s["photos"]] == [
        ("N0", "https://lh3/N0", 40), ("NA", "https://lh3/NA", 40)]
    for k in ("final", "meta", "stars", "counts", "species", "auto_breaks"):
        assert s[k] == before[k]
    assert s["photos"][0]["dets"] == before["photos"][0]["dets"] and s["photos"][1]["ignored"] is True


def test_unmatched_photo_loses_fields_from_another_album(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item("NA")], NFILES)  # Z.JPG (KEY0, old album) isn't in the new album
    j = change({"album": NEW})
    assert j["matched"] == 1 and j["unmatched"] == ["Z.JPG"]
    z, a = state()["photos"]
    assert not any(k in z for k in ("media_key", "base_url", "album_w", "album_h"))
    assert a["media_key"] == "NA"


def test_same_album_keeps_fields_of_unmatched_photos(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item("KEYA")], FILES)  # same album, KEY0 since removed from it
    j = change({"album": server.read_state("o1")["album_url"]})
    assert j["matched"] == 1 and j["unmatched"] == ["Z.JPG"]
    z, a = state()["photos"]
    assert z["media_key"] == "KEY0" and a["media_key"] == "KEYA"


def test_add_missing_appends_after_rematch(outing, monkeypatch, tmp_path):
    got = album(monkeypatch, tmp_path, [item(k) for k in NFILES], NFILES)
    j = change({"album": NEW, "add_missing": True})
    assert j["error"] is None and j["matched"] == 2 and j["added"] == 1 and j["names"] == ["DSCF2399.JPG"]
    assert got == [["N9"]]
    s = state()
    assert [p["media_key"] for p in s["photos"]] == ["N0", "NA", "N9"]
    assert s["photos"][2]["id"] == "p0002" and s["photos"][2]["done"] and s["processing"] is False


def test_export_rewritten_after_change(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item(k) for k in NFILES], NFILES)
    written = []
    monkeypatch.setattr(server.export, "write", lambda st, d, counts: written.append(st["album_url"]))
    change({"album": NEW})
    for _ in range(100):
        if written:
            break
        time.sleep(0.02)
    assert written[-1] == NEW


@pytest.mark.parametrize("url", ["", "http://photos.app.goo.gl/x", "https://example.com/share/x",
                                 "https://photos.google.com/album/x", "https://photos.app.goo.gl/"])
def test_rejects_bad_links(outing, monkeypatch, url):
    monkeypatch.setattr(server, "album_items", lambda u: pytest.fail("scraped a bad link"))
    with pytest.raises(HTTPException) as e:
        server.set_album("o1", {"album": url})
    assert e.value.status_code == 400 and "Google Photos" in e.value.detail


def test_rejects_link_that_is_not_an_album(outing, monkeypatch):
    def bad(u):
        raise ValueError("That link didn't open a shared album. In Google Photos, use Share → Create link.")
    monkeypatch.setattr(server, "album_items", bad)
    with pytest.raises(HTTPException) as e:
        server.set_album("o1", {"album": "https://photos.google.com/share/AF1Qx"})
    assert e.value.status_code == 400 and "shared album" in e.value.detail
    assert state()["album_url"] == "https://photos.app.goo.gl/x"


def test_album_unreachable_is_502(outing, monkeypatch):
    def down(u):
        raise httpx.ConnectError("no network")
    monkeypatch.setattr(server, "album_items", down)
    with pytest.raises(HTTPException) as e:
        server.set_album("o1", {"album": NEW})
    assert e.value.status_code == 502


def test_refused_while_processing(outing, monkeypatch, tmp_path):
    album(monkeypatch, tmp_path, [item("N0")], NFILES)
    s = state()
    s["processing"] = True
    (outing / "state.json").write_text(json.dumps(s))
    with pytest.raises(HTTPException) as e:
        server.set_album("o1", {"album": NEW})
    assert e.value.status_code == 409


def test_job_progress_through_http(outing, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    album(monkeypatch, tmp_path, [item(k) for k in NFILES], NFILES)
    c = TestClient(server.app)
    assert c.post("/api/outings/o1/album", json={"album": "bad"}).status_code == 400
    job = c.post("/api/outings/o1/album", json={"album": NEW, "add_missing": False}).json()["job"]
    for _ in range(250):
        j = c.get(f"/api/imports/{job}").json()
        if j["id"] or j["error"]:
            break
        time.sleep(0.02)
    assert j["id"] == "o1" and j["matched"] == 2 and j["phase"] == "matching"
