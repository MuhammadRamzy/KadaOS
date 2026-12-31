#!/usr/bin/env python3
"""KadaOS Quick Settings — native live panels: Wi-Fi, Bluetooth, Clipboard history.

  panel.py control | sound | system | assistant | wifi | bluetooth | clipboard | calendar | inbox | remote | phone | storage | security | battery | projects | services | tasks   open that page (again = close; another page = switch)

One resident GTK4/libadwaita process: the first open takes ~1 s, later opens are instant. Pages listen to
NetworkManager / BlueZ / the clipboard database, so they update live while open. Closes on Esc or focus loss.
"""
import json, os, re, shlex, subprocess, sys, threading, time
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1"); gi.require_version("NM", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, NM, Pango

HOME = Path.home()
CLIPDB = HOME / ".cache/cliphist/db"
PINS = HOME / ".local/share/myos/clipboard-pins.json"
W, H = 400, 600

# ───────────────────────── pure helpers (tested) ─────────────────────────
def signal_icon(strength):
    s = "excellent" if strength >= 75 else "good" if strength >= 50 else "ok" if strength >= 25 else "weak"
    return f"network-wireless-signal-{s}-symbolic"

def ap_secured(flags, wpa, rsn):
    return bool(flags & 1) or bool(wpa) or bool(rsn)   # NM_802_11_AP_FLAGS_PRIVACY or any WPA/RSN flags

def ap_enterprise(wpa, rsn):
    return bool((wpa | rsn) & 0x200)                   # NM_802_11_AP_SEC_KEY_MGMT_802_1X

def best_networks(aps):
    """aps: dicts(ssid, strength, ...). One row per SSID (the access point in use, else the strongest), hidden SSIDs dropped, strongest first."""
    best = {}
    for a in aps:
        rank = lambda x: (bool(x.get("active")), x["strength"])
        if a["ssid"] and (a["ssid"] not in best or rank(a) > rank(best[a["ssid"]])): best[a["ssid"]] = a
    return sorted(best.values(), key=lambda a: (not a.get("active"), -a["strength"], a["ssid"].lower()))

def parse_cliphist(lines):
    """cliphist list lines -> [(id, preview, is_image)]."""
    out, seen = [], set()
    for line in lines:
        if "\t" not in line: continue
        cid, prev = line.split("\t", 1)
        if prev in seen: continue          # same text copied again: keep only the newest
        seen.add(prev)
        out.append((cid, prev, prev.startswith("[[ binary data") and any(t in prev for t in ("png", "jpeg", "jpg", "webp", "bmp", "gif"))))
    return out

def panel_origin(mon, width, right=10, top=8, bar=32):  # same margins as the notification centre (swaync)
    """Top-left for a panel: every bar item that opens one (clock, Wi-Fi, Bluetooth…) sits at the right end
    of the top bar, so panels drop down at the top-right, just under the bar."""
    mw = int(mon["width"] / mon["scale"])
    return mon["x"] + mw - width - right, mon["y"] + bar + top

def thumb_texture(data, width):
    """Decode an image already scaled down to `width` px (never holds the full-size pixels)."""
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    loader = GdkPixbuf.PixbufLoader()
    def size(l, w, h):                 # use the loader passed in: closing over `loader` makes a cycle that keeps
        if w > width: l.set_size(width, max(1, h * width // w))       # the full-size decoder alive (~25 MB each)
    loader.connect("size-prepared", size)
    loader.write(data); loader.close()
    pb = loader.get_pixbuf()
    return Gdk.Texture.new_for_pixbuf(pb) if pb else None

# ───────────────────────── shared UI helpers ─────────────────────────
CSS = """
window.panel { border-radius: 16px; background: alpha(#17171a, .92); }  /* dark glass: readable over white pages */
.panel-title { font-size: 15pt; font-weight: 700; }
.clip-text { font-family: "Adwaita Mono", monospace; font-size: 10pt; }
.clip-thumb { border-radius: 8px; }
.hint { font-size: 9pt; }
.cal-time { font-size: 30pt; font-weight: 800; }
.cal-date { font-size: 11pt; opacity: .65; margin-top: -2px; }
calendar { font-size: 11pt; padding: 4px; }
calendar:selected { background: @accent_bg_color; color: @accent_fg_color; border-radius: 8px; }
calendar.highlight, calendar:backdrop.highlight { color: @accent_color; font-weight: 800; }
.cal-up { font-size: 10pt; font-weight: 700; opacity: .6; }
.phone-card { padding-top: 6px; padding-bottom: 6px; }
.phone-icon.on { color: @accent_color; }
.phone-icon.away { opacity: .45; }
.phone-action { border-radius: 14px; padding: 0; }
.storage-free { font-size: 13pt; }
.sec-headline { font-size: 13pt; font-weight: 700; }
.bat-big { font-size: 26pt; }
.bat-chart { margin: 0 6px; }
calendar, calendar > header, calendar > grid { background: none; border: none; }
calendar > grid > label:checked:not(:selected) { color: @accent_color; font-weight: 800; }   /* a day with something on it */
.big-now { font-size: 22pt; font-weight: 800; font-feature-settings: "tnum"; }
progressbar.meter trough, progressbar.meter progress { min-height: 6px; border-radius: 99px; }
progressbar.meter.high progress { background: @warning_color; }
.cc-tile { background: alpha(@view_fg_color, .07); border-radius: 14px; }
.cc-tile button { background: none; box-shadow: none; border-radius: 14px; padding: 8px 10px; min-height: 40px; }
.cc-tile button:hover { background: alpha(@view_fg_color, .07); }
.cc-tile button.cc-more { padding: 0 8px; min-width: 16px; }
.cc-dot { min-width: 32px; min-height: 32px; border-radius: 99px; background: alpha(@view_fg_color, .12); }
.cc-tile .on .cc-dot { background: @accent_bg_color; color: @accent_fg_color; }
.cc-tile .alert .cc-dot { background: @warning_color; color: #0e0e10; }
.cc-name { font-size: 10.5pt; font-weight: 600; }
.cc-sub { font-size: 9pt; opacity: .7; }
.cc-card { background: alpha(@view_fg_color, .07); border-radius: 14px; padding: 6px 10px; }
.cc-power button:checked { background: @accent_bg_color; color: @accent_fg_color; }
.cc-pct { font-size: 9.5pt; font-feature-settings: "tnum"; }
.cc-short { padding: 8px 2px; border-radius: 12px; }
.cc-short label { font-size: 9pt; font-weight: 500; }
.cc-vital { font-size: 11.5pt; font-weight: 700; font-feature-settings: "tnum"; }
progressbar.disk-bar trough, progressbar.disk-bar progress { min-height: 8px; border-radius: 99px; }
progressbar.disk-bar.warn progress { background: @warning_color; }
progressbar.disk-bar.crit progress { background: @error_color; }
"""

def header(title, extra=None):
    box = Gtk.Box(spacing=8, margin_start=18, margin_end=14, margin_top=14, margin_bottom=6)
    box.append(Gtk.Label(label=title, css_classes=["panel-title"], hexpand=True, xalign=0))
    if extra: box.append(extra)
    return box

def footer_button(label, cmd, win):
    b = Gtk.Button(label=label, css_classes=["flat"], margin_bottom=8)
    def run(*_):
        win.hide_panel(); subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    b.connect("clicked", run); return b

def scroller(child):
    sw = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    clamp = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=12, margin_end=12, margin_bottom=8); clamp.append(child)
    sw.set_child(clamp); return sw

def status(icon, title, desc=""):
    return Adw.StatusPage(icon_name=icon, title=title, description=desc, vexpand=True, css_classes=["compact"])

# ───────────────────────── Wi-Fi (NetworkManager, live) ─────────────────────────
def trust_bin():
    return str(HOME / ".local/bin/trust") if (HOME / ".local/bin/trust").exists() else None     # not `which`: p11-kit also ships a /usr/bin/trust

class WifiPage(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.client, self.dev, self.pending, self.trust = win, None, None, None, ""
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Wi-Fi on/off")
        self.switch.update_property([Gtk.AccessibleProperty.LABEL], ["Wi-Fi"])
        self.spinner = Adw.Spinner(visible=False, tooltip_text="Scanning")
        hb = Gtk.Box(spacing=10); hb.append(self.spinner); hb.append(self.switch)
        self.append(header("Wi-Fi", hb))
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.group = Adw.PreferencesGroup(); self.stack.add_named(scroller(self.group), "list")
        self.off = status("network-wireless-disabled-symbolic", "Wi-Fi is off", "Turn it on to see networks.")
        self.none = status("network-wireless-no-route-symbolic", "No Wi-Fi adapter", "No wireless device was found.")
        self.empty = status("network-wireless-acquiring-symbolic", "Looking for networks…")
        for n, w in (("off", self.off), ("none", self.none), ("empty", self.empty)): self.stack.add_named(w, n)
        self.append(self.stack)
        self.append(footer_button("Wi-Fi settings…", ["gnome-control-center", "wifi"], win))
        self._timer = 0
        NM.Client.new_async(None, self._ready)

    def _ready(self, _src, res):
        try: self.client = NM.Client.new_finish(res)
        except GLib.Error as e: self.stack.set_visible_child(status("dialog-error-symbolic", "NetworkManager unavailable", e.message)); return
        self.switch.set_active(self.client.wireless_get_enabled())
        self.switch.connect("notify::active", lambda s, _p: self.client.wireless_get_enabled() != s.get_active()
                            and self.client.dbus_set_property(NM.DBUS_PATH, NM.DBUS_INTERFACE, "WirelessEnabled",
                                                              GLib.Variant("b", s.get_active()), -1, None, None))
        self.client.connect("notify::wireless-enabled", lambda *_: (self.switch.set_active(self.client.wireless_get_enabled()), self.refresh_soon()))
        self.client.connect("device-added", lambda *_: self._pick_device()); self.client.connect("device-removed", lambda *_: self._pick_device())
        self._pick_device()

    def _pick_device(self):
        self.dev = next((d for d in self.client.get_devices() if isinstance(d, NM.DeviceWifi)), None)
        if self.dev:
            for sig in ("access-point-added", "access-point-removed", "notify::active-access-point", "state-changed", "notify::last-scan"):
                self.dev.connect(sig, lambda *a: self.refresh_soon())
        self.refresh(); self.scan()

    def on_show(self): self._load_trust(); self.scan(); self.refresh()

    def scan(self):
        if self.dev and self.client and self.client.wireless_get_enabled():
            self.spinner.set_visible(True)
            self.dev.request_scan_async(None, lambda d, r: self._scanned(d, r))

    def _scanned(self, dev, res):
        try: dev.request_scan_finish(res)
        except GLib.Error: pass   # "scan already running" is normal
        GLib.timeout_add(2500, lambda: self.spinner.set_visible(False) or False)

    def refresh_soon(self):  # coalesce bursts of AP/strength signals
        if not self._timer: self._timer = GLib.timeout_add(400, self._tick)
    def _tick(self): self._timer = 0; self.refresh(); return False

    def refresh(self):
        if not self.client: return
        if not self.dev: self.stack.set_visible_child_name("none"); return
        if not self.client.wireless_get_enabled(): self.stack.set_visible_child_name("off"); return
        active = self.dev.get_active_access_point()
        known = {c.get_setting_wireless().get_ssid().get_data().decode(errors="replace"): c
                 for c in self.client.get_connections() if c.get_setting_wireless() and c.get_setting_wireless().get_ssid()}
        aps = []
        for ap in self.dev.get_access_points():
            ssid = ap.get_ssid().get_data().decode(errors="replace") if ap.get_ssid() else ""
            aps.append({"ssid": ssid, "strength": ap.get_strength(), "ap": ap, "active": bool(active and ap.get_path() == active.get_path()),
                        "secured": ap_secured(int(ap.get_flags()), int(ap.get_wpa_flags()), int(ap.get_rsn_flags())),
                        "enterprise": ap_enterprise(int(ap.get_wpa_flags()), int(ap.get_rsn_flags()))})
        nets = best_networks(aps)
        self.stack.remove(self.stack.get_child_by_name("list")); lists = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.stack.add_named(scroller(lists), "list")
        now, saved, other = Adw.PreferencesGroup(), Adw.PreferencesGroup(title="Saved"), Adw.PreferencesGroup(title="Other networks")
        state = self.dev.get_state()
        for n in nets:
            row = Adw.ActionRow(title=GLib.markup_escape_text(n["ssid"]), activatable=True)
            row.add_prefix(Gtk.Image(icon_name=signal_icon(n["strength"])))
            sub = []
            if n["active"]: sub.append("Connected" if state == NM.DeviceState.ACTIVATED else "Connecting…")
            elif n["ssid"] == self.pending: sub.append("Connecting…")
            if n["enterprise"]: sub.append("Enterprise")
            row.set_subtitle(" · ".join(sub))
            if n["secured"]: row.add_suffix(Gtk.Image(icon_name="system-lock-screen-symbolic", tooltip_text="Secured", css_classes=["dim-label"]))
            if n["active"]:
                b = Gtk.Button(label="Disconnect", valign=Gtk.Align.CENTER, css_classes=["flat"])
                b.connect("clicked", lambda *_: self.dev.disconnect_async(None, None)); row.add_suffix(b)
                if state == NM.DeviceState.ACTIVATED: row.set_subtitle(" · ".join(["Connected", *sub[1:], *self._link(n)])); row.set_subtitle_lines(2)
            else:
                row.connect("activated", lambda _r, n=n: self.connect_to(n, known.get(n["ssid"])))
            if not n["active"] and n["ssid"] in known:
                f = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=f"Forget {n['ssid']}", valign=Gtk.Align.CENTER, css_classes=["flat", "circular"])
                f.connect("clicked", lambda _b, n=n: self.forget(n["ssid"], known[n["ssid"]])); row.add_suffix(f)
            g = now if n["active"] else saved if n["ssid"] in known else other
            g.add(row); g.used = True
        if hasattr(now, "used") and trust_bin():
            t = Adw.ActionRow(title="How much to trust this network", subtitle=self.trust or "Home, Work or Public", activatable=True)
            t.add_prefix(Gtk.Image(icon_name="security-high-symbolic")); t.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            t.connect("activated", lambda *_: (self.win.hide_panel(), subprocess.Popen([trust_bin(), "menu"], start_new_session=True))); now.add(t)
        for g in (now, saved, other):
            if hasattr(g, "used"): lists.append(g)
        self.stack.set_visible_child_name("list" if nets else "empty")

    def _link(self, n):
        """IP address, band, speed and signal of the network you're on."""
        ip = self.dev.get_ip4_config(); a = ip.get_addresses() if ip else []
        ghz, mbit = n["ap"].get_frequency() / 1000, self.dev.get_bitrate() // 1000
        return [x for x in (a[0].get_address() if a else "", f"{'2.4' if ghz < 3 else '5' if ghz < 5.9 else '6'} GHz", f"{mbit} Mb/s" if mbit else "", f"signal {n['strength']}%") if x]

    def forget(self, ssid, conn):
        d = Adw.AlertDialog(heading=f"Forget “{ssid}”?", body="You'll need its password to connect again.")
        d.add_response("cancel", "Keep"); d.add_response("ok", "Forget"); d.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel"); d.set_close_response("cancel")
        def gone(c, r):
            try: c.delete_finish(r)
            except GLib.Error as e: self.win.toast(f"Couldn't forget {ssid}: {e.message}")
            self.refresh_soon()
        d.connect("response", lambda _d, r: r == "ok" and conn.delete_async(None, gone)); self.win.ask(d)

    def _load_trust(self):
        def work():
            try: c = json.loads(subprocess.run([trust_bin(), "--json"], capture_output=True, text=True, timeout=5).stdout or "null") or {}
            except (OSError, ValueError, subprocess.TimeoutExpired): c = {}
            GLib.idle_add(lambda: (setattr(self, "trust", (c.get("level") or "").title() or "Not set: Home, Work or Public"), self.refresh_soon(), False)[2])
        if trust_bin(): threading.Thread(target=work, daemon=True).start()

    def connect_to(self, n, conn):
        self.pending = n["ssid"]; self.refresh()
        done = lambda c, r: self._activated(c.add_and_activate_connection_finish, r, n["ssid"])
        if conn:
            self.client.activate_connection_async(conn, self.dev, n["ap"].get_path(), None,
                                                  lambda c, r: self._activated(c.activate_connection_finish, r, n["ssid"])); return
        if n["enterprise"]:
            self.win.toast("Enterprise network: finish setup in Wi-Fi settings")
            subprocess.Popen(["gnome-control-center", "wifi"], start_new_session=True); return
        if not n["secured"]:
            self.client.add_and_activate_connection_async(None, self.dev, n["ap"].get_path(), None, done); return
        d = Adw.AlertDialog(heading=f"Connect to “{n['ssid']}”", body="Enter the network password.")
        e = Adw.PasswordEntryRow(title="Password", activates_default=True); g = Adw.PreferencesGroup(); g.add(e)
        d.set_extra_child(g); d.add_response("cancel", "Cancel"); d.add_response("ok", "Connect")
        d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED); d.set_default_response("ok"); d.set_close_response("cancel")
        def resp(_d, r):
            if r != "ok" or not e.get_text(): self.pending = None; self.refresh(); return
            c = NM.SimpleConnection.new(); sec = NM.SettingWirelessSecurity.new()
            sec.set_property("key-mgmt", "wpa-psk"); sec.set_property("psk", e.get_text()); c.add_setting(sec)
            self.client.add_and_activate_connection_async(c, self.dev, n["ap"].get_path(), None, done)
        d.connect("response", resp); self.win.ask(d); GLib.idle_add(e.grab_focus)

    def _activated(self, finish, res, ssid):
        try: finish(res)
        except GLib.Error as e: self.win.toast(f"Couldn't connect to {ssid}: {e.message}")
        self.pending = None; self.refresh_soon()

