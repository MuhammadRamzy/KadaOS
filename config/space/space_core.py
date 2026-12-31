"""Local station, CelesTrak passes, and receive-only recordings."""
import ctypes
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import wave

UTC = timezone.utc
ASSETS = Path(__file__).resolve().parent
HOME = Path.home()
CONFIG = Path(os.getenv("XDG_CONFIG_HOME", HOME / ".config")) / "myos/space"
CACHE = Path(os.getenv("XDG_CACHE_HOME", HOME / ".cache")) / "myos/space"
DATA = Path(os.getenv("XDG_DATA_HOME", HOME / ".local/share")) / "myos/space"
TOOLS = {
    "Gpredict": "gpredict",
    "Stellarium": "stellarium",
    "GNU Radio Companion": "gnuradio-companion",
    "SatDump": "satdump-ui",
    "gr-satellites": "gr_satellites",
    "RTL-SDR capture": "rtl_sdr",
}
# A starter set; the user adds, edits and removes missions in the app (missions.json).
DEFAULT_MISSIONS = (
    {"name": "ISS", "norad": 25544, "downlink_mhz": 145.8, "mode": "FM"},
    {"name": "AO-73 FUNcube-1", "norad": 39444, "downlink_mhz": 145.935, "mode": "BPSK 1k2"},
    {"name": "SO-50", "norad": 27607, "downlink_mhz": 436.795, "mode": "FM"},
    {"name": "KOYO", "norad": 69916, "downlink_mhz": 435.4, "mode": "FSK 9k6",
     "url": "https://koyo.hex20.space/full"},
)
GP_URL = "https://celestrak.org/NORAD/elements/gp.php"
DEMO_TIME = datetime(2019, 7, 21, 0, tzinfo=UTC)
DEMO_TLE = (
    "1 25544U 98067A   19202.99936697  .00001264  00000-0  29621-4 0  9993",
    "2 25544  51.6438 108.8670 0007089  15.9100  94.0508 15.51042063 17902",
)


def now():
    return datetime.now(UTC)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def write_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(value)
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Station:
    name: str = "Greenwich demo station"
    latitude: float = 51.4779
    longitude: float = -0.0015
    altitude: float = 46
    horizon: float = 10

    def validate(self):
        if not self.name.strip() or len(self.name) > 72:
            raise ValueError("Enter a station name of 1–72 characters.")
        if not (-90 <= self.latitude <= 90 and -180 <= self.longitude <= 180):
            raise ValueError("Latitude must be −90 to 90 and longitude −180 to 180.")
        if not (-500 <= self.altitude <= 9000 and 0 <= self.horizon <= 60):
            raise ValueError("Use −500 to 9000 m altitude and a 0° to 60° minimum elevation.")
        return self


def station():
    settings = read_json(CONFIG / "station.json")
    return Station(**settings).validate() if settings is not None else Station()


def station_saved():
    return (CONFIG / "station.json").is_file()


def save_station(value):
    write_json(CONFIG / "station.json", asdict(value.validate()))


def locate():
    """(lat, lon, altitude or None) from GeoClue. Needs a location agent (GNOME has one); else ValueError."""
    script = ("import gi; gi.require_version('Geoclue', '2.0'); from gi.repository import Geoclue\n"
              "l = Geoclue.Simple.new_sync('org.myos.Space', Geoclue.AccuracyLevel.EXACT, None).get_location()\n"
              "print(l.props.latitude, l.props.longitude, l.props.altitude)")
    try:
        out = subprocess.run(["/usr/bin/python3", "-c", script], capture_output=True, text=True, timeout=12)
        lat, lon, alt = (float(value) for value in out.stdout.split())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise ValueError("The location service did not answer. Search for your town instead.") from None
    return lat, lon, (alt if -500 <= alt <= 9000 else None)


def search_place(query):
    """OpenStreetMap place search: [(display name, lat, lon)]. Sends only the typed text."""
    query = str(query).strip()
    if not 2 <= len(query) <= 120:
        raise ValueError("Enter a town or address.")
    rows = request_json("https://nominatim.openstreetmap.org/search", {"q": query, "format": "jsonv2", "limit": 5})
    return [(row["display_name"], float(row["lat"]), float(row["lon"]))
            for row in rows if row.get("display_name") and row.get("lat") and row.get("lon")]


