#!/usr/bin/env python3
"""Native GTK desktop interface for devCleaner."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import TimeoutExpired

import gi
import sys

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from cleaner import CATEGORIES, cleanup, docker_images, scan_home

CSS = b"""
window { background: #121815; color: #eef5e9; }
headerbar { background: #19211c; color: #eef5e9; }
.hero { background: #202c23; border: 1px solid #354739; border-radius: 16px; padding: 22px; }
.eyebrow, .size { font-family: monospace; font-weight: bold; color: #b5ec92; }
.headline { font-family: serif; font-size: 34px; font-weight: bold; }
.metric { font-family: monospace; font-size: 32px; font-weight: bold; color: #b5ec92; }
.muted { color: #a9b9ac; }
.results { background: #19211c; border: 1px solid #354739; border-radius: 12px; }
.result { padding: 10px 14px; border-bottom: 1px solid #2d3a30; }
.result:hover { background: #222f26; }
.scan { background: #b5ec92; color: #172315; font-weight: bold; }
.scan:disabled { background: #354739; color: #a9b9ac; }
"""


def pretty(size):
    return GLib.format_size_full(size, GLib.FormatSizeFlags.IEC_UNITS)


def label(text, *classes):
    widget = Gtk.Label(label=text, xalign=0)
    for name in classes:
        widget.add_css_class(name)
    return widget


class CleanerApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.ilyas_bkgo.DevCleaner",
                         flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.home = Path.home().resolve()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.items = []
        self.rows = {}
        self.selected = set()
        self.engine = None
        self.busy = False

    def do_activate(self):
        if self.get_active_window():
            self.get_active_window().present()
            return

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.window = Gtk.ApplicationWindow(application=self, title="devCleaner")
        self.window.set_default_size(880, 650)
        self.window.set_titlebar(Gtk.HeaderBar())

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ("top", "bottom", "start", "end"):
            getattr(main, f"set_margin_{side}")(20)
        self.window.set_child(main)

        hero = Gtk.Box(spacing=24)
        hero.add_css_class("hero")
        main.append(hero)
        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        intro.append(label("HOME FOLDER", "eyebrow"))
        intro.append(label("Developer storage", "headline"))
        intro.append(label("Find generated files and choose what to clear.", "muted"))
        hero.append(intro)
        totals = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        self.metric = label("—", "metric")
        totals.append(self.metric)
        totals.append(label("Listed folder size", "muted"))
        hero.append(totals)

        toolbar = Gtk.Box(spacing=10)
        self.scan = Gtk.Button(label="Scan home")
        self.scan.add_css_class("scan")
        self.scan.connect("clicked", self.start_scan)
        toolbar.append(self.scan)
        self.filter = Gtk.DropDown.new_from_strings(["All categories", *CATEGORIES])
        self.filter.connect("notify::selected", self.update_filter)
        toolbar.append(self.filter)
        self.spinner = Gtk.Spinner()
        toolbar.append(self.spinner)
        main.append(toolbar)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add_css_class("results")
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results.set_filter_func(self.visible_row)
        self.empty = label("Scan your home folder to find cleanup candidates.", "muted")
        self.empty.set_margin_top(25)
        self.empty.set_margin_bottom(25)
        self.empty.set_halign(Gtk.Align.CENTER)
        self.results.set_placeholder(self.empty)
        scroller.set_child(self.results)
        main.append(scroller)

        self.status = label("Ready to scan.", "muted")
        self.status.set_wrap(True)
        main.append(self.status)

        footer = Gtk.Box(spacing=10)
        self.summary = label("0 selected", "size")
        self.summary.set_hexpand(True)
        footer.append(self.summary)
        self.clear = Gtk.Button(label="Clear selection")
        self.clear.connect("clicked", self.clear_selection)
        footer.append(self.clear)
        self.remove = Gtk.Button(label="Review cleanup")
        self.remove.add_css_class("destructive-action")
        self.remove.connect("clicked", self.confirm)
        footer.append(self.remove)
        main.append(footer)
        self.update_controls()
        self.window.present()

    def set_busy(self, busy):
        self.busy = busy
        self.spinner.set_spinning(busy)
        self.update_controls()

    def run_task(self, work, finish):
        self.set_busy(True)
        self.hold()

        def receive(future):
            try:
                finish(future.result())
            except Exception as error:
                self.status.set_text(f"Operation failed. {error}")
            finally:
                self.set_busy(False)
                self.release()
            return GLib.SOURCE_REMOVE

        self.pool.submit(work).add_done_callback(lambda future: GLib.idle_add(receive, future))

    def start_scan(self, _button):
        self.status.set_text("Scanning folders and checking Docker…")

        def work():
            items, skipped = scan_home(self.home)
            try:
                engine, images = docker_images()
                return items + images, skipped, engine, ""
            except FileNotFoundError:
                return items, skipped, None, "Docker CLI unavailable."
            except (OSError, RuntimeError, ValueError, KeyError, TimeoutExpired):
                return items, skipped, None, "Docker scan unavailable. Check that the daemon is running and accessible."

        def finish(result):
            items, skipped, self.engine, message = result
            self.selected.clear()
            self.show_items(items)
            status = f"{len(items)} candidates found."
            if skipped:
                status += f" {skipped} unreadable or out-of-scope entries skipped."
            self.status.set_text(f"{status} {message}".strip())

        self.run_task(work, finish)

    @staticmethod
    def location(item, home):
        if item.identity is None:
            return item.location
        return str(Path("~") / Path(item.location).relative_to(home))

    def show_items(self, items):
        for row, _check in self.rows.values():
            self.results.remove(row)
        self.rows.clear()
        self.items = sorted(items, key=lambda item: (-item.size, item.location))
        self.empty.set_text("No candidates in this view.")
        for item in self.items:
            row = Gtk.ListBoxRow(activatable=False)
            row.category = item.category
            content = Gtk.Box(spacing=12)
            content.add_css_class("result")
            check = Gtk.CheckButton()
            check.set_active(item in self.selected)
            path = self.location(item, self.home)
            check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {path}"])
            check.connect("toggled", self.toggle, item)
            content.append(check)
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            details.append(label(item.category, "muted"))
            location = label(path)
            location.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            location.set_tooltip_text(item.location)
            details.append(location)
            content.append(details)
            content.append(label(pretty(item.size), "size"))
            row.set_child(content)
            self.rows[item] = (row, check)
            self.results.append(row)
        self.metric.set_text(pretty(sum(item.size for item in items if item.identity is not None)))
        self.update_controls()

    def visible_row(self, row):
        selected = self.filter.get_selected()
        return selected == 0 or row.category == CATEGORIES[selected - 1]

    def update_filter(self, *_args):
        self.results.invalidate_filter()

    def toggle(self, check, item):
        if check.get_active():
            self.selected.add(item)
        else:
            self.selected.discard(item)
        self.update_controls()

    def update_controls(self):
        selected = len(self.selected)
        size = sum(item.size for item in self.selected if item.identity is not None)
        self.summary.set_text(f"{selected} selected · {pretty(size)} in folders" if selected else "0 selected")
        self.scan.set_sensitive(not self.busy)
        self.results.set_sensitive(not self.busy)
        self.clear.set_sensitive(bool(selected) and not self.busy)
        self.remove.set_sensitive(bool(selected) and not self.busy)

    def clear_selection(self, _button):
        for item in tuple(self.selected):
            self.rows[item][1].set_active(False)

    def confirm(self, _button):
        selected = [item for item in self.items if item in self.selected]
        folders = sum(item.identity is not None for item in selected)
        images = len(selected) - folders
        actions = []
        if folders:
            actions.append(f"Move {folders} selected folder(s) to Trash.")
        if images:
            actions.append(f"Permanently remove {images} selected dangling Docker image(s).")
        locations = [self.location(item, self.home) for item in selected]
        preview = "\n".join(locations[:8])
        if len(locations) > 8:
            preview += f"\n…and {len(locations) - 8} more"
        dialog = Gtk.MessageDialog(
            transient_for=self.window, modal=True, text="Clean up selected items?",
            secondary_text="\n".join(actions) + "\n\n" + preview,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Clean up", Gtk.ResponseType.OK).add_css_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def response(widget, answer):
            widget.destroy()
            if answer == Gtk.ResponseType.OK:
                self.start_cleanup(selected)

        dialog.connect("response", response)
        dialog.present()

    def start_cleanup(self, selected):
        self.status.set_text("Cleaning up selected items…")

        def trash(path):
            Gio.File.new_for_path(path).trash(None)

        def finish(result):
            removed, failures = result
            removed = set(removed)
            self.selected.difference_update(removed)
            self.show_items([item for item in self.items if item not in removed])
            self.status.set_text(f"Cleaned up {len(removed)} items. {len(failures)} failed.")
            if failures:
                details = "\n\n".join(
                    f"{self.location(item, self.home)}\n{error}" for item, error in failures[:5]
                )
                if len(failures) > 5:
                    details += f"\n\n…and {len(failures) - 5} more."
                dialog = Gtk.MessageDialog(
                    transient_for=self.window, modal=True, text="Some items could not be cleaned up",
                    secondary_text=details, buttons=Gtk.ButtonsType.CLOSE,
                )
                dialog.connect("response", lambda widget, _answer: widget.destroy())
                dialog.present()

        self.run_task(lambda: cleanup(selected, self.home, self.engine, trash), finish)

    def do_shutdown(self):
        self.pool.shutdown(wait=False)
        Gtk.Application.do_shutdown(self)


if __name__ == "__main__":
    if Gdk.Display.get_default() is None:
        sys.exit("devCleaner requires a graphical Linux desktop session.")
    raise SystemExit(CleanerApp().run())
