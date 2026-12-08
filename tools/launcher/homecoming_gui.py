#!/usr/bin/env python3
"""The Homecoming launcher: a GTK 4 window with its own look (the banner's tiles and colours) for
playing, settings, the PortWatch Lab benchmark and upkeep. It drives the same scripts as the
`homecoming` command (run.sh, install.sh, tools/native/make-programs.sh) and reads and writes
run.conf the same way.

usage: homecoming gui        (or: python3 tools/launcher/homecoming_gui.py)
"""
import glob
import hashlib
import importlib.machinery
import importlib.util
import os
import re
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
APP_ID = "io.github.chainedtears.Homecoming"


def load_cli():
    """The `homecoming` command's own module: one place for settings and versions."""
    path = os.path.join(ROOT, "tools", "homecoming")
    loader = importlib.machinery.SourceFileLoader("homecoming_cli", path)
    spec = importlib.util.spec_from_loader("homecoming_cli", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


cli = load_cli()

ORANGE = (1.0, 0.420, 0.282)
PEACH = (1.0, 0.776, 0.541)
TILE = (0.102, 0.102, 0.114)
LOGO = ["...oo...", "..oooo..", ".oooooo.", "oooooooo", ".oooooo.", ".ooppoo.", ".ooppoo.", ".ooppoo."]


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -1.5708, 0)
    cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
    cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
    cr.arc(x + r, y + r, r, 3.1416, 4.7124)
    cr.close_path()


def draw_logo(area, cr, width, height):
    n = 8
    gap = max(1.0, min(width, height) / 40)
    cell = (min(width, height) - gap * (n - 1)) / n
    for row, line in enumerate(LOGO):
        for col, c in enumerate(line):
            cr.set_source_rgb(*(ORANGE if c == "o" else PEACH if c == "p" else TILE))
            rounded(cr, col * (cell + gap), row * (cell + gap), cell, cell, cell * 0.18)
            cr.fill()


def native_count():
    d = cli.current().get("VICTORY_NATIVE_CS_DIR", "")
    if not d or d == "0":
        return 0
    try:
        with open(os.path.join(d, "list.txt")) as f:
            return len([l for l in f if l.strip()])
    except OSError:
        return 0


def qualified_count():
    """How many programs this version runs natively once they are made (config/native-cs-qualified.txt)."""
    try:
        with open(os.path.join(ROOT, "config", "native-cs-qualified.txt")) as f:
            return sum(1 for l in f if l[:1] in "0123456789abcdef" and l.strip()) or 661
    except OSError:
        return 661


def strip_on(r, c, share):
    h = hashlib.blake2b(f"{r},{c}".encode(), digest_size=2).digest()
    return int.from_bytes(h, "big") / 65535 < share