@dataclass(frozen=True)
class Mission:
    name: str
    norad: int
    downlink_mhz: float | None = None
    mode: str = ""
    url: str = ""

    def validate(self):
        if not self.name.strip() or len(self.name) > 72:
            raise ValueError("Enter a mission name of 1–72 characters.")
        catalog_id(self.norad)
        if self.downlink_mhz is not None and not 24 <= self.downlink_mhz <= 6000:
            raise ValueError("Use a downlink between 24 and 6000 MHz, or leave it empty.")
        if len(self.mode) > 40:
            raise ValueError("Keep the mode under 40 characters.")
        if self.url and not re.fullmatch(r"https://\S{4,300}", self.url):
            raise ValueError("Mission links must start with https://.")
        return self


def missions():
    saved = read_json(CONFIG / "missions.json")
    items = saved if isinstance(saved, list) else DEFAULT_MISSIONS
    result = []
    for item in items:
        try:
            result.append(Mission(**item).validate())
        except (TypeError, ValueError):
            pass
    return result


def save_missions(items):
    items = [item.validate() for item in items]
    if len({item.norad for item in items}) != len(items):
        raise ValueError("Each NORAD ID can be saved once.")
    write_json(CONFIG / "missions.json", [asdict(item) for item in items])


def request_json(url, params):
    request = Request(url + "?" + urlencode(params), headers={"User-Agent": "KadaOS-Space/1.0",
                                                              "Accept": "application/json"})
    with urlopen(request, timeout=10) as response:
        data = response.read(3_000_001)
    if len(data) > 3_000_000:
        raise ValueError("The catalog response was too large.")
    items = json.loads(data)
    if not isinstance(items, list) or not all(isinstance(row, dict) for row in items):
        raise ValueError("The catalog returned an unexpected response.")
    return items


def catalog_id(value):
    value = str(value).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value):
        raise ValueError("Enter a NORAD catalog number of 1–9 digits.")
    return int(value)


