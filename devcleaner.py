#!/usr/bin/env python3
"""Native GTK desktop interface for devCleaner."""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import TimeoutExpired

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from cleaner import CATEGORIES, cleanup, docker_images, scan_home

APP_ID = "io.github.ilyas_bkgo.DevCleaner"

CSS = b"""
@define-color ink #e8edf4;
@define-color muted #a4b2c5;
@define-color line #2c3b50;
@define-color accent #9de8cb;

window.cleaner { background: #111822; color: @ink; }
.cleaner headerbar { background: #151e2b; color: @ink; border-bottom: 1px solid @line; }
.brand { font-weight: 800; letter-spacing: 0.4px; }
.hero {
    background: linear-gradient(112deg, #1c2f42, #192639 68%, #172330);
    border: 1px solid #34485f;
    border-radius: 18px;
    padding: 22px 24px;
}
.eyebrow { color: #b8c9de; font-size: 11px; font-weight: 800; letter-spacing: 2px; }
.headline { font-family: "C059", serif; font-size: 34px; font-weight: bold; }
.meter { border-left: 1px solid #3a5268; padding-left: 22px; }
.metric { font-family: monospace; font-size: 29px; font-weight: 800; color: @accent; }
.muted { color: @muted; }
.section { font-size: 17px; font-weight: 800; }
.results { background: #161f2c; border: 1px solid @line; border-radius: 13px; }
.results list { background: transparent; color: @ink; }
.table-head { background: #1c2838; color: #b8c9de; padding: 9px 16px; font-size: 11px;
    font-weight: 800; letter-spacing: 1.2px; border-bottom: 1px solid @line; }
.result { padding: 8px 15px; border-bottom: 1px solid #273549; }
.result:hover { background: #213047; }
.result.picked { background: #1d383c; }
.kind { font-weight: 700; color: #bac9df; font-size: 12px; }
.path, .size { font-family: monospace; }
.size { font-weight: bold; color: @accent; }
.scan { background: @accent; color: #142821; font-weight: 800; padding: 7px 16px; }
.scan:hover { background: #baf5dd; }
.cleaner searchentry, .cleaner dropdown button, .cleaner .footer button {
    background: #1b2839; color: @ink; border: 1px solid #3d5067;
}
.cleaner dropdown button:hover, .cleaner .footer button:hover { background: #273b52; }
.cleaner .footer .review { background: #264d49; color: #ddfff2; border-color: #4a8075; }
.cleaner .footer .review:hover { background: #33635b; }
.cleaner searchentry:disabled, .cleaner dropdown button:disabled, .cleaner .footer button:disabled {
    background: #19222e; color: #8291a4; border-color: #293749;
}
.scan:disabled { background: #2a3d49; color: #b0becd; }
.cleaner :focus-visible { outline: 2px solid @accent; outline-offset: -2px; }
.footer { padding-top: 11px; border-top: 1px solid @line; }
.empty-icon { color: @accent; }
.empty-title { font-weight: 800; font-size: 17px; }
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
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.home = Path.home().resolve()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.items = []
        self.rows = {}
        self.selected = set()
        self.engine = None
        self.busy = False
        self.scanned = False
        self.query = ""

    def do_activate(self):
        if self.get_active_window():
            self.get_active_window().present()
            return

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        self.window = Gtk.ApplicationWindow(application=self, title="devCleaner")
        self.window.add_css_class("cleaner")
        self.window.set_icon_name("drive-harddisk")
        self.window.set_default_size(900, 660)
        header = Gtk.HeaderBar()
        brand = Gtk.Box(spacing=8)
        brand.append(Gtk.Image.new_from_icon_name("drive-harddisk-symbolic"))
        brand.append(label("devCleaner", "brand"))
        header.set_title_widget(brand)
        self.window.set_titlebar(header)

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        for side in ("top", "bottom", "start", "end"):
            getattr(main, f"set_margin_{side}")(20)
        self.window.set_child(main)

        hero = Gtk.Box(spacing=22)
        hero.add_css_class("hero")
        main.append(hero)
        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        intro.append(label("LOCAL STORAGE", "eyebrow"))
        intro.append(label("Developer cleanup", "headline"))
        scope = label(str(self.home), "path", "muted")
        scope.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        scope.set_tooltip_text(str(self.home))
        intro.append(scope)
        hero.append(intro)
        totals = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, valign=Gtk.Align.CENTER)
        totals.add_css_class("meter")
        totals.append(label("FOLDER DISK USAGE", "eyebrow"))
        self.metric = label("—", "metric")
        totals.append(self.metric)
        self.tally = label("Scan to measure disk usage", "muted")
        totals.append(self.tally)
        hero.append(totals)

        toolbar = Gtk.Box(spacing=9)
        title = label("Scan results", "section")
        title.set_hexpand(True)
        toolbar.append(title)
        self.spinner = Gtk.Spinner()
        toolbar.append(self.spinner)
        self.scan = Gtk.Button(label="Scan home")
        self.scan.add_css_class("scan")
        self.scan.connect("clicked", self.start_scan)
        toolbar.append(self.scan)
        main.append(toolbar)

        filters = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry(hexpand=True, placeholder_text="Search names or paths…")
        self.search.update_property([Gtk.AccessibleProperty.LABEL], ["Search scan results"])
        self.search.connect("search-changed", self.update_filter)
        filters.append(self.search)
        self.filter = Gtk.DropDown.new_from_strings(["All categories", *CATEGORIES])
        self.filter.update_property([Gtk.AccessibleProperty.LABEL], ["Filter by category"])
        self.filter.connect("notify::selected", self.update_filter)
        filters.append(self.filter)
        main.append(filters)

        table = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        table.add_css_class("results")
        columns = Gtk.Box()
        columns.add_css_class("table-head")
        name = label("TYPE / LOCATION")
        name.set_hexpand(True)
        columns.append(name)
        columns.append(label("SIZE"))
        table.append(columns)
        scroller = Gtk.ScrolledWindow(vexpand=True, min_content_height=170)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results.set_filter_func(self.visible_row)
        self.results.connect("row-activated", self.activate_row)
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, valign=Gtk.Align.CENTER)
        empty.set_size_request(-1, 155)
        icon = Gtk.Image.new_from_icon_name("system-search-symbolic")
        icon.set_pixel_size(28)
        icon.add_css_class("empty-icon")
        empty.append(icon)
        self.empty_title = label("", "empty-title")
        self.empty_detail = label("", "muted")
        for widget in (self.empty_title, self.empty_detail):
            widget.set_halign(Gtk.Align.CENTER)
            widget.set_justify(Gtk.Justification.CENTER)
            widget.set_wrap(True)
            empty.append(widget)
        self.results.set_placeholder(empty)
        scroller.set_child(self.results)
        table.append(scroller)
        main.append(table)

        self.status = label("Folders move to Trash after you confirm cleanup.", "muted")
        self.status.set_wrap(True)
        main.append(self.status)

        footer = Gtk.Box(spacing=10)
        footer.add_css_class("footer")
        self.summary = label("0 selected", "size")
        self.summary.set_wrap(True)
        self.summary.set_hexpand(True)
        footer.append(self.summary)
        self.clear = Gtk.Button(label="Clear selection")
        self.clear.connect("clicked", self.clear_selection)
        footer.append(self.clear)
        self.remove = Gtk.Button(label="Review cleanup")
        self.remove.add_css_class("review")
        self.remove.connect("clicked", self.confirm)
        footer.append(self.remove)
        main.append(footer)
        self.update_empty()
        self.update_controls()
        self.window.present()

    def set_busy(self, busy):
        self.busy = busy
        self.spinner.set_spinning(busy)
        self.update_empty()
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
            self.scanned = True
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
        path = str(Path("~") / Path(item.location).relative_to(home))
        return path.encode("utf-8", "replace").decode("utf-8")

    def show_items(self, items):
        for row, _check in self.rows.values():
            self.results.remove(row)
        self.rows.clear()
        self.items = sorted(items, key=lambda item: (-item.size, item.location))
        for item in self.items:
            row = Gtk.ListBoxRow()
            row.item = item
            row.search_text = f"{item.location} {item.category}".casefold()
            content = Gtk.Box(spacing=12)
            content.add_css_class("result")
            if item in self.selected:
                content.add_css_class("picked")
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            check.set_active(item in self.selected)
            path = self.location(item, self.home)
            check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {path}"])
            check.connect("toggled", self.toggle, item)
            content.append(check)
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            details.append(label(item.category, "kind"))
            location = label(path, "path")
            location.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            location.set_tooltip_text(path)
            details.append(location)
            content.append(details)
            content.append(label(pretty(item.size), "size"))
            row.set_child(content)
            self.rows[item] = (row, check)
            self.results.append(row)
        folders = [item for item in items if item.identity is not None]
        self.metric.set_text(pretty(sum(item.size for item in folders)))
        self.tally.set_text(f"{len(folders)} folders · {len(items) - len(folders)} Docker images")
        self.update_empty()
        self.update_controls()

    def visible_row(self, row):
        category = self.filter.get_selected()
        return (category == 0 or row.item.category == CATEGORIES[category - 1]) and self.query in row.search_text

    def update_filter(self, *_args):
        self.query = self.search.get_text().strip().casefold()
        self.update_empty()
        self.results.invalidate_filter()

    def update_empty(self):
        if self.busy and not self.scanned:
            title, detail = "Scanning your home folder…", "This may take a moment on large drives."
        elif not self.scanned:
            title, detail = "Ready to scan", "Find dependencies, Python environments, caches, and Docker images."
        elif self.query or self.filter.get_selected():
            title, detail = "No matching items", "Try a different search or category."
        else:
            title, detail = "No cleanup candidates", "Run another scan when you want to check again."
        self.empty_title.set_text(title)
        self.empty_detail.set_text(detail)

    def activate_row(self, _list, row):
        check = self.rows[row.item][1]
        check.set_active(not check.get_active())

    def toggle(self, check, item):
        content = self.rows[item][0].get_child()
        if check.get_active():
            self.selected.add(item)
            content.add_css_class("picked")
        else:
            self.selected.discard(item)
            content.remove_css_class("picked")
        self.update_controls()

    def update_controls(self):
        selected = len(self.selected)
        size = sum(item.size for item in self.selected if item.identity is not None)
        self.summary.set_text(f"{selected} selected · {pretty(size)} in folders" if selected else "0 selected")
        self.scan.set_label("Scan again" if self.scanned else "Scan home")
        self.scan.set_sensitive(not self.busy)
        self.results.set_sensitive(not self.busy)
        self.search.set_sensitive(bool(self.items))
        self.filter.set_sensitive(bool(self.items))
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
        dialog = Gtk.Dialog(title="Review cleanup", transient_for=self.window, modal=True)
        dialog.set_default_size(575, 350)
        panel = dialog.get_content_area()
        panel.set_spacing(12)
        for side in ("top", "bottom", "start", "end"):
            getattr(panel, f"set_margin_{side}")(16)
        instructions = label("\n".join(actions))
        instructions.set_wrap(True)
        panel.append(instructions)
        review = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        for item in selected:
            path = label(self.location(item, self.home), "path")
            path.set_wrap(True)
            path.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            path.set_selectable(True)
            path.set_margin_top(5)
            path.set_margin_bottom(5)
            review.append(Gtk.ListBoxRow(child=path, activatable=False, selectable=False))
        scroll = Gtk.ScrolledWindow(child=review, vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        panel.append(scroll)
        cancel = dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        action = "Remove selected" if images else "Move to Trash"
        dialog.add_button(action, Gtk.ResponseType.OK).add_css_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        cancel.grab_focus()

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