def draw_strip(area, cr, width, height):
    """The banner's strip: one tile a program, lit where it runs natively (a fixed pattern)."""
    rows, size, gap = 6, 12.0, 4.0
    cols = max(1, int((width + gap) // (size + gap)))
    share = (native_count() or qualified_count()) / 2682
    for r in range(rows):
        for c in range(cols):
            cr.set_source_rgb(*(ORANGE if strip_on(r, c, share) else TILE))
            rounded(cr, c * (size + gap), r * (size + gap), size, size, 2.5)
            cr.fill()


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def ease_out(t):
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


class TileLogo(Gtk.DrawingArea):
    """The logo; on start its tiles light up in a diagonal wave."""

    def __init__(self, size, **kw):
        super().__init__(content_width=size, content_height=size, **kw)
        self.t = 1.0
        self.set_draw_func(self.draw)

    def intro(self):
        self.t, self.start = 0.0, None
        self.add_tick_callback(self.tick)

    def tick(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        self.start = self.start or now
        self.t = (now - self.start) / 0.9
        self.queue_draw()
        return self.t < 1.0

    def draw(self, area, cr, width, height):
        n = 8
        gap = max(1.0, min(width, height) / 40)
        cell = (min(width, height) - gap * (n - 1)) / n
        for row, line in enumerate(LOGO):
            for col, c in enumerate(line):
                target = ORANGE if c == "o" else PEACH if c == "p" else TILE
                k = ease_out((self.t * 1.6 - (row + col) / 14 * 0.6) / 0.4)
                cr.set_source_rgb(*mix(TILE, target, k))
                rounded(cr, col * (cell + gap), row * (cell + gap), cell, cell, cell * 0.18)
                cr.fill()


class Strip(Gtk.DrawingArea):
    """The banner's strip: one tile a program, lit where it runs natively. It boots in a wave
    when first shown, and every few seconds a faint glint runs across the lit tiles."""

    ROWS, SIZE, GAP = 6, 12.0, 4.0

    def __init__(self):
        super().__init__(content_height=6 * 16, hexpand=True)
        self.boot, self.glint, self.share = 1.0, -1.0, qualified_count() / 2682
        self.set_draw_func(self.draw)
        GLib.timeout_add(6500, self.start_glint)

    def start_boot(self):
        self.boot, self.boot_start = 0.0, None
        self.add_tick_callback(self.tick_boot)

    def tick_boot(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        self.boot_start = self.boot_start or now
        self.boot = (now - self.boot_start) / 1.1
        self.queue_draw()
        return self.boot < 1.0

    def start_glint(self):
        if self.get_mapped() and self.boot >= 1.0:
            self.glint, self.glint_start = 0.0, None
            self.add_tick_callback(self.tick_glint)
        return GLib.SOURCE_CONTINUE

    def tick_glint(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        self.glint_start = self.glint_start or now
        self.glint = (now - self.glint_start) / 1.6
        self.queue_draw()
        if self.glint >= 1.0:
            self.glint = -1.0
            return False
        return True

    def draw(self, area, cr, width, height):
        size, gap = self.SIZE, self.GAP
        cols = max(1, int((width + gap) // (size + gap)))
        band = self.glint * (cols + 16) - 8 if self.glint >= 0 else None
        for r in range(self.ROWS):
            for c in range(cols):
                on = strip_on(r, c, self.share)
                k = ease_out((self.boot * 1.5 - c / cols) / 0.5) if on else 1.0
                color = mix(TILE, ORANGE, k) if on else TILE
                if band is not None:
                    g = max(0.0, 1 - abs(c + r * 0.6 - band) / 5)
                    color = mix(color, PEACH if on else (0.14, 0.14, 0.16), g * (0.55 if on else 0.6))
                cr.set_source_rgb(*color)
                rounded(cr, c * (size + gap), r * (size + gap), size, size, 2.5)
                cr.fill()


class Sweep(Gtk.DrawingArea):
    """A row of tiles with a lit band running across it while something runs."""

    def __init__(self):
        super().__init__(content_height=6, hexpand=True)
        self.running = False
        self.phase = 0.0
        self.set_draw_func(self.draw)
        self.add_tick_callback(self.tick)

    def tick(self, widget, clock):
        if self.running:
            self.phase = (clock.get_frame_time() / 1e6) % 2.0
            self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def draw(self, area, cr, width, height):
        size, gap = 6.0, 3.0
        cols = max(1, int((width + gap) // (size + gap)))
        head = self.phase / 2.0 * (cols + 12) - 6
        for c in range(cols):
            lit = self.running and 0 <= head - c < 6
            cr.set_source_rgb(*(ORANGE if lit else TILE))
            rounded(cr, c * (size + gap), 0, size, size, 1.5)
            cr.fill()


class Task:
    """A script run with its output in the console; one at a time."""

    def __init__(self, window, title, argv, done=None):
        self.window, self.title, self.argv, self.done = window, title, argv, done
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
        launcher.set_cwd(ROOT)
        self.proc = launcher.spawnv(argv)
        self.stream = Gio.DataInputStream.new(self.proc.get_stdout_pipe())
        self.stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.on_line)
        self.proc.wait_async(None, self.on_exit)

    def on_line(self, stream, result):
        try:
            line, _ = stream.read_line_finish_utf8(result)
        except GLib.Error:
            return
        if line is None:
            return
        self.window.console_append(re.sub(r"\x1b\[[0-9;]*m", "", line))
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.on_line)

    def on_exit(self, proc, result):
        proc.wait_finish(result)
        code = proc.get_exit_status() if proc.get_if_exited() else -1
        self.window.task_finished(self, code)
        if self.done:
            self.done(code)

    def stop(self):
        self.proc.send_signal(15)


def label(text, *classes, xalign=0.0, **kw):
    return Gtk.Label(label=text, xalign=xalign, css_classes=list(classes), **kw)


def tile(name, value, *value_classes, big=False):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["tile"] + (["big"] if big else []))
    box.append(label(name.upper(), "tile-label"))
    v = label(value, "tile-value", *value_classes, ellipsize=3)
    box.append(v)
    box.value = v
    return box


class Stepper(Gtk.Box):
    """‹ value ›: cycles through a setting's values, the first being its default."""

    def __init__(self, values, index, on_change):
        super().__init__(spacing=2, valign=Gtk.Align.CENTER)
        self.values, self.index, self.on_change = values, index, on_change
        left = Gtk.Button(label="‹", css_classes=["step"])
        right = Gtk.Button(label="›", css_classes=["step"])
        self.text = label("", "step-value", xalign=0.5)
        left.connect("clicked", lambda *_: self.move(-1))
        right.connect("clicked", lambda *_: self.move(1))
        self.append(left)
        self.append(self.text)
        self.append(right)
        self.show_value()

    def show_value(self):
        self.text.set_label(self.values[self.index])
        (self.text.add_css_class if self.index == 0 else self.text.remove_css_class)("default")

    def move(self, step):
        self.index = (self.index + step) % len(self.values)
        self.show_value()
        self.text.add_css_class("flash")
        GLib.timeout_add(60, lambda: self.text.remove_css_class("flash") or False)
        self.on_change(self.index)


class Window(Gtk.ApplicationWindow):
    PAGES = [("play", "PLAY"), ("settings", "SETTINGS"), ("lab", "LAB"), ("tools", "TOOLS")]

    def __init__(self, app):
        super().__init__(application=app, title="Homecoming", css_classes=["hc-window"])
        self.set_default_size(1100, 720)
        self.task = None
        self.page_boxes = {}
        self.set_titlebar(self.titlebar())

        overlay = Gtk.Overlay()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["fade-in"])
        main = Gtk.Box(vexpand=True)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=220, hexpand=True)
        # Play, Lab and Tools scroll when the window is short; Settings has its own list scroller.
        self.stack.add_named(self.scrolling(self.keep("play", self.page_play())), "play")
        self.stack.add_named(self.keep("settings", self.page_settings()), "settings")
        self.stack.add_named(self.scrolling(self.keep("lab", self.page_lab())), "lab")
        self.stack.add_named(self.scrolling(self.keep("tools", self.page_tools())), "tools")
        main.append(self.rail())
        main.append(self.stack)
        outer.append(main)
        outer.append(self.console_panel())
        overlay.set_child(outer)
        overlay.add_overlay(self.toast_area())
        self.set_child(overlay)
        self.refresh()

    # --- Frame -----------------------------------------------------------------------------------
    def titlebar(self):
        handle = Gtk.WindowHandle()
        bar = Gtk.CenterBox(css_classes=["titlebar-hc"])
        bar.set_center_widget(label("HOMECOMING", "brand", xalign=0.5))
        buttons = Gtk.Box(spacing=4, margin_end=10, valign=Gtk.Align.CENTER)
        for text, cls, act in (("—", "min", lambda *_: self.minimize()),
                               ("□", "max", lambda *_: self.unmaximize() if self.is_maximized() else self.maximize()),
                               ("✕", "close", lambda *_: self.close())):
            b = Gtk.Button(label=text, css_classes=["wm-button", cls])
            b.connect("clicked", act)
            if os.environ.get("HOMECOMING_GUI_SNAPSHOT"):
                b.set_can_target(False)  # (test renders: no hover from wherever the pointer sits)
            buttons.append(b)
        bar.set_end_widget(buttons)
        handle.set_child(bar)
        return handle

    def rail(self):
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["rail"], width_request=210)
        self.logo = TileLogo(44, margin_start=22, margin_bottom=26, halign=Gtk.Align.START)
        rail.append(self.logo)
        self.nav = {}
        first = None
        for name, text in self.PAGES:
            content = Gtk.Box(spacing=14)
            content.append(Gtk.Box(css_classes=["marker"], valign=Gtk.Align.CENTER))
            content.append(label(text))
            button = Gtk.ToggleButton(child=content, css_classes=["nav"])
            if first:
                button.set_group(first)
            first = first or button
            button.connect("toggled", self.on_nav, name)
            rail.append(button)
            self.nav[name] = button
        rail.append(Gtk.Box(vexpand=True))
        self.rail_version = label("", "rail-foot", margin_start=22, margin_end=12, ellipsize=3)
        self.rail_native = label("", "rail-foot", margin_start=22, use_markup=True)
        rail.append(self.rail_native)
        rail.append(self.rail_version)
        first.set_active(True)
        return rail

    def on_nav(self, button, name):
        if button.get_active():
            self.stack.set_visible_child_name(name)
            self.animate_page(name)

    def animate_page(self, name):
        """The page's parts rise in one after another (CSS: .enter with a delay class)."""
        page = self.page_boxes.get(name)
        if page is None:
            return
        parts = []
        child = page.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.Grid):
                sub = child.get_first_child()
                grid_parts = []
                while sub is not None:
                    grid_parts.append(sub)
                    sub = sub.get_next_sibling()
                parts.extend(grid_parts)
            elif child.get_first_child() is not None or isinstance(child, (Gtk.Label, Gtk.Button, Gtk.DrawingArea)):
                parts.append(child)
            child = child.get_next_sibling()
        classes = ["enter"] + [f"d{i}" for i in range(1, 10)]
        for part in parts:
            for c in classes:
                part.remove_css_class(c)

        def again():
            for i, part in enumerate(parts):
                part.add_css_class("enter")
                part.add_css_class(f"d{min(i + 1, 9)}")
            return False

        GLib.timeout_add(20, again)
        if name == "play":
            self.strip.start_boot()

    def go(self, name):
        self.nav[name].set_active(True)

    @staticmethod
    def scrolling(page):
        return Gtk.ScrolledWindow(child=page, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)

    def page_box(self):
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, margin_top=40, margin_bottom=30,
                       margin_start=52, margin_end=52)

    def keep(self, name, page):
        self.page_boxes[name] = page
        return page

    # --- Play --------------------------------------------------------------------------------------
    def page_play(self):
        page = self.page_box()
        page.append(label("XBOX SERIES  ·  LINUX  ·  AMD", "kicker"))
        page.append(label("homecoming", "wordmark"))
        page.append(label("Console GPU code, back on native silicon.", "tagline"))

        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True, margin_top=8)
        self.t_game = tile("game", "")
        self.t_preset = tile("preset", "")
        self.t_native = tile("native compute", "")
        self.t_output = tile("output", "")
        for i, t in enumerate((self.t_game, self.t_preset, self.t_native, self.t_output)):
            grid.attach(t, i, 0, 1, 1)
        page.append(grid)

        actions = Gtk.Box(spacing=12, margin_top=6)
        self.play_button = Gtk.Button(label="▶  PLAY", css_classes=["primary"])
        self.play_button.connect("clicked", self.on_play)
        actions.append(self.play_button)
        shaders = Gtk.Button(label="PREPARE SHADERS", css_classes=["ghost"], valign=Gtk.Align.CENTER)
        shaders.connect("clicked", lambda *_: self.start("PREPARING SHADERS", ["./run.sh", "shaders"]))
        actions.append(shaders)
        page.append(actions)

        page.append(Gtk.Box(vexpand=True))
        self.strip = Strip()
        page.append(self.strip)
        caption = Gtk.Box()
        self.strip_left = label("", "small", "dim", hexpand=True, use_markup=True)
        caption.append(self.strip_left)
        caption.append(label("the rest: translated, as in VIctory xmem", "small", "faint"))
        page.append(caption)
        return page

    def refresh(self):
        values = cli.current()
        game = values.get("GAME", "")
        if game and os.path.isfile(os.path.join(game, "game_scarlett_master.exe")):
            self.t_game.value.set_label(os.path.basename(game.rstrip("/")) or game)
            self.t_game.value.remove_css_class("warn")
        else:
            self.t_game.value.set_label("not set · TOOLS")
            self.t_game.value.add_css_class("warn")
        self.t_preset.value.set_label(values.get("VICTORY_PRESET") or "default")
        n = native_count()
        if n and n != getattr(self, "shown_native", None):
            self.count_up(self.t_native.value, n, "{} programs")
        elif not n:
            self.t_native.value.set_label("off")
        self.shown_native = n
        (self.t_native.value.add_css_class if n else self.t_native.value.remove_css_class)("hi")
        self.t_output.value.set_label(values.get("VICTORY_OUTPUT") or "default")
        self.strip_left.set_markup(
            f"<span foreground='#ff6b48' weight='bold'>{n or qualified_count()}</span> of 2,682 compute programs "
            f"{'run native' if n else 'can run native · TOOLS'}")
        self.rail_version.set_label(cli.version().replace("source checkout", "checkout").split(" (")[0])
        self.rail_native.set_markup(f"<span foreground='#ff6b48'>■</span> {n or 0} native")
        self.strip.share = (n or qualified_count()) / 2682
        self.strip.queue_draw()

    def count_up(self, widget, target, fmt, seconds=0.8):
        start = GLib.get_monotonic_time()

        def step():
            t = (GLib.get_monotonic_time() - start) / 1e6 / seconds
            widget.set_label(fmt.format(round(target * ease_out(t))))
            return t < 1.0

        step()
        GLib.timeout_add(16, step)

    def on_play(self, *_):
        if self.task:
            self.task.stop()
            return
        self.start("PLAYING", ["./run.sh", "play"])

    # --- Settings ------------------------------------------------------------------------------------
    def page_settings(self):
        page = self.page_box()
        page.set_spacing(14)
        head = Gtk.Box(spacing=16)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        titles.append(label("CONFIGURE", "kicker"))
        titles.append(label("Settings", "page-title"))
        head.append(titles)
        self.search = Gtk.SearchEntry(placeholder_text="search settings", css_classes=["search"],
                                      valign=Gtk.Align.END, width_request=280)
        self.search.connect("search-changed", self.on_search)
        head.append(self.search)
        page.append(head)
        page.append(label("The same list as the in-game menu (F1). Changes apply at the next start.", "body"))

        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_end=12)
        values = cli.current()
        self.setting_rows = []
        group_head = None
        for group, name, text_label, choices, default, text in cli.settings_list():
            if group != group_head:
                group_head = group
                head_label = label(group.upper(), "group-title")
                body.append(head_label)
                self.setting_rows.append((head_label, group, ""))
            row = Gtk.Box(spacing=18, css_classes=["setting"])
            words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            top = Gtk.Box(spacing=10)
            top.append(label(text_label, "setting-name"))
            top.append(label(name, "setting-key"))
            words.append(top)
            if text:
                words.append(label(text, "setting-text", wrap=True, max_width_chars=90, lines=2, ellipsize=3))
            row.append(words)
            current = values.get(name)
            if choices == ["0", "1"]:
                switch = Gtk.Switch(valign=Gtk.Align.CENTER, active=(current if current is not None else default) == "1")
                switch.connect("notify::active", self.on_switch, name)
                row.append(switch)
            else:
                items = [f"default{f' · {default}' if default else ''}"] + choices
                if current and current not in choices:
                    items.append(current)
                index = items.index(current) if current in items else 0
                row.append(Stepper(items, index, lambda i, n=name, it=items: self.on_step(n, it, i)))
            body.append(row)
            self.setting_rows.append((row, group, f"{text_label} {name} {text}".lower()))
        scroller.set_child(body)
        page.append(scroller)
        return page

    def on_search(self, entry):
        q = entry.get_text().strip().lower()
        shown = set()
        for widget, group, hay in self.setting_rows:
            if hay:
                visible = not q or q in hay
                widget.set_visible(visible)
                if visible:
                    shown.add(group)
        for widget, group, hay in self.setting_rows:
            if not hay:
                widget.set_visible(not q or group in shown)

    def on_switch(self, switch, _pspec, name):
        cli.set_conf(name, "1" if switch.get_active() else "0")
        self.refresh()

    def on_step(self, name, items, index):
        cli.set_conf(name, None if index == 0 else items[index])
        self.refresh()

    # --- Lab ---------------------------------------------------------------------------------------------
    def page_lab(self):
        page = self.page_box()
        page.append(label("PORTWATCH LAB", "kicker"))
        page.append(label("Benchmark", "page-title"))
        page.append(label(
            "1440p rendered, FSR 4 Quality to a 4K output, ray tracing on, no frame generation. The game "
            "closes itself when the time is up and writes the form's answers and a 4K screenshot. Play once "
            "first: a brand-new profile stops at the game's first-start screens.", "body", wrap=True))
        row = Gtk.Box(spacing=14, margin_top=4)
        self.minutes = 5
        minutes = [f"{m} min" for m in range(2, 31)]
        row.append(Stepper(minutes, 3, lambda i: setattr(self, "minutes", i + 2)))
        run = Gtk.Button(label="▶  RUN BENCHMARK", css_classes=["primary"])
        run.connect("clicked", self.on_bench)
        row.append(run)
        page.append(row)

        self.stats = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True, margin_top=10)
        page.append(self.stats)
        self.lab_note = label("", "small", "dim", wrap=True, selectable=True)
        page.append(self.lab_note)
        self.open_results = Gtk.Button(label="OPEN RESULTS FOLDER", css_classes=["ghost"], halign=Gtk.Align.START,
                                       sensitive=False)
        self.open_results.connect("clicked", self.on_open_results)
        page.append(self.open_results)
        self.show_last_bench()
        return page

    def on_bench(self, *_):
        self.start(f"LAB BENCHMARK · {self.minutes} MIN",
                   ["./run.sh", "play", "VICTORY_BENCH=rt", f"VICTORY_BENCH_MINUTES={self.minutes}"],
                   done=lambda code: self.show_last_bench())

    def show_last_bench(self):
        while (child := self.stats.get_first_child()) is not None:
            self.stats.remove(child)
        found = sorted(glob.glob(os.path.join(ROOT, "local", "benchmark", "*", "bench_results.txt")),
                       key=os.path.getmtime)
        self.last_bench = os.path.dirname(found[-1]) if found else None
        if not found:
            self.lab_note.set_label("No benchmark yet.")
            return
        text = open(found[-1], errors="replace").read()

        def get(key):
            m = re.search(rf"^{key}:\s*(\S+)", text, re.M)
            return m.group(1) if m else "–"

        for i, (name, value, hi) in enumerate((("average fps", get("Average"), True), ("1% low", get(r"1% low"), False),
                                               ("lowest second", get("Lowest"), False),
                                               ("highest second", get("Highest"), False))):
            self.stats.attach(tile(name, value, *(["hi"] if hi else []), big=True), i, 0, 1, 1)
        when = GLib.DateTime.new_from_unix_local(int(os.path.getmtime(found[-1]))).format("%Y-%m-%d %H:%M")
        notes = re.search(r"^Notes:\s*(.+)$", text, re.M)
        self.lab_note.set_label(f"LAST RUN {when}   {notes.group(1) if notes else ''}")
        self.open_results.set_sensitive(True)

    def on_open_results(self, *_):
        if self.last_bench:
            Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(self.last_bench), None)

    # --- Tools ---------------------------------------------------------------------------------------------
    def page_tools(self):
        page = self.page_box()
        page.append(label("UPKEEP", "kicker"))
        page.append(label("Tools", "page-title"))
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True, margin_top=6)

        game = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["tile", "card"])
        game.append(label("GAME FOLDER", "tile-label"))
        self.game_path = label(cli.current().get("GAME", "not set"), "small", wrap=True)
        game.append(self.game_path)
        pick = Gtk.Button(label="CHOOSE…", css_classes=["ghost"], halign=Gtk.Align.START, margin_top=6)
        pick.connect("clicked", self.on_pick_game)
        game.append(pick)
        grid.attach(game, 0, 0, 2, 1)

        cards = (
            ("SHADERS", "Prepare them once, and after a game update.", "PREPARE", ["./run.sh", "shaders"]),
            ("NATIVE COMPUTE", "Make the native programs from your game files. RDNA 3.5, a few minutes.", "MAKE",
             ["tools/native/make-programs.sh"]),
            ("THIS PC", "Check the GPU, memory, system, Proton and disk.", "CHECK", ["./install.sh", "--check"]),
            ("UPDATE", "The newest release. Settings, prefix, caches and saves are kept.", "UPDATE",
             [sys.executable, os.path.join(ROOT, "tools", "homecoming"), "update"]),
        )
        for i, (title, text, action, argv) in enumerate(cards):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["tile", "card"])
            card.append(label(title, "tile-label"))
            card.append(label(text, "small", "dim", wrap=True, yalign=0))
            card.append(Gtk.Box(vexpand=True))
            b = Gtk.Button(label=action, css_classes=["ghost"], halign=Gtk.Align.START)
            b.connect("clicked", lambda *_, t=title, a=argv: self.start(t, a, done=lambda code: self.refresh()))
            card.append(b)
            grid.attach(card, i % 2, 1 + i // 2, 1, 1)

        logs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["tile", "card"])
        logs.append(label("LOGS", "tile-label"))
        logs.append(label(os.path.join(ROOT, "local", "run"), "small", "dim", wrap=True, selectable=True))
        open_logs = Gtk.Button(label="OPEN", css_classes=["ghost"], halign=Gtk.Align.START)
        open_logs.connect("clicked", lambda *_: Gio.AppInfo.launch_default_for_uri(
            GLib.filename_to_uri(os.path.join(ROOT, "local", "run")), None))
        logs.append(open_logs)
        grid.attach(logs, 0, 3, 2, 1)
        page.append(grid)
        return page

    def on_pick_game(self, *_):
        dialog = Gtk.FileDialog(title="Your game folder (the one with game_scarlett_master.exe)")
        dialog.select_folder(self, None, self.on_game_picked)

    def on_game_picked(self, dialog, result):
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        path = folder.get_path()
        if not os.path.isfile(os.path.join(path, "game_scarlett_master.exe")):
            self.toast(f"No game_scarlett_master.exe in {path}")
            return
        cli.set_conf("GAME", path)
        self.game_path.set_label(path)
        self.refresh()

    # --- Console and toasts ---------------------------------------------------------------------------------
    def console_panel(self):
        self.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP, transition_duration=260)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["console-panel"])
        self.sweep = Sweep()
        panel.append(self.sweep)
        bar = Gtk.Box(spacing=10, margin_top=8, margin_bottom=4, margin_start=22, margin_end=14)
        self.console_title = label("", "console-title", hexpand=True)
        bar.append(self.console_title)
        self.stop_button = Gtk.Button(label="STOP", css_classes=["ghost"])
        self.stop_button.connect("clicked", lambda *_: self.task and self.task.stop())
        bar.append(self.stop_button)
        hide = Gtk.Button(label="▾", css_classes=["step"])
        hide.connect("clicked", lambda *_: self.revealer.set_reveal_child(False))
        bar.append(hide)
        panel.append(bar)
        self.scroller = Gtk.ScrolledWindow(min_content_height=200, max_content_height=200)
        self.console = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, css_classes=["console"],
                                    left_margin=22, right_margin=22, bottom_margin=12)
        self.scroller.set_child(self.console)
        panel.append(self.scroller)
        self.revealer.set_child(panel)
        return self.revealer

    def toast_area(self):
        self.toast_revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=240,
                                           halign=Gtk.Align.CENTER, valign=Gtk.Align.START, margin_top=16)
        self.toast_label = label("", "toast")
        self.toast_revealer.set_child(self.toast_label)
        self.toast_revealer.set_can_target(False)
        return self.toast_revealer

    def toast(self, text):
        self.toast_label.set_label(text)
        self.toast_revealer.set_reveal_child(True)
        GLib.timeout_add(3200, lambda: self.toast_revealer.set_reveal_child(False) or False)

    def console_append(self, line):
        buf = self.console.get_buffer()
        buf.insert(buf.get_end_iter(), line + "\n")
        if buf.get_line_count() > 4000:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_line(buf.get_line_count() - 4000)[1])
        adj = self.scroller.get_vadjustment()
        GLib.idle_add(lambda: adj.set_value(adj.get_upper()) or False)

    def start(self, title, argv, done=None):
        if self.task:
            self.toast("Something is already running")
            return
        self.console.get_buffer().set_text("")
        self.console_title.set_label(f"{title} …")
        self.revealer.set_reveal_child(True)
        self.stop_button.set_sensitive(True)
        try:
            self.task = Task(self, title, argv, done)
        except GLib.Error as e:
            self.console_append(str(e))
            return
        self.sweep.running = True
        if argv[:2] == ["./run.sh", "play"]:
            self.play_button.set_label("■  STOP")
            self.play_button.add_css_class("running")

    def task_finished(self, task, code):
        self.task = None
        self.sweep.running = False
        self.sweep.queue_draw()
        self.console_title.set_label(f"{task.title} · {'DONE' if code == 0 else f'ENDED ({code})'}")
        self.stop_button.set_sensitive(False)
        self.play_button.set_label("▶  PLAY")
        self.play_button.remove_css_class("running")
        self.refresh()


