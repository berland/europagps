"""Parse GPX files into simplified, cached tracks."""

from __future__ import annotations

import io
import logging
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable

import numpy as np

# Only daily files like 2013-06-22-A-hirtshals-padborg.gpx; merged files and
# sync-conflict copies are ignored.
FILENAME_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})(?:-(?P<part>[A-Z]))?(?:-(?P<desc>[^()]*))?\.gpx$"
)
BARE_AMP_RE = re.compile(rb"&(?!amp;|lt;|gt;|quot;|apos;|#)")
CACHE_VERSION = 4
# Simplification tolerance in metres per level of detail; level 0 is the coarsest.
LEVEL_TOLERANCES_M = (100.0, 20.0, 4.0, 0.0)  # 0 = all raw points
EARTH_R = 6371008.8
log = logging.getLogger("uvicorn.error")


@dataclass
class Track:
    id: str
    key: str  # cache key
    date: str
    year: int
    title: str
    distance_km: float
    points: int
    bbox: list[float]  # [south, west, north, east]
    levels: int  # number of detail levels available on disk
    coords: list[list[float]]  # coarsest level: [[lat, lon], ...]


def parse_filename(name: str) -> tuple[str, str] | None:
    """Return (date, title) or None if the file is not a daily track."""
    m = FILENAME_RE.match(name)
    if not m:
        return None
    desc = (m["desc"] or "").strip()
    title = desc.replace("-", " → ", 1) if desc else m["date"]
    return m["date"], title


def read_points(path: Path) -> np.ndarray:
    """Read all track points of a GPX file as an (n, 2) array of lat, lon."""
    data = BARE_AMP_RE.sub(b"&amp;", path.read_bytes())
    pts: list[tuple[float, float]] = []
    for _, el in ET.iterparse(io.BytesIO(data), events=("end",)):
        if el.tag.rsplit("}", 1)[-1] == "trkpt":
            pts.append((float(el.get("lat")), float(el.get("lon"))))
            el.clear()
    return np.array(pts, dtype=float).reshape(-1, 2)


def _to_xy(pts: np.ndarray) -> np.ndarray:
    lat0 = np.radians(pts[:, 0].mean())
    x = np.radians(pts[:, 1]) * np.cos(lat0) * EARTH_R
    y = np.radians(pts[:, 0]) * EARTH_R
    return np.column_stack([x, y])


def distance_km(pts: np.ndarray) -> float:
    if len(pts) < 2:
        return 0.0
    lat, lon = np.radians(pts[:, 0]), np.radians(pts[:, 1])
    dlat, dlon = np.diff(lat), np.diff(lon)
    a = np.sin(dlat / 2) ** 2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(dlon / 2) ** 2
    return float(2 * EARTH_R * np.arcsin(np.sqrt(a)).sum() / 1000)


def simplify(pts: np.ndarray, tolerance_m: float) -> np.ndarray:
    """Ramer-Douglas-Peucker (iterative, numpy-vectorised)."""
    n = len(pts)
    if n < 3:
        return pts
    xy = _to_xy(pts)
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        s, e = stack.pop()
        if e <= s + 1:
            continue
        seg = xy[e] - xy[s]
        rel = xy[s + 1 : e] - xy[s]
        norm = np.hypot(*seg)
        if norm == 0:
            d = np.hypot(rel[:, 0], rel[:, 1])
        else:
            d = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / norm
        i = int(d.argmax())
        if d[i] > tolerance_m:
            idx = s + 1 + i
            keep[idx] = True
            stack.append((s, idx))
            stack.append((idx, e))
    return pts[keep]


def cache_key(path: Path) -> str:
    st = path.stat()
    key = f"{path.name}-{st.st_size}-{int(st.st_mtime)}-v{CACHE_VERSION}"
    return re.sub(r"[^\w.-]", "_", key)


def level_file(cache_dir: Path, key: str, level: int) -> Path:
    return cache_dir / f"{key}.L{level}.json"


def load_track(path: Path, cache_dir: Path) -> Track | None:
    """Load a track, parsing the GPX file only if it is not cached.

    The cache holds <key>.json (metadata + coarsest level) and one
    <key>.L<n>.json per level, so finer levels can be served straight from disk.
    """
    parsed = parse_filename(path.name)
    if parsed is None:
        return None
    date, title = parsed
    key = cache_key(path)
    meta_file = cache_dir / f"{key}.json"
    if meta_file.exists():
        return Track(**json.loads(meta_file.read_text()))

    pts = read_points(path)
    if len(pts) == 0:
        return None
    levels = []
    source = pts
    for tol in reversed(LEVEL_TOLERANCES_M):  # finest first; coarser levels derive from it (cheaper)
        if tol > 0:
            source = simplify(source, tol)
        levels.append(np.round(source, 6 if tol == 0 else 5).tolist())
    levels.reverse()
    track = Track(
        id=path.stem,
        key=key,
        date=date,
        year=int(date[:4]),
        title=title,
        distance_km=round(distance_km(pts), 1),
        points=len(pts),
        bbox=[*pts.min(axis=0).round(5).tolist(), *pts.max(axis=0).round(5).tolist()],
        levels=len(levels),
        coords=levels[0],
    )
    cache_dir.mkdir(parents=True, exist_ok=True)
    for n, coords in enumerate(levels):
        _write_atomic(level_file(cache_dir, key, n), json.dumps(coords))
    _write_atomic(meta_file, json.dumps(asdict(track), ensure_ascii=False))  # last: marks the entry complete
    return track


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def find_gpx_files(data_dir: Path) -> list[Path]:
    """Daily files live in <data_dir>/raw if it exists, else in <data_dir>."""
    root = data_dir / "raw" if (data_dir / "raw").is_dir() else data_dir
    return sorted(p for p in root.glob("*.gpx") if FILENAME_RE.match(p.name))


def load_all(
    data_dir: Path,
    cache_dir: Path,
    progress: Callable[[int, int], None] | None = None,
    known: dict[str, Track] | None = None,
) -> list[Track]:
    tracks = []
    files = find_gpx_files(data_dir)
    log.info("Loading %d GPX files (uncached ones are parsed, this can take a while)", len(files))
    for i, p in enumerate(files, 1):
        if progress:
            progress(i - 1, len(files))
        log.info("[%d/%d] %s", i, len(files), p.name)
        try:
            t = (known or {}).get(cache_key(p)) or load_track(p, cache_dir)
        except (ET.ParseError, ValueError) as exc:
            print(f"Skipping {p.name}: {exc}")
            continue
        if t:
            tracks.append(t)
    tracks.sort(key=lambda t: (t.date, t.id))
    if progress:
        progress(len(files), len(files))
    log.info("Loaded %d tracks", len(tracks))
    return tracks
