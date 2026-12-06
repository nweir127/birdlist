import os
from datetime import datetime

import httpx
import pytest

import taxonomy as T

VERSIONS = [{"authorityVer": 2026.0, "latest": True}, {"authorityVer": 2025.0, "latest": False},
            {"authorityVer": 2021.01, "latest": False}]


class Resp:
    def __init__(self, content=b"", data=None, status=200):
        self.content, self._data, self.status_code = content, data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(str(self.status_code), request=None, response=None)

    def json(self):
        return self._data


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "DATA", tmp_path)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: Resp(data=VERSIONS) if url.endswith("/versions")
                        else Resp(content=b"SCIENTIFIC_NAME\nParus major\n"))
    return tmp_path


def test_version_file_wins(data):
    (data / "ebird_taxonomy.version").write_text("2026")
    assert T.taxonomy_version() == ("2026", False)


def test_inferred_from_mtime(data):
    csv_path = data / "ebird_taxonomy.csv"
    csv_path.write_text("SCIENTIFIC_NAME\n")
    t = datetime(2025, 11, 1).timestamp()
    os.utime(csv_path, (t, t))
    assert T.taxonomy_version() == ("2025", True)


def test_download_writes_version(data):
    T.taxonomy()
    assert (data / "ebird_taxonomy.version").read_text() == "2026"
    assert T.taxonomy_version() == ("2026", False)


def _csv_year(data, year):
    csv_path = data / "ebird_taxonomy.csv"
    csv_path.write_text("SCIENTIFIC_NAME\n")
    t = datetime(year, 6, 1).timestamp()
    os.utime(csv_path, (t, t))


def test_offline_falls_back_to_csv_year_and_caches(data, monkeypatch):
    _csv_year(data, 2024)
    calls = []

    def offline(url, **kw):
        calls.append(url)
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", offline)
    assert T.taxonomy_version() == ("2024", True)
    assert (data / "ebird_taxonomy.version.inferred").read_text() == "2024"
    assert T.taxonomy_version() == ("2024", True)
    assert len(calls) == 1


def test_http_error_falls_back(data, monkeypatch):
    _csv_year(data, 2023)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: Resp(data={"error": "x"}, status=503))
    assert T.taxonomy_version() == ("2023", True)


def test_inferred_from_network_is_cached(data, monkeypatch):
    _csv_year(data, 2025)
    assert T.taxonomy_version() == ("2025", True)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("network called"))
    assert T.taxonomy_version() == ("2025", True)
