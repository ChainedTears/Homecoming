#!/usr/bin/env python3
"""The Homecoming launcher: a GTK 4 / libadwaita window for playing, settings, the PortWatch Lab
benchmark and upkeep. It drives the same scripts as the `homecoming` command (run.sh, install.sh,
tools/native/make-programs.sh) and reads and writes run.conf the same way.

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
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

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
TILE = (0.122, 0.122, 0.133)

# The logo: 8 by 8 tiles. o orange, p peach, . dark.
LOGO = [
    "...oo...",
    "..oooo..",
    ".oooooo.",
    "oooooooo",
    ".oooooo.",
    ".ooppoo.",
    ".ooppoo.",
    ".ooppoo.",
]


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
    values = cli.current()
    d = values.get("VICTORY_NATIVE_CS_DIR", "")
    if not d or d == "0":
        return 0
    try:
        with open(os.path.join(d, "list.txt")) as f:
            return len([l for l in f if l.strip()])
    except OSError:
        return 0


def draw_strip(area, cr, width, height):
    """The banner's strip: one tile a program, lit where it runs natively (a fixed pattern)."""
    rows, size, gap = 6, 14.0, 4.0
    cols = max(1, int((width + gap) // (size + gap)))
    lit = native_count() or 651
    share = lit / 2682
    for r in range(rows):
        for c in range(cols):
            h = hashlib.blake2b(f"{r},{c}".encode(), digest_size=2).digest()
            on = int.from_bytes(h, "big") / 65535 < share
            cr.set_source_rgb(*(ORANGE if on else TILE))
            rounded(cr, c * (size + gap), r * (size + gap), size, size, 3)
            cr.fill()


class Task:
    """A script run with its output in the console; one at a time."""

    def __init__(self, window, title, argv, done=None):
        self.window, self.title, self.done = window, title, done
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


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Homecoming")
        self.set_default_size(1040, 700)
        self.task = None

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        view.add_top_bar(header)

        self.stack.add_titled_with_icon(self.page_home(), "home", "Play", "media-playback-start-symbolic")
        self.stack.add_titled_with_icon(self.page_settings(), "settings", "Settings", "emblem-system-symbolic")
        self.stack.add_titled_with_icon(self.page_lab(), "lab", "Lab", "utilities-system-monitor-symbolic")
        self.stack.add_titled_with_icon(self.page_tools(), "tools", "Tools", "preferences-other-symbolic")

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.stack.set_vexpand(True)
        body.append(self.stack)
        body.append(self.console_panel())
        self.toasts = Adw.ToastOverlay(child=body)
        view.set_content(self.toasts)
        self.set_content(view)
        self.refresh()

    # --- Play --------------------------------------------------------------------------------
    def page_home(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=28, margin_top=40, margin_bottom=28,
                       margin_start=48, margin_end=48)
        page.add_css_class("hc-root")

        top = Gtk.Box(spacing=28)
        logo = Gtk.DrawingArea(content_width=132, content_height=132)
        logo.set_draw_func(draw_logo)
        top.append(logo)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        words.append(Gtk.Label(label="homecoming", xalign=0, css_classes=["wordmark"]))
        words.append(Gtk.Label(label="Console GPU code, back on native silicon. Linux · AMD · RDNA 3.5",
                               xalign=0, css_classes=["tagline"], wrap=True))
        self.version_label = Gtk.Label(xalign=0, css_classes=["caption"])
        words.append(self.version_label)
        top.append(words)
        page.append(top)

        self.chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=8,
                                 max_children_per_line=6)
        page.append(self.chips)

        actions = Gtk.Box(spacing=12)
        self.play_button = Gtk.Button(label="Play", css_classes=["play"])
        self.play_button.connect("clicked", self.on_play)
        actions.append(self.play_button)
        shaders = Gtk.Button(label="Prepare shaders", css_classes=["quiet"], valign=Gtk.Align.CENTER)
        shaders.connect("clicked", lambda *_: self.start("Preparing shaders", ["./run.sh", "shaders"]))
        actions.append(shaders)
        page.append(actions)

        spacer = Gtk.Box(vexpand=True)
        page.append(spacer)
        strip = Gtk.DrawingArea(content_height=6 * 18, hexpand=True)
        strip.set_draw_func(draw_strip)
        self.strip = strip
        page.append(strip)
        caption = Gtk.Box()
        self.strip_left = Gtk.Label(xalign=0, css_classes=["caption"], hexpand=True, use_markup=True)
        caption.append(self.strip_left)
        caption.append(Gtk.Label(label="the rest: translated, as in VIctory xmem", css_classes=["caption"]))
        page.append(caption)
        return page

    def chip(self, text, kind=""):
        label = Gtk.Label(label=text, css_classes=["chip"] + ([kind] if kind else []))
        self.chips.append(label)

    def refresh(self):
        values = cli.current()
        self.version_label.set_label(f"Homecoming {cli.version()}")
        while (child := self.chips.get_first_child()) is not None:
            self.chips.remove(child)
        game = values.get("GAME", "")
        if game and os.path.isfile(os.path.join(game, "game_scarlett_master.exe")):
            self.chip(f"game  {os.path.basename(game.rstrip('/')) or game}", "ok")
        else:
            self.chip("game folder not set: Tools", "warn")
        self.chip(f"preset  {values.get('VICTORY_PRESET') or 'default'}", "ok")
        n = native_count()
        self.chip(f"native compute  {f'on, {n} programs' if n else 'off'}", "ok" if n else "")
        self.chip(f"output  {values.get('VICTORY_OUTPUT') or 'default'}", "ok")
        self.strip_left.set_markup(
            f"<span foreground='#ff6b48' weight='bold'>{n or 651}</span> of 2,682 compute programs "
            f"{'run native' if n else 'can run native (Tools)'}")
        self.strip.queue_draw()

    def on_play(self, *_):
        if self.task:
            self.task.stop()
            return
        self.start("Playing", ["./run.sh", "play"])

    # --- Settings ------------------------------------------------------------------------------
    def page_settings(self):
        page = Adw.PreferencesPage()
        values = cli.current()
        groups = {}
        for group, name, label, choices, default, text in cli.settings_list():
            if group not in groups:
                groups[group] = Adw.PreferencesGroup(title=group)
                page.add(groups[group])
            subtitle = text[:160] + ("…" if len(text) > 160 else "")
            current = values.get(name)
            if choices == ["0", "1"]:
                row = Adw.SwitchRow(title=label, subtitle=subtitle, use_markup=False)
                row.set_active((current if current is not None else default) == "1")
                row.connect("notify::active", self.on_switch, name)
            else:
                items = [f"Default{f' ({default})' if default else ''}"] + choices
                if current and current not in choices:
                    items.append(current)
                row = Adw.ComboRow(title=label, subtitle=subtitle, use_markup=False,
                                   model=Gtk.StringList.new(items))
                row.set_selected(items.index(current) if current in items else 0)
                row.connect("notify::selected", self.on_combo, name, items)
            row.set_subtitle_lines(2)
            groups[group].add(row)
        return page

    def on_switch(self, row, _pspec, name):
        cli.set_conf(name, "1" if row.get_active() else "0")
        self.refresh()

    def on_combo(self, row, _pspec, name, items):
        i = row.get_selected()
        cli.set_conf(name, None if i == 0 else items[i])
        self.refresh()

    # --- Lab -------------------------------------------------------------------------------------
    def page_lab(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, margin_top=36, margin_bottom=24,
                       margin_start=48, margin_end=48)
        page.append(Gtk.Label(label="PortWatch Lab benchmark", xalign=0, css_classes=["title-1"]))
        page.append(Gtk.Label(
            label="1440p rendered, FSR 4 Quality to a 4K output, ray tracing on, no frame generation. "
                  "The game closes itself when the time is up and writes the form's answers and a 4K screenshot. "
                  "Play once first: a brand-new profile stops at the game's first-start screens.",
            xalign=0, wrap=True, css_classes=["dim-label"]))
        row = Gtk.Box(spacing=12)
        self.minutes = Gtk.SpinButton.new_with_range(2, 30, 1)
        self.minutes.set_value(5)
        row.append(Gtk.Label(label="Minutes"))
        row.append(self.minutes)
        run = Gtk.Button(label="Run the benchmark", css_classes=["play"])
        run.connect("clicked", self.on_bench)
        row.append(run)
        page.append(row)

        self.stats = Gtk.Box(spacing=12, homogeneous=True)
        page.append(self.stats)
        self.lab_note = Gtk.Label(xalign=0, wrap=True, css_classes=["caption"], selectable=True)
        page.append(self.lab_note)
        buttons = Gtk.Box(spacing=12)
        self.open_results = Gtk.Button(label="Open the results folder", css_classes=["quiet"], sensitive=False)
        self.open_results.connect("clicked", self.on_open_results)
        buttons.append(self.open_results)
        page.append(buttons)
        self.show_last_bench()
        return page

    def on_bench(self, *_):
        minutes = int(self.minutes.get_value())
        self.start(f"Lab benchmark, {minutes} min",
                   ["./run.sh", "play", "VICTORY_BENCH=rt", f"VICTORY_BENCH_MINUTES={minutes}"],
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

        for value, label, hi in ((get("Average"), "average fps", True), (get(r"1% low"), "1 % low", False),
                                 (get("Lowest"), "lowest second", False), (get("Highest"), "highest second", False)):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["stat"])
            box.append(Gtk.Label(label=value, xalign=0, css_classes=["stat-value"] + (["hi"] if hi else [])))
            box.append(Gtk.Label(label=label, xalign=0, css_classes=["stat-label"]))
            self.stats.append(box)
        when = GLib.DateTime.new_from_unix_local(int(os.path.getmtime(found[-1]))).format("%Y-%m-%d %H:%M")
        notes = re.search(r"^Notes:\s*(.+)$", text, re.M)
        self.lab_note.set_label(f"Last run {when}.  {notes.group(1) if notes else ''}")
        self.open_results.set_sensitive(True)

    def on_open_results(self, *_):
        if self.last_bench:
            Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(self.last_bench), None)

    # --- Tools -------------------------------------------------------------------------------------
    def page_tools(self):
        page = Adw.PreferencesPage()
        setup = Adw.PreferencesGroup(title="Setup")
        self.game_row = Adw.ActionRow(title="Game folder", subtitle=cli.current().get("GAME", "not set"), use_markup=False)
        pick = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER, css_classes=["quiet"])
        pick.connect("clicked", self.on_pick_game)
        self.game_row.add_suffix(pick)
        setup.add(self.game_row)
        for title, subtitle, argv in (
            ("Prepare the shaders", "Once, and after a game update", ["./run.sh", "shaders"]),
            ("Native compute", "Make the native programs from your game files (RDNA 3.5, a few minutes)",
             ["tools/native/make-programs.sh"]),
            ("Check this PC", "GPU, memory, system, Proton, disk", ["./install.sh", "--check"]),
        ):
            setup.add(self.tool_row(title, subtitle, argv))
        page.add(setup)

        upkeep = Adw.PreferencesGroup(title="Upkeep")
        upkeep.add(self.tool_row("Update", "Download the newest release; settings, prefix, caches and saves are kept",
                                 [sys.executable, os.path.join(ROOT, "tools", "homecoming"), "update"]))
        logs = Adw.ActionRow(title="Logs", subtitle=os.path.join(ROOT, "local", "run"), use_markup=False)
        open_logs = Gtk.Button(label="Open", valign=Gtk.Align.CENTER, css_classes=["quiet"])
        open_logs.connect("clicked", lambda *_: Gio.AppInfo.launch_default_for_uri(
            GLib.filename_to_uri(os.path.join(ROOT, "local", "run")), None))
        logs.add_suffix(open_logs)
        upkeep.add(logs)
        page.add(upkeep)
        return page

    def tool_row(self, title, subtitle, argv):
        row = Adw.ActionRow(title=title, subtitle=subtitle, use_markup=False)
        button = Gtk.Button(label="Run", valign=Gtk.Align.CENTER, css_classes=["quiet"])
        button.connect("clicked", lambda *_: self.start(title, argv, done=lambda code: self.refresh()))
        row.add_suffix(button)
        return row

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
        self.game_row.set_subtitle(path)
        self.refresh()

    # --- Console -------------------------------------------------------------------------------------
    def console_panel(self):
        self.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["console-panel"])
        bar = Gtk.Box(spacing=12, margin_top=10, margin_bottom=6, margin_start=20, margin_end=20)
        self.console_title = Gtk.Label(xalign=0, hexpand=True, css_classes=["console-title", "mono"])
        bar.append(self.console_title)
        self.stop_button = Gtk.Button(label="Stop", css_classes=["quiet"])
        self.stop_button.connect("clicked", lambda *_: self.task and self.task.stop())
        bar.append(self.stop_button)
        hide = Gtk.Button(icon_name="go-down-symbolic", css_classes=["flat"])
        hide.connect("clicked", lambda *_: self.revealer.set_reveal_child(False))
        bar.append(hide)
        panel.append(bar)
        scroller = Gtk.ScrolledWindow(min_content_height=190, max_content_height=190)
        self.console = Gtk.TextView(editable=False, monospace=True, cursor_visible=False,
                                    css_classes=["console"], left_margin=20, right_margin=20, bottom_margin=12)
        scroller.set_child(self.console)
        self.scroller = scroller
        panel.append(scroller)
        self.revealer.set_child(panel)
        return self.revealer

    def console_append(self, line):
        buf = self.console.get_buffer()
        buf.insert(buf.get_end_iter(), line + "\n")
        if buf.get_line_count() > 4000:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_line(buf.get_line_count() - 4000)[1])
        adj = self.scroller.get_vadjustment()
        GLib.idle_add(lambda: adj.set_value(adj.get_upper()))

    def start(self, title, argv, done=None):
        if self.task:
            self.toast("Something is already running")
            return
        self.console.get_buffer().set_text("")
        self.console_title.set_label(f"{title}…")
        self.revealer.set_reveal_child(True)
        self.stop_button.set_sensitive(True)
        try:
            self.task = Task(self, title, argv, done)
        except GLib.Error as e:
            self.console_append(str(e))
            return
        if argv[:2] == ["./run.sh", "play"]:
            self.play_button.set_label("Stop")
            self.play_button.add_css_class("running")

    def task_finished(self, task, code):
        self.task = None
        self.console_title.set_label(f"{task.title}: {'done' if code == 0 else f'ended ({code})'}")
        self.stop_button.set_sensitive(False)
        self.play_button.set_label("Play")
        self.play_button.remove_css_class("running")
        self.refresh()

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text)))


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        GLib.set_application_name("Homecoming")

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        icons = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        icons.add_search_path(os.path.join(HERE, "icons"))

    def do_activate(self):
        window = self.props.active_window or Window(self)
        window.present()
        shots = os.environ.get("HOMECOMING_GUI_SNAPSHOT")
        if shots:
            # Tests: each page to SHOTS-<page>.png, then quit (HOMECOMING_GUI_PAGE: that page only).
            pages = ["home", "settings", "lab", "tools"]
            only = os.environ.get("HOMECOMING_GUI_PAGE")
            if only:
                window.stack.set_visible_child_name(only)

                def one():
                    snapshot(window, f"{shots}-{only}.png")
                    self.quit()
                    return False

                GLib.timeout_add(1500, one)
                return

            def shoot(i=0):
                if i:
                    snapshot(window, f"{shots}-{pages[i - 1]}.png")
                if i == len(pages):
                    self.quit()
                    return False
                window.stack.set_visible_child_name(pages[i])
                GLib.timeout_add(600, shoot, i + 1)
                return False

            GLib.timeout_add(1200, shoot)


def snapshot(widget, path):
    w, h = widget.get_width(), widget.get_height()
    snap = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(widget).snapshot(snap, w, h)
    node = snap.to_node()
    rect = Graphene.Rect().init(0, 0, w, h)
    renderer = Gsk.CairoRenderer()
    renderer.realize_for_display(widget.get_display())
    renderer.render_texture(node, rect).save_to_png(path)
    renderer.unrealize()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
