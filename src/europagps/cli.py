import argparse
import os
from pathlib import Path

from .tracks import load_all


def main() -> None:
    ap = argparse.ArgumentParser(prog="europagps")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, helptext in (("serve", "Run the web server"), ("warm", "Pre-build the track cache")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--data", default=os.environ.get("EUROPAGPS_DATA", "."))
        p.add_argument("--cache", default=os.environ.get("EUROPAGPS_CACHE", "./.cache"))
        if name == "serve":
            p.add_argument("--host", default="127.0.0.1")
            p.add_argument("--port", type=int, default=8000)

    args = ap.parse_args()
    if args.cmd == "serve":
        import uvicorn

        from .app import create_app

        uvicorn.run(create_app(Path(args.data), Path(args.cache)), host=args.host, port=args.port)
    else:
        tracks = load_all(Path(args.data), Path(args.cache))
        print(f"{len(tracks)} tracks, {sum(t.distance_km for t in tracks):.0f} km")
