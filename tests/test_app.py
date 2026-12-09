from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from europagps.app import create_app
from europagps.tracks import parse_filename, simplify

GPX = """<?xml version="1.0"?>
<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1"><trk><name>A & B</name><trkseg>
{pts}</trkseg></trk></gpx>"""


def write_gpx(path: Path, n=200):
    pts = "".join(f'<trkpt lat="{60 + i * 0.001}" lon="{10 + i * 0.001}"/>\n' for i in range(n))
    path.write_text(GPX.format(pts=pts), encoding="utf-8")


def test_parse_filename():
    assert parse_filename("2013-06-22-A-ålgård-kristiansand.gpx") == ("2013-06-22", "ålgård → kristiansand")
    assert parse_filename("2019(conflicted copy).gpx") is None
    assert parse_filename("2019.gpx") is None


def test_simplify_straight_line():
    pts = np.column_stack([np.linspace(60, 61, 100), np.linspace(10, 11, 100)])
    assert len(simplify(pts, 30.0)) == 2


def test_api_picks_up_new_files(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    write_gpx(raw / "2020-01-01-a-b.gpx")
    write_gpx(raw / "2020.gpx")  # merged file, must be ignored
    client = TestClient(create_app(tmp_path, tmp_path / "cache"))
    assert client.get("/api/tracks").status_code == 503  # not loaded yet (startup hook not run)
    assert client.post("/api/reload").json() == {"tracks": 1}
    listing = client.get("/api/tracks").json()
    assert len(listing) == 1 and listing[0]["levels"] == 4
    assert client.get(f"/api/tracks/{listing[0]['id']}/3").status_code == 200
    assert client.get(f"/api/tracks/{listing[0]['id']}/9").status_code == 404
    write_gpx(raw / "2021-02-02-c-d.gpx")
    assert client.post("/api/reload").json() == {"tracks": 2}
    assert client.get("/").status_code == 200
