#!/usr/bin/env python3
"""OMEN Keyboard Lighting: GTK4/libadwaita front end for the omen-rgb-keyboard driver.

Talks only to /sys/devices/platform/omen-rgb-keyboard/rgb_zones. Writing there
needs membership of the 'input' group (set up by the driver's udev rules).
"""
import json
import os
import re
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

APP_ID = "io.github.vu3raz.OmenRgbGui"
SYSFS = "/sys/devices/platform/omen-rgb-keyboard/rgb_zones"
CONF_DIR = os.path.join(GLib.get_user_config_dir(), "omen-rgb-gui")
PRESET_FILE = os.path.join(CONF_DIR, "presets.json")
CAL_FILE = os.path.join(CONF_DIR, "calibration.json")    # white-balance gains
STATE_FILE = os.path.join(CONF_DIR, "colours.json")      # colours as picked, before gains

MODES = ["static", "breathing", "rainbow", "wave", "pulse", "chase", "sparkle",
         "candle", "aurora", "disco", "gradient", "spectrum"]
MODE_LABELS = ["Static", "Breathing", "Rainbow", "Wave", "Pulse", "Chase",
               "Sparkle", "Candle", "Aurora", "Disco", "Gradient", "Spectrum"]
# Effects that ignore the zone colours and use their own palette.
OWN_COLOURS = {"rainbow", "candle", "aurora", "disco", "spectrum", "gradient"}

# zone index -> name, as HP's 4-zone firmware lays them out (right .. WASD).
ZONES = [("zone00", "Right"), ("zone01", "Middle"), ("zone02", "Left"), ("zone03", "WASD")]

BUILTIN_PRESETS = {
    "OMEN factory": ["0f84fa", "710ffa", "f9350f", "faac0f"],
    "OMEN red": ["ff0000"] * 4,
    "White": ["ffffff"] * 4,
    "Ocean": ["00ffd0", "00a0ff", "0040ff", "ffffff"],
    "Sunset": ["ffd000", "ff7a00", "ff2a00", "ff0060"],
    "Matrix": ["00ff40"] * 4,
    "Cyber": ["ff00ff", "8000ff", "00ffff", "ff00ff"],
}


# ---------------------------------------------------------------- sysfs ----

def sysfs_read(name):
    try:
        with open(os.path.join(SYSFS, name)) as f:
            return f.read().strip()
    except OSError:
        return None


def sysfs_write(name, value):
    """Return None on success, else an error string."""
    try:
        with open(os.path.join(SYSFS, name), "w") as f:
            f.write(f"{value}\n")
        return None
    except PermissionError:
        return "Permission denied: log out and back in so the 'input' group applies"
    except OSError as e:
        return f"{name}: {e.strerror or e}"


def hex_to_rgba(h):
    c = Gdk.RGBA()
    c.parse("#" + h.lstrip("#"))
    return c


def rgba_to_hex(c):
    return "%02x%02x%02x" % (round(c.red * 255), round(c.green * 255), round(c.blue * 255))


# ------------------------------------------------------- white balance ----
# The driver sends colours to the firmware as-is, and the keyboard's blue LEDs
# are brighter than its red ones, so ffffff looks cold. Each channel is scaled
# by a gain (percent, at most 100) before it is written; what the user picked
# is kept in STATE_FILE so the buttons keep showing it.

HEX6 = re.compile(r"(?<![0-9A-Fa-f])#?([0-9A-Fa-f]{6})(?![0-9A-Fa-f])")


def apply_gains(h, gains):
    """'rrggbb' -> 'rrggbb' with each channel scaled by gains[i] percent."""
    h = h.lstrip("#")
    try:
        vals = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return h
    return "%02x%02x%02x" % tuple(min(255, round(v * g / 100)) for v, g in zip(vals, gains))


def gains_in_text(txt, gains):
    """Apply the gains to every rrggbb in a gradient_config string."""
    return HEX6.sub(lambda m: apply_gains(m.group(1), gains).upper(), txt)


