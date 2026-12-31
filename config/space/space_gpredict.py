"""Keep a Gpredict "Space" tab in step with the saved missions and station, without replacing other preferences."""
import configparser
from pathlib import Path
import re
import shutil
import subprocess

import space_core as core

GPREDICT = core.CONFIG.parents[1] / "Gpredict"
MODULE = "modules/Space.mod"
QTH = "kada-space.qth"
TRSP_HEADER = "[Space downlink]\n"


def create(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x") as handle:
            handle.write(content)
    except FileExistsError:
        pass


def backup_settings(settings):
    backup = settings.with_suffix(".cfg.pre-space")
    if not backup.exists():
        shutil.copy2(settings, backup)


def update_satellite(root, mission, sat):
    from sgp4.exporter import export_tle

    tle1, tle2 = export_tle(sat.model)
    path = root / "satdata" / f"{mission.norad}.sat"
    if not path.exists():
        create(path, f"[Satellite]\nVERSION=1.1\nNAME={mission.name}\nNICKNAME={mission.name}\n"
                     f"TLE1={tle1}\nTLE2={tle2}\n")
        return
    current = path.read_text()
    parsed = configparser.ConfigParser(interpolation=None)
    try:
        parsed.read_string(current)
        from skyfield.api import EarthSatellite
        previous = EarthSatellite(parsed["Satellite"]["TLE1"], parsed["Satellite"]["TLE2"], ts=sat.epoch.ts)
    except (configparser.Error, KeyError, ValueError):
        return
    if sat.epoch.tt > previous.epoch.tt:
        backup = path.with_suffix(".sat.kada-backup")
        if not backup.exists():
            shutil.copy2(path, backup)
        for key, value in (("TLE1", tle1), ("TLE2", tle2)):
            current = re.sub(rf"(?m)^{key}=.*$", lambda _: f"{key}={value}", current)
        core.write_text(path, current)


def install(refresh=True, root=None):
    """Write the Space tab and return the names of missions Gpredict has no orbit for."""
    from skyfield.api import load

    root = root or GPREDICT
    ts = load.timescale(builtin=True)
    tracked, missing = [], []
    for mission in core.missions():
        sat = core.satellite(ts, mission.norad, refresh)[0]
        if sat is not None:
            try:
                update_satellite(root, mission, sat)
            except ValueError:  # ponytail: export_tle can't write 6-digit (Alpha-5) IDs; Gpredict skips those
                pass
        if not (root / "satdata" / f"{mission.norad}.sat").exists():
            missing.append(mission.name)
            continue
        tracked.append(mission.norad)
        trsp = root / f"trsp/{mission.norad}.trsp"
        if mission.downlink_mhz and (not trsp.exists() or trsp.read_text().startswith(TRSP_HEADER)):
            hz = round(mission.downlink_mhz * 1e6)
            core.write_text(trsp, f"{TRSP_HEADER}DOWN_LOW={hz}\nDOWN_HIGH={hz}\nMODE={mission.mode}\n")
    module = root / MODULE
    satellites = "SATELLITES=" + "".join(f"{number};" for number in tracked)
    if module.exists():
        core.write_text(module, re.sub(r"(?m)^SATELLITES=.*$", lambda _: satellites, module.read_text()))
    else:
        create(module, f"[GLOBAL]\n{satellites}\nQTHFILE={QTH}\n")
    sync_station(core.station(), root)
    return missing


def gpredict_running():
    return subprocess.run(["pgrep", "-x", "gpredict"], capture_output=True).returncode == 0


def sync_station(site, root=None):
    """Write the station file and make it Gpredict's default location, so every tab uses it."""
    root = root or GPREDICT
    name = site.name.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
    core.write_text(root / QTH, f"[QTH]\nLOCATION={name}\nLAT={site.latitude}\nLON={site.longitude}\n"
                                f"ALT={site.altitude:.0f}\nQTH_TYPE=0\n")
    settings = root / "gpredict.cfg"
    if not settings.is_file():
        return
    current = settings.read_text()
    if re.search(r"(?m)^DEFAULT_QTH=", current):
        new = re.sub(r"(?m)^DEFAULT_QTH=.*$", f"DEFAULT_QTH={QTH}", current)
    else:
        new = re.sub(r"(?m)^\[GLOBAL\]$", f"[GLOBAL]\nDEFAULT_QTH={QTH}", current, count=1)
    if new != current:
        backup_settings(settings)
        core.write_text(settings, new)


def enable_tab(root=None):
    root = root or GPREDICT
    settings = root / "gpredict.cfg"
    if not settings.is_file():
        return
    current = settings.read_text()
    match = re.search(r"(?m)^OPEN_MODULES=(.*)$", current)
    if not match:
        return
    modules = [value for value in match[1].split(";") if value]
    if "Space" not in modules:
        backup_settings(settings)
        core.write_text(settings, current[:match.start(1)] + ";".join([*modules, "Space"]) + current[match.end(1):])
