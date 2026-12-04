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

FILTERS = (
    ("All results", "view-grid-symbolic"),
    ("Node modules", "package-x-generic-symbolic"),
    ("Virtual environments", "folder-symbolic"),
    ("Python bytecode", "text-x-generic-symbolic"),
    ("Old caches", "document-open-recent-symbolic"),
    ("Docker images", "drive-harddisk-symbolic"),
)

CSS = b"""
@define-color ink #f0efed;
@define-color muted #b4b4af;
@define-color line #3e4140;
@define-color accent #dce9d6;

window.cleaner { background: #191b1c; color: @ink; font-family: Cantarell, sans-serif; }
.cleaner headerbar { background: #242626; color: @ink; border-bottom: 1px solid @line; }
.brand { font-weight: 800; letter-spacing: 0.4px; }
.sidebar { background: #252727; border-right: 1px solid @line; padding: 20px 12px; }
.sidebar-title, .eyebrow { color: @muted; font-size: 11px; font-weight: 800; letter-spacing: 1.4px; }
.sidebar-title, .scope { margin: 0 8px; }
.sidebar button { background: transparent; color: @ink; border: 1px solid transparent;
    box-shadow: none; padding: 8px; border-radius: 8px; font-weight: 600; }
.sidebar button:hover { background: #333736; }
.sidebar button:checked { background: #393e3a; border-color: #555e54; color: #eaf4e5; }
.hero {
    background: linear-gradient(115deg, #202521 8%, #262e2a 60%, #46554c);
    border: 1px solid #49564d; border-radius: 15px; padding: 17px 20px;
}
.headline { font-size: 30px; font-weight: 800; letter-spacing: -0.5px; }
.hero-icon { background: #35413a; color: #e2e9dd; border: 1px solid #627167;
    padding: 11px; border-radius: 999px; }
.hero-large { background: #dce9d6; color: #27392c; padding: 14px; }
.muted { color: @muted; }
.section { font-size: 17px; font-weight: 750; }
.stat { border-radius: 11px; color: #222a25; padding: 10px 12px; }
.stat.disk { background: #d6e1eb; }
.stat.folders { background: #dce9d6; }
.stat.docker { background: #f6e8b7; }
.stat.selection { background: #e7def0; }
.stat-value { font-size: 21px; font-weight: 850; }
.stat-label { font-size: 12px; font-weight: 650; }
.results { background: #212323; border: 1px solid @line; border-radius: 11px; }
.results list { background: transparent; color: @ink; }
.table-head { background: #292c2b; color: #c3c7c1; padding: 8px 14px; font-size: 11px;
    font-weight: 750; letter-spacing: 1.1px; border-bottom: 1px solid @line; }
.result { padding: 7px 13px; border-bottom: 1px solid #343735; }
.result:hover { background: #303632; }
.result.picked { background: #344138; }
.kind { font-weight: 750; color: #c5cec5; font-size: 12px; }
.path, .size { font-family: monospace; }
.size { font-weight: bold; color: @accent; }
.scan { background: @accent; color: #233128; font-weight: 800; padding: 6px 14px; }
.scan:hover { background: #edf7e9; }
.cleaner searchentry, .cleaner .footer button {
    background: #292c2b; color: @ink; border: 1px solid #494d49;
}
.cleaner .footer button:hover { background: #393f3a; }
.cleaner .footer .review { background: #dce9d6; color: #233128; border-color: #dce9d6; }
.cleaner .footer .review:hover { background: #edf7e9; }
.cleaner searchentry:disabled, .cleaner .footer button:disabled, .scan:disabled {
    background: #282a29; color: #969b96; border-color: #393d39;
}
.cleaner :focus-visible { outline: 2px solid #b9d2b3; outline-offset: -2px; }
.footer { padding-top: 9px; border-top: 1px solid @line; }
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
        self.category = None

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
        self.window.set_default_size(1060, 740)
        header = Gtk.HeaderBar()
        brand = Gtk.Box(spacing=8)
        brand.append(Gtk.Image.new_from_icon_name("drive-harddisk-symbolic"))
        brand.append(label("devCleaner", "brand"))
        header.pack_start(brand)
        self.search = Gtk.SearchEntry(width_chars=28, placeholder_text="Search names or paths…")
        self.search.update_property([Gtk.AccessibleProperty.LABEL], ["Search scan results"])
        self.search.connect("search-changed", self.update_filter)
        header.set_title_widget(self.search)
        self.window.set_titlebar(header)

        layout = Gtk.Box()
        self.window.set_child(layout)
        layout.append(self.build_sidebar())
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11, hexpand=True)
        for side in ("top", "bottom", "start", "end"):
            getattr(main, f"set_margin_{side}")(16)
        layout.append(main)

        hero = Gtk.Box(spacing=16)
        hero.add_css_class("hero")
        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        intro.append(label("STORAGE OVERVIEW", "eyebrow"))
        headline = label("Developer cleanup", "headline")
        headline.set_wrap(True)
        intro.append(headline)
        detail = label("Find generated files and choose what to clear.", "muted")
        detail.set_wrap(True)
        intro.append(detail)
        actions = Gtk.Box(spacing=8, margin_top=4)
        self.scan = Gtk.Button(label="Scan home")
        self.scan.add_css_class("scan")
        self.scan.connect("clicked", self.start_scan)
        actions.append(self.scan)
        self.spinner = Gtk.Spinner()
        actions.append(self.spinner)
        intro.append(actions)
        hero.append(intro)
        artwork = Gtk.Grid(column_spacing=6, row_spacing=6, valign=Gtk.Align.CENTER)
        for symbol, col, row, large in (
            ("folder-symbolic", 0, 0, False),
            ("drive-harddisk-symbolic", 1, 0, True),
            ("package-x-generic-symbolic", 0, 1, False),
            ("document-open-recent-symbolic", 2, 1, False),
        ):
            image = Gtk.Image.new_from_icon_name(symbol)
            image.set_pixel_size(31 if large else 18)
            image.add_css_class("hero-icon")
            if large:
                image.add_css_class("hero-large")
            artwork.attach(image, col, row, 1, 2 if large else 1)
        hero.append(artwork)
        main.append(hero)

        stats = Gtk.Box(spacing=9, homogeneous=True)
        self.metric = self.add_stat(stats, "Folder disk usage", "disk", "drive-harddisk-symbolic")
        self.folder_count = self.add_stat(stats, "Folders found", "folders", "folder-symbolic")
        self.image_count = self.add_stat(stats, "Docker images", "docker", "package-x-generic-symbolic")
        self.selected_count = self.add_stat(stats, "Selected items", "selection", "object-select-symbolic")
        main.append(stats)

        self.results_title = label("Scan results", "section")
        main.append(self.results_title)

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

    def build_sidebar(self):
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, width_request=176)
        sidebar.add_css_class("sidebar")
        sidebar.append(label("SCAN CATEGORIES", "sidebar-title"))
        group = None
        for (title, icon), category in zip(FILTERS, (None, *CATEGORIES)):
            button = Gtk.ToggleButton()
            row = Gtk.Box(spacing=8)
            row.append(Gtk.Image.new_from_icon_name(icon))
            row.append(label(title))
            button.set_child(row)
            if group is None:
                group = button
                button.set_active(True)
            else:
                button.set_group(group)
            button.connect("toggled", self.change_category, category)
            sidebar.append(button)
        spacer = Gtk.Box(vexpand=True)
        sidebar.append(spacer)
        sidebar.append(label("SCAN LOCATION", "sidebar-title"))
        scope = label(str(self.home), "path", "muted", "scope")
        scope.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        scope.set_tooltip_text(str(self.home))
        sidebar.append(scope)
        return sidebar

    @staticmethod
    def add_stat(container, title, style, symbol):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("stat")
        card.add_css_class(style)
        icon = Gtk.Image.new_from_icon_name(symbol)
        icon.set_halign(Gtk.Align.START)
        card.append(icon)
        value = label("—", "stat-value")
        card.append(value)
        caption = label(title, "stat-label")
        caption.set_wrap(True)
        card.append(caption)
        container.append(card)
        return value

    def change_category(self, button, category):
        if button.get_active():
            self.category = category
            self.results_title.set_text(category or "Scan results")
            self.update_filter()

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
        self.folder_count.set_text(str(len(folders)))
        self.image_count.set_text(str(len(items) - len(folders)) if self.engine else "—")
        self.update_empty()
        self.update_controls()

    def visible_row(self, row):
        return (self.category is None or row.item.category == self.category) and self.query in row.search_text

    def update_filter(self, *_args):
        self.query = self.search.get_text().strip().casefold()
        self.update_empty()
        self.results.invalidate_filter()

    def update_empty(self):
        if self.busy and not self.scanned:
            title, detail = "Scanning your home folder…", "This may take a moment on large drives."
        elif not self.scanned:
            title, detail = "Ready to scan", "Find dependencies, Python environments, caches, and Docker images."
        elif self.query or self.category:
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
        self.selected_count.set_text(str(selected))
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
        dialog.add_css_class("cleaner")
        dialog.set_default_size(575, 350)
        panel = dialog.get_content_area()
        panel.set_spacing(12)
        for side in ("top", "bottom", "start", "end"):
            getattr(panel, f"set_margin_{side}")(16)
        instructions = label("\n".join(actions))
        instructions.set_wrap(True)
        panel.append(instructions)
        review = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        review.add_css_class("results")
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