def elements(key, refresh=True):
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / f"gp-{key}.json"
    attempt = CACHE / f"gp-{key}.attempt"
    with (CACHE / f"gp-{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = read_json(cache) or {}
        rows = saved.get("rows", [])
        fetched = saved.get("fetched")
        if not refresh:
            return rows, "Cached offline" if rows else "No cached orbital data"
        last_attempt = read_json(attempt) or {}
        if now().timestamp() - last_attempt.get("at", 0) < 7200:
            message = last_attempt.get("error") or ("Cached" if rows else "Update already requested")
            return rows, message
        write_json(attempt, {"at": now().timestamp()})
        try:
            query = {"CATNR" if key.isdecimal() else "GROUP": key, "FORMAT": "JSON"}
            latest = request_json(GP_URL, query)
            valid = [row for row in latest if row.get("NORAD_CAT_ID") and row.get("EPOCH")]
            if not valid:
                raise ValueError("No orbital elements returned.")
            write_json(cache, {"fetched": now().isoformat(), "rows": valid})
            return valid, "Updated"
        except (OSError, ValueError) as error:
            message = f"Update unavailable ({error})"
            write_json(attempt, {"at": now().timestamp(), "error": message})
            return rows, ("Using cache · " if fetched else "") + message


def fallback_satellite(ts, number, refresh):
    """SatNOGS republishes TLEs for some targets when the primary GP feed is unavailable."""
    cache = CACHE / f"satnogs-{number}.json"
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / f"satnogs-{number}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = read_json(cache) or {}
        row = saved.get("row")
        if refresh and now().timestamp() - saved.get("attempt", 0) >= 7200:
            saved["attempt"] = now().timestamp()
            write_json(cache, saved)
            try:
                candidates = request_json("https://db.satnogs.org/api/tle/",
                                          {"norad_cat_id": number, "format": "json"})
                row = next((item for item in candidates
                            if item.get("norad_cat_id") == number and item.get("tle0")
                            and item.get("tle1") and item.get("tle2")), row)
                saved["row"] = row
                write_json(cache, saved)
            except (OSError, ValueError):
                pass
        if row:
            from skyfield.api import EarthSatellite

            satellite = EarthSatellite(row["tle1"], row["tle2"], row["tle0"].removeprefix("0 "), ts)
            if satellite.model.satnum == number:
                return satellite
    return None


@dataclass
class Pass:
    name: str
    catalog: int
    start: datetime
    peak: datetime
    end: datetime
    elevation: float
    epoch: datetime
    track: list
    demo: bool = False
    source: str = "CelesTrak OMM"

    def record(self):
        return {"target": self.name, "norad": self.catalog, "aos_utc": self.start.isoformat(),
                "peak_utc": self.peak.isoformat(), "los_utc": self.end.isoformat(),
                "max_elevation_deg": round(self.elevation, 1), "epoch_utc": self.epoch.isoformat(),
                "orbit_source": self.source}

    @property
    def stale(self):
        return not self.demo and abs(self.start - self.epoch) > timedelta(days=7)


def satellite_passes(satellite, site, start, days=2, demo=False, source="CelesTrak OMM"):
    from skyfield.api import wgs84

    ts = satellite.epoch.ts
    position = wgs84.latlon(site.latitude, site.longitude, elevation_m=site.altitude)
    begin = ts.from_datetime(start - timedelta(hours=3))
    end = ts.from_datetime(start + timedelta(days=days, hours=3))
    times, events = satellite.find_events(position, begin, end, altitude_degrees=site.horizon)
    relative = satellite - position
    result = []
    rise = None
    peaks = []
    for event, at in zip(events, times):
        if event == 0:
            rise, peaks = at, []
        elif event == 1 and rise is not None:
            peaks.append(at)
        elif event == 2 and rise is not None:
            if peaks and at.utc_datetime() >= start and rise.utc_datetime() < start + timedelta(days=days):
                peak = max(peaks, key=lambda p: relative.at(p).altaz()[0].degrees)
                elevation = float(relative.at(peak).altaz()[0].degrees)
                track_times = ts.linspace(rise, at, 36)
                altitude, azimuth, _ = relative.at(track_times).altaz()
                result.append(Pass(satellite.name, satellite.model.satnum, rise.utc_datetime(),
                                   peak.utc_datetime(), at.utc_datetime(), elevation,
                                   satellite.epoch.utc_datetime(),
                                   list(zip(altitude.degrees.tolist(), azimuth.degrees.tolist())), demo, source))
            rise, peaks = None, []
    return result


def satellite(ts, number, refresh=True):
    """(EarthSatellite or None, source, status) from CelesTrak OMM, else the SatNOGS TLE fallback."""
    from skyfield.api import EarthSatellite

    rows, message = elements(str(number), refresh)
    for fields in rows:
        if fields.get("NORAD_CAT_ID") == number:
            try:
                return EarthSatellite.from_omm(ts, fields), "CelesTrak OMM", message
            except (ValueError, KeyError, TypeError, OverflowError) as error:
                message = f"Invalid orbital elements ({error})"
    try:
        sat = fallback_satellite(ts, number, refresh)
    except (ValueError, TypeError, OverflowError):
        sat = None
    return (sat, "SatNOGS TLE", "SatNOGS TLE fallback") if sat else (None, "", f"No elements · {message}")


def predictions(site, ids=None, refresh=True, demo=False, clock=None):
    from skyfield.api import EarthSatellite, load

    ts = load.timescale(builtin=True)
    if demo:
        sat = EarthSatellite(*DEMO_TLE, "ISS (ZARYA)", ts)
        return satellite_passes(sat, Station(), DEMO_TIME, demo=True,
                                source="Historical TLE"), "Historical demonstration · 21 July 2019"
    clock = clock or now()
    names = {item.norad: item.name for item in missions()}
    result, messages = [], []
    for number in ids or names:
        sat, source, message = satellite(ts, number, refresh)
        messages.append(f"{names.get(number, 'NORAD')} {number} · {message}")
        for item in satellite_passes(sat, site, clock, source=source) if sat else ():
            item.name = names.get(number, item.name)
            result.append(item)
    return sorted(result, key=lambda item: item.start), "\n".join(messages)


def radio_reference(number):
    rows = request_json("https://db.satnogs.org/api/transmitters/",
                        {"satellite__norad_cat_id": catalog_id(number), "format": "json"})
    return [row for row in rows if row.get("alive") and row.get("downlink_low")]


def recording_root():
    saved = read_json(CONFIG / "recording.json") or {}
    return Path(saved["directory"]) if saved.get("directory") else DATA / "recordings"


def set_recording_root(path):
    path = Path(path).expanduser()
    if not path.is_absolute():
        raise ValueError("Use an absolute recording folder.")
    path.mkdir(parents=True, exist_ok=True)
    write_json(CONFIG / "recording.json", {"directory": str(path)})


def rtl_count():
    try:
        packaged = next(iter((ASSETS / "runtime/usr/lib").glob("*/librtlsdr.so.0")), None)
        try:
            library = ctypes.CDLL("librtlsdr.so.0")
        except OSError:
            if packaged is None:
                return None
            library = ctypes.CDLL(str(packaged))
        count = library.rtlsdr_get_device_count
        count.restype = ctypes.c_uint32
        return count()
    except (OSError, AttributeError):
        return None


def tools():
    return {title: tool(command) for title, command in TOOLS.items()}


def tool(command):
    path = ASSETS / "tool-bin" / command
    return shutil.which(command) or (str(path) if os.access(path, os.X_OK) else None)


def decoder_ids():
    executable = tool(TOOLS["gr-satellites"])
    if not executable:
        return set()
    output = subprocess.check_output([executable, "--list_satellites"], text=True,
                                     timeout=25, stderr=subprocess.STDOUT)
    return {int(number) for number in re.findall(r"\(NORAD (\d+)\)", output)}


def new_session(root, number, kind):
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{now():%Y%m%dT%H%M%SZ}-{number}-{kind}-", dir=root))


def wav_details(path):
    with wave.open(os.fspath(path), "rb") as audio:
        if audio.getnchannels() not in (1, 2) or not audio.getnframes():
            raise ValueError("Choose a nonempty mono audio or stereo I/Q WAV.")
        return audio.getframerate(), audio.getnchannels()


def frame_count(path):
    if not path.is_file():
        return 0
    with path.open("rb") as stream:
        count = size = 0
        for chunk in iter(lambda: stream.read(65536), b""):
            for byte in chunk:
                if byte == 0xc0:
                    count += size > 1
                    size = 0
                else:
                    size += 1
    return count


def cu8_to_ci16(source, destination):
    import numpy as np

    with source.open("rb") as reader, destination.open("wb") as writer:
        for chunk in iter(lambda: reader.read(1_048_576), b""):
            if len(chunk) % 2:
                raise ValueError("I/Q file ends with a partial sample.")
            data = np.frombuffer(chunk, dtype=np.uint8).astype("<i2")
            ((data - 128) * 256).astype("<i2", copy=False).tofile(writer)


def decode(path, number, root=None, pass_data=None, sample=False, satyaml=None):
    number = catalog_id(number)
    executable = tool(TOOLS["gr-satellites"])
    if not executable:
        raise ValueError("Install gr-satellites to decode recordings.")
    path = Path(path).resolve()
    if satyaml is not None and (satyaml.suffix != ".yml" or not satyaml.is_file()):
        raise ValueError("Choose a local SatYAML .yml file.")
    raw_source = None
    if path.suffix == ".sigmf-meta":
        meta = read_json(path)
        if not isinstance(meta, dict) or not isinstance(meta.get("global"), dict):
            raise ValueError("Invalid SigMF metadata.")
        rate, channels = meta["global"].get("core:sample_rate"), 2
        if not isinstance(rate, (int, float)) or not 1 <= rate <= 100_000_000:
            raise ValueError("Invalid SigMF sample rate.")
        if meta["global"].get("core:datatype") == "cu8":
            raw_source = path.with_suffix(".sigmf-data")
        input_args = ["--sigmf", str(path)]
    else:
        rate, channels = wav_details(path)
        input_args = ["--wavfile", str(path)] + (["--iq"] if channels == 2 else [])
    output = new_session(root or recording_root(), number, "decode")
    env = {**os.environ, "GR_SATELLITES_SUBMIT_TLM": "0"}
    manifest = {"kind": "decode", "created_utc": now().isoformat(), "norad": number,
                "source": str(path), "sample_rate": rate, "channels": channels, "pass": pass_data,
                "state": "running", "sample": sample,
                "decoder": str(satyaml.resolve()) if satyaml is not None else str(number)}
    write_json(output / "session.json", manifest)
    try:
        with (output / "decode.log").open("w") as log, tempfile.TemporaryDirectory(dir=output) as work:
            if raw_source is not None:
                if shutil.disk_usage(output).free < raw_source.stat().st_size * 2 + 128 * 1024**2:
                    raise ValueError("More free space is needed to prepare this I/Q file for the decoder.")
                raw = Path(work) / "capture.ci16"
                cu8_to_ci16(raw_source, raw)
                input_args = ["--rawint16", str(raw), "--iq", "--samp_rate", str(rate)]
            args = [executable, manifest["decoder"], *input_args, "--kiss_out", str(output / "frames.kiss")]
            result = subprocess.run(args, cwd=output, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=600, stdin=subprocess.DEVNULL)
        frames = frame_count(output / "frames.kiss")
        manifest.update(state="failed" if result.returncode else "complete", frames=frames)
        if result.returncode:
            raise ValueError(f"Decoder exited with status {result.returncode}. Review decode.log in {output}")
    except (ValueError, OSError, subprocess.TimeoutExpired, ImportError):
        manifest.update(state="failed")
        raise
    finally:
        write_json(output / "session.json", manifest)
    return output, frames


def capture(number, frequency, seconds, device=0, root=None, pass_data=None):
    number = catalog_id(number)
    executable = tool(TOOLS["RTL-SDR capture"])
    if not executable:
        raise ValueError("Install RTL-SDR utilities to capture.")
    count = rtl_count()
    if count == 0 or device < 0 or (count is not None and device >= count):
        raise ValueError("Connect an RTL-SDR and select a detected receiver.")
    if not (24_000_000 <= frequency <= 1_766_000_000 and 1 <= seconds <= 900):
        raise ValueError("Use 24–1766 MHz and 1–900 seconds.")
    root = root or recording_root()
    root.mkdir(parents=True, exist_ok=True)
    rate = 2_048_000
    estimated = seconds * rate * 2
    if shutil.disk_usage(root).free < estimated + 128 * 1024**2:
        raise ValueError("Choose a recording folder with more free space.")
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / "capture.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another Space recording is active.") from error
        output = new_session(root, number, "iq")
        iq = output / "capture.sigmf-data"
        manifest = {"kind": "rf-capture", "created_utc": now().isoformat(), "norad": number,
                    "center_frequency_hz": frequency, "sample_rate": rate, "sample_format": "cu8",
                    "seconds_requested": seconds, "device_index": device, "pass": pass_data, "state": "running"}
        write_json(output / "session.json", manifest)
        try:
            with (output / "capture.log").open("w") as log:
                result = subprocess.run([executable, "-d", str(device), "-f", str(frequency), "-s", str(rate),
                                         "-n", str(rate * seconds), str(iq)],
                                        stdout=log, stderr=subprocess.STDOUT, timeout=seconds + 25)
            size = iq.stat().st_size if iq.exists() else 0
            if result.returncode or size < estimated:
                raise ValueError(f"Recording incomplete. Check USB access or receiver use and review {output / 'capture.log'}")
            write_json(output / "capture.sigmf-meta", {
                "global": {"core:datatype": "cu8", "core:sample_rate": rate, "core:version": "1.2.5"},
                "captures": [{"core:sample_start": 0, "core:frequency": frequency, "core:datetime": manifest["created_utc"]}],
                "annotations": [],
            })
            manifest.update(state="complete", bytes=size)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            manifest.update(state="failed")
            raise
        finally:
            write_json(output / "session.json", manifest)
    return output
