import os
from datetime import datetime

import httpx
import pytest

import pipeline

VERSIONS = [{"authorityVer": 2026.0, "latest": True}, {"authorityVer": 2025.0, "latest": False},
            {"authorityVer": 2021.01, "latest": False}]


class Resp:
    def __init__(self, content=b"", data=None):
        self.content, self._data = content, data

    def json(self):
        return self._data


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "DATA", tmp_path)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: Resp(data=VERSIONS) if url.endswith("/versions")
                        else Resp(content=b"SCIENTIFIC_NAME\nParus major\n"))
    return tmp_path


def test_version_file_wins(data):
    (data / "ebird_taxonomy.version").write_text("2026")
    assert pipeline.taxonomy_version() == ("2026", False)


def test_inferred_from_mtime(data):
    csv_path = data / "ebird_taxonomy.csv"
    csv_path.write_text("SCIENTIFIC_NAME\n")
    t = datetime(2025, 11, 1).timestamp()
    os.utime(csv_path, (t, t))
    assert pipeline.taxonomy_version() == ("2025", True)


def test_download_writes_version(data):
    pipeline.taxonomy()
    assert (data / "ebird_taxonomy.version").read_text() == "2026"
    assert pipeline.taxonomy_version() == ("2026", False)