def _same(a, b):
    return (a or "").replace("#", "").replace(" ", "").lower() == \
           (b or "").replace("#", "").replace(" ", "").lower()


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    os.makedirs(CONF_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def load_gains():
    g = load_json(CAL_FILE, {})
    try:
        return [max(1, min(100, int(g.get(k, 100)))) for k in ("red", "green", "blue")]
    except (AttributeError, TypeError, ValueError):
        return [100, 100, 100]


# ------------------------------------------------------------- presets ----

def load_user_presets():
    try:
        with open(PRESET_FILE) as f:
            data = json.load(f)
        return {k: v for k, v in data.items()
                if isinstance(v, list) and len(v) == 4 and all(isinstance(x, str) for x in v)}
    except (OSError, ValueError):
        return {}


def save_user_presets(presets):
    os.makedirs(CONF_DIR, exist_ok=True)
    tmp = PRESET_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(presets, f, indent=2)
    os.replace(tmp, PRESET_FILE)


# ------------------------------------------------------- keyboard view ----

# Simplified 15" OMEN layout: rows of (width in key units, legend).
# Zone by position: left block = 2, W/A/S/D = 3, middle = 1, right = 0.
def _row(widths, labels):
    return list(zip(widths, labels))


KB_ROWS = [
    _row([1] * 15, ["Esc", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12", "Ins", "Del"]),
    _row([1] * 13 + [2], ["`", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "=", "Bksp"]),
    _row([1.5] + [1] * 12 + [1.5], ["Tab", "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "[", "]", "\\"]),
    _row([1.75] + [1] * 11 + [2.25], ["Caps", "A", "S", "D", "F", "G", "H", "J", "K", "L", ";", "'", "Enter"]),
    _row([2.25] + [1] * 10 + [2.75], ["Shift", "Z", "X", "C", "V", "B", "N", "M", ",", ".", "/", "Shift"]),
    _row([1.25, 1, 1.25, 1.25, 5, 1.25, 1, 1, 1, 1], ["Ctrl", "Fn", "Win", "Alt", "", "Alt", "Ctrl", "◀", "▼▲", "▶"]),
]
KB_UNITS = 15.0
WASD = {"W", "A", "S", "D"}


def zone_for(label, x_mid):
    if label in WASD:
        return 3
    frac = x_mid / KB_UNITS
    if frac < 0.34:
        return 2
    if frac < 0.67:
        return 1
    return 0


def _mix(a, b, f):
    """Blend two (r,g,b) 0..1 tuples; f=0 -> a, f=1 -> b. Returns #rrggbb."""
    return "#%02x%02x%02x" % tuple(round(255 * (x + (y - x) * f)) for x, y in zip(a, b))


class Style:
    """One app-wide CSS provider, regenerated when colours change (no cairo needed)."""

    BASE = """
    .kbd { background: #161619; border-radius: 14px; padding: 10px; }
    .key { border-radius: 5px; margin: 2px; min-height: 30px; font-size: 10px;
           font-weight: bold; transition: background 150ms, color 150ms; }
    .flash { background: #ffffff; color: #000000; }
    .chip { min-width: 16px; min-height: 16px; border-radius: 8px; }
    .effect-note { color: alpha(currentColor, 0.7); font-size: 11px; }
    """

    def __init__(self):
        self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.zone_css = ""
        self.chips = set()

    def set_zones(self, colours, brightness, lit):
        s = (0.15 + 0.85 * brightness / 100.0) if (lit and brightness > 0) else 0.0
        cap = (0.17, 0.17, 0.19)
        out = []
        for z, h in enumerate(colours):
            c = hex_to_rgba(h)
            rgb = (c.red, c.green, c.blue)
            bg = _mix(cap, rgb, 0.28 * s)
            fg = _mix((0.12, 0.12, 0.12), rgb, s)
            out.append(f".z{z} {{ background: {bg}; color: {fg}; }}")
        self.zone_css = "\n".join(out)
        self._load()

    def chip_class(self, h):
        h = h.lstrip("#").lower()
        if h not in self.chips:
            self.chips.add(h)
            self._load()
        return f"chip-{h}"

    def _load(self):
        chips = "\n".join(f".chip-{h} {{ background: #{h}; }}" for h in self.chips)
        # .flash must come after the zone rules to win
        self.provider.load_from_string(self.BASE + self.zone_css + chips +
                                       "\n.key.flash { background: #ffffff; color: #000000; }")


class KeyboardView(Gtk.Box):
    def __init__(self, style, on_zone_clicked):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.style = style
        self.colours = ["000000"] * 4
        self.brightness = 100
        self.lit = True
        self.mode = "static"
        grid = Gtk.Grid(column_homogeneous=True, hexpand=True)
        grid.add_css_class("kbd")
        self.keys = {0: [], 1: [], 2: [], 3: []}
        for r, row in enumerate(KB_ROWS):
            col = 0
            for w, label in row:
                span = int(round(w * 4))
                z = zone_for(label, col / 4 + w / 2)
                k = Gtk.Label(label=label)
                k.add_css_class("key")
                k.add_css_class(f"z{z}")
                click = Gtk.GestureClick()
                click.connect("pressed", lambda *_a, zz=z: on_zone_clicked(zz))
                k.add_controller(click)
                grid.attach(k, col, r, span, 1)
                self.keys[z].append(k)
                col += span
        self.append(grid)
        self.note = Gtk.Label(xalign=1)
        self.note.add_css_class("effect-note")
        self.append(self.note)

    def update(self, colours=None, brightness=None, lit=None, mode=None):
        if colours is not None:
            self.colours = colours
        if brightness is not None:
            self.brightness = brightness
        if lit is not None:
            self.lit = lit
        if mode is not None:
            self.mode = mode
        self.style.set_zones(self.colours, self.brightness, self.lit)
        note = ""
        if self.mode != "static":
            note = f"effect: {self.mode}"
            if self.mode in OWN_COLOURS:
                note += " (uses its own colours)"
        self.note.set_label(note)

    def flash(self, zone):
        for k in self.keys[zone]:
            k.add_css_class("flash")

        def clear():
            for k in self.keys[zone]:
                k.remove_css_class("flash")
            return False
        GLib.timeout_add(900, clear)


# --------------------------------------------------------------- window ----

class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="OMEN Keyboard Lighting")
        self.set_default_size(820, 860)
        self._updating = False
        self._pending = {}
        self.user_presets = load_user_presets()
        self.gains = load_gains()
        st = load_json(STATE_FILE, {})
        self.picked = st.get("zones") if isinstance(st, dict) else None
        if not (isinstance(self.picked, list) and len(self.picked) == 4):
            self.picked = None
        self.picked_gradient = st.get("gradient", "") if isinstance(st, dict) else ""
        self._white_test = None     # mode to restore while "Show white" is on

        self.toasts = Adw.ToastOverlay()
        tv = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.power = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Keyboard lighting on/off")
        self.power.connect("notify::active", self._on_power)
        header.pack_start(self.power)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Re-read from the driver")
        refresh.connect("clicked", lambda *_: self.load_state())
        header.pack_end(refresh)
        tv.add_top_bar(header)

        page = Adw.PreferencesPage()
        self.banner = Adw.Banner()
        tv.add_top_bar(self.banner)

        # preview
        g = Adw.PreferencesGroup(title="Keyboard",
                                 description="Click a key to flash its zone; colours below.")
        self.style = Style()
        self.kb = KeyboardView(self.style, self._identify_zone)
        frame = Gtk.Box(margin_top=4, margin_bottom=4)
        frame.append(self.kb)
        g.add(frame)
        page.add(g)

        # zones
        g = Adw.PreferencesGroup(title="Zone colours")
        self.zone_buttons = []
        for i, (attr, name) in enumerate(ZONES):
            row = Adw.ActionRow(title=name, subtitle=attr)
            btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False),
                                        valign=Gtk.Align.CENTER)
            btn.connect("notify::rgba", self._on_zone_colour, i)
            ident = Gtk.Button(icon_name="find-location-symbolic", valign=Gtk.Align.CENTER,
                               tooltip_text="Flash this zone white on the keyboard")
            ident.add_css_class("flat")
            ident.connect("clicked", lambda _b, z=i: self._identify_zone(z))
            row.add_suffix(ident)
            row.add_suffix(btn)
            g.add(row)
            self.zone_buttons.append(btn)
        all_row = Adw.ActionRow(title="All zones", subtitle="Set every zone to one colour")
        self.all_button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False),
                                                valign=Gtk.Align.CENTER)
        self.all_button.connect("notify::rgba", self._on_all_colour)
        all_row.add_suffix(self.all_button)
        g.add(all_row)
        page.add(g)

        # brightness + effect
        g = Adw.PreferencesGroup(title="Brightness and effect")
        row = Adw.ActionRow(title="Brightness")
        self.bright = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.bright.set_hexpand(True)
        self.bright.set_size_request(320, -1)
        self.bright.set_draw_value(True)
        self.bright.set_value_pos(Gtk.PositionType.RIGHT)
        self.bright.connect("value-changed", self._on_brightness)
        row.add_suffix(self.bright)
        g.add(row)

        self.mode_row = Adw.ComboRow(title="Effect", model=Gtk.StringList.new(MODE_LABELS))
        self.mode_row.connect("notify::selected", self._on_mode)
        g.add(self.mode_row)

        row = Adw.ActionRow(title="Effect speed", subtitle="1 slow – 10 fast")
        self.speed = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 10, 1)
        self.speed.set_size_request(320, -1)
        self.speed.set_draw_value(True)
        self.speed.set_value_pos(Gtk.PositionType.RIGHT)
        self.speed.connect("value-changed", self._on_speed)
        row.add_suffix(self.speed)
        g.add(row)
        self.speed_row = row

        self.grad_row = Adw.EntryRow(title="Gradient (zones:colours;…)  e.g. 0,1,2:FF0000,00FF00,0000FF;3:800080,FFA500",
                                     show_apply_button=True)
        self.grad_row.connect("apply", self._on_gradient)
        g.add(self.grad_row)

        self.lock_row = Adw.SwitchRow(
            title="Stop GNOME dimming the keyboard",
            subtitle="Ignore idle dimming from the desktop (brightness_lock)")
        self.lock_row.connect("notify::active", self._on_lock)
        g.add(self.lock_row)
        page.add(g)

        # white balance
        g = Adw.PreferencesGroup(
            title="White balance",
            description="Scales each colour channel before it is sent, so white looks white. "
                        "Turn on “Show white”, lower blue first (often 70–80 %), then green. "
                        "Effects with their own palette are not corrected.")
        test = Gtk.ToggleButton(label="Show white", valign=Gtk.Align.CENTER,
                                tooltip_text="Light the whole keyboard white (static) while adjusting")
        test.add_css_class("flat")
        test.connect("toggled", self._on_white_test)
        reset = Gtk.Button(label="Reset", valign=Gtk.Align.CENTER)
        reset.add_css_class("flat")
        reset.connect("clicked", self._on_gain_reset)
        hb = Gtk.Box(spacing=6)
        hb.append(test)
        hb.append(reset)
        g.set_header_suffix(hb)
        self.white_test_btn = test
        self.gain_scales = []
        for i, name in enumerate(("Red", "Green", "Blue")):
            row = Adw.ActionRow(title=name)
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 20, 100, 1)
            sc.set_size_request(320, -1)
            sc.set_draw_value(True)
            sc.set_value_pos(Gtk.PositionType.RIGHT)
            sc.set_format_value_func(lambda _s, v: f"{int(v)} %")
            sc.set_value(max(20, self.gains[i]))
            sc.connect("value-changed", self._on_gain, i)
            row.add_suffix(sc)
            g.add(row)
            self.gain_scales.append(sc)
        page.add(g)

        # presets
        self.preset_group = Adw.PreferencesGroup(title="Presets")
        save = Gtk.Button(label="Save current…", valign=Gtk.Align.CENTER)
        save.add_css_class("flat")
        save.connect("clicked", self._on_save_preset)
        self.preset_group.set_header_suffix(save)
        page.add(self.preset_group)
        self._preset_rows = []
        self._build_presets()

        tv.set_content(page)
        self.toasts.set_child(tv)
        self.set_content(self.toasts)
        self.connect("close-request", self._on_close)
        self.load_state()

    def _on_close(self, *_a):
        # don't leave the keyboard lit white if the window closes mid-test
        if self.white_test_btn.get_active():
            self.white_test_btn.set_active(False)
        return False

    # ------------------------------------------------------------ state --
    def load_state(self):
        if self._white_test is not None:
            self.white_test_btn.set_active(False)   # restore before re-reading
        if not os.path.isdir(SYSFS):
            self.banner.set_title("Driver not loaded: omen-rgb-keyboard is missing "
                                  "(sudo modprobe omen_rgb_keyboard)")
            self.banner.set_revealed(True)
            return
        if not os.access(os.path.join(SYSFS, "all"), os.W_OK):
            self.banner.set_title("Read-only: log out and back in so the 'input' group applies")
            self.banner.set_revealed(True)
        else:
            self.banner.set_revealed(False)
        self._updating = True
        try:
            raw = [(sysfs_read(a) or "#000000").lstrip("#").lower() for a, _ in ZONES]
            # show what was picked, unless something else has changed the keyboard since
            cols = [p if self.picked and _same(apply_gains(p, self.gains), r) else r
                    for p, r in zip(self.picked or raw, raw)]
            for b, c in zip(self.zone_buttons, cols):
                b.set_rgba(hex_to_rgba(c))
            self.all_button.set_rgba(hex_to_rgba(cols[0]))
            br = int(sysfs_read("brightness") or 100)
            self.bright.set_value(br)
            lit = (sysfs_read("lighting") or "1") == "1"
            self.power.set_active(lit)
            mode = sysfs_read("animation_mode") or "static"
            if mode in MODES:
                self.mode_row.set_selected(MODES.index(mode))
            self.speed.set_value(int(sysfs_read("animation_speed") or 5))
            graw = sysfs_read("gradient_config") or ""
            if self.picked_gradient and _same(gains_in_text(self.picked_gradient, self.gains), graw):
                graw = self.picked_gradient
            self.grad_row.set_text(graw)
            self.lock_row.set_active((sysfs_read("brightness_lock") or "0") == "1")
            self.kb.update(colours=cols, brightness=br, lit=lit, mode=mode)
            self._sync_sensitivity(mode)
        finally:
            self._updating = False

    def _sync_sensitivity(self, mode):
        self.speed_row.set_sensitive(mode != "static")
        self.grad_row.set_visible(mode == "gradient")

    def _write(self, attr, value):
        err = sysfs_write(attr, value)
        if err:
            self.toasts.add_toast(Adw.Toast(title=err, timeout=4))
        return err is None

    def _debounced(self, attr, value, delay=120):
        """Coalesce rapid slider moves into one sysfs write."""
        old = self._pending.pop(attr, None)
        if old:
            GLib.source_remove(old)

        def fire():
            self._pending.pop(attr, None)
            self._write(attr, value)
            return False
        self._pending[attr] = GLib.timeout_add(delay, fire)

    def _current_colours(self):
        return [rgba_to_hex(b.get_rgba()) for b in self.zone_buttons]

    def _write_colour(self, attr, h):
        """Write a picked colour with the white-balance gains applied."""
        return self._write(attr, apply_gains(h, self.gains))

    def _remember(self, zones=None, gradient=None):
        if zones is not None:
            self.picked = list(zones)
        if gradient is not None:
            self.picked_gradient = gradient
        try:
            save_json(STATE_FILE, {"zones": self.picked, "gradient": self.picked_gradient})
        except OSError:
            pass

    def _send_colours(self, cols):
        """Write four picked colours (one write if they are all the same)."""
        if len(set(cols)) == 1:
            return self._write_colour("all", cols[0])
        ok = True
        for (attr, _n), c in zip(ZONES, cols):
            ok = self._write_colour(attr, c) and ok
        return ok

    # --------------------------------------------------------- handlers --
    def _on_zone_colour(self, btn, _p, idx):
        if self._updating:
            return
        h = rgba_to_hex(btn.get_rgba())
        self._write_colour(ZONES[idx][0], h)
        self._remember(zones=self._current_colours())
        self.kb.update(colours=self._current_colours())

    def _on_all_colour(self, btn, _p):
        if self._updating:
            return
        h = rgba_to_hex(btn.get_rgba())
        if self._write_colour("all", h):
            self._remember(zones=[h] * 4)
            self._updating = True
            for b in self.zone_buttons:
                b.set_rgba(hex_to_rgba(h))
            self._updating = False
            self.kb.update(colours=[h] * 4)

    def _on_brightness(self, scale):
        if self._updating:
            return
        v = int(scale.get_value())
        self.kb.update(brightness=v)
        self._debounced("brightness", v)

    def _on_power(self, sw, _p):
        if self._updating:
            return
        on = sw.get_active()
        self._write("lighting", 1 if on else 0)
        self.kb.update(lit=on)

    def _on_mode(self, row, _p):
        if self._updating:
            return
        mode = MODES[row.get_selected()]
        if self._white_test is not None:
            self._white_test = None
            self.white_test_btn.set_active(False)
            self._send_colours(self._current_colours())
        self._write("animation_mode", mode)
        self.kb.update(mode=mode)
        self._sync_sensitivity(mode)

    def _on_speed(self, scale):
        if self._updating:
            return
        self._debounced("animation_speed", int(scale.get_value()))

    def _on_gradient(self, row):
        txt = row.get_text().strip()
        if txt and self._write("gradient_config", gains_in_text(txt, self.gains)):
            self._remember(gradient=txt)
            self.toasts.add_toast(Adw.Toast(title="Gradient applied", timeout=2))

    def _on_lock(self, row, _p):
        if self._updating:
            return
        self._write("brightness_lock", 1 if row.get_active() else 0)

    def _identify_zone(self, z):
        """Flash one zone white on the real keyboard for ~1 s, then restore it."""
        attr = ZONES[z][0]
        orig = rgba_to_hex(self.zone_buttons[z].get_rgba())
        self.kb.flash(z)
        if self._write_colour(attr, "ffffff"):
            GLib.timeout_add(900, lambda: (self._write_colour(attr, orig), False)[1])

    # ---------------------------------------------------- white balance --
    def _on_gain(self, scale, idx):
        self.gains[idx] = int(scale.get_value())
        old = self._pending.pop("_gains", None)
        if old:
            GLib.source_remove(old)

        def fire():
            self._pending.pop("_gains", None)
            try:
                save_json(CAL_FILE, dict(zip(("red", "green", "blue"), self.gains)))
            except OSError:
                pass
            self._reapply()
            return False
        self._pending["_gains"] = GLib.timeout_add(120, fire)

    def _on_gain_reset(self, _b):
        for sc in self.gain_scales:
            sc.set_value(100)       # each fires _on_gain

    def _reapply(self):
        """Re-send the picked colours with the current gains."""
        if self._white_test is not None:
            self._write_colour("all", "ffffff")
            return
        self._send_colours(self._current_colours())
        txt = self.grad_row.get_text().strip()
        if txt and MODES[self.mode_row.get_selected()] == "gradient":
            self._write("gradient_config", gains_in_text(txt, self.gains))

    def _on_white_test(self, btn):
        if btn.get_active():
            self._white_test = MODES[self.mode_row.get_selected()]
            if self._white_test != "static":
                self._write("animation_mode", "static")
            self._write_colour("all", "ffffff")
        elif self._white_test is not None:
            mode, self._white_test = self._white_test, None
            self._send_colours(self._current_colours())
            if mode != "static":
                self._write("animation_mode", mode)

    # ---------------------------------------------------------- presets --
    def _build_presets(self):
        for r in self._preset_rows:
            self.preset_group.remove(r)
        self._preset_rows = []
        for name, cols in list(BUILTIN_PRESETS.items()) + list(self.user_presets.items()):
            row = Adw.ActionRow(title=name)
            sw = Gtk.Box(spacing=3, valign=Gtk.Align.CENTER)
            for c in cols:
                chip = Gtk.Box()
                chip.add_css_class("chip")
                chip.add_css_class(self.style.chip_class(c))
                sw.append(chip)
            row.add_prefix(sw)
            if name in self.user_presets:
                rm = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text="Delete preset")
                rm.add_css_class("flat")
                rm.connect("clicked", self._on_delete_preset, name)
                row.add_suffix(rm)
            apply = Gtk.Button(label="Apply", valign=Gtk.Align.CENTER)
            apply.connect("clicked", self._on_apply_preset, cols)
            row.add_suffix(apply)
            row.set_activatable_widget(apply)
            self.preset_group.add(row)
            self._preset_rows.append(row)

    def _on_apply_preset(self, _b, cols):
        if self.white_test_btn.get_active():
            self.white_test_btn.set_active(False)
        ok = self._send_colours(cols)
        self._remember(zones=cols)
        if self.mode_row.get_selected() != 0 and MODES[self.mode_row.get_selected()] in OWN_COLOURS:
            self._write("animation_mode", "static")
        self.load_state()
        if ok:
            self.toasts.add_toast(Adw.Toast(title="Preset applied", timeout=2))

    def _on_save_preset(self, _b):
        dlg = Adw.AlertDialog(heading="Save preset", body="Name for the current four zone colours")
        entry = Gtk.Entry(placeholder_text="My colours", activates_default=True)
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("save", "Save")
        dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("save")

        def done(d, res):
            if d.choose_finish(res) != "save":
                return
            name = entry.get_text().strip()
            if not name:
                return
            if name in BUILTIN_PRESETS:
                name += " (mine)"
            self.user_presets[name] = self._current_colours()
            save_user_presets(self.user_presets)
            self._build_presets()
            self.toasts.add_toast(Adw.Toast(title=f"Saved “{name}”", timeout=2))
        dlg.choose(self, None, done)

    def _on_delete_preset(self, _b, name):
        self.user_presets.pop(name, None)
        save_user_presets(self.user_presets)
        self._build_presets()


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_activate(self):
        win = self.get_active_window() or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
