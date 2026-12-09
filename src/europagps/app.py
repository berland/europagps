"""FastAPI app serving the map and track data."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .tracks import Track, find_gpx_files, level_file, load_all

STATIC = Path(__file__).parent / "static"


class TrackStore:
    """Holds tracks in memory; reloads when the set of GPX files changes."""

    def __init__(self, data_dir: Path, cache_dir: Path, min_interval: float = 10.0):
        self.data_dir, self.cache_dir = data_dir, cache_dir
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._signature: tuple | None = None
        self._checked = 0.0
        self._tracks: list[Track] = []
        self.ready = False
        self.done = 0
        self.total = 0

    def _progress(self, done: int, total: int) -> None:
        self.done, self.total = done, total

    def _current_signature(self) -> tuple:
        sigs = []
        for p in find_gpx_files(self.data_dir):
            st = p.stat()
            sigs.append((p.name, st.st_size, st.st_mtime_ns))
        return tuple(sigs)

    def get(self, force: bool = False) -> list[Track]:
        with self._lock:
            now = time.monotonic()
            if not force and self._signature is not None and now - self._checked < self.min_interval:
                return self._tracks
            sig = self._current_signature()
            if force or sig != self._signature:
                self._tracks = load_all(
                    self.data_dir, self.cache_dir, self._progress, {t.key: t for t in self._tracks}
                )
                self._signature = sig
                self.ready = True
            self._checked = now
            return self._tracks


def create_app(data_dir: Path | None = None, cache_dir: Path | None = None) -> FastAPI:
    data_dir = data_dir or Path(os.environ.get("EUROPAGPS_DATA", "."))
    cache_dir = cache_dir or Path(os.environ.get("EUROPAGPS_CACHE", "./.cache"))
    store = TrackStore(data_dir, cache_dir, min_interval=float(os.environ.get("EUROPAGPS_RESCAN_SECONDS", "10")))
    app = FastAPI(title="Europa GPS")

    @app.on_event("startup")
    def warm_in_background():
        threading.Thread(target=store.get, daemon=True).start()

    @app.get("/api/tracks")
    def tracks():
        if not store.ready:
            return JSONResponse({"loading": True, "done": store.done, "total": store.total}, status_code=503)
        data = []
        for t in store.get():
            d = asdict(t)
            d.pop("key")
            data.append(d)
        return JSONResponse(data, headers={"Cache-Control": "no-cache"})

    @app.get("/api/tracks/{track_id}/{level}")
    def track_level(track_id: str, level: int):
        for t in store.get():
            if t.id == track_id:
                if not 0 <= level < t.levels:
                    raise HTTPException(404, "No such level")
                return FileResponse(
                    level_file(store.cache_dir, t.key, level),
                    media_type="application/json",
                    headers={"Cache-Control": "no-cache"},
                )
        raise HTTPException(404, "No such track")

    @app.get("/api/version")
    def version():
        tracks = store.get()
        return {"version": f"{len(tracks)}-{hash(tuple((t.key) for t in tracks)) & 0xFFFFFFFF:x}"}

    @app.post("/api/reload")
    def reload():
        return {"tracks": len(store.get(force=True))}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
