"""KadaOS Space, a native tracking and receive workspace."""
from datetime import timedelta
from pathlib import Path
import os
import re
import subprocess
import threading
from urllib.parse import urlencode

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import space_core as core

CSS = """
.space-workbench {
    background: #17171a;
    --accent-bg-color: #5b9cff;
    --accent-fg-color: #0e0e10;
    --accent-color: #86b6ff;
}
.space-tools { padding: 8px 12px; background: #1e1e22; border-bottom: 1px solid alpha(@window_fg_color, 0.10); }
.space-content { padding: 18px 20px 24px; }
.space-data { font-family: 'Adwaita Mono', monospace; }
.space-plot { background: #1e1e22; border-radius: 12px; }
.space-note { color: #b5b5bf; }
"""
VERTICAL = Gtk.Orientation.VERTICAL
RAD = 0.017453292519943295


def action(label, callback, style=None):
    button = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
    if style:
        button.add_css_class(style)
    button.connect("clicked", callback)
    return button


def text(label="", *styles):
    return Gtk.Label(label=label, xalign=0, wrap=True, css_classes=list(styles))


def flow(*children):
    box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, row_spacing=6, column_spacing=6,
                      homogeneous=False, min_children_per_line=1, max_children_per_line=7)
    for child in children:
        box.append(child)
    return box


def heading(value):
    return text(value, "title-3")


def wipe(box):
    while child := box.get_first_child():
        box.remove(child)


def stamp(value, pattern="%a %d %b · %H:%M:%S"):
    return value.astimezone().strftime(pattern)


def row(title, subtitle=None):
    item = Adw.ActionRow(title=title, use_markup=False)
    if subtitle:
        item.set_subtitle(subtitle)
    return item


def group():
    return Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])


class SpaceWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Space", default_width=880, default_height=780,
                         css_classes=["space-workbench"])
        self.site = core.station()
        self.target_path = core.CONFIG / "targets.json"
        saved = core.read_json(self.target_path)
        self.ids = tuple(core.catalog_id(item) for item in saved) if saved else self.mission_ids()
        self.pass_rows = []
        self.selected = None
        self.radio_pass = None
        self.decoder_ids = None
        self.custom_decoders = {}
        self.radio_busy = False
        self.demo = False
        self.running = set()
        self.overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        self.overlay.set_child(toolbar)
        self.set_content(self.overlay)
        self.stack = Adw.ViewStack()
        bar = Adw.HeaderBar()
        bar.set_title_widget(Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE))
        toolbar.add_top_bar(bar)
        toolbar.set_content(self.stack)
        self.stack.add_titled_with_icon(self.track_page(), "track", "Track & Observe", "find-location-symbolic")
        self.stack.add_titled_with_icon(self.radio_page(), "radio", "Receive & Decode", "network-wireless-symbolic")
        settings = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text="Station settings")
        settings.connect("clicked", self.edit_station)
        bar.pack_end(settings)
        self.load_passes()
        self.refresh_devices()

    def toast(self, message):
        self.overlay.add_toast(Adw.Toast(title=GLib.markup_escape_text(str(message)), timeout=5))

    def work(self, name, task, finish, fail=None):
        if name in self.running:
            return
        self.running.add(name)

        def done(result, error):
            self.running.discard(name)
            if error is None:
                finish(result)
            elif fail:
                fail(error)
            else:
                self.toast(error)
            return GLib.SOURCE_REMOVE

        def run():
            try:
                result = task()
            except Exception as error:
                GLib.idle_add(done, None, str(error))
            else:
                GLib.idle_add(done, result, None)

        threading.Thread(target=run, daemon=True).start()

    def page(self):
        view = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        body = Gtk.Box(orientation=VERTICAL, spacing=14, css_classes=["space-content"])
        view.set_child(Adw.Clamp(maximum_size=920, child=body))
        return view, body

    def launch(self, name):
        executable = core.tools().get(name)
        if not executable:
            self.toast(f"{name} is available from the Space installer.")
            return
        if name == "Gpredict":
            import space_gpredict

            def update():
                try:
                    return space_gpredict.install(refresh=False)
                except ValueError:
                    return None

            self.work("gpredict", update, lambda _: self.start_app(executable),
                      lambda _: self.start_app(executable))
            return
        self.start_app(executable)

    def start_app(self, executable):
        try:
            subprocess.Popen([executable], start_new_session=True)
        except OSError as error:
            self.toast(error)

    def app_button(self, name):
        button = action(name, lambda *_: self.launch(name))
        button.set_sensitive(bool(core.tools().get(name)))
        if not button.get_sensitive():
            button.set_tooltip_text(f"Install {name} with the Space package installer")
        return button

    def uri(self, uri):
        try:
            Gio.AppInfo.launch_default_for_uri(uri)
        except GLib.Error as error:
            self.toast(error.message)

    def track_page(self):
        view, body = self.page()
        self.site_text = text("", "space-note")
        body.append(self.site_text)
        self.track_status = text("Looking up orbital elements…", "space-note")
        body.append(self.track_status)
        self.refresh = action("Refresh passes", lambda *_: self.load_passes())
        self.demo_btn = action("Historical demo", lambda *_: self.load_passes(demo=not self.demo))
        body.append(flow(self.refresh, self.demo_btn, self.app_button("Gpredict"),
                         self.app_button("Stellarium")))
        missions = core.missions()
        body.append(flow(*(action(item.name, lambda *_, n=item.norad: self.open_mission(n)) for item in missions),
                         *(action(f"{item.name} page", lambda *_, u=item.url: self.uri(u), "flat") for item in missions if item.url)))
        identity = Gtk.Box(spacing=8)
        self.custom = Gtk.Entry(placeholder_text="NORAD catalog ID", input_purpose=Gtk.InputPurpose.DIGITS, max_length=9)
        self.custom.connect("activate", self.lookup)
        identity.append(self.custom)
        identity.append(action("Track", self.lookup))
        identity.append(action("All missions", self.restore_targets, "flat"))
        body.append(identity)
        self.detail = Gtk.Box(orientation=VERTICAL, spacing=8)
        body.append(self.detail)
        body.append(heading("Passes"))
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["boxed-list"])
        self.list.connect("row-selected", self.select_pass)
        body.append(self.list)
        return view

    @staticmethod
    def mission_ids():
        return tuple(item.norad for item in core.missions())

    def open_mission(self, number):
        try:
            self.store_targets((number,))
        except OSError as error:
            self.toast(error)

    def lookup(self, *_):
        try:
            number = core.catalog_id(self.custom.get_text())
            self.store_targets((number,))
        except (ValueError, OSError) as error:
            self.toast(error)

    def restore_targets(self, *_):
        try:
            self.store_targets(self.mission_ids())
        except OSError as error:
            self.toast(error)

    def store_targets(self, ids):
        if "passes" in self.running:
            self.toast("Wait for the current pass lookup to finish.")
            return
        core.write_json(self.target_path, ids)
        self.ids = ids
        self.load_passes()

    def load_passes(self, demo=False):
        if "passes" in self.running:
            return
        self.demo = demo
        self.refresh.set_sensitive(False)
        self.demo_btn.set_sensitive(False)
        self.demo_btn.set_label("Back to live passes" if demo else "Historical demo")
        site, ids = self.site, self.ids
        shown_site = core.Station() if demo else site
        self.site_text.set_text(f"{shown_site.name}  ·  Minimum elevation {shown_site.horizon:g}°")
        self.track_status.set_text("Calculating passes…" if demo else "Checking orbital elements…")
        self.work("passes", lambda: core.predictions(site, ids, demo=demo), self.show_passes,
                  lambda error: self.show_passes(([], error)))

    def show_passes(self, result):
        self.refresh.set_sensitive(True)
        self.demo_btn.set_sensitive(True)
        previous = self.selected.record() if self.selected else None
        self.pass_rows, message = result
        self.pass_rows = self.pass_rows[:24]
        self.track_status.set_text(message)
        wipe(self.list)
        for item in self.pass_rows:
            label = f"{item.name}   ·   {item.elevation:.0f}° peak"
            quality = "  ·  Stale elements" if item.stale else ""
            self.list.append(row(label, f"{stamp(item.start)} local  ·  NORAD {item.catalog}{quality}"))
        if self.pass_rows:
            index = next((i for i, item in enumerate(self.pass_rows) if item.record() == previous), 0)
            self.list.select_row(self.list.get_row_at_index(index))
        else:
            self.selected = None
            wipe(self.detail)
            self.detail.append(heading("No passes to show"))
            self.detail.append(text("Try a lower minimum elevation or open the historical demo.", "space-note"))

    def select_pass(self, _list, selected):
        if selected is None:
            return
        item = self.pass_rows[selected.get_index()]
        self.selected = item
        wipe(self.detail)
        self.detail.append(heading(item.name))
        self.detail.append(text(f"NORAD {item.catalog}  ·  {item.source}  ·  Epoch {item.epoch:%d %b %Y %H:%M} UTC"
                                + ("  ·  Stale" if item.stale else ""), "space-note"))
        plot = Gtk.DrawingArea(content_height=168, css_classes=["space-plot"],
                               tooltip_text="Polar sky track. North is up; the center is overhead.")
        plot.set_draw_func(lambda _plot, cr, w, h: self.plot(cr, w, h, item.track))
        self.detail.append(plot)
        timezone = item.start.astimezone().tzname()
        self.detail.append(text(f"AOS  {stamp(item.start, '%H:%M:%S')} {timezone}  /  {item.start:%H:%M:%S} UTC\n"
                                f"Peak {stamp(item.peak, '%H:%M:%S')} {timezone}  /  {item.peak:%H:%M:%S} UTC  ·  {item.elevation:.1f}°\n"
                                f"LOS  {stamp(item.end, '%H:%M:%S')} {timezone}  /  {item.end:%H:%M:%S} UTC",
                                "space-data"))
        radio = action("Use pass in radio", lambda *_: self.to_radio(item), "suggested-action")
        radio.set_sensitive(not item.demo and not self.radio_busy)
        reminder = action("Remind me 5 min before", lambda *_: self.reminder(item))
        reminder.set_sensitive(not item.demo and not item.stale and item.start > core.now() + timedelta(minutes=5))
        self.detail.append(flow(radio, reminder))

    @staticmethod
    def plot(cr, width, height, track):
        from math import cos, pi, sin

        cx, cy, radius = width / 2, height / 2, min(width / 2 - 26, height / 2 - 18)
        cr.set_line_width(1)
        cr.set_source_rgb(0.30, 0.30, 0.34)
        for scale in (1, 2 / 3, 1 / 3):
            cr.arc(cx, cy, radius * scale, 0, 2 * pi)
            cr.stroke()
        cr.set_source_rgb(0.76, 0.76, 0.81)
        cr.set_font_size(11)
        for label, x, y in (("N", cx, cy - radius - 7), ("S", cx, cy + radius + 13),
                            ("W", cx - radius - 13, cy + 4), ("E", cx + radius + 13, cy + 4)):
            width_label = cr.text_extents(label)[4]
            cr.move_to(x - width_label / 2, y)
            cr.show_text(label)
        cr.set_source_rgb(0.53, 0.71, 1)
        cr.set_line_width(2.4)
        coords = [(cx + radius * (1 - alt / 90) * sin(az * RAD),
                   cy - radius * (1 - alt / 90) * cos(az * RAD)) for alt, az in track]
        if coords:
            cr.move_to(*coords[0])
            for point in coords[1:]:
                cr.line_to(*point)
            cr.stroke()
            for i, point in enumerate((coords[0], coords[-1])):
                cr.arc(*point, 3 if i == 0 else 2, 0, 2 * pi)
                cr.fill()

    def edit_station(self, *_):
        site = self.site
        dialog = Adw.AlertDialog(heading="Observing station", body="Coordinates are stored on this PC.")
        fields = Adw.PreferencesGroup()
        specs = (("name", "Station name"), ("latitude", "Latitude °"), ("longitude", "Longitude °"),
                 ("altitude", "Altitude m"), ("horizon", "Minimum elevation °"))
        entries = {}
        for attr, label in specs:
            entry = Adw.EntryRow(title=label, text=str(getattr(site, attr)))
            entries[attr] = entry
            fields.add(entry)
        dialog.set_extra_child(fields)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("save", "Save station")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def save(_dialog, response):
            if response != "save":
                return
            try:
                values = {key: entry.get_text().strip() for key, entry in entries.items()}
                candidate = core.Station(values.pop("name"), **{k: float(v) for k, v in values.items()})
                core.save_station(candidate)
                self.site = candidate
                import space_gpredict
                if (space_gpredict.GPREDICT / space_gpredict.MODULE).exists():
                    space_gpredict.sync_station(candidate)
                if "passes" in self.running:
                    GLib.timeout_add(200, self.reload_when_ready)
                else:
                    self.load_passes()
            except (ValueError, OSError) as error:
                self.toast(error)

        dialog.connect("response", save)
        dialog.present(self)

    def reload_when_ready(self):
        if "passes" in self.running:
            return GLib.SOURCE_CONTINUE
        self.load_passes()
        return GLib.SOURCE_REMOVE

    def reminder(self, item):
        due = item.start - timedelta(minutes=5)
        if due <= core.now() or item.demo or item.stale:
            self.toast("Choose a fresh pass that starts in over five minutes.")
            return
        name = f"kada-space-{item.catalog}-{int(item.start.timestamp())}"
        when = due.strftime("%Y-%m-%d %H:%M:%S UTC")

        def schedule():
            result = subprocess.run(["systemd-run", "--user", "--quiet", f"--unit={name}", f"--on-calendar={when}",
                                     "--timer-property=AccuracySec=1s", "notify-send", "-a", "Space", "--",
                                     f"{item.name} in 5 minutes", f"AOS {stamp(item.start)} · Peak {item.elevation:.0f}°"],
                                    capture_output=True, text=True, timeout=8)
            if result.returncode:
                raise ValueError(result.stderr.strip() or "Could not schedule reminder.")
            return due

        self.work("reminder", schedule, lambda at: self.toast(f"Reminder set for {stamp(at)}"))

    def radio_page(self):
        view, body = self.page()
        body.append(heading("Recording session"))
        self.session_text = text("Use a pass from Track & Observe, or enter a catalog ID.", "space-note")
        body.append(self.session_text)
        self.target = Gtk.Entry(placeholder_text="NORAD catalog ID", input_purpose=Gtk.InputPurpose.DIGITS, max_length=9)
        self.target.connect("changed", self.target_changed)
        body.append(self.target)
        body.append(flow(action("Find downlinks", self.references),
                         action("Check decoder", self.check_decoder),
                         action("Use local SatYAML…", self.choose_decoder),
                         action("Clear linked pass", self.clear_pass, "flat")))
        self.decoder_text = text("", "space-note")
        self.decoder_text.set_visible(False)
        body.append(self.decoder_text)
        self.references_box = Gtk.Box(orientation=VERTICAL, spacing=5)
        body.append(self.references_box)
        body.append(heading("Decode a recording"))
        body.append(text("Open a WAV or SigMF recording. Decoded frames and the log are saved to the session folder.",
                         "space-note"))
        self.sample_button = action("Decode AO-73 sample", self.sample, "suggested-action")
        self.wav_button = action("Choose recording…", self.choose_recording)
        self.sample_button.set_sensitive(bool(core.tools()["gr-satellites"]))
        self.wav_button.set_sensitive(bool(core.tools()["gr-satellites"]))
        body.append(flow(self.sample_button, self.wav_button, self.app_button("GNU Radio Companion"),
                         self.app_button("SatDump")))
        body.append(heading("Capture with RTL-SDR"))
        self.device_status = text("", "space-note")
        body.append(self.device_status)
        self.device = Gtk.SpinButton.new_with_range(0, 0, 1)
        self.frequency = Gtk.SpinButton.new_with_range(24, 1766, 0.001)
        self.frequency.set_digits(6)
        self.frequency.set_value(145.960)
        self.duration = Gtk.SpinButton.new_with_range(1, 900, 1)
        self.duration.set_value(60)
        self.duration.connect("value-changed", self.estimate)
        capture_fields = group()
        for label, widget in (("Receiver index", self.device), ("Center frequency (MHz)", self.frequency),
                              ("Duration (seconds)", self.duration)):
            setting = row(label)
            setting.add_suffix(widget)
            widget.set_valign(Gtk.Align.CENTER)
            capture_fields.append(setting)
        body.append(capture_fields)
        self.size = text("", "space-note")
        body.append(self.size)
        self.estimate()
        self.capture_button = action("Start capture", self.record)
        body.append(flow(self.capture_button, action("Check receiver", self.refresh_devices),
                         action("Recording folder…", self.choose_folder)))
        self.job_status = text("", "space-note")
        body.append(self.job_status)
        self.result_button = action("Open session folder", self.open_result)
        self.result_button.set_visible(False)
        self.last_result = None
        self.last_capture = None
        body.append(self.result_button)
        self.decode_capture = action("Decode captured I/Q", self.decode_last_capture)
        self.decode_capture.set_visible(False)
        body.append(self.decode_capture)
        return view

    def target_changed(self, field):
        wipe(self.references_box)
        self.show_decoder()
        if self.radio_pass and field.get_text() != str(self.radio_pass.catalog):
            self.clear_pass()

    def clear_pass(self, *_):
        self.radio_pass = None
        self.session_text.set_text("Use a pass from Track & Observe, or enter a catalog ID.")

    def to_radio(self, item):
        self.target.set_text(str(item.catalog))
        self.radio_pass = item
        self.session_text.set_text(f"{item.name}  ·  AOS {stamp(item.start)} local  ·  {item.elevation:.0f}° peak")
        downlink = next((m.downlink_mhz for m in core.missions() if m.norad == item.catalog), None)
        if downlink:
            self.frequency.set_value(downlink)
        self.stack.set_visible_child_name("radio")
        self.references()

    def target_id(self):
        try:
            return core.catalog_id(self.target.get_text())
        except ValueError as error:
            self.toast(error)
            return None

    def references(self, *_):
        number = self.target_id()
        if not number or "references" in self.running:
            return
        wipe(self.references_box)
        self.references_box.append(text("Looking up SatNOGS downlinks…", "space-note"))

        def show(rows, error=None):
            if self.target.get_text() != str(number):
                return
            wipe(self.references_box)
            if rows:
                listbox = group()
                for entry in rows[:8]:
                    low = entry["downlink_low"]
                    high = entry.get("downlink_high") or low
                    center = (high + low) / 2
                    mode = entry.get("mode") or "Mode unspecified"
                    band = f"{low / 1e6:.6f}" if low == high else f"{low / 1e6:.6f}–{high / 1e6:.6f}"
                    channel = row(entry.get("description") or "Downlink", f"{band} MHz  ·  {mode}")
                    select = action("Tune", lambda _b, hz=center: self.frequency.set_value(hz / 1e6))
                    select.set_sensitive(24e6 <= center <= 1766e6)
                    channel.add_suffix(select)
                    listbox.append(channel)
                self.references_box.append(listbox)
            else:
                self.references_box.append(text(error or "SatNOGS lists no active downlinks.", "space-note"))
            sat_id = next((entry.get("sat_id") for entry in rows if entry.get("sat_id")), "")
            url = ("https://db.satnogs.org/satellite/" + sat_id + "/" if re.fullmatch(r"[A-Z0-9-]+", sat_id)
                   else "https://db.satnogs.org/")
            network = "https://network.satnogs.org/observations/?" + urlencode({"norad": number})
            self.references_box.append(flow(action("SatNOGS DB", lambda *_: self.uri(url), "flat"),
                                            action("Public observations", lambda *_: self.uri(network), "flat")))

        self.work("references", lambda: core.radio_reference(number), show, lambda error: show([], error))

    def check_decoder(self, *_):
        number = self.target_id()
        if not number:
            return
        if number in self.custom_decoders:
            self.toast(f"Using {self.custom_decoders[number].name} for NORAD {number}.")
            return

        def result(ids):
            self.decoder_ids = ids
            if not core.tools()["gr-satellites"]:
                self.toast("Install gr-satellites to check decoder coverage.")
            else:
                self.toast(f"gr-satellites {'supports' if number in ids else 'has no bundled decoder for'} NORAD {number}.")

        if self.decoder_ids is not None:
            result(self.decoder_ids)
        else:
            self.work("decoder list", core.decoder_ids, result)

    def show_decoder(self):
        value = self.target.get_text()
        path = self.custom_decoders.get(int(value)) if value.isascii() and value.isdecimal() else None
        self.decoder_text.set_visible(path is not None)
        self.decoder_text.set_text(f"Selected decoder · {path.name}" if path else "")

    def choose_decoder(self, *_):
        number = self.target_id()
        if not number:
            return
        dialog = Gtk.FileDialog(title="Choose a local SatYAML decoder")

        def chosen(source, result):
            try:
                path = source.open_finish(result).get_path()
                if path and Path(path).suffix == ".yml":
                    self.custom_decoders[number] = Path(path)
                    self.show_decoder()
                elif path:
                    self.toast("Choose a SatYAML file ending in .yml.")
            except GLib.Error:
                pass

        dialog.open(self, None, chosen)

    def refresh_devices(self, *_):
        count = core.rtl_count()
        self.device.set_range(0, max(0, (count or 1) - 1))
        capture_installed = bool(core.tools()["RTL-SDR capture"])
        label = ("Install RTL-SDR utilities for direct capture." if not capture_installed
                 else "Plug in an RTL-SDR receiver, then check again." if count == 0
                 else f"{count} RTL-SDR receiver{'s' if count != 1 else ''} detected." if count is not None
                 else "Receiver discovery unavailable. Check USB access if capture fails.")
        self.device_status.set_text(label)
        self.capture_button.set_sensitive(capture_installed and count != 0 and not self.radio_busy)

    def estimate(self, *_):
        mb = self.duration.get_value_as_int() * 4.096
        self.size.set_text(f"Estimated size {mb:,.0f} MB  ·  2.048 MS/s  ·  Fixed center frequency")

    def set_job(self, running, message):
        self.radio_busy = running
        supported = bool(core.tools()["gr-satellites"])
        self.sample_button.set_sensitive(supported and not running)
        self.wav_button.set_sensitive(supported and not running)
        self.decode_capture.set_sensitive(supported and not running)
        self.job_status.set_text(message)
        self.refresh_devices()
        if self.selected:
            self.select_pass(self.list, self.list.get_selected_row())

    def radio_task(self, message, task, success):
        if self.radio_busy:
            self.toast("A recording job is already running.")
            return
        self.set_job(True, message)
        app = self.get_application()
        app.hold()
        self.result_button.set_visible(False)

        def failed(error):
            try:
                self.set_job(False, error)
            finally:
                app.release()

        def finished(result):
            try:
                success(result)
            finally:
                app.release()

        self.work("radio job", task, finished, failed)

    def completed(self, folder, status):
        self.last_result = folder
        self.result_button.set_visible(True)
        self.set_job(False, status)
        self.toast(status)

    def sample(self, *_):
        self.decode(core.ASSETS / "ao73.wav", 39444, sample=True)

    def decode(self, path, number, sample=False, pass_data=None):
        def success(result):
            folder, frames = result
            message = (f"Saved {frames} decoded frame{'s' if frames != 1 else ''}."
                       if frames else "Decoder finished with zero frames. Check tuning, mode, and input format.")
            self.completed(folder, message)

        decoder = None if sample else self.custom_decoders.get(number)
        self.radio_task("Decoding recording…",
                        lambda: core.decode(path, number, pass_data=pass_data, sample=sample, satyaml=decoder), success)

    def choose_recording(self, *_):
        number = self.target_id()
        if not number:
            return
        pass_data = self.radio_pass.record() if self.radio_pass else None
        dialog = Gtk.FileDialog(title="Choose a WAV or SigMF recording")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        supported = Gtk.FileFilter(name="WAV and SigMF recordings")
        supported.add_pattern("*.wav")
        supported.add_pattern("*.WAV")
        supported.add_pattern("*.sigmf-meta")
        filters.append(supported)
        dialog.set_filters(filters)

        def chosen(source, result):
            try:
                path = source.open_finish(result).get_path()
                if path:
                    self.decode(Path(path), number, pass_data=pass_data)
            except GLib.Error:
                pass

        dialog.open(self, None, chosen)

    def choose_folder(self, *_):
        dialog = Gtk.FileDialog(title="Choose the recording folder",
                                initial_folder=Gio.File.new_for_path(str(core.recording_root())))

        def chosen(source, result):
            try:
                path = source.select_folder_finish(result).get_path()
                if path:
                    core.set_recording_root(path)
                    self.toast(f"Recording folder set to {path}")
            except GLib.Error:
                pass
            except (ValueError, OSError) as error:
                self.toast(error)

        dialog.select_folder(self, None, chosen)

    def record(self, *_):
        number = self.target_id()
        if not number:
            return
        frequency = round(self.frequency.get_value() * 1_000_000)
        seconds = self.duration.get_value_as_int()
        device = self.device.get_value_as_int()
        pass_data = self.radio_pass.record() if self.radio_pass else None
        def saved(folder):
            self.last_capture = folder / "capture.sigmf-meta", number, pass_data
            self.decode_capture.set_visible(True)
            self.completed(folder, "I/Q and SigMF metadata saved.")

        self.radio_task(f"Capturing {seconds} seconds of I/Q…",
                        lambda: core.capture(number, frequency, seconds, device, pass_data=pass_data), saved)

    def decode_last_capture(self, *_):
        if self.last_capture:
            path, number, pass_data = self.last_capture
            self.decode(path, number, pass_data=pass_data)

    def open_result(self, *_):
        if self.last_result:
            self.uri(self.last_result.as_uri())


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.myos.Space", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None

    def do_command_line(self, command):
        _, page = command.get_arguments()
        self.activate()
        self.window.stack.set_visible_child_name(page)
        return 0

    def do_activate(self):
        if self.window is None:
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            css = Gtk.CssProvider()
            css.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.window = SpaceWindow(self)
            self.window.connect("close-request", self.close_window)
        self.window.present()

    def close_window(self, window):
        if window.radio_busy:
            window.hide()
            return True
        self.window = None
        return False