# ───────────────────────── Bluetooth (GNOME Bluetooth, live) ─────────────────────────
class BluetoothPage(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Bluetooth on/off")
        self.switch.update_property([Gtk.AccessibleProperty.LABEL], ["Bluetooth"])
        self.append(header("Bluetooth", self.switch))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.append(footer_button("Pair a new device…", ["blueman-manager"], win))
        try:
            gi.require_version("GnomeBluetooth", "3.0"); from gi.repository import GnomeBluetooth
            self.client = GnomeBluetooth.Client()
        except Exception as e:
            self.client = None; self.stack.add_named(status("bluetooth-disabled-symbolic", "Bluetooth unavailable", str(e)), "err"); return
        self.client.connect("notify::default-adapter-powered", lambda *_: self.refresh())
        self.client.connect("notify::default-adapter", lambda *_: self.refresh())
        self.switch.connect("notify::active", self._toggle)
        self.devices = self.client.get_devices()
        self.devices.connect("items-changed", lambda *_: self.refresh())
        self._watched = set(); self.refresh()

    def _toggle(self, s, _p):
        if self.client and self.client.props.default_adapter_powered != s.get_active():
            self.client.props.default_adapter_powered = s.get_active()

    def on_show(self): self.refresh()

    def refresh(self):
        if not self.client: return
        has = bool(self.client.props.default_adapter); on = has and self.client.props.default_adapter_powered
        self.switch.set_sensitive(has); self.switch.set_active(bool(on))
        old = self.stack.get_child_by_name("view")
        if old: self.stack.remove(old)
        if not has: view = status("bluetooth-disabled-symbolic", "No Bluetooth adapter", "Try: rfkill unblock bluetooth")
        elif not on: view = status("bluetooth-disabled-symbolic", "Bluetooth is off", "Turn it on to use your devices.")
        else:
            group = Adw.PreferencesGroup(title="My devices")
            devs = [self.devices.get_item(i) for i in range(self.devices.get_n_items())]
            devs = sorted([d for d in devs if d.props.paired or d.props.connected], key=lambda d: (not d.props.connected, (d.props.alias or "").lower()))
            for d in devs:
                if d.props.path not in self._watched:
                    self._watched.add(d.props.path)
                    for p in ("connected", "battery-percentage", "alias"): d.connect(f"notify::{p}", lambda *_: GLib.idle_add(self.refresh))
                row = Adw.ActionRow(title=GLib.markup_escape_text(d.props.alias or d.props.name or d.props.address or "Device"))
                row.add_prefix(Gtk.Image(icon_name=(d.props.icon or "bluetooth") + "-symbolic" if not (d.props.icon or "").endswith("symbolic") else d.props.icon))
                sub = ["Connected" if d.props.connected else "Not connected"]
                try:
                    if d.props.battery_percentage > 0: sub.append(f"{d.props.battery_percentage:.0f}% battery")
                except Exception: pass
                row.set_subtitle(" · ".join(sub))
                b = Gtk.Button(label="Disconnect" if d.props.connected else "Connect", valign=Gtk.Align.CENTER,
                               css_classes=["flat"] if d.props.connected else ["suggested-action"])
                b.connect("clicked", lambda btn, d=d: self.toggle_device(btn, d)); row.add_suffix(b); group.add(row)
            view = scroller(group) if devs else status("bluetooth-active-symbolic", "No paired devices", "Use “Pair a new device…” below.")
        self.stack.add_named(view, "view"); self.stack.set_visible_child(view)
        return False

    def toggle_device(self, btn, d):
        btn.set_sensitive(False); btn.set_label("Connecting…" if not d.props.connected else "Disconnecting…")
        def done(c, res):
            try: c.connect_service_finish(res)
            except GLib.Error as e: self.win.toast(f"{d.props.alias}: {e.message}")
            self.refresh()
        self.client.connect_service(d.props.path, not d.props.connected, None, done)

# ───────────────────────── Clipboard history (cliphist, live) ─────────────────────────
def clip_kind(text, img):
    return "Images" if img else "Links" if re.fullmatch(r"https?://\S+", text.strip()) else "Text"

def load_pins():
    try: return [p for p in json.loads(PINS.read_text()) if isinstance(p, str)]
    except (OSError, ValueError): return []

def save_pins(pins):
    """Private file (0600): pins are clipboard text."""
    PINS.parent.mkdir(parents=True, exist_ok=True); tmp = PINS.with_suffix(".tmp"); tmp.touch(0o600); tmp.chmod(0o600)
    tmp.write_text(json.dumps(list(dict.fromkeys(pins))[:50], ensure_ascii=False)); os.replace(tmp, PINS)

class ClipboardPage(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        clear = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Clear history", css_classes=["flat", "circular"])
        clear.connect("clicked", self.clear_all)
        self.append(header("Clipboard", clear))
        self.search = Gtk.SearchEntry(placeholder_text="Search clipboard", margin_start=12, margin_end=12, margin_bottom=6)
        self._items = []; self.search.connect("search-changed", lambda *_: self.fill())
        self.search.connect("activate", lambda *_: self.activate_first())
        self.search.connect("stop-search", lambda *_: win.hide_panel())
        self.append(self.search)
        kinds = Gtk.Box(css_classes=["linked"], homogeneous=True, margin_start=12, margin_end=12, margin_bottom=6); self.append(kinds); self.kind, first = "All", None
        for k in ("All", "Text", "Links", "Images"):
            b = Gtk.ToggleButton(label=k, active=k == "All", group=first); first = first or b; kinds.append(b)
            b.connect("toggled", lambda b, k=k: b.get_active() and (setattr(self, "kind", k), self.fill()))
        self.all_btn = first
        self.list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.BROWSE)
        self.list.connect("row-activated", lambda _l, r: self.paste(r))
        self.empty = status("edit-paste-symbolic", "Nothing copied yet", "Things you copy appear here.")
        self.stack = Gtk.Stack(vexpand=True); self.stack.add_named(scroller(self.list), "list"); self.stack.add_named(self.empty, "empty")
        self.append(self.stack)
        self.append(Gtk.Label(label="Enter paste · Del remove · Esc close", css_classes=["dim-label", "hint"], margin_bottom=10))
        key = Gtk.EventControllerKey(); key.connect("key-pressed", self.on_key); self.add_controller(key)
        self.thumbs, self._loading = {}, {}
        import concurrent.futures
        self._thumb_pool = concurrent.futures.ThreadPoolExecutor(2)      # at most two decodes at once
        if CLIPDB.exists():
            self.mon = Gio.File.new_for_path(str(CLIPDB)).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.mon.connect("changed", lambda *_: self.win.is_visible() and self.win.page == "clipboard" and self.refresh_soon())
        self._timer = 0

    def refresh_soon(self):
        if not self._timer: self._timer = GLib.timeout_add(300, lambda: (setattr(self, "_timer", 0), self.refresh())[1] or False)

    def on_show(self): self.search.set_text(""); self.all_btn.set_active(True); self.refresh(); self.search.grab_focus()

    def entries(self):
        # cliphist cuts previews mid-character, so decode leniently (strict decoding hid the whole history)
        try: out = subprocess.run(["cliphist", "list"], capture_output=True, timeout=5).stdout.decode("utf-8", "replace")
        except Exception: return []
        return parse_cliphist(out.splitlines()[:300])

    def refresh(self):
        in_background(self.win, None, self.entries, lambda es: (setattr(self, "_items", es or []), self.fill()))

    def fill(self):
        q = self.search.get_text().lower().strip()
        while (r := self.list.get_row_at_index(0)): self.list.remove(r)
        pins = load_pins(); short = {p.strip()[:90] for p in pins}
        items = [(None, p, False) for p in pins] + [e for e in self._items if e[1].strip()[:90] not in short]
        items = [e for e in items if self.kind in ("All", clip_kind(e[1], e[2])) and (not q or (not e[2] and q in e[1].lower()))]
        for cid, prev, img in items[:150]:
            row = Gtk.ListBoxRow(); row.cid, row.text = cid, prev if cid is None else None
            box = Gtk.Box(spacing=10, margin_top=8, margin_bottom=8, margin_start=10, margin_end=6)
            if img:
                pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, css_classes=["clip-thumb"], can_shrink=True)
                pic.set_size_request(-1, 90); pic.set_hexpand(True); self._thumb(cid, pic); box.append(pic)
                row.update_property([Gtk.AccessibleProperty.LABEL], ["Image"])
            else:
                lbl = Gtk.Label(label=prev.strip()[:400], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=3,
                                ellipsize=Pango.EllipsizeMode.END, hexpand=True, css_classes=["clip-text"])
                box.append(lbl)
            def small(icon, tip, fn):
                b = Gtk.Button(icon_name=icon, css_classes=["flat", "circular"], valign=Gtk.Align.START, tooltip_text=tip); b.connect("clicked", fn); box.append(b)
            if clip_kind(prev, img) == "Links": small("web-browser-symbolic", "Open the link", lambda _b, row=row: self.open_link(row))
            if not img and cid is not None: small("view-pin-symbolic", "Keep it on top, even after clearing", lambda _b, row=row: self.pin(row))
            if cid is None: box.prepend(Gtk.Image(icon_name="view-pin-symbolic", css_classes=["accent"], valign=Gtk.Align.START, margin_top=8))
            rm = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat", "circular"], valign=Gtk.Align.START, tooltip_text="Remove")
            rm.connect("clicked", lambda _b, row=row: self.remove(row)); box.append(rm)
            row.set_child(box); self.list.append(row)
        self.stack.set_visible_child_name("list" if items else "empty")
        self.empty.set_title("No matches" if q else "Nothing copied yet")
        if (first := self.list.get_row_at_index(0)): self.list.select_row(first)

    THUMB_W, THUMB_CACHE = 760, 40     # decode at row size (2× for HiDPI): a 4K screenshot is ~1 MB here, not 32 MB

    def _thumb(self, cid, pic):
        if cid in self.thumbs:
            self.thumbs[cid] = self.thumbs.pop(cid); pic.set_paintable(self.thumbs[cid]); return   # LRU touch
        if cid in self._loading: self._loading[cid].append(pic); return
        self._loading[cid] = [pic]
        def load():
            tex = None
            try:
                data = subprocess.run(["cliphist", "decode", cid], input=b"", capture_output=True, timeout=5).stdout
                tex = thumb_texture(data, self.THUMB_W)
            except Exception: pass
            GLib.idle_add(done, tex)
        def done(tex):
            pics = self._loading.pop(cid, [])
            if tex:
                self.thumbs[cid] = tex
                while len(self.thumbs) > self.THUMB_CACHE: self.thumbs.pop(next(iter(self.thumbs)))
                for p in pics: p.set_paintable(tex)
            return False
        self._thumb_pool.submit(load)

    def _line(self, cid):
        return next((f"{c}\t{p}" for c, p, _ in self.entries() if c == cid), None)

    def _data(self, row):
        """The full content (the list only has the first 100 characters); None if it's gone."""
        if row.cid is None: return row.text.encode()
        line = self._line(row.cid)
        return subprocess.run(["cliphist", "decode"], input=line.encode(), capture_output=True, timeout=10).stdout if line else None

    def pin(self, row):
        def done(data):
            if data: save_pins([data.decode("utf-8", "replace"), *load_pins()])
            self.refresh()
        in_background(self.win, ("pin", row.cid), lambda: self._data(row), done)

    def open_link(self, row):
        self.win.hide_panel()
        in_background(self.win, None, lambda: (self._data(row) or b"").decode("utf-8", "replace").strip(), self._open_url)

    def _open_url(self, url):
        if url and clip_kind(url, False) == "Links": subprocess.Popen(["xdg-open", url], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def paste(self, row):
        def work():
            data = self._data(row)
            if data is not None: subprocess.run(["wl-copy"], input=data, timeout=5)
            return data is not None
        in_background(self.win, "paste", work, self._pasted)

    def _pasted(self, ok):
        if not ok: self.win.toast("Couldn't paste that item"); self.refresh(); return
        if not self.win.is_visible(): return                  # you closed the panel meanwhile: don't type into another window
        self.win.hide_panel()
        # focus returns to the previous window, then paste there (like Win+V)
        GLib.timeout_add(180, lambda: subprocess.Popen(["wtype", "-M", "ctrl", "v", "-m", "ctrl"]) and False)

    def activate_first(self):
        r = self.list.get_selected_row() or self.list.get_row_at_index(0)
        if r: self.paste(r)

    def remove(self, row):
        if row.cid is None: save_pins([p for p in load_pins() if p != row.text]); self.refresh(); return
        def work():
            if (line := self._line(row.cid)): subprocess.run(["cliphist", "delete"], input=line.encode(), timeout=10)
        self.list.remove(row); in_background(self.win, None, work, lambda _r: self.refresh())

    def clear_all(self, *_):
        d = Adw.AlertDialog(heading="Clear clipboard history?", body="All saved clipboard items will be deleted. Pinned ones stay.")
        d.add_response("cancel", "Cancel"); d.add_response("clear", "Clear")
        d.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        d.connect("response", lambda _d, r: r == "clear" and in_background(self.win, "wipe", lambda: subprocess.run(["cliphist", "wipe"], timeout=30), lambda _r: self.refresh()))
        self.win.ask(d)

    def on_key(self, _c, keyval, _code, state):
        if keyval == Gdk.KEY_Delete and (r := self.list.get_selected_row()): self.remove(r); return True
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up) and self.search.has_focus():
            r = self.list.get_selected_row(); i = (r.get_index() if r else -1) + (1 if keyval == Gdk.KEY_Down else -1)
            if (n := self.list.get_row_at_index(max(i, 0))): self.list.select_row(n); n.grab_focus()
            return True
        return False

