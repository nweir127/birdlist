import json
import zipfile

import pytest
from fastapi import HTTPException

from PIL import Image

import export
import server


def outing(tmp_path, monkeypatch, final, photos=(), stars=None):
    monkeypatch.setattr(server, "OUTINGS", tmp_path)
    (tmp_path / "o1").mkdir()
    state = dict(id="o1", name="Walk", photos=list(photos), final=final, stars=stars or {},
                 meta=dict(protocol="Stationary", first=None, last=None, clock_offset_min=0, location="L",
                           lat=None, lng=None, state="CA", country="US", observers=1, complete=True,
                           distance_mi=None, comments=""))
    (tmp_path / "o1" / "state.json").write_text(json.dumps(state))


def test_csv_served_when_export_write_fails(monkeypatch, tmp_path, caplog):
    code = next(iter(server.TAX_BY_CODE))
    outing(tmp_path, monkeypatch, {code: dict(n=2, comment="")})

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(export, "write", boom)
    r = server.export_csv("o1")
    assert r.status_code == 200 and server.TAX_BY_CODE[code]["COMMON_NAME"] in r.body.decode()
    assert "disk full" in caplog.text


def test_zip_respects_removed_photos(monkeypatch, tmp_path):
    """final.photos == [] (owner removed every photo) sends no photo, even with a detection box and a star."""
    code = next(iter(server.TAX_BY_CODE))
    src = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(src)
    det = dict(x=0, y=0, w=4, h=4, code=code, user=True)
    outing(tmp_path, monkeypatch, {code: dict(n=1, comment="", photos=[])},
           photos=[dict(id="p1", name="a.jpg", src=str(src), dets=[det])], stars={code: ["p1"]})
    server.export_photos("o1")
    assert zipfile.ZipFile(tmp_path / "o1" / "photos.zip").namelist() == []


def test_zip_respects_empty_stars(monkeypatch, tmp_path):
    code = next(iter(server.TAX_BY_CODE))
    src = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(src)
    det = dict(x=0, y=0, w=4, h=4, code=code, user=True)
    outing(tmp_path, monkeypatch, {code: dict(n=1, comment="")},
           photos=[dict(id="p1", name="a.jpg", src=str(src), dets=[det])], stars={code: []})
    server.export_photos("o1")
    assert zipfile.ZipFile(tmp_path / "o1" / "photos.zip").namelist() == []


def test_has_export_follows_export_json(monkeypatch, tmp_path):
    outing(tmp_path, monkeypatch, final={})
    st = json.loads((tmp_path / "o1" / "state.json").read_text())
    (tmp_path / "o1" / "state.json").write_text(json.dumps(dict(st, species=[], extra=[], counts={})))
    assert server.get_outing("o1")["has_export"] is False
    (tmp_path / "o1" / "export.json").write_text("{}")
    assert server.get_outing("o1")["has_export"] is True


def test_refresh_export_writes_from_current_state(monkeypatch, tmp_path):
    code = next(iter(server.TAX_BY_CODE))
    src = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(src)
    det = dict(x=0, y=0, w=4, h=4, code=code, user=False, det=0.9, bird=0.02, px=200, guesses=[dict(code=code, p=0.8)])
    outing(tmp_path, monkeypatch, {code: dict(n=3, comment="")},
           photos=[dict(id="p1", name="a.jpg", src=str(src), dets=[det])])
    assert server.refresh_export("o1") == dict(ok=True, album=None)
    out = json.loads((tmp_path / "o1" / "export.json").read_text())
    assert out["checklist"][code]["count"] == 3 and out["photos"][0]["birds"][0]["weak"] is True
    assert not (tmp_path / "o1" / "export.json.tmp").exists()


def test_refresh_export_needs_final(monkeypatch, tmp_path):
    outing(tmp_path, monkeypatch, final=None)
    with pytest.raises(HTTPException) as e:
        server.refresh_export("o1")
    assert e.value.status_code == 400 and "Send to eBird" in e.value.detail
    assert not (tmp_path / "o1" / "export.json").exists()


def _saved(tmp_path, monkeypatch, final, delay=0.05):
    monkeypatch.setattr(server, "EXPORT_DELAY", delay)
    outing(tmp_path, monkeypatch, final)
    return server.read_state("o1")


def test_save_rewrites_export_debounced(monkeypatch, tmp_path):
    import time
    code = next(iter(server.TAX_BY_CODE))
    s = _saved(tmp_path, monkeypatch, {code: dict(n=2, comment="")})
    calls = []
    real = export.write
    monkeypatch.setattr(export, "write", lambda *a: calls.append(1) or real(*a))
    for _ in range(3):
        server.write_state("o1", s)
    time.sleep(0.5)
    assert len(calls) == 1
    assert json.loads((tmp_path / "o1" / "export.json").read_text())["checklist"][code]["count"] == 2


def test_save_without_final_writes_no_export(monkeypatch, tmp_path):
    import time
    s = _saved(tmp_path, monkeypatch, None)
    server.write_state("o1", s)
    time.sleep(0.3)
    assert not (tmp_path / "o1" / "export.json").exists()


def test_export_cache_avoids_rehash(monkeypatch, tmp_path):
    (tmp_path / "o1").mkdir()
    src = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(src)
    ph = dict(id="p1", name="a", src=str(src), time=None, dets=[])
    state = dict(id="o1", name="W", photos=[ph], final={}, stars={}, meta={})
    n = []
    real = export.hashlib.sha1
    monkeypatch.setattr(export.hashlib, "sha1", lambda *a: n.append(1) or real(*a))
    first = export.build(state, tmp_path / "o1", {})
    second = export.build(state, tmp_path / "o1", {})
    assert len(n) == 1 and first == second and (tmp_path / "o1" / ".export_cache.json").exists()
    src.write_bytes(src.read_bytes() + b"x")  # size changed: rehash
    export.build(state, tmp_path / "o1", {})
    assert len(n) == 2
