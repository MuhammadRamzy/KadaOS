"""Space entry point for KadaOS, Gpredict setup, and reproducible offline checks."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys

import space_core as core


def doctor():
    print("KadaOS Space")
    for name, path in core.tools().items():
        print(f"  {name:22} {path or 'install the Space packages'}")
    try:
        from skyfield import __version__
        print(f"  {'Skyfield':22} {__version__}")
    except ImportError:
        print(f"  {'Skyfield':22} install python3-skyfield")
    count = core.rtl_count()
    print(f"  RTL-SDR receivers      {count if count is not None else 'discovery unavailable'}")
    folder = core.recording_root()
    parent = next(item for item in (folder, *folder.parents) if item.exists())
    print(f"  Recordings             {folder} ({os.statvfs(parent).f_bavail * os.statvfs(parent).f_frsize / 1e9:.1f} GB free)")
    for path in sorted(core.CACHE.glob("gp-*.json")):
        data = core.read_json(path) or {}
        if data.get("fetched"):
            print(f"  OMM cache {path.stem[3:]}: {data['fetched']}")
    for path in sorted(core.CACHE.glob("satnogs-*.json")):
        row = (core.read_json(path) or {}).get("row") or {}
        if row.get("updated"):
            print(f"  SatNOGS TLE {path.stem[8:]}: {row['updated']}")


def main():
    parser = argparse.ArgumentParser(prog="kada-space", description=__doc__)
    modes = parser.add_subparsers(dest="command")
    gui = modes.add_parser("gui", help="open the native workspace")
    gui.add_argument("page", choices=("track", "radio"), nargs="?", default="track")
    modes.add_parser("doctor", help="show app, catalog, storage, and receiver status")
    track = modes.add_parser("passes", help="list upcoming passes")
    track.add_argument("catalog", nargs="*", type=core.catalog_id)
    track.add_argument("--demo", action="store_true")
    track.add_argument("--offline", action="store_true")
    track.add_argument("--json", action="store_true")
    station = modes.add_parser("station", help="show or save an observing station")
    station.add_argument("--set", nargs=5, metavar=("NAME", "LAT", "LON", "ALT_M", "MIN_DEG"))
    sample = modes.add_parser("sample", help="decode the bundled AO-73 signal")
    sample.add_argument("--output", type=Path)
    decode = modes.add_parser("decode", help="decode a WAV or SigMF recording")
    decode.add_argument("catalog", type=core.catalog_id)
    decode.add_argument("path", type=Path)
    decode.add_argument("--output", type=Path)
    decode.add_argument("--satyaml", type=Path, help="use a local decoder definition")
    gpredict = modes.add_parser("gpredict", help="install or refresh the Space module")
    gpredict.add_argument("--offline", action="store_true")
    gpredict.add_argument("--enable-tab", action="store_true")
    options = parser.parse_args()
    try:
        if options.command in (None, "gui"):
            from space_ui import App
            return App().run(["kada-space", getattr(options, "page", "track")])
        if options.command == "doctor":
            doctor()
        elif options.command == "station":
            if options.set:
                name, *coordinates = options.set
                site = core.Station(name, *(float(value) for value in coordinates))
                core.save_station(site)
                import space_gpredict
                if (space_gpredict.GPREDICT / space_gpredict.MODULE).exists():
                    space_gpredict.sync_station(site)
            print(json.dumps(asdict(core.station()), ensure_ascii=False))
        elif options.command == "passes":
            items, status = core.predictions(core.station(), options.catalog or None,
                                             refresh=not options.offline, demo=options.demo)
            if options.json:
                print(json.dumps({"status": status, "passes": [item.record() | {"stale": item.stale} for item in items]}))
            else:
                print(status)
                for item in items:
                    print(f"{item.start:%Y-%m-%d %H:%M:%S} UTC  {item.name:22}  {item.elevation:4.0f}°"
                          + ("  Stale elements" if item.stale else ""))
        elif options.command in ("sample", "decode"):
            is_sample = options.command == "sample"
            path, number = (core.ASSETS / "ao73.wav", 39444) if is_sample else (options.path, options.catalog)
            folder, frames = core.decode(path, number, options.output, sample=is_sample,
                                         satyaml=None if is_sample else options.satyaml)
            print(f"{frames} frames · {folder}")
            return int(is_sample and frames != 2)
        elif options.command == "gpredict":
            import space_gpredict
            missing = space_gpredict.install(refresh=not options.offline)
            if options.enable_tab:
                space_gpredict.enable_tab()
            print(f"Space module · {len(core.missions())} missions" + (f" · no orbit yet: {', '.join(missing)}" if missing else ""))
    except (ImportError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Space: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