# ───────────────────────── calendar (agenda.py reads and writes it) ─────────────────────────
def _agenda():
    import importlib.util
    spec = importlib.util.spec_from_file_location("agenda", Path(__file__).resolve().with_name("agenda.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
AGENDA = _agenda()

class CalendarPage(Gtk.Box):
    """Month, what's coming, a box to add things in plain words, and timers. Pick a day to see (or fill) that day."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.day, self._events, self._gen, self._asked, self._quiet = win, None, [], 0, 0, False
        top = Gtk.Box(margin_start=20, margin_end=12, margin_top=14); self.append(top)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True); top.append(head)
        self.big = Gtk.Label(xalign=0, css_classes=["cal-time"]); self.date = Gtk.Label(xalign=0, css_classes=["cal-date"])
        head.append(self.big); head.append(self.date)
        for icon, tip, fn in (("view-refresh-symbolic", "Get the latest from Google", lambda *_: self._sync(True)),
                              ("web-browser-symbolic", "Open Google Calendar", lambda *_: self._web(time.time()))):
            b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat", "circular"], valign=Gtk.Align.CENTER); b.connect("clicked", fn); top.append(b)
        self.new = Gtk.Entry(placeholder_text="Add: lunch with Ali tomorrow 1pm", margin_start=16, margin_end=16, margin_top=8)
        self.new.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "list-add-symbolic")
        self.new.connect("changed", self._preview); self.new.connect("activate", self._add); self.append(self.new)
        self.hint = Gtk.Label(xalign=0, wrap=True, css_classes=["hint", "dim-label"], margin_start=20, margin_end=20, margin_top=4, visible=False); self.append(self.hint)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_bottom=12)
        sw = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER); sw.set_child(body); self.append(sw)
        self.cal = Gtk.Calendar(margin_start=12, margin_end=12, margin_top=4, margin_bottom=2, hexpand=True); body.append(self.cal)
        self._shown, self._dom = self._month(), self.cal.get_date().get_day_of_month(); self.cal.connect("day-selected", self._picked)
        for sig in ("next-month", "prev-month", "next-year", "prev-year"): self.cal.connect(sig, lambda *_: self._turned())
        bar = Gtk.Box(margin_start=20, margin_end=16); body.append(bar)
        self.up_title = Gtk.Label(label="Coming up", xalign=0, hexpand=True, css_classes=["cal-up"]); bar.append(self.up_title)
        self.back = Gtk.Button(label="Today", css_classes=["flat"], visible=False); self.back.connect("clicked", lambda *_: (self._today(), self._load())); bar.append(self.back)
        self.events_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=16, margin_end=16); body.append(self.events_box)
        self.timers = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=16, margin_end=16, margin_top=14)
        if (HOME / ".local/bin/alarm").exists(): body.append(self.timers); self._build_timers()
        self._tick()
        GLib.timeout_add_seconds(30, self._tick)

    def on_show(self):
        self._today(); self._tick(); self._load_timers(); self._load(); self._sync(False)

    # which days are shown
    def _month(self): d = self.cal.get_date(); return d.get_year(), d.get_month()

    def _picked(self, *_):
        if self._quiet: return
        import datetime
        d = self.cal.get_date().get_day_of_month(); turned = self._month() != self._shown; arrow = turned and d == min(self._dom, d if d >= 28 else 31)
        self._turned(); self._dom = d
        if arrow: return                                  # the arrows keep the day number; a click on a grey day of the next month changes it
        self.day = datetime.date(*self._shown, d); self._preview(); self._render_events()

    def _turned(self):
        if self._quiet or self._month() == self._shown: return
        self._shown, self.day = self._month(), None; self._preview(); self._load()

    def _today(self):
        n = GLib.DateTime.new_now_local(); self._quiet = True
        self.cal.select_day(n); self._quiet = False; self._shown, self.day, self._dom = self._month(), None, n.get_day_of_month()

    def _load(self):
        import datetime
        self._gen += 1; gen, (y, m) = self._gen, self._shown
        first = datetime.datetime(y, m, 1); after = datetime.datetime(y + m // 12, m % 12 + 1, 1); now = datetime.datetime.now()
        if (now.year, now.month) == (y, m): after = max(after, now + datetime.timedelta(days=21))
        def done(evs):
            if gen == self._gen and evs is not None: self._events = evs; self._render_events()
        in_background(self.win, None, lambda: AGENDA.events(first.timestamp(), after.timestamp()), done)

    def _sync(self, asked):
        """Changes made on the phone or the web: GNOME only looks now and then, so ask when you open this (at most every 2 minutes)."""
        if not asked and time.time() - self._asked < 120: return
        self._asked = time.time()
        in_background(self.win, "calendar-sync", lambda: (AGENDA.refresh(), time.sleep(3)), lambda _r: (self._load(), asked and self.win.toast("Calendar is up to date")))

    # adding
    def _parsed(self): return AGENDA.parse(self.new.get_text(), day=self.day)

    def _preview(self, *_):
        t = self.new.get_text().strip(); p = self._parsed() if t else None
        self.hint.set_visible(bool(t)); self.hint.set_text(f"{p['title']} · {AGENDA.day_name(p['at'])}, {AGENDA.hours(p)} · Enter adds it" if p else "Say when: tomorrow 3pm · friday 3-4pm · 6 jan")

    def _add(self, *_):
        p = self._parsed()
        if not p: return
        def done(r):
            msg, ok = r or ("Couldn't add it", False)
            self.win.toast(msg)
            if ok: self.new.set_text(""); self._load()
        in_background(self.win, "calendar-add", lambda: AGENDA.add(p), done)

    def _delete(self, e):
        dlg = Adw.AlertDialog(heading="Delete this event?", body=f"{e['title']}\n{AGENDA.day_name(e['at'])}, {AGENDA.hours(e)}\nIt goes from Google Calendar too.")
        dlg.add_response("no", "Keep"); dlg.add_response("yes", "Delete"); dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _d, r: r == "yes" and in_background(self.win, e["id"], lambda: AGENDA.delete(e["id"]),
                                                                          lambda m: (self.win.toast(m[0] if m else "Couldn't delete it"), self._load())))
        self.win.ask(dlg)

    def _web(self, ts): self._open(AGENDA.web(ts))
    def _open(self, url):
        self.win.hide_panel(); subprocess.Popen(["xdg-open", url], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # showing
    def _render_events(self):
        import datetime
        clear(self.events_box); self.cal.clear_marks()
        day_of = datetime.date.fromtimestamp; today = datetime.date.today(); now = time.time()
        for e in self._events:
            d, last = day_of(e["at"]), day_of(max(e["at"], e["end"] - 1))
            while d <= last and (d - day_of(e["at"])).days < 62:
                if (d.year, d.month) == self._shown: self.cal.mark_day(d.day)
                d += datetime.timedelta(days=1)
        this_month = self._shown == (today.year, today.month)
        if self.day:
            a = datetime.datetime.combine(self.day, datetime.time()).timestamp(); b = a + 86400
            evs = [e for e in self._events if e["at"] < b and max(e["end"], e["at"] + 1) > a]; title = AGENDA.day_name(a)
        else:
            evs = [e for e in self._events if e["end"] > now] if this_month else self._events
            title = "Coming up" if this_month else datetime.date(*self._shown, 1).strftime("%B %Y")
        self.up_title.set_text(title); self.back.set_visible(bool(self.day) or not this_month)
        if not evs: self.events_box.append(Gtk.Label(label="Nothing here. Type above to add something." if self.day else "Nothing coming up", xalign=0, css_classes=["dim-label"], margin_start=4, margin_bottom=4))
        box, head = None, None
        for e in evs[:40]:
            name = AGENDA.day_name(max(e["at"], now) if this_month and not self.day else e["at"])
            if box is None or name != head:
                if not self.day: self.events_box.append(Gtk.Label(label=name, xalign=0, css_classes=["cal-date"], margin_start=4, margin_top=4))
                head, box = name, Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE); self.events_box.append(box)
            box.append(self._row(e, now))

    def _row(self, e, now):
        mins = (e["at"] - now) / 60
        soon = "" if e["all_day"] else "now" if e["at"] <= now < e["end"] else f"in {mins:.0f} min" if 0 < mins < 90 else f"in {mins / 60:.0f} h" if 0 < mins < 720 else ""
        row = Adw.ExpanderRow(title=GLib.markup_escape_text(e["title"]), title_lines=2, subtitle_lines=1,
                              subtitle=GLib.markup_escape_text(" · ".join(x for x in (AGENDA.hours(e), soon, e["where"]) if x)))
        dot = Gtk.Label(use_markup=True, tooltip_text=e["cal"]); color = e["color"] if re.fullmatch(r"#[0-9a-fA-F]{6}", e["color"]) else "#888888"
        dot.set_markup(f'<span foreground="{color}">●</span>'); row.add_prefix(dot)
        if e["link"] and e["end"] > now:
            j = Gtk.Button(label="Join", valign=Gtk.Align.CENTER, css_classes=["suggested-action"] if mins < 15 else []); j.connect("clicked", lambda *_: self._open(e["link"])); row.add_suffix(j)
        info = Adw.ActionRow(title=GLib.markup_escape_text(e["where"] or e["cal"]), subtitle=GLib.markup_escape_text(e["cal"] if e["where"] else ""), title_lines=3)
        w = Gtk.Button(icon_name="web-browser-symbolic", tooltip_text="Open that day in Google Calendar", css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
        w.connect("clicked", lambda *_: self._web(e["at"])); info.add_suffix(w)
        if not (e["readonly"] or e["invite"] or e["repeats"]):
            x = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete", css_classes=["flat", "circular"], valign=Gtk.Align.CENTER); x.connect("clicked", lambda *_: self._delete(e)); info.add_suffix(x)
        row.add_row(info); return row

    def _build_timers(self):
        self.timers.append(Gtk.Label(label="Timers and alarms", xalign=0, css_classes=["cal-up"], margin_start=4))
        self.set_ = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE, visible=False); self.timers.append(self.set_)
        row = Gtk.Box(spacing=6); self.timers.append(row)
        e = Gtk.Entry(placeholder_text="wake me at 7 · tea in 4 min", hexpand=True)
        e.connect("activate", lambda *_: e.get_text().strip() and (self._alarm(e.get_text().strip()), e.set_text(""))); row.append(e)
        for m in (5, 25):
            b = Gtk.Button(label=f"{m} min", tooltip_text=f"Start a {m} minute timer"); b.connect("clicked", lambda _b, m=m: self._alarm(f"timer {m} min")); row.append(b)

    def _alarm(self, *args):
        def work():
            msg = run_tool([str(HOME / ".local/bin/alarm"), *args], 20)
            GLib.idle_add(lambda: (self.win.toast(msg), self._load_timers(), False)[2])
        threading.Thread(target=work, daemon=True).start()

    def _load_timers(self):
        if not self.timers.get_parent(): return
        def work():
            try: es = json.loads(subprocess.run([str(HOME / ".local/bin/alarm"), "ls", "--json"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL).stdout or "[]")
            except (OSError, ValueError, subprocess.TimeoutExpired): es = []
            GLib.idle_add(self._show_timers, es)
        threading.Thread(target=work, daemon=True).start()

    def _show_timers(self, es):
        clear(self.set_); self.set_.set_visible(bool(es))
        for e in es[:4]:
            mins = max(0, (e["at"] - time.time()) / 60)
            left = f"in {mins:.0f} min" if mins < 90 else f"in {mins / 60:.0f} h" if mins < 48 * 60 else f"in {mins / 1440:.0f} days"
            row = Adw.ActionRow(title=GLib.markup_escape_text(e.get("label") or e["kind"].title()),
                                subtitle=time.strftime("%a %-I:%M %p", time.localtime(e["at"])) + f" · {left}" + (" · repeats" if e.get("repeat") else ""))
            row.add_prefix(Gtk.Image(icon_name="alarm-symbolic"))
            b = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat", "circular"], valign=Gtk.Align.CENTER, tooltip_text="Cancel it")
            b.connect("clicked", lambda _b, i=e["id"]: self._alarm("cancel", i)); row.add_suffix(b); self.set_.append(row)
        return False

    def _tick(self):
        import datetime
        now = datetime.datetime.now()
        self.big.set_text(now.strftime("%-I:%M %p"))
        self.date.set_text(now.strftime("%A, %-d %B %Y"))
        if self.win.is_visible() and self.win.page == "calendar": self._load_timers()
        return True


# ───────────────────────── What needs me (secretary inbox) ─────────────────────────
def _secretary():
    import importlib.util
    for p in (Path.home() / ".local/share/local-ai/secretary.py", Path(__file__).resolve().parents[1] / "ai/secretary.py"):
        if p.exists():
            spec = importlib.util.spec_from_file_location("secretary", p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
            return m
    return None

def ago(t, now=None):
    m = int(((now or time.time()) - t) // 60)
    return "now" if m < 1 else (f"{m} min ago" if m < 60 else (f"{m // 60} h ago" if m < 24 * 60 else time.strftime("%a %-d %b", time.localtime(t))))

ALERT_PAGES = {"disk": "storage", "battery": "battery", "cpu-hot": "system", "gpu-hot": "system", "phone-link": "phone", "job:": "remote"}

class InboxPage(Gtk.Box):
    """Everything that needs you in one place: agents waiting or finished, important messages, what's next, warnings."""
    SECTIONS = (("needs", "Needs you", "dialog-question-symbolic"), ("done", "Finished", "emblem-ok-symbolic"),
                ("messages", "Messages", "mail-unread-symbolic"), ("upcoming", "Coming up", "x-office-calendar-symbolic"),
                ("warnings", "Warnings", "dialog-warning-symbolic"))

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.sec, self._events, self._loaded_at, self._box = win, _secretary(), [], 0, None
        self.subtitle = Gtk.Label(xalign=0, css_classes=["dim-label"], margin_start=18, margin_bottom=4)
        self.append(header("What needs you")); self.append(self.subtitle)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); self.stack.add_named(scroller(self.list), "list")
        self.stack.add_named(status("object-select-symbolic", "All clear", "Nothing needs you right now."), "empty")
        self.append(self.stack)
        clear = Gtk.Button(label="Mark all as done", css_classes=["flat"], margin_bottom=8)
        clear.connect("clicked", lambda *_: (self.sec and self.sec.clear(), setattr(self, "_box", None), self.refresh(), subprocess.Popen(["pkill", "-RTMIN+13", "waybar"])))
        self.append(clear)

    def on_show(self):
        self._box = self.sec.inbox() if self.sec else None      # what you're reading stays listed while the bar clears
        self.refresh()
        if time.time() - self._loaded_at > 120:
            threading.Thread(target=lambda: GLib.idle_add(self._set_events, AGENDA.calendar_events(days=2, limit=10)), daemon=True).start()
        if self.sec: self.sec.clear(needs=False)          # opening the inbox = messages and finished agents read
        subprocess.Popen(["pkill", "-RTMIN+13", "waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _set_events(self, evs):
        self._events, self._loaded_at = evs, time.time(); self.refresh(); return False

    def items(self, now=None):
        now = now or time.time()
        box = dict(self._box) if self._box else self.sec.inbox(now) if self.sec else {"needs": [], "done": [], "messages": [], "warnings": []}
        box["upcoming"] = [{"kind": "event", "title": t, "detail": cal, "t": ts} for ts, t, cal, allday in self._events
                           if not allday and now - 600 <= ts <= now + 36 * 3600][:3]
        return box

    def refresh(self):
        child = self.list.get_first_child()
        while child: self.list.remove(child); child = self.list.get_first_child()
        box, now = self.items(), time.time()
        n = len(box["needs"]) + len(box["done"]) + len(box["messages"])
        self.subtitle.set_text(f"{len(box['needs'])} waiting on you · {n} in total" if n else time.strftime("%A, %-d %B"))
        for key, title, icon in self.SECTIONS:
            if not box[key]: continue
            g = Adw.PreferencesGroup(title=title)
            for it in box[key][:8]:
                when = (time.strftime("%-I:%M %p", time.localtime(it["t"])) if key == "upcoming" else ago(it["t"], now))
                ws = f"\nworkspace {it['ws']}" if it.get("ws") else ""
                row = Adw.ActionRow(title=GLib.markup_escape_text(it["title"]), subtitle=GLib.markup_escape_text(f"{it['detail']}"[:120]),
                                    subtitle_lines=2, title_lines=1)
                row.add_prefix(Gtk.Image(icon_name=icon))
                row.add_suffix(Gtk.Label(label=when + ws, css_classes=["dim-label", "caption"], justify=Gtk.Justification.RIGHT, xalign=1))
                it["page"] = "calendar" if key == "upcoming" else next((pg for k, pg in ALERT_PAGES.items() if it.get("about", "").startswith(k)), None)
                if it.get("address") or it["page"]:
                    row.set_activatable(True); row.connect("activated", self._open, it, key)
                g.add(row)
            self.list.append(g)
        self.stack.set_visible_child_name("list" if any(box[k] for k, *_ in self.SECTIONS) else "empty")

    def _open(self, _row, it, key):
        if it.get("page"): self.win.show_page(it["page"]); return
        self.win.hide_panel()
        subprocess.Popen(["hyprctl", "dispatch", "focuswindow", f"address:{it['address']}"], stdout=subprocess.DEVNULL)


# ───────────────────────── Remote devices (board) ─────────────────────────
def board_bin():
    import shutil
    return shutil.which("board") or (str(HOME / ".local/bin/board") if (HOME / ".local/bin/board").exists() else None)

def board_json(what, timeout=20):
    b = board_bin()
    if not b: return None
    try: return json.loads(subprocess.run([b, "json", what], capture_output=True, text=True, timeout=timeout).stdout or "null")
    except (subprocess.TimeoutExpired, ValueError, OSError): return None

def board_json_args(args, timeout=20):
    b = board_bin()
    if not b: return None
    try: return json.loads(subprocess.run([b, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout or "null")
    except (subprocess.TimeoutExpired, ValueError, OSError): return None

def board_run(args, timeout=120, env=None):
    """(ok, last useful line) of a board command, colours stripped."""
    b = board_bin()
    if not b: return False, "board isn't installed"
    try: r = subprocess.run([b, *args], capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired: return False, "That took too long. Is the device powered and on the same network or cable?"
    import re
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", l).strip(" ✓✗") for l in (r.stdout + "\n" + r.stderr).splitlines()]
    lines = [l for l in lines if l.strip()]
    return r.returncode == 0, (lines[-1] if lines else "")

STATE_TEXT = {"online": ("●", "success", ""), "offline": ("●", "dim-label", "offline"), "unknown": ("●", "dim-label", "checking…"),
              "auth": ("●", "warning", "refused your key: board copy-id"), "hostkey": ("●", "warning", "host key changed: board forget"),
              "serial": ("◌", "dim-label", "serial only")}

def remote_rows(devs, stat, query=""):
    """[(name, dot, dot_class, title_line, detail_line, online)] online first, filtered by query (name, host, tags, model)."""
    q, out = query.lower().strip(), []
    for name, d in (devs or {}).items():
        hay = " ".join([name, d.get("host", ""), d.get("model", ""), d.get("kind", ""), " ".join(d.get("tags", []))]).lower()
        if q and q not in hay: continue
        st = (stat or {}).get(name) or {"state": "unknown"}
        dot, cls, why = STATE_TEXT.get(st.get("state"), STATE_TEXT["unknown"])
        what = d.get("model") or d.get("kind") or "device"
        if st.get("state") == "online":
            line = f"{what} · {st.get('via') or 'connected'}" + (f" · {st['ms']} ms" if st.get("ms") is not None else "")
            bits = []
            if st.get("temp_c"): bits.append(f"{st['temp_c']:.0f} °C")
            if st.get("load") is not None: bits.append(f"load {st['load']:.1f}")
            if st.get("disk_free_kb"): bits.append(f"{st['disk_free_kb'] / 1048576:.0f} GB free")
            if st.get("throttled") and st["throttled"] != ["ok"] and isinstance(st["throttled"], list): bits.append("⚠ " + ", ".join(st["throttled"])[:40])
            detail = " · ".join(bits)
        elif st.get("state") == "serial":
            line, detail = f"{what} · serial only", ("adapter plugged in" if st.get("serial_present") else "adapter not plugged in")
        else:
            line, detail = f"{what} · {d.get('host') or name + '.local'}", why
        out.append((name, dot, cls, line, detail, st.get("state") == "online"))
    return sorted(out, key=lambda r: (not r[5], r[0].lower()))

def suggest_device(h):
    """Prefill for the add form from a `board json net` host: (name, host, user)."""
    import re
    raw = (h.get("name") or "").split(".")[0]
    name = re.sub(r"[^A-Za-z0-9_-]", "-", raw).strip("-") or f"dev-{h['ip'].split('.')[-1]}"
    if name in ("_gateway", "gateway"): name = "router"
    host = h["name"] if (h.get("name") or "").endswith(".local") else h["ip"]
    user = "pi" if "raspberry" in (h.get("vendor") or "").lower() else os.environ.get("USER", "")
    return name[:40], host, user

def terminal_cmd(title, *argv):
    import shutil
    if shutil.which("ptyxis"): return ["ptyxis", "--new-window", "-T", title, "--", *argv]
    if shutil.which("kitty"): return ["kitty", "--title", title, "--", *argv]
    return ["x-terminal-emulator", "-e", *argv]

def make_ssh_key(passphrase):
    """Create ~/.ssh/id_ed25519 by answering ssh-keygen's prompts on a pty (the passphrase never touches argv)."""
    import pty, socket
    k = HOME / ".ssh/id_ed25519"
    if k.exists(): return True, "You already have a key."
    (HOME / ".ssh").mkdir(mode=0o700, exist_ok=True)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("ssh-keygen", ["ssh-keygen", "-q", "-t", "ed25519", "-a", "64", "-f", str(k),
                                 "-C", f"{os.environ.get('USER', 'me')}@{socket.gethostname()}"])
    try:
        while True:
            try: data = os.read(fd, 1024)
            except OSError: break
            if not data: break
            if b"passphrase" in data.lower(): os.write(fd, passphrase.encode() + b"\n")
    finally:
        _, st = os.waitpid(pid, 0); os.close(fd)
    ok = os.waitstatus_to_exitcode(st) == 0 and k.exists()
    return ok, "Key created." if ok else "ssh-keygen failed."

def askpass_env(password):
    """Env that makes ssh / ssh-copy-id read the device password from us once (never written to disk)."""
    helper = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "myos-askpass"
    if not helper.exists():
        helper.write_text('#!/bin/sh\nprintf "%s\\n" "$MYOS_ASKPASS"\n'); helper.chmod(0o700)
    return dict(os.environ, SSH_ASKPASS=str(helper), SSH_ASKPASS_REQUIRE="force", MYOS_ASKPASS=password,
                DISPLAY=os.environ.get("DISPLAY", ":0"))

class RemotePage(Gtk.Box):
    """Your SSH devices (from `board`) with guided setup: key, finding devices, cables, hotspot, adding. No terminal needed."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.devs, self.stat, self.links, self._timer, self._busy = win, {}, {}, {}, None, False
        self.back = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["flat", "circular"], tooltip_text="Back", visible=False)
        self.back.connect("clicked", lambda *_: self.step_back())
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Check again")
        self.refresh_btn.connect("clicked", lambda *_: self.reload())
        hb = Gtk.Box(spacing=8, margin_start=10, margin_end=14, margin_top=14, margin_bottom=6)
        hb.append(self.back)
        self.title = Gtk.Label(label="Remote", css_classes=["panel-title"], hexpand=True, xalign=0, margin_start=8)
        hb.append(self.title); hb.append(self.refresh_btn); self.append(hb)
        self.subtitle = Gtk.Label(xalign=0, css_classes=["dim-label"], margin_start=18, margin_bottom=6, wrap=True)
        self.append(self.subtitle)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=160)
        self.append(self.stack)
        self._build_list(); self._build_nearby(); self._build_add(); self._build_setup(); self._build_detail(); self._build_edit()
        self.stack.add_named(status("dialog-information-symbolic", "board isn't installed", "Run: bash scripts/install-remote.sh"), "missing")
        self.foot = Gtk.Box(halign=Gtk.Align.CENTER, spacing=4, margin_bottom=8)
        b = Gtk.Button(label="Find or connect a device", css_classes=["flat"]); b.connect("clicked", lambda *_: self.go("nearby"))
        self.foot.append(b)
        self.append(self.foot)

    # ── views ──
    def _build_list(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.search = Gtk.SearchEntry(placeholder_text="Search devices…", margin_start=12, margin_end=12, margin_bottom=8)
        self.search.connect("search-changed", lambda *_: self.render())
        self.search.connect("activate", lambda *_: self._first("ssh"))
        box.append(self.search)
        self.list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.connect("row-activated", lambda _l, row: self.open_detail(row.name))
        keys = Gtk.EventControllerKey(); keys.connect("key-pressed", self._key); self.list.add_controller(keys)
        box.append(scroller(self.list))
        self.stack.add_named(box, "list")
        empty = status("network-server-symbolic", "No devices yet", "Find a Pi, board or server on your network or a cable, and add it in a few clicks.")
        b = Gtk.Button(label="Find devices", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.go("nearby")); empty.set_child(b)
        self.stack.add_named(empty, "empty")

    def _build_nearby(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.links_group = Adw.PreferencesGroup(title="Connect a device", description="No router? Use a cable or the laptop's hotspot.")
        self.eth_row = Adw.ExpanderRow(title="Ethernet cable", subtitle="Pi 3/4/5, Jetson, any board with a network port")
        self.eth_sw = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Share this laptop's network on the Ethernet port")
        self.eth_sw.connect("notify::active", lambda sw, _p: self._toggle("link", sw))
        self.eth_row.add_suffix(self.eth_sw)
        self.eth_row.add_row(self._steps("1. Plug the cable into the laptop and the device.\n2. Turn this on: the device gets a 10.42.0.x "
                                         "address and your internet.\n3. Power the device. In about 30 s it shows up below."))
        self.hot_row = Adw.ExpanderRow(title="Laptop hotspot", subtitle="Several devices, no cables")
        self.hot_sw = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Start a Wi-Fi hotspot for devices")
        self.hot_sw.connect("notify::active", lambda sw, _p: self._toggle("hotspot", sw))
        self.hot_row.add_suffix(self.hot_sw)
        self.hot_steps = self._steps("")
        self.hot_row.add_row(self.hot_steps)
        self.usb_row = Adw.ExpanderRow(title="USB cable", subtitle="Pi Zero 2 W, Pi 4, Pi 5 (the USB-C power port)")
        self.usb_row.add_row(self._steps("One time per Pi, while it's on Wi-Fi: add it here, then run `board usb enable NAME` "
                                         "(or flash the card with `board flash`, which turns it on).\nAfter that, one USB cable "
                                         "powers the Pi and connects it. It appears here as \"via USB cable\"."))
        for r in (self.eth_row, self.hot_row, self.usb_row): self.links_group.add(r)
        box.append(self.links_group)
        self.found_group = Adw.PreferencesGroup(title="On your network")
        self.scan_btn = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Scan again", valign=Gtk.Align.CENTER)
        self.scan_btn.connect("clicked", lambda *_: self.scan())
        self.found_group.set_header_suffix(self.scan_btn)
        self.found_list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.found_group.add(self.found_list)
        box.append(self.found_group)
        manual = Gtk.Button(label="Add by name or IP…", css_classes=["flat"], halign=Gtk.Align.CENTER)
        manual.connect("clicked", lambda *_: self.open_add({"ip": "", "name": ""}))
        box.append(manual)
        self.stack.add_named(scroller(box), "nearby")

    def _steps(self, text):
        return Gtk.Label(label=text, wrap=True, xalign=0, css_classes=["caption"], margin_start=14, margin_end=14, margin_top=8, margin_bottom=10, selectable=True)

    def _build_add(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        g = Adw.PreferencesGroup(description="Your SSH key is copied to the device once. The password is only used for that and isn't saved.")
        self.f_name, self.f_host, self.f_user = Adw.EntryRow(title="Name"), Adw.EntryRow(title="Address (name.local or IP)"), Adw.EntryRow(title="User on the device")
        self.f_pw = Adw.PasswordEntryRow(title="Device password")
        for r in (self.f_name, self.f_host, self.f_user, self.f_pw): g.add(r)
        self.f_pw.connect("entry-activated", lambda *_: self.do_add())
        box.append(g)
        self.add_status = Gtk.Label(wrap=True, xalign=0, css_classes=["caption"], margin_start=6, margin_end=6)
        self.add_spin = Gtk.Spinner(visible=False)
        self.add_btn = Gtk.Button(label="Add device", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)
        self.add_btn.connect("clicked", lambda *_: self.do_add())
        row = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER); row.append(self.add_spin); row.append(self.add_btn)
        box.append(row); box.append(self.add_status)
        self.stack.add_named(scroller(box), "add")

    def _build_setup(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        g = Adw.PreferencesGroup(title="First, your SSH key",
                                 description="One key lets you into every device without passwords. Pick a passphrase; you type it "
                                             "once per login and the keyring remembers it. Leave it empty for no passphrase.")
        self.k1, self.k2 = Adw.PasswordEntryRow(title="Passphrase"), Adw.PasswordEntryRow(title="Repeat passphrase")
        g.add(self.k1); g.add(self.k2); self.k2.connect("entry-activated", lambda *_: self.do_key())
        box.append(g)
        self.key_btn = Gtk.Button(label="Create key", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)
        self.key_btn.connect("clicked", lambda *_: self.do_key()); box.append(self.key_btn)
        self.key_status = Gtk.Label(wrap=True, xalign=0, css_classes=["caption"], margin_start=6)
        box.append(self.key_status)
        self.tools_group = Adw.PreferencesGroup(title="Optional tools")
        self.tools_label = self._steps(""); self.tools_group.add(self.tools_label)
        copy = Gtk.Button(label="Copy the install command", css_classes=["flat"], halign=Gtk.Align.START)
        copy.connect("clicked", lambda *_: (Gdk.Display.get_default().get_clipboard().set("bash ~/KadaOS/scripts/phase12-embedded.sh"),
                                            self.win.toast("Copied. Paste it in a terminal (it asks for your password).")))
        self.tools_group.add(copy)
        box.append(self.tools_group)
        self.stack.add_named(scroller(box), "setup")

    # ── navigation ──
    TITLES = {"list": ("Remote", None), "empty": ("Remote", None), "nearby": ("Find devices", None), "add": ("Add a device", None),
              "setup": ("Set up", None), "missing": ("Remote", None), "detail": ("Device", None), "edit": ("Edit device", None)}

    def go(self, view):
        if view == "list" and not self.devs: view = "empty"
        if view in ("nearby", "add") and not self.links.get("key", True): view = "setup"
        self.stack.set_visible_child_name(view)
        self.title.set_label(self.TITLES[view][0])
        self.back.set_visible(view not in ("list", "empty", "missing"))
        self.foot.set_visible(view in ("list", "empty"))
        if view == "nearby": self.scan(); self._load_links()
        if view == "setup": self._fill_setup()
        if view == "list": self.search.grab_focus()
        if view in ("list", "empty"): self._subtitle()
        self.subtitle.set_visible(view in ("list", "empty"))

    def _subtitle(self):
        on = sum((self.stat.get(n) or {}).get("state") == "online" for n in self.devs)
        self.subtitle.set_text(f"{len(self.devs)} devices · {on} online" if self.devs else "SSH devices, boards and servers")

    # ── data ──
    def on_show(self):
        self.search.set_text("")
        if not board_bin(): self.stack.set_visible_child_name("missing"); self.subtitle.set_text(""); return
        self.go("list"); self.render(); self.fresh(self.reload)
        v = os.environ.get("MYOS_REMOTE_VIEW", "")                                        # off-screen audit opens one view
        if v.startswith("detail") or v.startswith("edit"):
            GLib.timeout_add(1200, lambda: (self.open_detail("pi5") if v == "detail" else self.open_edit("pi5"), False)[1])
        elif v: self.go(v)
        if not self._timer: self._timer = GLib.timeout_add_seconds(10, self._tick)

    def fresh(self, then=None):
        """Read the saved devices again (in the background), show them, then()."""
        def done(d):
            if d is not None: self.devs = d
            self.render()
            if then: then()
        in_background(self.win, None, lambda: board_json("devices", 5), done)

    def _tick(self):
        if not self.win.is_visible() or self.win.page != "remote": self._timer = None; return False
        if self.stack.get_visible_child_name() == "list": self.reload()
        return True

    def reload(self):
        if self.stack.get_visible_child_name() == "nearby": self.scan(); self._load_links(); return
        self._load_links()
        if self.devs and not self._busy:
            self._busy = True
            threading.Thread(target=lambda: GLib.idle_add(self._set_stat, board_json("status", 25)), daemon=True).start()

    def _set_stat(self, st):
        self._busy = False
        if isinstance(st, dict): self.stat = st
        self.render(); return False

    def _load_links(self):
        threading.Thread(target=lambda: GLib.idle_add(self._set_links, board_json("links", 15)), daemon=True).start()

    def _set_links(self, lk):
        if not isinstance(lk, dict): return False
        self.links = lk
        self._quiet = True
        e, h, u = lk["eth"], lk["hotspot"], lk["usb"]
        self.eth_sw.set_active(e["on"])
        self.eth_row.set_subtitle(("On · " if e["on"] else "") + (f"cable plugged into {e['iface']}" if e["cable"] else
                                  (f"no cable in {e['iface']}" if e["iface"] else "no Ethernet port (a USB adapter works)")))
        self.hot_sw.set_active(h["on"])
        self.hot_row.set_subtitle(f"On · {h['ssid']}" if h["on"] else "Several devices, no cables (your Wi-Fi drops while on)")
        self.hot_steps.set_label(f"Network: {h['ssid']}\nPassword: {h['password'] or 'made when you first turn it on'}\n"
                                 "Boards flashed with `board flash` join it by themselves. Others: connect them to this network once.")
        self.usb_row.set_subtitle(f"Pi connected on {', '.join(u['connected'])}" if u["connected"] else
                                  ("Ready: plug in a prepared Pi" if u["ready"] else "Pi Zero 2 W, Pi 4, Pi 5 (USB-C power port)"))
        self._quiet = False
        if self.stack.get_visible_child_name() == "setup": self._fill_setup()
        return False

    def _toggle(self, what, sw):
        if getattr(self, "_quiet", False) or not self.links: return
        on = sw.get_active()
        args = [what, "on" if on else "off"] + (["-y"] if what == "hotspot" and on else [])
        sw.set_sensitive(False)
        def work():
            ok, msg = board_run(args, timeout=45)
            GLib.idle_add(done, ok, msg)
        def done(ok, msg):
            sw.set_sensitive(True); self.win.toast(msg if msg else ("Done" if ok else "That didn't work"))
            self._load_links()
            if ok and on: GLib.timeout_add_seconds(3, lambda: (self.scan(), False)[1])
            return False
        threading.Thread(target=work, daemon=True).start()

    # ── list ──
    def render(self):
        sel = self.list.get_selected_row(); keep = getattr(sel, "name", None)
        child = self.list.get_first_child()
        while child: self.list.remove(child); child = self.list.get_first_child()
        for name, dot, cls, line, detail, online in remote_rows(self.devs, self.stat, self.search.get_text()):
            self.list.append(self._row(name, dot, cls, line, detail, (self.stat.get(name) or {}).get("state")))
            if name == keep: self.list.select_row(self.list.get_last_child())
        if self.stack.get_visible_child_name() in ("list", "empty"):
            self.stack.set_visible_child_name("list" if self.devs else "empty"); self._subtitle()

    def _row(self, name, dot, cls, line, detail, state=None):
        row = Gtk.ListBoxRow(); row.name = name
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=10, margin_bottom=10, margin_start=12, margin_end=10)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=dot, css_classes=[cls]))
        top.append(Gtk.Label(label=name, css_classes=["heading"], xalign=0))
        top.append(Gtk.Label(label=line, css_classes=["dim-label", "caption"], xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
        box.append(top)
        if detail: box.append(Gtk.Label(label=detail, css_classes=["caption"] + (["warning"] if cls == "warning" else []),
                                        xalign=0, margin_start=20, ellipsize=Pango.EllipsizeMode.END))
        acts = Gtk.Box(spacing=4, margin_start=16)
        for icon, tip, act in (("utilities-terminal-symbolic", "Terminal (Enter)", "ssh"), ("text-editor-symbolic", "VS Code (C)", "code"),
                               ("folder-symbolic", "Files (F)", "files"), ("network-wired-symbolic", "Serial console (S)", "serial")):
            if state == "serial" and act != "serial": continue        # a bare board: only its console makes sense
            b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat", "circular"])
            b.update_property([Gtk.AccessibleProperty.LABEL], [f"{tip.split(' (')[0]}: {name}"])
            b.connect("clicked", lambda _b, a=act: self.act(name, a)); acts.append(b)
        box.append(acts); row.set_child(box)
        return row

    # ── nearby ──
    def scan(self):
        if getattr(self, "_scanning", False): return
        self._scanning = True
        self.found_group.set_description("Looking for devices… (about 5 s)")
        self.scan_btn.set_sensitive(False)
        threading.Thread(target=lambda: GLib.idle_add(self._set_found, board_json("net", 60)), daemon=True).start()

    def _set_found(self, hosts):
        self._scanning = False; self.scan_btn.set_sensitive(True)
        child = self.found_list.get_first_child()
        while child: self.found_list.remove(child); child = self.found_list.get_first_child()
        hosts = [h for h in (hosts or []) if h.get("role") != "this laptop"]
        hosts.sort(key=lambda h: (22 not in h.get("ports", []), bool(h.get("role")), h["ip"]))
        ssh = sum(22 in h.get("ports", []) for h in hosts)
        if not hosts:
            self.found_group.set_description("Nothing found yet. Plug in a cable or turn on the hotspot above, then scan again.")
        elif all(h.get("role") for h in hosts):
            self.found_group.set_description("Only the router answered. Office and guest Wi-Fi hide devices from each other: "
                                             "use the Ethernet cable or hotspot above.")
        else:
            self.found_group.set_description(f"{len(hosts)} devices · {ssh} accept SSH")
        for h in hosts:
            v = h.get("vendor") or ""
            title = ("Router" if h.get("role") == "router" else
                     h.get("name") or ("Phone or laptop (private address)" if v.startswith("random") else v) or "Unknown device")
            sub = " · ".join(x for x in (h["ip"], "" if v.startswith("random") or title == v else v,
                                         h.get("name") if h.get("role") == "router" and h.get("name", "").strip("_") != "gateway" else "") if x)
            row = Adw.ActionRow(title=GLib.markup_escape_text(title[:40]), subtitle=GLib.markup_escape_text(sub[:60]))
            if h.get("known"):
                row.add_suffix(Gtk.Label(label=f"✓ {h['known']}", css_classes=["success", "caption"]))
            elif 22 in h.get("ports", []):
                b = Gtk.Button(label="Add", css_classes=["suggested-action"], valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, hh=h: self.open_add(hh)); row.add_suffix(b)
            else:
                row.add_suffix(Gtk.Label(label="no SSH", css_classes=["dim-label", "caption"]))
            self.found_list.append(row)
        return False

    # ── add ──
    def open_add(self, h):
        self.add_mode = "add"
        for r in (self.f_name, self.f_host, self.f_user): r.set_editable(True)
        self.add_btn.set_label("Add device")
        name, host, user = suggest_device(h) if h.get("ip") else ("", "", "pi")
        self.f_name.set_text(name); self.f_host.set_text(host); self.f_user.set_text(user); self.f_pw.set_text("")
        self.add_status.set_text(""); self.add_btn.set_sensitive(True)
        self.go("add"); (self.f_pw if name else self.f_name).grab_focus()

    def do_add(self):
        name, host, user, pw = (self.f_name.get_text().strip(), self.f_host.get_text().strip(),
                                self.f_user.get_text().strip(), self.f_pw.get_text())
        if not name or not host: self.add_status.set_text("Give it a name and an address."); return
        self.add_btn.set_sensitive(False); self.add_spin.set_visible(True); self.add_spin.start()
        self.add_status.set_text(f"Connecting to {host}…")
        key_mode = getattr(self, "add_mode", "add") == "key"
        def work():
            args = ["copy-id", name] if key_mode else ["add", name, host, "-u", user, "--update", "-y"]
            ok, msg = board_run(args, timeout=90, env=askpass_env(pw))
            GLib.idle_add(done, ok, msg)
        def done(ok, msg):
            self.add_spin.stop(); self.add_spin.set_visible(False); self.add_btn.set_sensitive(True); self.f_pw.set_text("")
            if ok and key_mode:
                self.win.toast(f"Key sent. {name} won't ask for a password again.")
                self.stat.pop(name, None); self.reload(); self.open_detail(name)
            elif ok:
                self.win.toast(f"{name} added.")
                self.fresh(lambda: (self.reload(), self.open_detail(name)))
            else:
                hint = " Check the password and user." if "refused" in msg.lower() or "denied" in msg.lower() else ""
                self.add_status.set_text((msg or "Couldn't add it.") + hint)
            return False
        threading.Thread(target=work, daemon=True).start()

    # ── setup ──
    def _fill_setup(self):
        lk = self.links or {}
        miss = lk.get("missing", [])
        lines = []
        if miss: lines.append("Not installed yet: " + ", ".join(miss) + ". Needed for serial consoles, mounting and GUI apps.")
        if lk and not lk.get("dialout"): lines.append("Serial ports need the dialout group (the same command adds it; log out once after).")
        self.tools_label.set_label("\n".join(lines) or "Everything is installed.")
        self.tools_group.set_visible(bool(lines))
        self.key_status.set_text("")

    def do_key(self):
        a, b = self.k1.get_text(), self.k2.get_text()
        if a != b: self.key_status.set_text("The two passphrases don't match."); return
        self.key_btn.set_sensitive(False); self.key_status.set_text("Creating your key…")
        def work():
            ok, msg = make_ssh_key(a)
            if ok: board_run(["gen"], timeout=30)
            GLib.idle_add(done, ok, msg)
        def done(ok, msg):
            self.key_btn.set_sensitive(True); self.k1.set_text(""); self.k2.set_text("")
            if ok: self.links["key"] = True; self.win.toast("SSH key ready."); self.go("nearby")
            else: self.key_status.set_text(msg)
            return False
        threading.Thread(target=work, daemon=True).start()


    # ── device page ──
    def step_back(self):
        v = self.stack.get_visible_child_name()
        if v == "edit": self.open_detail(self.cur)
        elif v == "add" and getattr(self, "add_mode", "add") == "key": self.open_detail(self.cur)
        elif v == "add": self.go("nearby")
        else: self.go("list")

    def _build_detail(self):
        self.detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.stack.add_named(scroller(self.detail_box), "detail")

    def _group(self, title, desc=None):
        g = Adw.PreferencesGroup(title=title, description=desc); self.detail_box.append(g); return g

    def _info(self, g, title, value, icon=None, cls=None):
        r = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(str(value)), subtitle_selectable=True)
        r.add_css_class("property")
        if icon: r.add_prefix(Gtk.Image(icon_name=icon))
        if cls: r.add_css_class(cls)
        g.add(r); return r

    def _action(self, g, title, sub, icon, fn, suffix=None, destructive=False):
        r = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
        r.add_prefix(Gtk.Image(icon_name=icon))
        r.add_suffix(suffix or Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"]))
        if destructive: r.add_css_class("error")
        r.connect("activated", lambda *_: fn()); g.add(r); return r

    def open_detail(self, name):
        if name not in self.devs: self.go("list"); return
        self.cur = name
        d, st = self.devs[name], self.stat.get(name) or {"state": "unknown"}
        child = self.detail_box.get_first_child()
        while child: self.detail_box.remove(child); child = self.detail_box.get_first_child()
        state = st.get("state")
        # what's wrong, in one sentence, with the fix
        fix = {"auth": (f"{name} refused your key (new device or password reset).", "Send key", lambda: self.open_key(name)),
               "hostkey": (f"{name} has a new host key. Expected after reflashing.", "Check and trust", lambda: self.trust(name)),
               "offline": (f"{name} isn't answering. Is it powered and on this network or a cable?", "Find it", lambda: self.go("nearby"))}.get(state)
        if fix:
            ban = Adw.Banner(title=fix[0], button_label=fix[1], revealed=True)
            ban.connect("button-clicked", lambda *_: fix[2]()); self.detail_box.append(ban)
        dot, cls, _ = STATE_TEXT.get(state, STATE_TEXT["unknown"])
        head = Gtk.Box(spacing=10, margin_start=6)
        head.append(Gtk.Label(label=dot, css_classes=[cls, "title-3"]))
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        tb.append(Gtk.Label(label=d.get("model") or (d.get("kind") or "device").capitalize(), css_classes=["heading"], xalign=0,
                            ellipsize=Pango.EllipsizeMode.END))
        tb.append(Gtk.Label(label={"online": "Online", "offline": "Offline", "auth": "Needs your key", "hostkey": "New host key",
                                   "serial": "Serial only"}.get(state, "Checking…"), css_classes=["dim-label", "caption"], xalign=0))
        head.append(tb); self.detail_box.append(head)
        self.title.set_label(name)
        serial_only = state == "serial"
        online = state == "online"
        # facts
        g = self._group("Status")
        if online:
            self._info(g, "Connected", f"via {st.get('via') or '?'} · {st.get('ms', '?')} ms", "network-transmit-receive-symbolic")
            health = [f"{st['temp_c']:.0f} °C" if st.get("temp_c") else "", f"load {st['load']:.1f}" if st.get("load") is not None else "",
                      f"up {int(st['uptime_s'] // 3600)} h" if st.get("uptime_s") else ""]
            self._info(g, "Health", " · ".join(h for h in health if h) or "?", "power-profile-performance-symbolic")
            thr = st.get("throttled")
            if isinstance(thr, list) and thr and thr != ["ok"]:
                self._info(g, "Power", ", ".join(thr).capitalize() + ". Use a better power supply or cable.", "battery-caution-symbolic", "warning")
            if st.get("mem_total_kb"):
                self._info(g, "Memory", f"{(st.get('mem_avail_kb') or 0) / 1048576:.1f} GB free of {st['mem_total_kb'] / 1048576:.1f} GB", "drive-multidisk-symbolic")
            if st.get("disk_total_kb"):
                self._info(g, "Storage", f"{st['disk_free_kb'] / 1048576:.0f} GB free of {st['disk_total_kb'] / 1048576:.0f} GB", "drive-harddisk-symbolic")
            if st.get("os"): self._info(g, "System", f"{st['os']} · {st.get('arch', '')}", "computer-symbolic")
        elif not serial_only:
            self._info(g, "Status", {"offline": "Not answering", "auth": "Refused your key", "hostkey": "Host key changed"}.get(state, "Checking…"), "dialog-information-symbolic")
        if not serial_only: self._info(g, "Address", f"{d.get('user', '?')}@{d.get('host') or name + '.local'}" + (f":{d['port']}" if d.get("port") else ""), "network-server-symbolic")
        if d.get("project"): self._info(g, "Project folder", d["project"], "folder-symbolic")
        if d.get("serial"): self._info(g, "Serial port", f"{d['serial'].split('/')[-1]} · {d.get('baud', 115200)} baud", "network-wired-symbolic")
        if d.get("notes"): self._info(g, "Notes", d["notes"], "accessories-text-editor-symbolic")
        # open
        g = self._group("Open")
        if not serial_only:
            self._action(g, "Terminal", "Inside tmux on the device: survives Wi-Fi drops", "utilities-terminal-symbolic", lambda: self.act(name, "ssh"))
            self._action(g, "VS Code", "Edit and run code on the device", "text-editor-symbolic", lambda: self.act(name, "code"))
            self._action(g, "Files", "Browse the device in Files", "folder-symbolic", lambda: self.act(name, "files"))
        self._action(g, "Serial console", "Boot messages and a login without the network", "network-wired-symbolic", lambda: self.act(name, "serial"))
        if not serial_only:
            self._action(g, "Logs", "Follow the system journal live", "text-x-generic-symbolic", lambda: self.in_term(name, ["logs", name]))
            self._action(g, "Processes", "What's running and using CPU / memory", "view-list-symbolic", lambda: self.in_term(name, ["top", name]))
            # files and ports
            g = self._group("Files and ports")
            mp = str(HOME / "Remote" / name)
            sw = Gtk.Switch(valign=Gtk.Align.CENTER, active=os.path.ismount(mp))
            sw.connect("notify::active", lambda w, _p: self.quick(["mount" if w.get_active() else "umount", name],
                                                                 f"Mounted at ~/Remote/{name}" if w.get_active() else "Unmounted"))
            self._action(g, "Mount as a folder", f"~/Remote/{name}: use it from any app", "folder-remote-symbolic", lambda: sw.set_active(not sw.get_active()), sw)
            self._action(g, "Send a file…", f"Copies into {d.get('project') or 'the home folder'}", "document-send-symbolic", lambda: self.send_file(name))
            port = Adw.EntryRow(title="Open a device port here (e.g. 8080)", show_apply_button=True)
            port.add_prefix(Gtk.Image(icon_name="network-workgroup-symbolic"))
            port.connect("apply", lambda r: self.open_port(name, r))
            g.add(port)
            if d.get("local"):
                self._action(g, "Sync project", f"{d['local']} → device on every save", "view-refresh-symbolic",
                             lambda: self.in_term(name, ["sync", name]))
            # device
            g = self._group("Device")
            self._action(g, "Edit details", "Name, address, user, project folder, tags", "document-edit-symbolic", lambda: self.open_edit(name))
            self._action(g, "Set up common tools", "tmux, updates, key-only login (asks for sudo on the device)", "system-software-install-symbolic",
                         lambda: self.in_term(name, ["bootstrap", name]))
            self._action(g, "Reboot", "Restarts it and tells you when it's back", "system-reboot-symbolic",
                         lambda: self.confirm(f"Reboot {name}?", "Anything running on it stops.", "Reboot", lambda: self.in_term(name, ["reboot", name, "-y"])))
            self._action(g, "Power off", "Safe shutdown before you unplug it", "system-shutdown-symbolic",
                         lambda: self.confirm(f"Power off {name}?", "You'll need to unplug and replug it to start it again.", "Power off",
                                              lambda: self.in_term(name, ["poweroff", name, "-y"])))
            if d.get("mac"): self._action(g, "Wake up", "Wake-on-LAN", "media-playback-start-symbolic", lambda: self.quick(["wake", name], f"Sent wake-up to {name}"))
            self._action(g, "Back up the SD card", "A compressed image in ~/Embedded/backups", "media-floppy-symbolic", lambda: self.in_term(name, ["backup", name]))
        # fix and remove
        g = self._group("Fix or remove")
        if not serial_only:
            self._action(g, "Send my key again", "After reinstalling or resetting the device", "dialog-password-symbolic", lambda: self.open_key(name))
            self._action(g, "Trust a new host key", "After reflashing (shows the key first)", "security-high-symbolic", lambda: self.trust(name))
        self._action(g, "Remove", "From this laptop only. Nothing on the device changes.", "user-trash-symbolic",
                     lambda: self.confirm(f"Remove {name}?", "It's removed from your list, SSH config and Files sidebar. The device isn't touched.",
                                          "Remove", lambda: self.quick(["rm", name, "-y", "--forget"], f"{name} removed", self._after_rm)), destructive=True)
        self.stack.set_visible_child_name("detail"); self.back.set_visible(True); self.foot.set_visible(False); self.subtitle.set_visible(False)

    def _after_rm(self):
        self.go("list"); self.fresh()

    # helpers for device actions
    def quick(self, args, ok_text, after=None):
        def done(r):
            ok, msg = r or (False, "")
            self.win.toast(ok_text if ok else (msg or "That didn't work"))
            if ok and after: after()
            elif getattr(self, "cur", None) in self.devs and self.stack.get_visible_child_name() == "detail": self.open_detail(self.cur)
        in_background(self.win, ("board", *args), lambda: board_run(args, timeout=60), done)

    def in_term(self, name, args):
        b = board_bin()
        if not b: return
        self.win.hide_panel()
        cmd = " ".join([b] + [GLib.shell_quote(x) for x in args])
        subprocess.Popen(terminal_cmd(f"{name} · {args[0]}", "sh", "-c", f"{cmd}; echo; read -r -p 'Enter to close ' _"),
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def confirm(self, heading, body, label, fn):
        dlg = Adw.AlertDialog(heading=heading, body=body)
        dlg.add_response("cancel", "Cancel"); dlg.add_response("ok", label)
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel"); dlg.set_close_response("cancel")
        dlg.connect("response", lambda _d, r: r == "ok" and fn())
        self.win.ask(dlg)

    def send_file(self, name):
        self.win.pick_files(f"Send to {name}", lambda ps: [self.quick(["push", name, f], f"Sent {Path(f).name} to {name}") for f in ps])

    def open_port(self, name, row):
        spec = row.get_text().strip()
        if not spec.replace(":", "").isdigit(): self.win.toast("Type a port number, like 8080 (or 8080:80)."); return
        row.set_text("")
        local = spec.split(":")[0]
        self.quick(["ports", name, spec], f"Open: http://localhost:{local} (stays open while the panel's connection does)")

    def trust(self, name):
        def work():
            info = board_json_args(["trust", name, "--check"], 20)
            GLib.idle_add(show, info)
        def show(info):
            fps = (info or {}).get("fingerprints") or []
            if not fps: self.win.toast(f"{name} didn't answer. Is it on?"); return False
            when = (info or {}).get("flashed_at")
            body = ("New key: " + "\n".join(fps) + "\n\n" + (f"Expected: you flashed it on {when}." if when else
                    "Expected if you reflashed or reinstalled it. If you didn't, someone may be intercepting the connection."))
            self.confirm(f"Trust {name}'s new key?", body, "Trust", lambda: self.quick(["trust", name, "-y"], f"{name}'s new key is trusted"))
            return False
        threading.Thread(target=work, daemon=True).start()

    def open_key(self, name):
        d = self.devs.get(name, {})
        self.add_mode = "key"; self.cur = name
        self.f_name.set_text(name); self.f_host.set_text(d.get("host", "")); self.f_user.set_text(d.get("user", "")); self.f_pw.set_text("")
        for r in (self.f_name, self.f_host, self.f_user): r.set_editable(False)
        self.add_btn.set_label("Send key"); self.add_status.set_text("")
        self.go("add"); self.title.set_label(f"Send key to {name}"); self.f_pw.grab_focus()

    # ── edit ──
    EDIT_FIELDS = (("name", "Name"), ("host", "Address (name.local or IP)"), ("user", "User"), ("port", "SSH port (empty = 22)"),
                   ("project", "Project folder on the device (e.g. ~/robot)"), ("local", "Project folder on this laptop"),
                   ("tags", "Tags, comma separated (lab, robot)"), ("notes", "Notes"))

    def _build_edit(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        g = Adw.PreferencesGroup()
        self.e = {}
        for k, t in self.EDIT_FIELDS:
            self.e[k] = Adw.EntryRow(title=t); g.add(self.e[k])
        box.append(g)
        self.edit_status = Gtk.Label(wrap=True, xalign=0, css_classes=["caption"], margin_start=6)
        save = Gtk.Button(label="Save", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)
        save.connect("clicked", lambda *_: self.save_edit())
        box.append(save); box.append(self.edit_status)
        self.stack.add_named(scroller(box), "edit")

    def open_edit(self, name):
        d = self.devs.get(name, {}); self.cur = name
        for k, _ in self.EDIT_FIELDS:
            v = name if k == "name" else d.get(k, "")
            self.e[k].set_text(", ".join(v) if isinstance(v, list) else str(v or ""))
        self.edit_status.set_text("")
        self.go("edit"); self.title.set_label(f"Edit {name}")

    def save_edit(self):
        old = self.cur
        new = self.e["name"].get_text().strip()
        pairs = [f"{k}={self.e[k].get_text().strip()}" for k, _ in self.EDIT_FIELDS if k != "name"]
        port = self.e["port"].get_text().strip()
        if port and not port.isdigit(): self.edit_status.set_text("The port must be a number."); return
        def work():
            if new and new != old:
                ok, msg = board_run(["mv", old, new], timeout=20)
                if not ok: GLib.idle_add(fail, msg); return
            ok, msg = board_run(["set", new or old, *pairs], timeout=20)
            if ok: board_run(["gen"], timeout=30)
            GLib.idle_add(done if ok else fail, msg)
        def fail(msg): self.edit_status.set_text(msg or "Couldn't save."); return False
        def done(_msg):
            self.win.toast("Saved")
            if new != old and old in self.stat: self.stat[new] = self.stat.pop(old)
            self.fresh(lambda: self.open_detail(new or old)); return False
        threading.Thread(target=work, daemon=True).start()

    # ── actions ──
    def act(self, name, action):
        b = board_bin()
        if not b: return
        self.win.hide_panel()
        if action in ("ssh", "serial"):
            argv = terminal_cmd(name, "sh", "-c", f"{b} {action} {name} || {{ echo; read -r -p 'Enter to close ' _; }}")
        else:
            argv = [b, action, name]
        subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _first(self, action):
        row = self.list.get_selected_row() or self.list.get_row_at_index(0)
        if row: self.act(row.name, action)

    def _key(self, _c, keyval, _code, state):
        act = {Gdk.KEY_c: "code", Gdk.KEY_f: "files", Gdk.KEY_s: "serial"}.get(keyval)
        row = self.list.get_selected_row()
        if act and row and not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            self.act(row.name, act); return True
        return False


# ───────────────────────── Phone (the `phone` tool: KDE Connect + USB cable + ntfy) ─────────────────────────
def phone_bin():
    import shutil
    return shutil.which("phone") or (str(HOME / ".local/bin/phone") if (HOME / ".local/bin/phone").exists() else None)

def phone_call(args, timeout=60):
    """(ok, last useful line) of a phone command, colours stripped."""
    b = phone_bin()
    if not b: return False, "The phone tool isn't installed."
    import re
    try: r = subprocess.run([b, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired: return False, "That took too long."
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", l).strip(" ✓✗") for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip()]
    return r.returncode == 0, (lines[-1] if lines else "")

def phone_summary(st):
    """(title, subtitle, state) for the phone card: state = on | away | none | missing."""
    if not st: return "Phone", "The phone tool isn't installed.", "missing"
    ph = st.get("phone")
    if not st.get("kdeconnect"): return "Phone", "KDE Connect isn't installed yet.", "missing"
    if not ph: return "No phone paired", "Plug the phone in and set it up once.", "none"
    if ph.get("reachable"):
        bits = ["Connected over Wi-Fi"]
        if st.get("signal"): bits.append(st["signal"])
        if st.get("battery") is not None: bits.append(f"{st['battery']}%" + (" · charging" if st.get("charging") else ""))
        return ph["name"], " · ".join(bits), "on"
    when = ago(st["seen"]) if st.get("seen") else "never"
    return ph["name"], f"Not reachable · last seen {when}", "away"

PUSH_RULES = [("away", "When the laptop is locked"), ("always", "Always"), ("off", "Never")]
PUSH_DETAIL = [("short", "Short title"), ("private", "Just “new alert”"), ("full", "Title and details")]

class PhonePage(Gtk.Box):
    """Your phone in one place: status, send files / clipboard, find it, mirror it, alerts. Drop files to send them."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.st, self._timer, self._busy, self._quiet = win, None, None, False, False
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Reconnect")
        self.refresh_btn.update_property([Gtk.AccessibleProperty.LABEL], ["Reconnect"])
        self.refresh_btn.connect("clicked", lambda *_: self.reconnect())
        self.append(header("Phone", self.refresh_btn))
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE); self.append(self.stack)

        setup = status("phone-symbolic", "Set up your phone", "Plug it in with a USB cable. Setup takes about 5 minutes and you only tap on the phone.")
        b = Gtk.Button(label="Set up", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.run_in_terminal("Phone setup", "setup")); setup.set_child(b)
        self.setup_page = setup; self.stack.add_named(setup, "setup")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        card = Adw.PreferencesGroup()
        self.card = Adw.ActionRow(css_classes=["phone-card"])
        self.card_icon = Gtk.Image(icon_name="phone-symbolic", pixel_size=36, css_classes=["phone-icon"])
        self.card.add_prefix(self.card_icon); card.add(self.card)
        self.help = Adw.ActionRow(title="Open KDE Connect on the phone", subtitle_lines=4, visible=False)
        self.help.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
        card.add(self.help); box.append(card)

        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        self.btn = {}
        for i, (key, icon, label, fn) in enumerate([
                ("send", "document-send-symbolic", "Send files", self.pick_files),
                ("clip", "edit-paste-symbolic", "Send clipboard", lambda *_: self.act(["clip"], "Clipboard sent")),
                ("find", "audio-volume-high-symbolic", "Find phone", lambda *_: self.act(["find"], "Ringing")),
                ("mirror", "video-display-symbolic", "Mirror screen", lambda *_: self.mirror())]):
            bt = Gtk.Button(css_classes=["phone-action"])
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12, margin_bottom=10)
            inner.append(Gtk.Image(icon_name=icon, pixel_size=22)); inner.append(Gtk.Label(label=label))
            bt.set_child(inner); bt.update_property([Gtk.AccessibleProperty.LABEL], [label]); bt.connect("clicked", fn)
            grid.attach(bt, i % 2, i // 2, 1, 1); self.btn[key] = bt
        box.append(grid)
        self.say_ = Gtk.Entry(placeholder_text="Message or link for the phone", secondary_icon_name="document-send-symbolic", secondary_icon_tooltip_text="Send")
        self.say_.connect("activate", self.send_text); self.say_.connect("icon-press", self.send_text); box.append(self.say_)
        self.drop_hint = Gtk.Label(label="Drop files here to send them to the phone", css_classes=["dim-label", "hint"])
        box.append(self.drop_hint)

        self.waiting = Adw.PreferencesGroup(visible=False); box.append(self.waiting)
        self.wait_row = Adw.ActionRow(subtitle_lines=2); self.waiting.add(self.wait_row)
        cancel = Gtk.Button(label="Cancel", css_classes=["flat"], valign=Gtk.Align.CENTER)
        cancel.connect("clicked", lambda *_: self.act(["unsend"], "")); self.wait_row.add_prefix(Gtk.Image(icon_name="document-open-recent-symbolic")); self.wait_row.add_suffix(cancel)

        files = Adw.PreferencesGroup(title="From the phone", description="On the phone: Share → KDE Connect → this laptop.")
        r = Adw.ActionRow(title="Received files", subtitle="~/Downloads", activatable=True)
        r.add_suffix(Gtk.Image(icon_name="folder-open-symbolic")); r.connect("activated", lambda *_: self.open_path(HOME / "Downloads"))
        files.add(r)
        self.browse = Adw.ActionRow(title="Browse the phone's files", subtitle="Photos, downloads and folders, over Wi-Fi", activatable=True)
        self.browse.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.browse.connect("activated", lambda *_: (self.win.toast("Opening the phone's files…"), self.act(["browse"], ""))); files.add(self.browse)
        self.get_row = Adw.ActionRow(title="Copy the phone's latest download", subtitle="Over the USB cable", activatable=True, visible=False)
        self.get_row.add_suffix(Gtk.Image(icon_name="folder-download-symbolic"))
        self.get_row.connect("activated", lambda *_: self.act(["get", "1"], "Copied to ~/Downloads/Phone", timeout=600))
        files.add(self.get_row); box.append(files)

        alerts = Adw.PreferencesGroup(title="Alerts on the phone", description="Laptop problems, finished jobs and Pi alerts, through ntfy. Works anywhere.")
        self.rule = Adw.ComboRow(title="Send alerts", model=Gtk.StringList.new([l for _, l in PUSH_RULES]))
        self.rule.connect("notify::selected", lambda *_: self.set_opt("push", PUSH_RULES, self.rule))
        self.detail = Adw.ComboRow(title="What the alert says", subtitle="ntfy topics are public: keep it short",
                                   model=Gtk.StringList.new([l for _, l in PUSH_DETAIL]))
        self.detail.connect("notify::selected", lambda *_: self.set_opt("detail", PUSH_DETAIL, self.detail))
        test = Adw.ActionRow(title="Send a test alert", activatable=True)
        test.add_suffix(Gtk.Image(icon_name="mail-send-symbolic"))
        test.connect("activated", lambda *_: self.act(["push", "KadaOS: test alert from the laptop"], "Test alert sent"))
        for w in (self.rule, self.detail, test): alerts.add(w)
        self.alerts = alerts; box.append(alerts)
        self.stack.add_named(scroller(box), "main")
        self.append(footer_button("Something wrong? Check the link", terminal_cmd("Phone doctor", "sh", "-c", "phone doctor; echo; read -p 'Enter to close' x"), win))

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._dropped); self.add_controller(drop)

    # ── data ──
    def on_show(self):
        self.reload()
        if not self._timer: self._timer = GLib.timeout_add_seconds(8, self._tick)

    def _tick(self):
        if not self.win.is_visible() or self.win.page != "phone": self._timer = None; return False
        self.reload(); return True

    def reload(self):
        if self._busy: return
        self._busy = True
        def work():
            st = None
            b = phone_bin()
            if b:
                try: st = json.loads(subprocess.run([b, "status", "--json"], capture_output=True, text=True, timeout=25, stdin=subprocess.DEVNULL).stdout or "null")
                except (subprocess.TimeoutExpired, ValueError, OSError): st = None
            GLib.idle_add(self.render, st)
        threading.Thread(target=work, daemon=True).start()

    def render(self, st):
        self._busy = False; self.st = st
        title, sub, state = phone_summary(st)
        if state in ("missing", "none"):
            self.setup_page.set_title("Set up your phone" if state == "none" or st else "Phone")
            self.setup_page.set_description(sub + ("" if state == "none" else " Run: bash scripts/phase13-phone.sh"))
            self.stack.set_visible_child_name("setup"); return False
        self.card.set_title(GLib.markup_escape_text(title)); self.card.set_subtitle(sub)
        for c in ("on", "away"): self.card_icon.remove_css_class(c)
        self.card_icon.add_css_class(state)
        on, cable = state == "on", bool(st.get("cable"))
        self.help.set_visible(not on)
        if not on:
            self.help.set_subtitle("Same Wi-Fi as the laptop? Office and campus Wi-Fi often hide devices from each other: in KDE Connect "
                                   f"on the phone, ⋮ → Add devices by IP → {st.get('laptop_ip') or 'this laptop’s address'}. Or plug in the USB cable.")
        self.browse.set_visible(on)
        self.drop_hint.set_label("Drop files here to send them to the phone" if on or cable else "Files and messages wait here and go out when the phone is back")
        w = st.get("waiting") or []
        self.waiting.set_visible(bool(w)); self.wait_row.set_title(f"{len(w)} waiting for the phone"); self.wait_row.set_subtitle(GLib.markup_escape_text(", ".join(x[:60] for x in w[:5])))
        self.btn["clip"].set_sensitive(on); self.btn["find"].set_sensitive(on)
        self.btn["mirror"].set_sensitive(cable)
        self.btn["mirror"].set_tooltip_text("" if cable else "Needs the USB cable")
        self.get_row.set_visible(cable)
        a = st.get("alerts") or {}
        self.alerts.set_visible(bool(a.get("topic")))
        self._quiet = True
        self.rule.set_selected(next((i for i, (k, _) in enumerate(PUSH_RULES) if k == a.get("rule")), 0))
        self.detail.set_selected(next((i for i, (k, _) in enumerate(PUSH_DETAIL) if k == a.get("detail")), 0))
        self._quiet = False
        if a.get("topic"): self.alerts.set_description(f"Through ntfy, topic {a['topic']}. Works anywhere."
                                                       + (f" {a['queued']} waiting for internet." if a.get("queued") else ""))
        self.stack.set_visible_child_name("main")
        return False

    # ── actions ──
    def act(self, args, done_msg, timeout=120):
        def done(r):
            ok, line = r or (False, ""); self.win.toast((done_msg or line or "Done") if ok else (line or "That didn't work")); self.reload()
        in_background(self.win, ("phone", *args), lambda: phone_call(args, timeout), done)

    def reconnect(self):
        self.card.set_subtitle("Reconnecting…")
        self.act(["_tick"], "Checked the link")

    def set_opt(self, key, options, row):
        if self._quiet: return
        self.act(["set", key, options[row.get_selected()][0]], "Saved")

    def send_paths(self, paths):
        if not paths: return
        names = Path(paths[0]).name if len(paths) == 1 else f"{len(paths)} files"
        self.win.toast(f"Sending {names}…")
        self.act(["send", "--later", *paths], "", timeout=900)

    def send_text(self, *_):
        t = self.say_.get_text().strip()
        if not t: return
        self.say_.set_text("")
        self.act(["send", "--later", *([t] if t.startswith(("http://", "https://")) and " " not in t else ["-t", t])], "")

    def pick_files(self, *_): self.win.pick_files("Send to phone", self.send_paths)

    def _dropped(self, _t, value, _x, _y):
        self.send_paths([f.get_path() for f in value.get_files() if f.get_path()]); return True

    def mirror(self):
        self.win.hide_panel()
        b = phone_bin()
        if b: subprocess.Popen([b, "mirror"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_path(self, path):
        self.win.hide_panel(); subprocess.Popen(["xdg-open", str(path)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def run_in_terminal(self, title, *args):
        self.win.hide_panel()
        subprocess.Popen(terminal_cmd(title, "sh", "-c", "phone " + " ".join(args) + "; echo; read -p 'Enter to close' x"),
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ───────────────────────── Storage (the `disk` tool) ─────────────────────────
def disk_bin():
    import shutil
    return shutil.which("disk") or (str(HOME / ".local/bin/disk") if (HOME / ".local/bin/disk").exists() else None)

def disk_json(args, timeout=180):
    b = disk_bin()
    if not b: return None
    try: return json.loads(subprocess.run([b, *args, "--json"], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout or "null")
    except (subprocess.TimeoutExpired, ValueError, OSError): return None

RUNNING = set()
def in_background(win, key, work, done=None):
    """work() in a thread, then done(its result) back on the UI thread. Nothing that runs a program may run on the UI thread: the
    window can't redraw or answer until it's finished. The same key clicked again while it's running is ignored."""
    if key is not None and key in RUNNING: win.toast("Still working on that…"); return
    if key is not None: RUNNING.add(key)
    def finish(r):
        RUNNING.discard(key)
        if done: done(r)
        return False
    def go():
        try: r = work()
        except Exception as e: print(f"{key or 'background'}: {e}", file=sys.stderr); r = None
        GLib.idle_add(finish, r)
    threading.Thread(target=go, daemon=True).start()

def human_bytes(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or u == "TB": return f"{n:.0f} {u}" if u in ("B", "KB", "MB") else f"{n:.1f} {u}"
        n /= 1000

class StoragePage(Gtk.Box):
    """Disk space at a glance and freeing it safely: caches and build leftovers in one click, your files only to the Trash."""
    SKIP_IN_ALL = ("trash", "chrome-cache")       # "Free up" never empties the Trash or needs Chrome closed

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.data, self._busy = win, None, False
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Check again")
        self.refresh_btn.connect("clicked", lambda *_: self.reload())
        self.append(header("Storage", self.refresh_btn))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("drive-harddisk-symbolic", "Checking the disk…", ""), "loading")
        self.stack.add_named(status("dialog-information-symbolic", "The disk tool isn't installed", "Run: bash scripts/install-panels.sh"), "missing")
        self.stack.add_named(status("dialog-warning-symbolic", "Couldn't check the disk", "Use Check again to retry."), "error")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=4, margin_end=4)
        self.free_lbl = Gtk.Label(xalign=0, css_classes=["storage-free"]); top.append(self.free_lbl)
        self.bar = Gtk.ProgressBar(css_classes=["disk-bar"]); top.append(self.bar)      # colour = how full it is (CSS)
        self.free_btn = Gtk.Button(css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER, margin_top=6)
        self.free_btn.connect("clicked", lambda *_: self.free_all()); top.append(self.free_btn)
        self.cleanup_status = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["dim-label"])
        self.work_row = Gtk.Box(spacing=10, visible=False); self.work_bar = Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER, css_classes=["meter"])
        self.stop_btn = Gtk.Button(label="Stop", css_classes=["flat"]); self.stop_btn.connect("clicked", lambda *_: self.stop_clean())
        self.work_row.append(self.work_bar); self.work_row.append(self.stop_btn); top.append(self.work_row)
        top.append(self.cleanup_status)
        box.append(top)
        self.safe = Adw.PreferencesGroup(title="Safe to free", description="Caches and leftovers that come back by themselves when needed.")
        self.root = Adw.PreferencesGroup(title="Needs your password", description="Run these in a terminal.")
        self.files = Adw.PreferencesGroup(title="Your files", description="Only ever moved to the Trash.")
        self.big_row = Adw.ActionRow(title="Big files in Downloads", subtitle="200 MB or more", activatable=True)
        self.big_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic")); self.big_row.connect("activated", lambda *_: self.load_big())
        self.dup_row = Adw.ActionRow(title="Find duplicate files", subtitle="Downloads, Documents, Pictures, Desktop, Videos", activatable=True)
        self.dup_row.add_suffix(Gtk.Image(icon_name="edit-find-symbolic")); self.dup_row.connect("activated", lambda *_: self.load_dupes())
        self.files.add(self.big_row); self.files.add(self.dup_row)
        self.tidy = Adw.PreferencesGroup(title="Tidy Downloads", description="Sorts files older than a day into folders by kind.", visible=False)
        self.tidy_row = Adw.ActionRow(subtitle_lines=3); self.tidy_btn, self.undo_btn = (Gtk.Button(label=l, css_classes=["flat"], valign=Gtk.Align.CENTER) for l in ("Tidy", "Undo"))
        self.undo_btn.connect("clicked", lambda *_: self.tidy_do("undo")); self.tidy_btn.connect("clicked", lambda *_: self.tidy_do("--apply"))
        self.tidy_row.add_suffix(self.undo_btn); self.tidy_row.add_suffix(self.tidy_btn); self.tidy.add(self.tidy_row)
        self.tidy_day = Adw.SwitchRow(title="Every day by itself"); self.tidy.add(self.tidy_day); self._quiet = False
        self.tidy_day.connect("notify::active", lambda r, _p: self._quiet or self.tidy_do("on" if r.get_active() else "off"))
        self.found = Adw.PreferencesGroup(visible=False)
        for g in (self.safe, self.root, self.tidy, self.files, self.found): box.append(g)
        self.stack.add_named(scroller(box), "main")
        self._rows = []

    def on_show(self):
        if not disk_bin(): self.stack.set_visible_child_name("missing"); return
        if self.data is None: self.stack.set_visible_child_name("loading")
        self.reload()

    def reload(self):
        if self._busy: return
        self.set_busy(True)
        threading.Thread(target=lambda: GLib.idle_add(self.render, disk_json([])), daemon=True).start(); self.load_tidy()

    def load_tidy(self):
        def work():
            try: GLib.idle_add(self.show_tidy, json.loads(query({"t": f"{LB}/tidy --json"})["t"]))
            except ValueError: pass                            # not installed: the group stays hidden
        threading.Thread(target=work, daemon=True).start()

    def show_tidy(self, t):
        n = t["files"]
        self.tidy_row.set_title(f"{n} files to sort" if n > 1 else "1 file to sort" if n else "Downloads is tidy"); self.tidy_row.set_subtitle(GLib.markup_escape_text(t["summary"]))
        self.tidy_btn.set_visible(n > 0); self.undo_btn.set_visible(t["undo"] > 0); self.undo_btn.set_tooltip_text(f"Put the last {t['undo']} back")
        self._quiet = True; self.tidy_day.set_active(t["enabled"]); self._quiet = False
        self.tidy.set_visible(True); return False

    def tidy_do(self, what):
        self.tidy.set_sensitive(False)
        def work():
            msg = run_tool([str(HOME / ".local/bin/tidy"), what], 120)
            GLib.idle_add(lambda: (self.tidy.set_sensitive(True), self.win.toast(msg), self.load_tidy(), False)[3])
        threading.Thread(target=work, daemon=True).start()

    def set_busy(self, busy):
        self._busy = busy
        for widget in (self.refresh_btn, self.free_btn, self.safe):
            widget.set_sensitive(not busy)

    def render(self, data):
        self.set_busy(False)
        if not data:
            self.stack.set_visible_child_name("error" if disk_bin() else "missing")
            return False
        self.data = data; d = data["disk"]
        self.free_lbl.set_markup(f"<b>{human_bytes(d['free'])} free</b>  <span alpha='60%'>of {human_bytes(d['total'])}</span>")
        self.bar.set_fraction(d["used_pct"] / 100)
        for c in ("ok", "warn", "crit"): self.bar.remove_css_class(c)
        self.bar.add_css_class("crit" if d["used_pct"] >= 90 else "warn" if d["used_pct"] >= 80 else "ok")
        total = sum(i["size"] for i in data["items"] if not i["root"] and i["id"] not in self.SKIP_IN_ALL)
        self.free_btn.set_label(f"Free up {human_bytes(total)}"); self.free_btn.set_visible(total > 50e6)
        for g, r in self._rows: g.remove(r)
        self._rows = []
        for i in data["items"]:
            row = Adw.ActionRow(title=GLib.markup_escape_text(i["title"]), subtitle=GLib.markup_escape_text(i.get("why") or ""), subtitle_lines=2)
            if i["size"]: row.add_suffix(Gtk.Label(label=human_bytes(i["size"]), css_classes=["dim-label", "numeric"]))
            if i["root"]:
                b = Gtk.Button(icon_name="edit-copy-symbolic", css_classes=["flat"], valign=Gtk.Align.CENTER, tooltip_text="Copy the command")
                b.connect("clicked", lambda _b, c=i["cmd"]: (self.get_clipboard().set(c), self.win.toast("Command copied: paste it in a terminal")))
                group = self.root
            else:
                b = Gtk.Button(label="Free", css_classes=["flat"], valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, it=i: self.ask([it]))
                group = self.safe
            row.add_suffix(b); group.add(row); self._rows.append((group, row))
        self.stack.set_visible_child_name("main"); return False

    def ask(self, its):
        if self._busy or not its:
            return
        size = sum(i["size"] for i in its)
        body = "\n".join(f"• {i['title']}" + (f" ({human_bytes(i['size'])})" if i["size"] else "") for i in its)
        dlg = Adw.AlertDialog(heading=f"Free {human_bytes(size)}?" if size else "Clean up?", body=body + "\n\nThese come back by themselves when needed.")
        dlg.add_response("cancel", "Cancel"); dlg.add_response("ok", "Free")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED); dlg.set_default_response("ok"); dlg.set_close_response("cancel")
        dlg.connect("response", lambda _d, r: r == "ok" and self.clean(its)); self.win.ask(dlg)

    def free_all(self):
        if self.data: self.ask([i for i in self.data["items"] if not i["root"] and i["id"] not in self.SKIP_IN_ALL])

    def clean(self, items):
        if self._busy:
            return
        self.set_busy(True)
        self.cleanup_status.set_visible(True)
        self.cleanup_status.set_label("Starting cleanup…"); self._stop = False
        self.free_btn.set_visible(False); self.work_row.set_visible(True); self.stop_btn.set_sensitive(True); self.stop_btn.set_label("Stop")
        beat = GLib.timeout_add(150, lambda: (self.work_bar.pulse(), True)[1])      # one step can take minutes: show it's alive
        free = lambda: os.statvfs("/").f_bavail * os.statvfs("/").f_frsize
        before = free()

        def show_progress(message):
            self.cleanup_status.set_label(message)
            return False

        def work():
            failures = []
            for step, item in enumerate(items, 1):
                if self._stop: break
                title = item["title"]
                GLib.idle_add(show_progress, f"Cleaning {step} of {len(items)} · {title}")
                result = disk_json(["clean", item["id"]], timeout=660)
                if not result:
                    failures.append(f"{title}: cleanup timed out or couldn't be completed")
                elif not result[0][1]:
                    failures.append(f"{title}: {result[0][2]}")
            GLib.idle_add(done, failures)

        def done(failures):
            GLib.source_remove(beat); self.work_row.set_visible(False); self.set_busy(False)
            self.cleanup_status.set_visible(bool(failures))
            if failures:
                self.cleanup_status.set_label("\n".join(failures))
            self.win.toast(("Stopped. " if self._stop else "Some steps failed. " if failures else "") + f"Freed {human_bytes(max(0, free() - before))}")
            self.reload()
            return False

        threading.Thread(target=work, daemon=True).start()

    def stop_clean(self):
        self._stop = True; self.stop_btn.set_sensitive(False); self.stop_btn.set_label("Stopping after this one…")

    def _show_found(self, title, rows):
        for r in getattr(self, "_found_rows", []): self.found.remove(r)
        self._found_rows = rows
        self.found.set_title(title); self.found.set_visible(True)
        for r in rows: self.found.add(r)

    def load_big(self):
        self.big_row.set_subtitle("Looking…")
        def work(): GLib.idle_add(show, disk_json(["big"]) or [])
        def show(fs):
            self.big_row.set_subtitle("200 MB or more")
            rows = []
            for f in fs[:20]:
                r = Adw.ActionRow(title=GLib.markup_escape_text(Path(f["path"]).name), subtitle=f"{human_bytes(f['size'])} · " + time.strftime("%d %b %Y", time.localtime(f["mtime"])))
                b = Gtk.Button(icon_name="user-trash-symbolic", css_classes=["flat"], valign=Gtk.Align.CENTER, tooltip_text="Move to the Trash")
                b.connect("clicked", lambda _b, p=f["path"], row=r: self.to_trash([p], row)); r.add_suffix(b); rows.append(r)
            self._show_found("Big files in Downloads" if rows else "No big files in Downloads", rows); return False
        threading.Thread(target=work, daemon=True).start()

    def load_dupes(self):
        self.dup_row.set_subtitle("Comparing files… (can take a minute)")
        def work(): GLib.idle_add(show, disk_json(["dupes"], timeout=900) or [])
        def show(gs):
            self.dup_row.set_subtitle("Downloads, Documents, Pictures, Desktop, Videos")
            rows = []
            for g in gs[:20]:
                keep, extra = g["paths"][0], g["paths"][1:]
                r = Adw.ActionRow(title=GLib.markup_escape_text(Path(keep).name), subtitle_lines=3,
                                  subtitle=GLib.markup_escape_text(f"{human_bytes(g['size'])} × {len(g['paths'])} · keeps {keep.replace(str(HOME), '~')}"))
                b = Gtk.Button(label=f"Trash {len(extra)}", css_classes=["flat"], valign=Gtk.Align.CENTER, tooltip_text="Move the extra copies to the Trash")
                b.connect("clicked", lambda _b, ps=extra, row=r: self.to_trash(ps, row)); r.add_suffix(b); rows.append(r)
            self._show_found("Duplicates" if rows else "No duplicates found", rows); return False
        threading.Thread(target=work, daemon=True).start()

    def to_trash(self, paths, row):
        row.set_sensitive(False)
        def work():
            b = disk_bin()
            try: ok = bool(b) and subprocess.run([b, "trash", *paths], capture_output=True, timeout=300).returncode == 0
            except (subprocess.TimeoutExpired, OSError): ok = False
            GLib.idle_add(done, ok)
        def done(ok):
            row.set_sensitive(not ok); row.set_subtitle("Moved to the Trash" if ok else row.get_subtitle())
            self.win.toast("Moved to the Trash (restore it from Files → Trash)" if ok else "Couldn't move it to the Trash")
            if ok: self.reload()
            return False
        threading.Thread(target=work, daemon=True).start()


# ───────────────────────── Security checkup (the `security` tool, read-only) ─────────────────────────
def security_bin():
    import shutil
    return shutil.which("security-check") or (str(HOME / ".local/bin/security-check") if (HOME / ".local/bin/security-check").exists() else None)

SEC_ICON = {"ok": ("object-select-symbolic", "success"), "warn": ("dialog-warning-symbolic", "warning"),
            "bad": ("dialog-error-symbolic", "error"), "info": ("dialog-information-symbolic", "dim-label")}

def security_headline(summary):
    """(title, css class) for the top of the Security page."""
    b, w = summary.get("bad", 0), summary.get("warn", 0)
    if b: return f"{b} thing{'s' if b > 1 else ''} to fix soon", "error"
    if w: return f"{w} thing{'s' if w > 1 else ''} worth fixing", "warning"
    return "Looking good", "success"

SEC_LAST = HOME / ".cache/myos/security-last.json"

class SecurityPage(Gtk.Box):
    """This laptop's security checkup in plain words, worst first. Read-only; fixes are buttons (safe ones) or copied commands."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self._busy, self._rows = win, False, []
        rb = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Check again")
        rb.connect("clicked", lambda *_: self.reload()); self.append(header("Security", rb))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("security-high-symbolic", "Checking…", "Firewall, network, disk, updates, keys, logins"), "loading")
        self.stack.add_named(status("dialog-information-symbolic", "The checkup isn't installed", "Run: bash scripts/install-panels.sh"), "missing")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        top = Gtk.Box(spacing=12, margin_start=6)
        self.shield = Gtk.Image(icon_name="security-high-symbolic", pixel_size=40); top.append(self.shield)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        self.headline = Gtk.Label(xalign=0, css_classes=["sec-headline"]); self.counts = Gtk.Label(xalign=0, css_classes=["dim-label"])
        tb.append(self.headline); tb.append(self.counts); top.append(tb); box.append(top)
        self.todo = Adw.PreferencesGroup(title="To look at"); self.good = Adw.PreferencesGroup(title="Looking good")
        box.append(self.todo); box.append(self.good)
        self.stack.add_named(scroller(box), "main")
        self.loaded = False

    def on_show(self):
        if not security_bin(): self.stack.set_visible_child_name("missing"); return
        if not self.loaded:
            self.stack.set_visible_child_name("loading")
            try: self.render(json.loads(SEC_LAST.read_text()))          # the checkup takes seconds: start from the last one
            except (OSError, ValueError, KeyError, TypeError): pass
            if self.loaded: self.counts.set_label("Last result · checking again…")
        self.reload()

    def reload(self):
        if self._busy: return
        self._busy = True
        def work():
            data = None
            try: data = json.loads(subprocess.run([security_bin(), "--json"], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL).stdout or "null")
            except (subprocess.TimeoutExpired, ValueError, OSError, TypeError): pass
            GLib.idle_add(self.render, data)
        threading.Thread(target=work, daemon=True).start()

    def render(self, data):
        self._busy = False
        if not data: self.stack.set_visible_child_name("missing"); return False
        self.loaded = True
        title, cls = security_headline(data["summary"])
        self.headline.set_label(title)
        for c in ("success", "warning", "error"): self.shield.remove_css_class(c)
        self.shield.add_css_class(cls)
        self.shield.set_from_icon_name({"success": "security-high-symbolic", "warning": "security-medium-symbolic"}.get(cls, "security-low-symbolic"))
        s = data["summary"]; self.counts.set_label(f"{s['good']} good · {s['warn']} worth fixing · {s['bad']} fix soon")
        for g, r in self._rows: g.remove(r)
        self._rows = []
        for c in data["checks"]:
            icon, icls = SEC_ICON.get(c["state"], SEC_ICON["info"])
            if c["state"] in ("warn", "bad"):
                row = Adw.ExpanderRow(title=GLib.markup_escape_text(c["title"]), subtitle=GLib.markup_escape_text(c["detail"]), subtitle_lines=3)
                if c.get("why"):
                    why = Gtk.Label(label=c["why"], wrap=True, xalign=0, css_classes=["dim-label"], margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
                    row.add_row(why)
                fix = c.get("fix") or {}
                if fix.get("cmd"):
                    b = Gtk.Button(label=("Copy command: " if fix["root"] else "") + fix["label"], halign=Gtk.Align.START,
                                   css_classes=["pill"] + ([] if fix["root"] else ["suggested-action"]), margin_start=12, margin_bottom=10)
                    b.connect("clicked", lambda _b, f=fix: self.do_fix(f)); row.add_row(b)
                group = self.todo
            else:
                row = Adw.ActionRow(title=GLib.markup_escape_text(c["title"]), subtitle=GLib.markup_escape_text(c["detail"]), subtitle_lines=2)
                group = self.good
            img = Gtk.Image(icon_name=icon, css_classes=[icls]); row.add_prefix(img)
            group.add(row); self._rows.append((group, row))
        self.todo.set_visible(any(g is self.todo for g, _ in self._rows))
        self.stack.set_visible_child_name("main"); return False

    def do_fix(self, fix):
        if fix["root"]:
            self.get_clipboard().set(fix["cmd"]); self.win.toast("Copied: paste it in a terminal (it asks for your password)")
            return
        self.win.hide_panel()
        subprocess.Popen(terminal_cmd(fix["label"], "sh", "-c", fix["cmd"] + "; echo; read -p 'Enter to close' x"),
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ───────────────────────── Live pages (control center, sound, system, battery, assistant) ─────────────────────────
HS, LB = "~/.config/hypr/scripts", "~/.local/bin"
POWER_MODES = (("power-saver", "Saver"), ("balanced", "Balanced"), ("performance", "Performance"))

def query(cmds):
    """Run read-only commands together: {key: output}. A missing tool or a slow one = ""."""
    from concurrent.futures import ThreadPoolExecutor
    def one(cmd):
        argv = shlex.split(cmd); argv[0] = os.path.expanduser(argv[0])
        try: return subprocess.run(argv, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL).stdout
        except (OSError, subprocess.TimeoutExpired): return ""
    with ThreadPoolExecutor(8) as ex: return dict(zip(cmds, ex.map(one, cmds.values())))

def clear(box):
    while (c := box.get_first_child()): box.remove(c)

def shortcut_button(name, icon, on_click):
    b = Gtk.Button(css_classes=["flat", "cc-short"], hexpand=True); v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
    v.append(Gtk.Image(icon_name=icon, pixel_size=18)); v.append(Gtk.Label(label=name, ellipsize=Pango.EllipsizeMode.END)); b.set_child(v)
    b.connect("clicked", on_click); return b

class LivePage(Gtk.Box):
    """A page that reads its state in the background every EVERY seconds, only while you look at it.
    Subclasses: read() runs in a worker thread, render(data) puts it on screen."""
    EVERY = 3
    def __init__(self, win, name):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self.name, self._timer, self._busy, self._gen, self._pending = win, name, None, False, 0, {}

    def on_show(self):
        self.reload()
        if not self._timer: self._timer = GLib.timeout_add_seconds(self.EVERY, self._tick)

    def _tick(self):
        if not self.win.is_visible() or self.win.page != self.name: self._timer = None; return False
        self.reload(); return True

    def reload(self):
        if self._busy: return
        self._busy, gen = True, self._gen
        def work():
            try: data = self.read()
            except Exception as e: print(f"{self.name}: {e}", file=sys.stderr); data = None
            def done():
                self._busy = False
                if data is not None and gen == self._gen: self.render(data)      # else you changed something meanwhile: the next refresh has the truth
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def launch(self, cmd):
        """Close first (a screenshot must not include this panel), then run."""
        self.win.hide_panel()
        subprocess.Popen(["sh", "-c", f"sleep 0.3; exec {cmd}"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def act(self, cmd, timeout=30):
        """Run a command (string or argv), say why if it fails, then show the new state."""
        self._gen += 1                                        # a refresh that started before this click would show the old state
        argv = shlex.split(cmd) if isinstance(cmd, str) else list(cmd); argv[0] = os.path.expanduser(argv[0])
        def work():
            try:
                r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
                err = "" if r.returncode == 0 else ((r.stderr or r.stdout).strip().splitlines() or [f"Failed (exit {r.returncode})"])[-1]
            except (OSError, subprocess.TimeoutExpired) as e: err = f"Couldn't do that: {e}"
            def done():
                if err: self.win.toast(err)
                self._gen += 1; self._busy = False; self.reload(); return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def slider(self, icon, name, cmd, lowest=0, on_icon=None):
        """icon + slider + percent; cmd gets {v}. The row is .row, the label .pct, the icon .icon."""
        row = Gtk.Box(spacing=4)
        if on_icon: b = Gtk.Button(icon_name=icon, css_classes=["flat", "circular"], tooltip_text=f"Mute {name.lower()}"); b.connect("clicked", on_icon)
        else: b = Gtk.Image(icon_name=icon, margin_start=9, margin_end=9)
        s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lowest, 100, 5); s.set_hexpand(True)
        s.update_property([Gtk.AccessibleProperty.LABEL], [name])
        pct = Gtk.Label(width_chars=5, xalign=1, css_classes=["cc-pct"])
        s.connect("change-value", lambda _s, _t, v: self._slide(s, cmd, max(lowest, min(100, round(v)))))
        for w in (b, s, pct): row.append(w)
        s.pct, s.icon, s.row = pct, b, row; return s

    def show_level(self, s, vol, muted, on="audio-volume-high-symbolic", off="audio-volume-muted-symbolic"):
        s.set_value(vol); s.pct.set_text("Muted" if muted else f"{vol}%"); s.icon.set_icon_name(off if muted else on)
        s.icon.set_tooltip_text("Unmute" if muted else "Mute")

    def _slide(self, s, cmd, v):
        """Follow the finger, but run one command at a time and always finish on the last value."""
        self._gen += 1; s.pct.set_text(f"{v}%"); running = s in self._pending; self._pending[s] = v
        if running: return False
        def work():
            last = None
            while (want := self._pending[s]) != last:
                run_tool(cmd.format(v=want).split(), 5); last = want
            GLib.idle_add(lambda: self._slid(s, last))
        threading.Thread(target=work, daemon=True).start(); return False

    def _slid(self, s, last):
        v = self._pending.pop(s); self._gen += 1
        if v != last: s.emit("change-value", Gtk.ScrollType.JUMP, float(v))       # moved while the worker was finishing
        return False

    def power_modes(self):
        """Saver | Balanced | Performance; set_power(output of powerprofilesctl get) marks the current one."""
        self.power = Gtk.Box(css_classes=["linked", "cc-power"], homogeneous=True); self.modes = {}
        for mode, name in POWER_MODES:
            b = Gtk.ToggleButton(label=name, tooltip_text=f"Power mode: {name.lower()}")
            b.connect("clicked", lambda _b, m=mode: self.act(f"sh -c 'powerprofilesctl set {m} && {{ pkill -RTMIN+9 waybar || true; }}'"))
            self.modes[mode] = b; self.power.append(b)
        return self.power

    def set_power(self, text):
        self.power.set_visible(bool(text.strip()))
        for m, btn in self.modes.items(): btn.set_active(m == text.strip())


# ───────────────────────── Battery health (the `battery-health` tool) ─────────────────────────
def battery_bin():
    import shutil
    return shutil.which("battery-health") or (str(HOME / ".local/bin/battery-health") if (HOME / ".local/bin/battery-health").exists() else None)

def health_points(history, width, height, lo=75.0, hi=100.0):
    """(x, y) pixel points for the health chart: oldest left, 100 % at the top, `lo` % at the bottom."""
    if not history: return []
    n = len(history)
    return [((i / (n - 1) if n > 1 else 1.0) * width, (1 - (min(hi, max(lo, h["health"])) - lo) / (hi - lo)) * height)
            for i, h in enumerate(history)]

def battery_now(d):
    """'Charging · 46 W · full in about 50 min' from battery-health's report."""
    w, parts = d.get("power_w") or 0, [d["status"]]
    if w >= 0.5: parts.append(f"{w:.0f} W")
    def span(h):
        m = round(h * 12) * 5 if h >= 1 else round(h * 60)            # to 5 minutes once it's hours
        return " ".join(x for x in (f"{m // 60} h" if m >= 60 else "", f"{m % 60} min" if m % 60 or not m else "") if x)
    if d["status"] == "Charging" and w >= 0.5 and d.get("now_wh"): parts.append(f"full in about {span(max(0, d['full_wh'] - d['now_wh']) / w)}")
    elif d["status"] == "Discharging" and d.get("hours_left"): parts.append(f"about {span(d['hours_left'])} left")
    return " · ".join(parts)

class BatteryPage(LivePage):
    """What the battery is doing now and the power mode, then how it's aging: health vs new, cycles, the trend."""
    EVERY = 5
    def __init__(self, win):
        super().__init__(win, "battery"); self.data = None
        self.append(header("Battery"))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("battery-missing-symbolic", "No battery found", ""), "none")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=6)
        self.now = Gtk.Label(xalign=0, css_classes=["bat-big"]); self.doing = Gtk.Label(xalign=0, css_classes=["dim-label"])
        self.bar = Gtk.ProgressBar(css_classes=["disk-bar"], margin_top=8, margin_end=6)
        for w in (self.now, self.doing, self.bar): top.append(w)
        box.append(top); box.append(self.power_modes())
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=6)
        self.big = Gtk.Label(xalign=0, css_classes=["sec-headline"]); self.verdict = Gtk.Label(xalign=0, css_classes=["dim-label"])
        head.append(self.big); head.append(self.verdict); box.append(head)
        self.chart = Gtk.DrawingArea(content_height=110, css_classes=["bat-chart"]); self.chart.set_draw_func(self._draw)
        box.append(self.chart)
        self.chart_note = Gtk.Label(xalign=0, css_classes=["dim-label", "hint"], margin_start=6); box.append(self.chart_note)
        self.facts = Adw.PreferencesGroup(); box.append(self.facts); self._rows = []
        tips = Adw.PreferencesGroup(title="Make it last")
        for t, sub in (("Don't keep it at 100 % all day", "If it's plugged in most of the time, look for HP's battery care / "
                        "Adaptive Battery Optimizer option in the BIOS (it limits the charge to about 80 %)."),
                       ("Heat ages it fastest", "Gaming or AI work on battery gets it hot; plug in for heavy work (profile: AI work)."),
                       ("Deep drains add wear", "Charging from 20–30 % is gentler than running it down to 0 %.")):
            tips.add(Adw.ActionRow(title=t, subtitle=sub, subtitle_lines=3))
        box.append(tips)
        self.stack.add_named(scroller(box), "main")

    def read(self):
        b = battery_bin()
        o = query({"bat": f"{shlex.quote(b)} --json" if b else "false", "power": "powerprofilesctl get"})
        try: return json.loads(o["bat"] or "null"), o["power"]
        except ValueError: return None, o["power"]

    def render(self, data):
        d, power = data
        if not d: self.stack.set_visible_child_name("none"); return False
        self.set_power(power)
        self.now.set_markup(f"<b>{d['percent']}%</b>"); self.doing.set_label(battery_now(d)); self.bar.set_fraction(d["percent"] / 100)
        (self.bar.add_css_class if d["percent"] <= 25 and d["status"] == "Discharging" else self.bar.remove_css_class)("crit")
        self.data = d
        self.big.set_label(f"Health {d['health']:.0f}%")
        self.verdict.set_label(f"{d['verdict']} · holds {d['full_wh']:.1f} of {d['design_wh']:.1f} Wh it had when new")
        t = d.get("trend")
        self.chart_note.set_label("History builds up with one reading a day." if not t else
                                  f"Only {t['days']} days of history: a trend needs about 90." if t["days"] < 90 else
                                  f"Last {t['days']} days: " + (f"−{t['per_year']}% a year" if t["per_year"] else "no measurable loss")
                                  + (f" · about {d['years_to_worn']} years until 80 %" if d.get("years_to_worn") else ""))
        for r in self._rows: self.facts.remove(r)
        self._rows = []
        for title, sub in (("Charge cycles", str(d["cycles"]) if d.get("cycles") is not None else "not reported"),
                           ("Battery", f"{d.get('maker') or ''} {d.get('tech') or ''} · {d['design_wh']:.0f} Wh".strip())):
            row = Adw.ActionRow(title=title, subtitle=sub); self.facts.add(row); self._rows.append(row)
        self.chart.queue_draw(); self.stack.set_visible_child_name("main"); return False

    def _draw(self, area, cr, w, h):
        rgba = area.get_color(); cr.set_line_width(1); cr.set_font_size(9)
        plot_w = w - 62                                             # room for the % labels on the right ("80% worn")
        for pct in (100, 90, 80):                                   # guide lines; 80 % = worn
            y = (1 - (pct - 75) / 25) * (h - 8) + 4
            cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, 0.12); cr.move_to(0, y); cr.line_to(plot_w, y); cr.stroke()
            cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, 0.55); cr.move_to(plot_w + 6, y + 3)
            cr.show_text(f"{pct}%" + (" worn" if pct == 80 else ""))
        pts = health_points((self.data or {}).get("history") or [], plot_w, h - 8)
        if not pts: return
        cr.set_source_rgba(0.42, 0.70, 1.0, 1); cr.set_line_width(2.5)
        cr.move_to(pts[0][0], pts[0][1] + 4)
        for x, y in pts[1:]: cr.line_to(x, y + 4)
        if len(pts) == 1: cr.arc(pts[0][0] - 4, pts[0][1] + 4, 3, 0, 6.3); cr.fill()
        else: cr.stroke()


# ───────────────────────── Projects (the `projects` tool: git + GitHub) ─────────────────────────
def projects_bin():
    import shutil
    return shutil.which("projects") or (str(HOME / ".local/bin/projects") if (HOME / ".local/bin/projects").exists() else None)

def projects_json(gh=False, timeout=60):
    b = projects_bin()
    if not b: return None
    try: return json.loads(subprocess.run([b, "--json"] + (["--gh"] if gh else []), capture_output=True, text=True,
                                          timeout=timeout, stdin=subprocess.DEVNULL).stdout or "null")
    except (subprocess.TimeoutExpired, ValueError, OSError): return None

def project_attention(i):
    """True when a repo has something to do: uncommitted work, commits to push/pull or on no server, failing CI or open PRs."""
    return bool(i.get("changed") or i.get("ahead") or i.get("local") or i.get("behind") or i.get("ci") == "fail" or i.get("prs"))

class ProjectsPage(Gtk.Box):
    """Every repo at a glance: branch, uncommitted work, push/pull, CI and PRs. Click one = VS Code + terminal there."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self._rows, self._gen = win, [], 0
        rb = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Check again")
        rb.connect("clicked", lambda *_: self.reload()); self.append(header("Projects", rb))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("folder-symbolic", "Looking at your repos…", ""), "loading")
        self.stack.add_named(status("dialog-information-symbolic", "No projects found", "Repos in ~/Projects and ~/work show up here (projects --help)"), "missing")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.note = Gtk.Label(xalign=0, css_classes=["dim-label"], margin_start=6); box.append(self.note)
        self.search = Gtk.SearchEntry(placeholder_text="Search repos"); box.append(self.search)
        self.search.connect("search-changed", lambda *_: self.filter()); self.search.connect("stop-search", lambda *_: win.hide_panel())
        self.search.connect("activate", lambda *_: next((r.activate() for _, r in self._rows if r.get_visible()), None))
        self.todo = Adw.PreferencesGroup(title="Needs attention"); self.rest = Adw.PreferencesGroup(title="Up to date")
        box.append(self.todo); box.append(self.rest)
        self.stack.add_named(scroller(box), "main")
        self.loaded = False

    def on_show(self):
        self.search.set_text("")
        if not projects_bin(): self.stack.set_visible_child_name("missing"); return
        if not self.loaded: self.stack.set_visible_child_name("loading")
        self.reload()

    def reload(self):
        self._gen += 1; gen = self._gen
        def work():
            GLib.idle_add(self.render, projects_json(), gen, False)          # git only: instant
            GLib.idle_add(self.render, projects_json(gh=True), gen, True)    # then CI + PRs from GitHub
        threading.Thread(target=work, daemon=True).start()

    def render(self, items, gen, gh):
        if gen != self._gen or (gh and items is None): return False
        if not items: self.stack.set_visible_child_name("missing"); return False
        self.loaded = True
        for g, r in self._rows: g.remove(r)
        self._rows = []
        for i in items:
            row = Adw.ActionRow(title=GLib.markup_escape_text(i["name"]), subtitle=GLib.markup_escape_text(i.get("summary", i["branch"])),
                                activatable=True, tooltip_text=i["path"])
            icon, cls = (("dialog-error-symbolic", "error") if i.get("ci") == "fail" else
                         ("document-edit-symbolic", "warning") if project_attention(i) else ("object-select-symbolic", "success"))
            row.add_prefix(Gtk.Image(icon_name=icon, css_classes=[cls]))
            if i.get("url"):
                url = i["url"] + ("/pulls" if i.get("prs") else "/actions" if i.get("ci") == "fail" else "")
                b = Gtk.Button(icon_name="web-browser-symbolic", css_classes=["flat", "circular"], valign=Gtk.Align.CENTER,
                               tooltip_text="Open its pull requests" if i.get("prs") else "See what failed" if i.get("ci") == "fail" else "Open on GitHub")
                b.connect("clicked", lambda _b, u=url: (self.win.hide_panel(), subprocess.Popen(["xdg-open", u], start_new_session=True))); row.add_suffix(b)
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic")); row.words = f"{i['name']} {i['branch']} {i['path']}".lower()
            row.connect("activated", lambda _r, p=i["path"]: self.open(p))
            g = self.todo if project_attention(i) else self.rest
            g.add(row); self._rows.append((g, row))
        n = sum(project_attention(i) for i in items)
        self.note.set_label(f"{len(items)} repos · {n} need attention" + ("" if gh else " · checking GitHub…"))
        self.filter(); self.stack.set_visible_child_name("main")
        if not gh: self.search.grab_focus()
        return False

    def filter(self):
        q = self.search.get_text().lower().split()
        for _, r in self._rows: r.set_visible(all(w in r.words for w in q))
        for g in (self.todo, self.rest): g.set_visible(any(r.get_visible() for h, r in self._rows if h is g))

    def open(self, path):
        self.win.hide_panel()
        subprocess.Popen([projects_bin(), "open", path], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ───────────────────────── Services (the `services` tool: ports + Docker) ─────────────────────────
def services_bin():
    import shutil
    return shutil.which("services") or (str(HOME / ".local/bin/services") if (HOME / ".local/bin/services").exists() else None)

def stack_state(items):
    """'running' / 'partial' / 'stopped' and a short label for a compose project."""
    up = sum(c["state"] == "running" for c in items)
    if up == len(items): return "running", f"all {up} running" if up > 1 else "running"
    return ("partial", f"{up} of {len(items)} running") if up else ("stopped", "stopped")

def run_tool(argv, timeout):
    """Run a helper command → its last line of output, or why it didn't finish (never raises: used in worker threads)."""
    try: r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired: return f"{Path(argv[0]).name} is taking too long; it was stopped"
    except OSError as e: return f"Couldn't run {Path(argv[0]).name}: {e.strerror}"
    lines = (r.stdout or r.stderr).strip().splitlines()
    return lines[-1] if lines else "Done" if r.returncode == 0 else f"Failed (exit {r.returncode})"

class ServicesPage(Gtk.Box):
    """Dev servers and ports your programs listen on, and Docker containers by compose project: stop, start, logs."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self._busy, self._rows = win, False, []
        rb = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Check again")
        rb.connect("clicked", lambda *_: self.reload()); self.append(header("Services", rb))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("network-server-symbolic", "Looking…", ""), "loading")
        self.stack.add_named(status("dialog-information-symbolic", "The services tool isn't installed", "Run: bash scripts/install-panels.sh"), "missing")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.ports = Adw.PreferencesGroup(title="Listening", description="Ports your programs have open")
        self.docker = Adw.PreferencesGroup(title="Docker")
        box.append(self.ports); box.append(self.docker)
        self.stack.add_named(scroller(box), "main")
        self.loaded = False

    def on_show(self):
        if not services_bin(): self.stack.set_visible_child_name("missing"); return
        if not self.loaded: self.stack.set_visible_child_name("loading")
        self.reload()

    def reload(self):
        if self._busy: return
        self._busy = True
        def work():
            try: d = json.loads(subprocess.run([services_bin(), "--json"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout or "null")
            except (subprocess.TimeoutExpired, ValueError, OSError, TypeError): d = None
            GLib.idle_add(self.render, d)
        threading.Thread(target=work, daemon=True).start()

    def _btn(self, icon, tip, fn, destructive=False):
        b = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER, css_classes=["flat", "circular"] + (["destructive-action"] if destructive else []))
        b.connect("clicked", lambda *_: fn()); return b

    def _add(self, group, row):
        group.add(row); self._rows.append((group, row))

    def render(self, d):
        self._busy = False
        if not d: self.stack.set_visible_child_name("missing"); return False
        self.loaded = True
        for g, r in self._rows: g.remove(r)
        self._rows = []
        for p in d["ports"]:
            sub = " · ".join(x for x in (p.get("what") or p.get("cmd"), p.get("cwd") if not p.get("what") else "",
                                         "local only" if p["local"] else "open to the network") if x)
            row = Adw.ActionRow(title=GLib.markup_escape_text(f":{p['port']}  {p['name']}"), subtitle=GLib.markup_escape_text(sub), subtitle_lines=2)
            row.add_prefix(Gtk.Image(icon_name="network-transmit-receive-symbolic" if p["local"] else "network-wireless-symbolic",
                                     css_classes=["dim-label" if p["local"] else "warning"]))
            if not p.get("what"):
                row.add_suffix(self._btn("web-browser-symbolic", f"Open http://localhost:{p['port']}",
                                         lambda u=f"http://localhost:{p['port']}": self.launch(["xdg-open", u])))
            if not p.get("protected"):
                row.add_suffix(self._btn("process-stop-symbolic", f"Stop {p['name']}", lambda port=p["port"]: self.act(["stop-port", str(port)]), True))
            self._add(self.ports, row)
        if not d["ports"]: self._add(self.ports, Adw.ActionRow(title="Nothing listening", subtitle="Start a dev server and it shows up here"))
        cs = d.get("containers")
        if cs is None: self._add(self.docker, Adw.ActionRow(title="Docker isn't available", subtitle="Not running, or not open to your account (being in the docker group equals root)"))
        elif not cs: self._add(self.docker, Adw.ActionRow(title="No containers"))
        for proj, items in (d.get("stacks") or {}).items():
            if proj:
                state, label = stack_state(items)
                exp = Adw.ExpanderRow(title=GLib.markup_escape_text(proj), subtitle=GLib.markup_escape_text(f"{label} · {items[0].get('folder') or 'compose'}"))
                exp.add_prefix(Gtk.Image(icon_name="media-playback-start-symbolic" if state != "stopped" else "media-playback-stop-symbolic",
                                         css_classes=["success" if state == "running" else "warning" if state == "partial" else "dim-label"]))
                exp.add_suffix(self._btn("media-playback-stop-symbolic" if state != "stopped" else "media-playback-start-symbolic",
                                         ("Stop" if state != "stopped" else "Start") + " the whole project",
                                         lambda pr=proj, a=("stop" if state != "stopped" else "start"): self.act(["compose", a, pr])))
                for c in items: exp.add_row(self._container_row(c))
                self._add(self.docker, exp)
            else:
                for c in items: self._add(self.docker, self._container_row(c))
        self.stack.set_visible_child_name("main"); return False

    def _container_row(self, c):
        up = c["state"] == "running"
        sub = " · ".join(x for x in (c["image"], c["status"], c.get("ports")) if x)
        row = Adw.ActionRow(title=GLib.markup_escape_text(c.get("service") or c["name"]), subtitle=GLib.markup_escape_text(sub), subtitle_lines=2)
        row.add_suffix(self._btn("utilities-terminal-symbolic", "Logs", lambda n=c["name"]: self.launch(terminal_cmd(f"logs {n}", services_bin(), "logs", n))))
        row.add_suffix(self._btn("media-playback-stop-symbolic" if up else "media-playback-start-symbolic", "Stop" if up else "Start",
                                 lambda n=c["name"], a=("stop" if up else "start"): self.act(["docker", a, n])))
        return row

    def launch(self, argv):
        self.win.hide_panel(); subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def act(self, args):
        if tuple(args) not in RUNNING: self.win.toast("Working…")
        in_background(self.win, tuple(args), lambda: run_tool([services_bin(), *args], 180), lambda msg: (self.win.toast(msg or "That didn't work"), self.reload()))


# ───────────────────────── Agent tasks (the `tasks` tool) ─────────────────────────
def tasks_bin():
    import shutil
    return shutil.which("tasks") or (str(HOME / ".local/bin/tasks") if (HOME / ".local/bin/tasks").exists() else None)

TASK_LOOK = {"queued": ("content-loading-symbolic", "dim-label", "Queued"), "running": ("emblem-synchronizing-symbolic", "accent", "Working"),
             "review": ("emblem-default-symbolic", "success", "Ready to review"), "failed": ("dialog-error-symbolic", "error", "Failed"),
             "merged": ("object-select-symbolic", "dim-label", "Merged"), "discarded": ("user-trash-symbolic", "dim-label", "Discarded")}

class TasksPage(Gtk.Box):
    """Hand a coding task to Claude or Codex: it works on its own branch; you review the diff, then merge or discard."""
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win, self._rows, self._repos, self._busy = win, [], [], False
        rb = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat", "circular"], tooltip_text="Refresh")
        rb.connect("clicked", lambda *_: self.reload()); self.append(header("Agent tasks", rb))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("dialog-information-symbolic", "The task board isn't installed", "Run: bash scripts/install-panels.sh"), "missing")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        new = Adw.PreferencesGroup(title="New task", description="Runs on its own branch; your checkout isn't touched.")
        self.repo = Adw.ComboRow(title="Project"); self.agent = Adw.ComboRow(title="Agent", model=Gtk.StringList.new(["claude", "codex"]))
        self.prompt = Adw.EntryRow(title="What should it do?")
        self.prompt.connect("entry-activated", lambda *_: self.add())
        go = Gtk.Button(label="Start", css_classes=["pill", "suggested-action"], halign=Gtk.Align.END, margin_top=8)
        go.connect("clicked", lambda *_: self.add())
        for w in (self.repo, self.agent, self.prompt): new.add(w)
        box.append(new); box.append(go)
        self.active = Adw.PreferencesGroup(title="Tasks"); self.old = Adw.PreferencesGroup(title="Done")
        box.append(self.active); box.append(self.old)
        self.stack.add_named(scroller(box), "main")

    def on_show(self):
        if not tasks_bin(): self.stack.set_visible_child_name("missing"); return
        self.stack.set_visible_child_name("main"); self.reload()

    def reload(self):
        def work():
            try: ts = json.loads(subprocess.run([tasks_bin(), "ls", "--json"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout or "[]")
            except (subprocess.TimeoutExpired, ValueError, OSError): ts = []
            repos = (projects_json() or []) if not self._repos else None
            GLib.idle_add(self.render, ts, repos)
        threading.Thread(target=work, daemon=True).start()

    def render(self, ts, repos):
        if repos is not None:
            self._repos = [r["path"] for r in repos]
            self.repo.set_model(Gtk.StringList.new([r["name"] for r in repos] or ["(no projects found)"]))
        for g, r in self._rows: g.remove(r)
        self._rows = []
        for t in ts:
            icon, cls, label = TASK_LOOK.get(t["state"], TASK_LOOK["failed"])
            sub = " · ".join(x for x in (label, t["agent"], t["name"], t.get("stat") or t.get("error")) if x)
            row = Adw.ActionRow(title=GLib.markup_escape_text(t["task"][:80]), subtitle=GLib.markup_escape_text(sub), subtitle_lines=2,
                                tooltip_text=t.get("branch", ""))
            row.add_prefix(Gtk.Image(icon_name=icon, css_classes=[cls]))
            acts = {"running": [("utilities-terminal-symbolic", "Watch the agent's output", ["log", "-f"], True)],
                    "review": [("document-properties-symbolic", "See the changes", ["diff"], True),
                               ("system-search-symbolic", "Second opinion: another agent reviews it", ["review"], True),
                               ("object-select-symbolic", "Merge into " + t.get("base", "the branch"), ["merge"], False),
                               ("user-trash-symbolic", "Discard the branch", ["discard"], False)],
                    "failed": [("utilities-terminal-symbolic", "What happened", ["log"], True),
                               ("view-refresh-symbolic", "Try again", ["start"], False),
                               ("user-trash-symbolic", "Discard", ["discard"], False)],
                    "queued": [("media-playback-start-symbolic", "Start", ["start"], False),
                               ("user-trash-symbolic", "Discard", ["discard"], False)]}.get(t["state"], [])
            for ic, tip, args, term in acts:
                b = Gtk.Button(icon_name=ic, tooltip_text=tip, valign=Gtk.Align.CENTER, css_classes=["flat", "circular"])
                b.connect("clicked", lambda _b, a=args, i=t["id"], tm=term: self.act(a, i, tm)); row.add_suffix(b)
            g = self.old if t["state"] in ("merged", "discarded") else self.active
            g.add(row); self._rows.append((g, row))
        self.active.set_visible(any(g is self.active for g, _ in self._rows))
        self.old.set_visible(any(g is self.old for g, _ in self._rows))
        return False

    def add(self):
        text = self.prompt.get_text().strip(); i = self.repo.get_selected()
        if not text or i >= len(self._repos): self.win.toast("Pick a project and say what to do"); return
        agent = ["claude", "codex"][self.agent.get_selected()]
        self.prompt.set_text("")
        self.run([tasks_bin(), "add", self._repos[i], text, "--agent", agent, "--start"])

    def act(self, args, tid, term):
        if term:
            self.win.hide_panel()
            cmd = [tasks_bin(), args[0], tid, *args[1:]]
            line = " ".join(shlex.quote(c) for c in cmd) + ("" if "-f" in args else " | less -R")
            subprocess.Popen(terminal_cmd(f"task {tid}", "sh", "-c", line),
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif args[0] == "discard":
            dlg = Adw.AlertDialog(heading="Discard this task?", body="The agent's branch and its changes are deleted. This can't be undone.")
            dlg.add_response("cancel", "Keep"); dlg.add_response("ok", "Discard")
            dlg.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE); dlg.set_default_response("cancel"); dlg.set_close_response("cancel")
            dlg.connect("response", lambda _d, r: r == "ok" and self.run([tasks_bin(), "discard", tid])); self.win.ask(dlg)
        else: self.run([tasks_bin(), args[0], tid])

    def run(self, argv):
        in_background(self.win, tuple(argv), lambda: run_tool(argv, 120), lambda msg: (self.win.toast(msg or "That didn't work"), self.reload()))


# ───────────────────────── Control center ─────────────────────────
CC_LAYOUT = HOME / ".config/myos/control-center.json"          # {"tiles": [...], "shortcuts": [...]}: what shows, in order
# read-only queries, run together each time the page refreshes
CC_QUERIES = {
    "wifi": "nmcli radio wifi", "net": "nmcli -t -f NAME,TYPE con show --active",
    "bt": "bluetoothctl show", "bt_dev": "bluetoothctl devices Connected",
    "dnd": "swaync-client -D -sw", "count": "swaync-client -c -sw", "night": "pgrep -x wlsunset",
    "awake": f"{HS}/keep-awake.sh status", "tablet": f"{HS}/tablet-control.py status", "profile": f"{LB}/profile --json",
    "power": "powerprofilesctl get", "vol": "wpctl get-volume @DEFAULT_AUDIO_SINK@", "mic": "wpctl get-volume @DEFAULT_AUDIO_SOURCE@",
    "bright": "brightnessctl -m", "media": "playerctl metadata --format '{{status}}\t{{title}}\t{{artist}}'",
}
# key: (name, icon, page behind the arrow, command to switch it; {v} = on|off)
CC_TILES = {
    "wifi": ("Wi-Fi", "network-wireless-symbolic", "wifi", f"{HS}/cc-toggle.sh wifi {{v}}"),
    "bt": ("Bluetooth", "bluetooth-symbolic", "bluetooth", f"{HS}/cc-toggle.sh bt {{v}}"),
    "dnd": ("Do not disturb", "notifications-disabled-symbolic", None, f"{HS}/cc-toggle.sh dnd {{v}}"),
    "mic": ("Microphone", "audio-input-microphone-symbolic", None, f"{HS}/cc-toggle.sh mic {{v}}"),
    "night": ("Night light", "weather-clear-night-symbolic", None, f"{HS}/cc-toggle.sh night {{v}}"),
    "awake": ("Keep awake", "weather-clear-symbolic", None, f"{HS}/keep-awake.sh {{v}}"),
    "tablet": ("Pad control", "input-tablet-symbolic", None, f"{HS}/cc-toggle.sh tablet {{v}}"),
    "profile": ("Profile", "applications-science-symbolic", None, f"{LB}/profile menu"),
}
# key: (name, icon, "page:NAME" to open here, or a command)
CC_SHORTCUTS = {
    "screenshot": ("Screenshot", "camera-photo-symbolic", f"{HS}/screenshot.sh menu"),
    "record": ("Record", "media-record-symbolic", f"{HS}/record.sh toggle"),
    "clipboard": ("Clipboard", "edit-paste-symbolic", "page:clipboard"),
    "dictate": ("Dictate", "audio-input-microphone-symbolic", f"{LB}/ai-dictate toggle"),
    "assistant": ("Assistant", "chat-message-new-symbolic", f"{LB}/ai-chat"),
    "files": ("Find files", "system-search-symbolic", f"{LB}/ai-search"),
    "phone": ("Phone", "phone-symbolic", "page:phone"),
    "projects": ("Projects", "folder-symbolic", "page:projects"),
    "storage": ("Storage", "drive-harddisk-symbolic", "page:storage"),
    "security": ("Security", "security-high-symbolic", "page:security"),
    "hydration": ("Hydration", "weather-showers-symbolic", f"{LB}/myos-hydration panel"),
    "sound": ("Sound", "audio-volume-high-symbolic", "page:sound"),
    "system": ("System", "utilities-system-monitor-symbolic", "page:system"),
    "keys": ("Shortcuts", "input-keyboard-symbolic", f"{HS}/keyhelp.sh"),
    "talk": ("Talk", "audio-input-microphone-symbolic", f"{LB}/ai-chat --listen"),
    "ocr": ("Copy text", "insert-text-symbolic", f"{LB}/ai-ocr copy"),
    "color": ("Pick colour", "color-select-symbolic", "hyprpicker -a"),
    "tasks": ("Agent tasks", "system-run-symbolic", "page:tasks"),
    "services": ("Services", "network-server-symbolic", "page:services"),
    "remote": ("Remote", "network-workgroup-symbolic", "page:remote"),
    "calendar": ("Calendar", "x-office-calendar-symbolic", "page:calendar"),
}
CC_DEFAULT = {"tiles": list(CC_TILES), "shortcuts": [k for k in CC_SHORTCUTS if k not in ("sound", "system")][:12]}

def cc_layout(saved):
    """What shows, in order. Anything unknown, repeated or damaged in the saved file is ignored; a missing part = the default."""
    out = {}
    for part, known in (("tiles", CC_TILES), ("shortcuts", CC_SHORTCUTS)):
        keys = saved.get(part) if isinstance(saved, dict) else None
        out[part] = list(dict.fromkeys(k for k in keys if isinstance(k, str) and k in known)) if isinstance(keys, list) else list(CC_DEFAULT[part])
    return out

def cc_installed(cmd):
    import shutil
    return cmd.startswith("page:") or shutil.which(os.path.expanduser(cmd.split()[0])) is not None

def parse_volume(text):
    """wpctl get-volume → (percent, muted), None without a device."""
    w = text.split()
    try: return round(float(w[1]) * 100), "[MUTED]" in w
    except (IndexError, ValueError): return None

def cc_tiles_state(o):
    """Query output → {tile: (on, the line under its name)}."""
    wifi, bt = o["wifi"].strip() == "enabled", "Powered: yes" in o["bt"]
    ssid = next((l.rsplit(":", 1)[0].replace("\\:", ":") for l in o["net"].splitlines() if l.endswith(":802-11-wireless")), "")
    devs = [l.split(" ", 2)[2] for l in o["bt_dev"].splitlines() if l.startswith("Device ") and l.count(" ") >= 2]
    mic, n = parse_volume(o["mic"]), len(devs)
    try: prof = json.loads(o["profile"])
    except ValueError: prof = {}
    word = lambda on: "On" if on else "Off"
    dnd, night, awake, pad = o["dnd"].strip() == "true", bool(o["night"].strip()), o["awake"].strip() == "on", o["tablet"].strip() == "on"
    return {"wifi": (wifi, (ssid or "Not connected") if wifi else "Off"),
            "bt": (bt, (devs[0] if n == 1 else f"{n} devices" if n else "On") if bt else "Off"),
            "dnd": (dnd, word(dnd)), "night": (night, word(night)), "awake": (awake, word(awake)), "tablet": (pad, word(pad)),
            "mic": (bool(mic and not mic[1]), "No microphone" if not mic else "Muted" if mic[1] else "On"),
            "profile": (prof.get("name", "auto") != "auto", prof.get("label", "Automatic"))}

def cc_vitals():
    """[(value, name, worrying?, where a click goes)]"""
    import psutil
    mem, disk, bat = psutil.virtual_memory().percent, psutil.disk_usage(str(HOME)), psutil.sensors_battery()
    cpu = psutil.cpu_percent(interval=0.2)
    v = [(f"{cpu:.0f}%", "CPU", cpu >= 85, "system"), (f"{mem:.0f}%", "Memory", mem >= 90, "system"),
         (human_bytes(disk.free), "Free disk", disk.percent >= 92, "storage")]
    if bat: v.append((f"{bat.percent:.0f}%", "Charging" if bat.power_plugged else "Battery", bat.percent <= 25 and not bat.power_plugged, "battery"))
    return v

class CCTile(Gtk.Box):
    """Round icon + name + live detail. `more` adds an arrow that opens the page behind it."""
    def __init__(self, name, icon, on_click, more=None, toggles=True):
        super().__init__(css_classes=["cc-tile"], hexpand=True)
        box = Gtk.Box(spacing=9)
        box.append(Gtk.Image(icon_name=icon, css_classes=["cc-dot"], valign=Gtk.Align.CENTER))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        text.append(Gtk.Label(label=name, xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["cc-name"]))
        self.sub = Gtk.Label(label="…", xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, hexpand=True, css_classes=["cc-sub"])
        text.append(self.sub); box.append(text)
        self.btn = (Gtk.ToggleButton if toggles else Gtk.Button)(child=box, hexpand=True)
        self.btn.connect("clicked", on_click); self.append(self.btn)
        if more:
            b = Gtk.Button(icon_name="go-next-symbolic", css_classes=["cc-more"], tooltip_text=f"{name} details")
            b.connect("clicked", more); self.append(b)

    def set(self, on, sub, cls="on"):
        if isinstance(self.btn, Gtk.ToggleButton): self.btn.set_active(on)
        self.sub.set_text(sub); self.btn.set_tooltip_text(sub if len(sub) > 14 else None)
        (self.btn.add_css_class if on else self.btn.remove_css_class)(cls)

class ControlPage(LivePage):
    """Super+N: what needs you, switches with live state, sound, screen, power, music and your own shortcuts, on one page."""
    def __init__(self, win):
        super().__init__(win, "control"); self.sec = _secretary()
        self.layout_ = cc_layout(self._read())
        tools = Gtk.Box(spacing=2)
        self.edit = Gtk.ToggleButton(icon_name="document-edit-symbolic", css_classes=["flat", "circular"], tooltip_text="Choose what shows here")
        self.edit.connect("toggled", self._edit_mode); tools.append(self.edit)
        for icon, tip, cmd in (("preferences-system-symbolic", "Settings", f"{HS}/settings.sh"), ("system-lock-screen-symbolic", "Lock", f"{HS}/lock.sh"),
                               ("system-shutdown-symbolic", "Power menu", f"{HS}/power-menu.sh")):
            b = Gtk.Button(icon_name=icon, css_classes=["flat", "circular"], tooltip_text=tip)
            b.connect("clicked", lambda _b, c=cmd: self.launch(c)); tools.append(b)
        self.append(header("Control center", tools))
        self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        top = Gtk.Box(spacing=8, homogeneous=True)
        self.inbox = CCTile("Needs you", "mail-unread-symbolic", lambda *_: self.win.show_page("inbox", back="control"), toggles=False)
        self.notes = CCTile("Notifications", "preferences-system-notifications-symbolic", lambda *_: self.launch("swaync-client -op -sw"), toggles=False)
        top.append(self.inbox); top.append(self.notes); box.append(top)
        self.tiles = Gtk.Grid(row_spacing=8, column_spacing=8, column_homogeneous=True); box.append(self.tiles)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["cc-card"]); box.append(card)
        self.vol = self.slider("audio-volume-high-symbolic", "Volume", "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ {v}%",
                               on_icon=lambda *_: self.act(f"{HS}/cc-toggle.sh sound flip"))
        more = Gtk.Button(icon_name="go-next-symbolic", css_classes=["flat", "circular"], tooltip_text="Sound details: devices and apps")
        more.connect("clicked", lambda *_: self.win.show_page("sound", back="control")); self.vol.row.append(more)
        self.bright = self.slider("display-brightness-symbolic", "Brightness", "brightnessctl -q set {v}%", 2)
        self.bright.row.append(Gtk.Box(width_request=34))          # lines up with the arrow above
        card.append(self.vol.row); card.append(self.bright.row)
        box.append(self.power_modes())
        self.media = Gtk.Box(spacing=4, css_classes=["cc-card"], visible=False)
        self.song = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END, css_classes=["cc-name"]); self.media.append(self.song)
        for icon, tip, cmd in (("media-skip-backward-symbolic", "Previous", "previous"), ("media-playback-start-symbolic", "Play or pause", "play-pause"),
                               ("media-skip-forward-symbolic", "Next", "next")):
            b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b, c=cmd: self.act(f"playerctl {c}")); self.media.append(b)
            if cmd == "play-pause": self.play = b
        box.append(self.media)
        self.shorts = Gtk.Grid(row_spacing=2, column_spacing=2, column_homogeneous=True); box.append(self.shorts)
        self.vitals = Gtk.Box(spacing=2, homogeneous=True, css_classes=["cc-card"]); self._vital = []
        box.append(self.vitals)
        self.stack.add_named(scroller(box), "main")
        self.editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14); self.stack.add_named(scroller(self.editor), "edit")
        self._fill()

    # ── what shows ──
    def _read(self):
        try: return json.loads(CC_LAYOUT.read_text())
        except (OSError, ValueError): return None

    def _save(self):
        try: CC_LAYOUT.parent.mkdir(parents=True, exist_ok=True); CC_LAYOUT.write_text(json.dumps(self.layout_, indent=2) + "\n")
        except OSError as e: self.win.toast(f"Couldn't save the layout: {e.strerror}")
        self._fill(); self._fill_editor()

    def _available(self, part):
        return [k for k, v in (CC_TILES if part == "tiles" else CC_SHORTCUTS).items() if cc_installed(v[-1])]

    def _fill(self):
        for grid in (self.tiles, self.shorts): clear(grid)
        self.tile = {}
        have = self._available("tiles")
        for i, k in enumerate(k for k in self.layout_["tiles"] if k in have):
            name, icon, page, cmd = CC_TILES[k]
            click = (lambda _b, c=cmd: self.launch(c)) if k == "profile" else (lambda b, k=k, c=cmd: self.switch(k, b.get_active(), c))
            t = CCTile(name, icon, click, page and (lambda _b, p=page: self.win.show_page(p, back="control")), toggles=k != "profile")
            self.tile[k] = t; self.tiles.attach(t, i % 2, i // 2, 1, 1)
        have = self._available("shortcuts")
        for i, k in enumerate(k for k in self.layout_["shortcuts"] if k in have):
            name, icon, cmd = CC_SHORTCUTS[k]
            b = shortcut_button(name, icon, lambda _b, c=cmd: self.win.show_page(c[5:], back="control") if c.startswith("page:") else self.launch(c))
            self.shorts.attach(b, i % 4, i // 4, 1, 1)

    def _edit_mode(self, b):
        if b.get_active(): self._fill_editor()
        self.stack.set_visible_child_name("edit" if b.get_active() else "main")
        if not b.get_active(): self.reload()

    def _fill_editor(self):
        clear(self.editor)
        for part, title, known in (("tiles", "Switches", CC_TILES), ("shortcuts", "Shortcuts", CC_SHORTCUTS)):
            g, have, shown = Adw.PreferencesGroup(title=title), self._available(part), self.layout_[part]
            for k in [k for k in shown if k in have] + [k for k in have if k not in shown]:
                row = Adw.ActionRow(title=known[k][0]); row.add_prefix(Gtk.Image(icon_name=known[k][1]))
                if k in shown:
                    up = Gtk.Button(icon_name="go-up-symbolic", css_classes=["flat", "circular"], valign=Gtk.Align.CENTER, tooltip_text=f"Move {known[k][0]} up",
                                    sensitive=shown.index(k) > 0)
                    up.connect("clicked", lambda _b, p=part, k=k: self._move(p, k)); row.add_suffix(up)
                sw = Gtk.Switch(active=k in shown, valign=Gtk.Align.CENTER)
                sw.connect("notify::active", lambda s, _p, p=part, k=k: self._show(p, k, s.get_active())); row.add_suffix(sw); row.set_activatable_widget(sw)
                g.add(row)
            self.editor.append(g)
        reset = Gtk.Button(label="Back to the original layout", css_classes=["flat"])
        reset.connect("clicked", lambda *_: (setattr(self, "layout_", cc_layout(None)), GLib.idle_add(lambda: self._save() or False))); self.editor.append(reset)

    def _move(self, part, k):
        keys = self.layout_[part]; i = keys.index(k)
        if i: keys[i - 1], keys[i] = keys[i], keys[i - 1]
        GLib.idle_add(lambda: self._save() or False)          # after the click finishes: saving rebuilds the row that was clicked

    def _show(self, part, k, on):
        keys = self.layout_[part]
        if on and k not in keys: keys.append(k)
        elif not on and k in keys: keys.remove(k)
        GLib.idle_add(lambda: self._save() or False)

    def switch(self, key, on, cmd):
        self.tile[key].set(on, "Turning on…" if on else "Turning off…"); self.act(cmd.format(v="on" if on else "off"))

    def on_show(self):
        self.edit.set_active(False); super().on_show()
        if (t := self.tiles.get_first_child()): t.btn.grab_focus()

    def reload(self):
        if not self.edit.get_active(): super().reload()

    def read(self): return query(CC_QUERIES), cc_vitals(), self.sec.inbox() if self.sec else {}

    def render(self, data):
        o, vitals, box = data
        for k, (on, sub) in cc_tiles_state(o).items():
            if k in self.tile: self.tile[k].set(on, sub)
        waiting, news = len(box.get("needs", [])), len(box.get("done", [])) + len(box.get("messages", []))
        self.inbox.set(bool(waiting), f"{waiting} waiting on you" if waiting else f"{news} new" if news else "All clear", "alert")
        n = o["count"].strip(); n = int(n) if n.isdigit() else 0
        self.notes.set(n > 0, f"{n} unread" if n else "None")
        vol = parse_volume(o["vol"]); self.vol.row.set_visible(vol is not None)
        if vol:
            self.show_level(self.vol, *vol)
        b = o["bright"].strip().split(",")
        self.bright.row.set_visible(len(b) >= 4)
        if len(b) >= 4: self.bright.set_value(int(b[3].rstrip("%"))); self.bright.pct.set_text(b[3])
        self.set_power(o["power"])
        state, title, artist = (o["media"].strip("\n").split("\n")[0].split("\t") + ["", "", ""])[:3]
        self.media.set_visible(state in ("Playing", "Paused"))
        self.song.set_text(" · ".join(x for x in (title, artist) if x) or "Unknown track"); self.song.set_tooltip_text(self.song.get_text())
        self.play.set_icon_name("media-playback-pause-symbolic" if state == "Playing" else "media-playback-start-symbolic")
        if len(vitals) != len(self._vital):
            clear(self.vitals)
            self._vital = []
            for *_, to in vitals:
                btn = Gtk.Button(css_classes=["flat"]); v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); val, name = Gtk.Label(css_classes=["cc-vital"]), Gtk.Label(css_classes=["cc-sub"])
                v.append(val); v.append(name); btn.set_child(v); self.vitals.append(btn); self._vital.append((val, name))
                btn.connect("clicked", lambda _b, to=to: self.win.show_page(to, back="control"))
        for (val, name), (text, label, bad, _to) in zip(self._vital, vitals):
            val.set_text(text); name.set_text(label); (val.add_css_class if bad else val.remove_css_class)("warning")
        return False


# ───────────────────────── Sound (PipeWire) ─────────────────────────
def parse_audio(objs):
    """pw-dump → {"out": [...], "in": [...], "apps": [...]}; each {id, name, vol (as wpctl shows it), mute, default}. Outputs with
    nothing plugged in are left out."""
    info = {o["id"]: o.get("info") or {} for o in objs}
    default = {m.get("key"): (m.get("value") or {}).get("name") for o in objs for m in o.get("metadata") or [] if str(m.get("key", "")).startswith("default.audio.")}
    out = {"out": [], "in": [], "apps": []}
    for i, n in info.items():
        p = n.get("props") or {}; kind = {"Audio/Sink": "out", "Audio/Source": "in", "Stream/Output/Audio": "apps"}.get(p.get("media.class"))
        if not kind: continue
        v = next((x for x in (n.get("params") or {}).get("Props", []) if x.get("channelVolumes")), {})
        is_default = p.get("node.name") == default.get("default.audio.sink" if kind == "out" else "default.audio.source")
        if kind != "apps" and not is_default:
            routes = [r for r in ((info.get(p.get("device.id")) or {}).get("params") or {}).get("EnumRoute", []) if p.get("card.profile.device") in (r.get("devices") or [])]
            if routes and all(r.get("available") == "no" for r in routes): continue
        name = (p.get("application.name") or p.get("node.name")) if kind == "apps" else (p.get("node.nick") or p.get("node.description") or p.get("node.name"))
        if kind == "apps" and p.get("media.name") and p["media.name"] not in ("Playback", "playback", "audio-src", name): name += f" · {p['media.name']}"
        out[kind].append({"id": i, "name": name or "Unknown", "vol": round(100 * max(v.get("channelVolumes") or [0]) ** (1 / 3)), "mute": bool(v.get("mute")),
                          "default": kind != "apps" and is_default})
    return out

class SoundPage(LivePage):
    """Where sound goes and comes from, how loud, and a volume for each app that is playing."""
    EVERY = 2
    def __init__(self, win):
        super().__init__(win, "sound"); self._shape = None
        self.append(header("Sound")); self.stack = Gtk.Stack(vexpand=True); self.append(self.stack)
        self.stack.add_named(status("audio-volume-muted-symbolic", "No sound system", "PipeWire isn't answering."), "none")
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14); self.stack.add_named(scroller(self.box), "main")
        self.append(footer_button("Sound settings…", [os.path.expanduser(f"{HS}/settings.sh"), "sound"], win))

    def read(self):
        return parse_audio(json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout or "[]"))

    def render(self, a):
        if not (a["out"] or a["in"]): self.stack.set_visible_child_name("none"); return
        shape = [[(d["id"], d["name"], d["default"]) for d in a[k]] for k in ("out", "in", "apps")]
        if shape != self._shape: self._shape = shape; self._build(a)      # rebuild only when devices or apps change, so a drag isn't interrupted
        for k, devs in a.items():
            for d in devs:
                if d["id"] in self._levels:
                    mic = k == "in"
                    self.show_level(self._levels[d["id"]], d["vol"], d["mute"], *(("audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic") if mic else ()))
        self.stack.set_visible_child_name("main")

    def _build(self, a):
        clear(self.box); self._levels = {}
        for k, title, none in (("out", "Output", "No speakers or headphones"), ("in", "Microphone", "No microphone")):
            g = Adw.PreferencesGroup(title=title); self.box.append(g); first = None
            if not a[k]: g.add(Adw.ActionRow(title=none))
            for d in a[k]:
                row = Adw.ActionRow(title=GLib.markup_escape_text(d["name"]))
                if len(a[k]) == 1: g.add(row); continue                   # nothing to choose between
                c = Gtk.CheckButton(active=d["default"], valign=Gtk.Align.CENTER, tooltip_text=f"Use {d['name']}")
                if first: c.set_group(first)
                first = first or c
                c.connect("toggled", lambda b, i=d["id"]: b.get_active() and self.act(f"wpctl set-default {i}"))
                row.add_prefix(c); row.set_activatable_widget(c); g.add(row)
            if (cur := next((d for d in a[k] if d["default"]), None)): self.box.append(self._level(cur, title))
        g = Gtk.Label(label="Apps playing" if a["apps"] else "No app is playing sound", xalign=0, css_classes=["heading"]); self.box.append(g)
        for d in a["apps"]:
            card = self._level(d, d["name"]); card.prepend(Gtk.Label(label=d["name"], xalign=0, margin_start=8, ellipsize=Pango.EllipsizeMode.END, css_classes=["cc-name"])); self.box.append(card)

    def _level(self, d, name):
        i = d["id"]; s = self.slider("audio-volume-high-symbolic", f"{name} volume", f"wpctl set-volume -l 1.0 {i} {{v}}%", on_icon=lambda *_: self.act(f"wpctl set-mute {i} toggle"))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["cc-card"]); card.append(s.row); self._levels[i] = s; return card


# ───────────────────────── System: what's using the laptop ─────────────────────────
def _adapt():
    import importlib.util
    for p in (HOME / ".local/share/local-ai/system-adapt.py", Path(__file__).resolve().parents[1] / "ai/system-adapt.py"):
        if p.exists():
            spec = importlib.util.spec_from_file_location("system_adapt", p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
    return None

def gpu_state(pci=Path("/sys/bus/pci/devices")):
    """(percent or None, text) for the NVIDIA GPU, None without one. Never wakes a sleeping GPU: that alone costs battery."""
    for d in pci.glob("*"):
        try:
            if (d / "vendor").read_text().strip() != "0x10de" or not (d / "class").read_text().startswith("0x03"): continue
            if (d / "power/runtime_status").read_text().strip() != "active": return None, "Asleep, saving power"
        except OSError: continue
        try:
            use, temp, used, total = (float(x) for x in subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4).stdout.split(","))
            return use, f"{use:.0f}% · {temp:.0f}° · {used / 1024:.1f} of {total / 1024:.0f} GB"
        except (OSError, ValueError, subprocess.TimeoutExpired): return None, "On, but not answering"
    return None

def fan_state(root=Path("/sys/class/hwmon")):
    """{"rpm": [...], "full", "switch": the firmware has the switch, "can": you may use it}; None without fan sensors. HP laptops first."""
    best = None
    for d in root.glob("hwmon*"):
        try:
            rpm = [int(f.read_text()) for f in sorted(d.glob("fan*_input"))]; hp = (d / "name").read_text().strip() == "hp"; sw = d / "pwm1_enable"
            if rpm and (hp or not best): best = {"rpm": rpm, "full": hp and sw.exists() and sw.read_text().strip() == "0", "switch": hp and sw.exists(), "can": hp and os.access(sw, os.W_OK)}
            if rpm and hp: break
        except (OSError, ValueError): continue
    return best

class SystemPage(LivePage):
    """CPU, memory, GPU and disk now, and the apps using the most, each with a Close button."""
    def __init__(self, win):
        super().__init__(win, "system"); self.adapt, self._rows, self._apps = _adapt(), [], None
        self.append(header("System"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14); self.append(scroller(box)); self.meters = {}
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["cc-card"]); box.append(card)
        for name in ("Processor", "Memory", "Graphics", "Disk"):
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, margin_top=4, margin_bottom=4); top = Gtk.Box()
            top.append(Gtk.Label(label=name, xalign=0, hexpand=True, css_classes=["cc-name"])); text = Gtk.Label(label="…", css_classes=["cc-pct"]); top.append(text)
            bar = Gtk.ProgressBar(css_classes=["meter"]); v.append(top); v.append(bar); card.append(v); self.meters[name] = (v, text, bar)
        self.fans = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["cc-card"], visible=False); box.append(self.fans)
        top = Gtk.Box(); top.append(Gtk.Label(label="Fans", xalign=0, hexpand=True, css_classes=["cc-name"])); self.rpm = Gtk.Label(css_classes=["cc-pct"]); top.append(self.rpm); self.fans.append(top)
        self.fan_modes = Gtk.Box(css_classes=["linked", "cc-power"], homogeneous=True); self.fans.append(self.fan_modes); self.fan_btn = {}
        for mode, name in (("auto", "Automatic"), ("full", "Full speed")):
            b = self.fan_btn[mode] = Gtk.ToggleButton(label=name); b.connect("clicked", lambda _b, m=mode: self.act(f"{HS}/fans.sh {m}")); self.fan_modes.append(b)
        self.fan_setup = Gtk.Button(label="Set up switching (copies a command)", css_classes=["flat"], visible=False, tooltip_text="Run it once in a terminal; then choose automatic or full speed here")
        self.fan_setup.connect("clicked", lambda *_: (self.get_clipboard().set("bash ~/KadaOS/scripts/phase19-fans.sh"), self.win.toast("Copied: paste it in a terminal"))); self.fans.append(self.fan_setup)
        self.group = Adw.PreferencesGroup(title="Using the most memory"); box.append(self.group)
        self.append(footer_button("Every process…", ["kitty", "--class", "kitty-scratch", "-e", "btop"], win))

    def read(self):
        import psutil
        cpu, m, sw, d = psutil.cpu_percent(interval=0.4), psutil.virtual_memory(), psutil.swap_memory(), psutil.disk_usage(str(HOME))
        temp = max((t.current for ts in psutil.sensors_temperatures().values() for t in ts if t.current), default=0)
        gb = lambda n: f"{n / 2**30:.1f}"
        meters = {"Processor": (cpu, f"{cpu:.0f}%" + (f" · {temp:.0f}°" if temp else ""), cpu >= 85 or temp >= 88),
                  "Memory": (m.percent, f"{gb(m.total - m.available)} of {gb(m.total)} GB" + (f" · swap {gb(sw.used)}" if sw.used > 2**28 else ""), m.percent >= 85),
                  "Graphics": None, "Disk": (d.percent, f"{human_bytes(d.free)} free of {human_bytes(d.total)}", d.percent >= 92)}
        if (g := gpu_state()): meters["Graphics"] = (g[0] or 0, g[1], False)
        return meters, fan_state(), [a for a in self.adapt.biggest_apps() if a[2] > 50e6][:7] if hasattr(self.adapt, "biggest_apps") else []

    def render(self, data):
        meters, fans, apps = data
        self.fans.set_visible(bool(fans))
        if fans:
            self.rpm.set_text(" · ".join(f"{r:,} rpm" if r else "stopped" for r in fans["rpm"]))
            for m, b in self.fan_btn.items(): b.set_active((m == "full") == fans["full"])
            self.fan_modes.set_visible(fans["can"]); self.fan_setup.set_visible(fans["switch"] and not fans["can"])
        for name, v in meters.items():
            row, text, bar = self.meters[name]; row.set_visible(v is not None)
            if v: text.set_text(v[1]); bar.set_fraction(min(1, v[0] / 100)); (bar.add_css_class if v[2] else bar.remove_css_class)("high")
        if [a[0] for a in apps] != self._apps:
            self._apps = [a[0] for a in apps]
            for r in self._rows: self.group.remove(r)
            self._rows = []
            for unit, name, _ in apps:
                row = Adw.ActionRow(title=GLib.markup_escape_text(name[:1].upper() + name[1:])); row.size = Gtk.Label(css_classes=["cc-pct"]); row.add_suffix(row.size)
                b = Gtk.Button(label="Close", valign=Gtk.Align.CENTER, css_classes=["flat"]); b.connect("clicked", lambda _b, u=unit, n=name: self.close_app(u, n))
                row.add_suffix(b); self.group.add(row); self._rows.append(row)
        for row, (_, _, size) in zip(self._rows, apps): row.size.set_text(human_bytes(size))
        self.group.set_visible(bool(apps))

    def close_app(self, unit, name):
        d = Adw.AlertDialog(heading=f"Close {name}?", body="Everything running in it stops. Save your work there first.")
        d.add_response("cancel", "Cancel"); d.add_response("ok", "Close it"); d.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel"); d.set_close_response("cancel")
        d.connect("response", lambda _d, r: r == "ok" and self.act(["systemctl", "--user", "stop", "--", unit], 100)); self.win.ask(d)


# ───────────────────────── Assistant and agents ─────────────────────────
AI_TOOLS = (("Open chat", "chat-message-new-symbolic", f"{LB}/ai-chat"), ("Talk", "audio-input-microphone-symbolic", f"{LB}/ai-chat --listen"),
            ("Dictate", "input-keyboard-symbolic", f"{LB}/ai-dictate toggle"), ("Find files", "system-search-symbolic", f"{LB}/ai-search"),
            ("Selection", "edit-select-all-symbolic", f"{LB}/ai-menu"), ("Copy text", "insert-text-symbolic", f"{LB}/ai-ocr copy"),
            ("Ask screen", "camera-photo-symbolic", f"{LB}/ai-ocr ask"), ("New agent", "utilities-terminal-symbolic", f"{LB}/agent-menu"))
AGENT_LOOK = {"needs": ("dialog-question-symbolic", "warning", "Needs you"), "working": ("system-run-symbolic", "accent", "Working"),
              "done": ("object-select-symbolic", "success", "Finished"), "seen": ("utilities-terminal-symbolic", "dim-label", "Idle")}

def ai_state(text, wanted):
    """(state, line) from Ollama's /api/ps: off, asleep or loaded."""
    try: models = json.loads(text)["models"]
    except (ValueError, KeyError, TypeError): return "off", "The local AI server isn't running"
    if not models: return "asleep", f"{wanted or 'The model'} is asleep · wakes in a few seconds when you ask"
    return "loaded", " · ".join(f"{m['name']}, {m.get('size_vram', 0) / 2**30:.1f} GB on the GPU" for m in models)

class AssistantPage(LivePage):
    """Ask, the AI tools in one place, the model's state, and every coding agent with a jump to its window."""
    def __init__(self, win):
        super().__init__(win, "assistant"); self.sec, self.state = _secretary(), None
        self.append(header("Assistant"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); self.append(scroller(box))
        self.ask = Gtk.Entry(placeholder_text="Ask anything, or say what to do", margin_top=2, secondary_icon_name="go-next-symbolic", secondary_icon_tooltip_text="Ask")
        self.ask.connect("activate", self._ask); self.ask.connect("icon-press", self._ask); box.append(self.ask)
        grid = Gtk.Grid(row_spacing=2, column_spacing=2, column_homogeneous=True); box.append(grid)
        for i, (name, icon, cmd) in enumerate(t for t in AI_TOOLS if cc_installed(t[2])):
            grid.attach(shortcut_button(name, icon, lambda _b, c=cmd: self.launch(c)), i % 4, i // 4, 1, 1)
        g = Adw.PreferencesGroup(title="Local model", description="Private and free: it runs on this laptop."); box.append(g)
        self.model = Adw.ActionRow(title="…", subtitle_lines=2); self.btn = Gtk.Button(valign=Gtk.Align.CENTER, visible=False)
        self.btn.connect("clicked", self._model); self.model.add_suffix(self.btn); g.add(self.model)
        self.agents = Adw.PreferencesGroup(title="Coding agents"); box.append(self.agents); self._rows, self._shown = [], None

    def on_show(self): super().on_show(); self.ask.grab_focus()

    def _ask(self, *_):
        q = self.ask.get_text().strip()
        if q: self.ask.set_text(""); self.launch(f"{LB}/ai-chat --ask {shlex.quote(q)}")

    def read(self):
        try: wanted = json.loads((HOME / ".config/local-ai/config.json").read_text()).get("model", "")
        except (OSError, ValueError): wanted = ""
        return ai_state(query({"ps": "curl -s --max-time 2 127.0.0.1:11434/api/ps"})["ps"], wanted), self.sec.agents() if self.sec else {}

    def render(self, data):
        (self.state, line), agents = data
        self.model.set_title({"off": "Off", "asleep": "Ready", "loaded": "Awake"}[self.state]); self.model.set_subtitle(GLib.markup_escape_text(line))
        self.btn.set_label({"off": "Start", "asleep": "", "loaded": "Free the GPU"}[self.state]); self.btn.set_visible(self.state != "asleep")
        es = sorted(agents.values(), key=lambda e: (list(AGENT_LOOK).index(e.get("state")) if e.get("state") in AGENT_LOOK else 9, -e.get("since", 0)))[:8]
        shown = [(e.get("agent"), e.get("proj"), e.get("state"), e.get("summary"), int((time.time() - e.get("since", 0)) // 60)) for e in es]
        if shown == self._shown: return
        self._shown = shown
        for r in self._rows: self.agents.remove(r)
        self._rows = []
        for e in es:
            icon, cls, word = AGENT_LOOK.get(e.get("state"), AGENT_LOOK["seen"])
            row = Adw.ActionRow(title=GLib.markup_escape_text(f"{str(e.get('agent', 'agent')).title()} · {e.get('proj', '')}"), title_lines=1, subtitle_lines=2,
                                subtitle=GLib.markup_escape_text(" · ".join(x for x in (word, ago(e.get("since", 0)), (e.get("summary") or "")[:90]) if x)))
            row.add_prefix(Gtk.Image(icon_name=icon, css_classes=[cls]))
            if e.get("address"):
                row.add_suffix(Gtk.Image(icon_name="go-next-symbolic")); row.set_activatable(True)
                row.connect("activated", lambda _r, a=e["address"]: (self.win.hide_panel(), subprocess.Popen(["hyprctl", "dispatch", "focuswindow", f"address:{a}"], stdout=subprocess.DEVNULL)))
            self._rows.append(row); self.agents.add(row)
        if not es: row = Adw.ActionRow(title="No agents running", subtitle="Start Claude, Codex or another with New agent"); self._rows.append(row); self.agents.add(row)

    def _model(self, *_):
        self.act("systemctl --user start ollama-local" if self.state == "off" else f"{LB}/ai-status unload")


class Panel(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Quick Settings", default_width=W, default_height=H, resizable=False,
                         css_classes=["panel"])
        self.page = None; self.shown_at = 0
        self.toasts = Adw.ToastOverlay(); self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        # each page is built the first time it's opened (then kept for instant reopen): no NM / BlueZ / clipboard work
        # for pages you never use
        self.pages, self.page_types = {}, {"control": ControlPage, "sound": SoundPage, "system": SystemPage, "assistant": AssistantPage, "wifi": WifiPage, "bluetooth": BluetoothPage, "clipboard": ClipboardPage,
                                           "calendar": CalendarPage, "inbox": InboxPage, "remote": RemotePage,
                                           "phone": PhonePage, "storage": StoragePage,
                                           "security": SecurityPage, "battery": BatteryPage,
                                           "projects": ProjectsPage, "services": ServicesPage, "tasks": TasksPage}
        self.back_to = None                                    # set when a page was opened from the control center
        self.back_bar = Gtk.Button(css_classes=["flat"], halign=Gtk.Align.START, margin_start=10, margin_top=8, visible=False)
        self.back_bar.set_child(Adw.ButtonContent(icon_name="go-previous-symbolic", label="Control center"))
        self.back_bar.connect("clicked", lambda *_: self.show_page(self.back_to))
        self.stack.set_vexpand(True); outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); outer.append(self.back_bar); outer.append(self.stack)
        self.toasts.set_child(outer); self.set_content(self.toasts)
        key = Gtk.EventControllerKey(); key.connect("key-pressed", lambda _c, k, *_: k == Gdk.KEY_Escape and (self.escape() or True))
        self.add_controller(key)
        self.connect("notify::is-active", self._focus)
        self.connect("close-request", lambda *_: (self.hide_panel(), True)[1])

    def _focus(self, *_):
        if os.environ.get("MYOS_PANEL_NOHIDE"):
            return
        if not self.is_active() and self.is_visible() and time.time() - self.shown_at > 0.4 and not self.get_visible_dialog():
            self.hide_panel()

    def show_page(self, name, back=None):
        if self.is_visible() and self.page == name: self.hide_panel(); return
        if name not in self.pages:
            self.pages[name] = self.page_types[name](self); self.stack.add_named(self.pages[name], name)
        self.back_to = back; self.back_bar.set_visible(bool(back))
        self.page = name; self.stack.set_visible_child_name(name); self.shown_at = time.time()
        room = min((m.get_geometry().height for m in Gdk.Display.get_default().get_monitors()), default=900) - 60   # under the bar
        self.set_default_size(W, min(816, room) if name == "control" or back else min(700, room) if name in ("sound", "system", "assistant", "battery") else room if name == "calendar" else 640 if name in ("inbox", "remote", "phone", "storage", "security", "battery", "projects", "services", "tasks") else H)
        self.present(); self.pages[name].on_show()
        GLib.timeout_add(60, self._place)

    def _place(self):
        def work():
            mon = next((m for m in json.loads(subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True, timeout=3).stdout or "[]") if m["focused"]), None)
            if not mon: return
            x, y = panel_origin(mon, W)
            subprocess.run(["hyprctl", "dispatch", "movewindowpixel", f"exact {x} {y},class:^(org\\.myos\\.Panel)$"], capture_output=True, timeout=3)
        in_background(self, None, work); return False

    def escape(self):
        rp = self.pages.get("remote")       # inside Remote's sub-views (find / add / setup) Esc steps back first
        if self.page == "remote" and rp and rp.back.get_visible(): rp.step_back()
        elif self.page == "control" and self.pages["control"].edit.get_active(): self.pages["control"].edit.set_active(False)
        elif self.back_to: self.show_page(self.back_to)
        else: self.hide_panel()

    def hide_panel(self): self.set_visible(False)

    def ask(self, dlg):
        """Show a question inside the panel. GTK puts it in a separate window when this one has a fixed size, and that window ends up
        behind the panel, which is pinned and keeps the keyboard: it looks frozen. So: resizable just while GTK decides."""
        self.set_resizable(True); dlg.present(self); self.set_resizable(False)

    def pick_files(self, title, then):
        """Choose files (a separate window, so the panel steps aside), come back, then(paths)."""
        page, back = self.page, self.back_to; self.hide_panel()
        dlg = Gtk.FileDialog(title=title)
        def done(d, res):
            try: files = [f.get_path() for f in d.open_multiple_finish(res) if f.get_path()]
            except GLib.Error: files = []
            if not self.is_visible(): self.show_page(page, back)
            if files: then(files)
        dlg.open_multiple(None, None, done)
    def toast(self, msg): self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(msg), timeout=4))

PAGES = ("control", "sound", "system", "assistant", "wifi", "bluetooth", "clipboard", "calendar", "inbox", "remote", "phone", "storage", "security", "battery", "projects", "services", "tasks")

class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.myos.Panel", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        # "show" action: the myos-panel wrapper calls it over D-Bus, so reopening skips Python startup entirely
        act = Gio.SimpleAction.new("show", GLib.VariantType.new("s"))
        act.connect("activate", lambda _a, v: self.open(v.get_string())); self.add_action(act)
    def do_command_line(self, cmd):
        args = cmd.get_arguments()[1:]; page = args[0] if args else "wifi"
        if page not in PAGES: cmd.printerr_literal(f"unknown page: {page}\n"); return 2
        self.open(page); return 0
    def open(self, page):
        if page not in PAGES: return
        if not self.win:
            prov = Gtk.CssProvider(); prov.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
            self.win = Panel(self); self.hold()   # stay resident for instant reopen
        self.win.show_page(page)

if __name__ == "__main__":
    import gpu; sys.exit(gpu.integrated(App()).run(sys.argv))