class App(Gtk.Application):
    def __init__(self):
        # Test renders (HOMECOMING_GUI_SNAPSHOT) are their own instance, apart from an open launcher.
        flags = Gio.ApplicationFlags.NON_UNIQUE if os.environ.get("HOMECOMING_GUI_SNAPSHOT") else Gio.ApplicationFlags.DEFAULT_FLAGS
        super().__init__(application_id=APP_ID, flags=flags)
        GLib.set_application_name("Homecoming")

    def do_startup(self):
        Gtk.Application.do_startup(self)
        settings = Gtk.Settings.get_default()
        if settings:
            settings.set_property("gtk-application-prefer-dark-theme", True)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)

    def do_activate(self):
        fresh = self.props.active_window is None
        window = self.props.active_window or Window(self)
        window.present()
        window.set_focus(None)
        if fresh:
            window.logo.intro()
            window.animate_page("play")
        shots = os.environ.get("HOMECOMING_GUI_SNAPSHOT")
        frames = os.environ.get("HOMECOMING_GUI_FRAMES")
        if shots and frames:
            # Tests: the opening animation, captured at the given milliseconds, then quit.
            times = [int(t) for t in frames.split(",")]
            for t in times:
                GLib.timeout_add(t, lambda t=t: snapshot(window, f"{shots}-t{t}.png") or False)
            GLib.timeout_add(times[-1] + 300, lambda: self.quit() or False)
        elif shots:
            # Tests (off-screen, e.g. in a headless gamescope): each page to SHOTS-<page>.png, then quit.
            pages = [p for p, _ in Window.PAGES]

            def shoot(i=0):
                if i:
                    snapshot(window, f"{shots}-{pages[i - 1]}.png")
                if i == len(pages):
                    self.quit()
                    return False
                window.go(pages[i])
                GLib.timeout_add(700, shoot, i + 1)
                return False

            GLib.timeout_add(1200, shoot)


def snapshot(widget, path):
    w, h = widget.get_width(), widget.get_height()
    snap = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(widget).snapshot(snap, w, h)
    node = snap.to_node()
    if node is None:  # nothing drawn in that frame
        return
    rect = Graphene.Rect().init(0, 0, w, h)
    renderer = Gsk.CairoRenderer()
    renderer.realize_for_display(widget.get_display())
    renderer.render_texture(node, rect).save_to_png(path)
    renderer.unrealize()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
