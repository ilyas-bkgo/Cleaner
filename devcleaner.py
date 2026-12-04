#!/usr/bin/env python3
"""Native GTK desktop interface for devCleaner."""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import NamedTemporaryFile
from threading import Event

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from cleaner import CATEGORIES, RECENT_AGE, ScanCancelled, cleanup, docker_images, open_absolute, scan_home

APP_ID = "io.github.ilyas_bkgo.DevCleaner"

FILTER_ICONS = (
    "view-grid-symbolic", "package-x-generic-symbolic", "folder-symbolic",
    "text-x-generic-symbolic", "document-open-recent-symbolic", "applications-engineering-symbolic",
    "folder-open-symbolic", "utilities-terminal-symbolic", "drive-harddisk-symbolic",
)
SORTS = (
    ("Project / Location", lambda item: item.name.casefold(), 0),
    ("Type", lambda item: item.category, 148),
    ("Last modified", lambda item: item.modified, 120),
    ("Size", lambda item: item.size, 99),
)

CSS = b"""
@define-color canvas #101010;
@define-color panel #171717;
@define-color raised #222222;
@define-color ink #f2f2f2;
@define-color muted #adadad;
@define-color line #303030;
@define-color focus #78b5ff;
@define-color metal #ededed;

window.cleaner { background: @canvas; color: @ink; font-family: "Adwaita Sans", "Noto Sans", Cantarell, sans-serif; }
.cleaner headerbar { background: #191919; color: @ink; border-bottom: 1px solid @line; }
.brand { font-weight: 800; letter-spacing: -0.2px; }
.sidebar { background: #191919; border-right: 1px solid @line; padding: 20px 12px; }
.sidebar-title { color: @muted; font-size: 11px; font-weight: 800; letter-spacing: 1.4px; }
.sidebar-title, .scope { margin: 0 8px; }

.cleaner button {
    background: @panel; color: @ink; border: 1px solid @line;
    border-radius: 7px; box-shadow: none; padding: 5px 11px;
}
.cleaner button:hover { background: #303030; border-color: #535353; }
.cleaner button:active { background: #222222; }
.cleaner button:disabled { background: #222222; color: #969696; border-color: #303030; }
.cleaner windowcontrols button {
    background: transparent; border-color: transparent; padding: 0; min-width: 28px; min-height: 28px;
}
.cleaner windowcontrols button:hover { background: #303030; }
.cleaner .sidebar button { background: transparent; border-color: transparent; padding: 8px; }
.cleaner .sidebar button:hover { background: #232323; }
.cleaner .sidebar button:checked { background: #17283d; border-color: #315575; color: #eaf3ff; }
.cleaner .sidebar button:checked image { color: @focus; }
.sidebar image { color: #c3c3c3; }
.brand-mark { background: #2a2a2a; color: #f1f1f1; border-radius: 6px; padding: 5px; }

.hero {
    background: #191919;
    border: 1px solid #373737; border-radius: 8px; padding: 12px 15px;
    box-shadow: inset 0 1px alpha(white, 0.05);
}
.headline { font-size: 23px; font-weight: 700; letter-spacing: -0.55px; }
.muted { color: @muted; }
.section { font-size: 16px; font-weight: 700; }
.stat {
    background: @raised; color: @ink; border: 1px solid @line; border-radius: 7px;
    padding: 10px 12px; box-shadow: 0 2px 3px alpha(black, 0.18);
}
.stat image { color: #c6c6c6; background: #2c2c2c; padding: 5px; border-radius: 5px; }
.stat.disk { border-color: #454545; }
.stat.disk image, .stat.selection image { color: @focus; }
.stat-value { font-size: 23px; font-weight: 650; letter-spacing: -0.35px; }
.stat-label { color: @muted; font-size: 12px; font-weight: 500; }

.results { background: @panel; border: 1px solid @line; border-radius: 9px; }
.results list { background: transparent; color: @ink; }
.table-head { background: #1d1d1d; color: @muted; padding: 7px 14px; font-size: 11px;
    font-weight: 750; letter-spacing: 0.8px; border-bottom: 1px solid @line; }
.cleaner .column-button { background: transparent; color: @muted; border-color: transparent; padding: 3px; }
.cleaner .column-button:hover { background: #2d2d2d; color: @ink; }
.cleaner .column-button.sorted { color: #91c4ff; }
.project-name { font-weight: 650; }
.item-path { font-size: 11px; }
.result { padding: 7px 13px; border-bottom: 1px solid #2a2a2a; }
.result:hover { background: #252525; }
.result.picked { background: #17283d; box-shadow: inset 2px 0 #4298ff; }
.result.picked:hover { background: #1c354f; }
.kind { font-weight: 700; color: #c4c4c4; font-size: 12px; }
.path { font-family: "Adwaita Mono", monospace; }
.size { font-weight: bold; color: @metal; }

.cleaner .scan, .cleaner .review {
    background: #075acb; color: #ffffff; border-color: #2877df; font-weight: 700;
}
.cleaner .scan:hover, .cleaner .review:hover { background: #1063d3; border-color: #438bea; }
.cleaner .scan:active, .cleaner .review:active { background: #084ba8; }
.cleaner .scan:disabled, .cleaner .review:disabled {
    background: #222222; color: #969696; border-color: @line;
}
.cleaner button.destructive-action { background: #602333; color: #ffe8ec; border-color: #a14659; }
.cleaner button.destructive-action:hover { background: #792c40; border-color: #bc6273; }
.cleaner button.destructive-action:disabled { background: #21191d; color: #a08991; border-color: #3a2b31; }
.cleaner searchentry, .cleaner entry, .cleaner textview text {
    background: #121212; color: @ink; border-color: #363636;
}
.cleaner searchentry:disabled { color: #969696; }
.cleaner checkbutton check { background: #181818; border-color: #757575; }
.cleaner checkbutton check:checked, .cleaner checkbutton check:indeterminate {
    background: #0863d6; color: white; border-color: #4a92ec;
}
.cleaner checkbutton check:disabled { opacity: 0.55; }
.cleaner progressbar progress { background: #78b5ff; border-color: #78b5ff; }
.cleaner :focus-visible { outline: 2px solid @focus; outline-offset: -2px; }
.footer { padding-top: 9px; border-top: 1px solid @line; }
.empty-icon { color: @focus; }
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
        self.config = Path(GLib.get_user_config_dir()) / "devcleaner" / "settings.json"
        self.log = Path(GLib.get_user_state_dir()) / "devcleaner" / "trash.jsonl"
        self.home = Path.home().resolve()
        self.ignore = ()
        self.settings_error = ""
        try:
            config = json.loads(self.config.read_text(encoding="utf-8"))
            self.home, self.ignore = self.parse_settings(config["root"], config.get("ignore", []))
        except FileNotFoundError:
            pass
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            self.settings_error = f"Could not load scan settings. {error}"
        self.scan_cancel = None
        self.scan_pulse = 0
        self.size_cache = {}
        self.sort_column = 2
        self.descending = False
        self.bulk = False
        self.header_handler = None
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
        brand_icon = Gtk.Image.new_from_icon_name("drive-harddisk-symbolic")
        brand_icon.add_css_class("brand-mark")
        brand.append(brand_icon)
        brand.append(label("devCleaner", "brand"))
        header.pack_start(brand)
        self.search = Gtk.SearchEntry(width_chars=28, placeholder_text="Search names or paths…")
        self.search.update_property([Gtk.AccessibleProperty.LABEL], ["Search scan results"])
        self.search.connect("search-changed", self.update_filter)
        header.set_title_widget(self.search)
        self.settings = Gtk.Button(icon_name="emblem-system-symbolic")
        self.settings.set_tooltip_text("Settings")
        self.settings.update_property([Gtk.AccessibleProperty.LABEL], ["Settings"])
        self.settings.connect("clicked", self.show_settings)
        header.pack_end(self.settings)
        self.window.set_titlebar(header)

        layout = Gtk.Box()
        self.window.set_child(layout)
        layout.append(self.build_sidebar())
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11, hexpand=True)
        for side in ("top", "bottom", "start", "end"):
            getattr(main, f"set_margin_{side}")(16)
        layout.append(main)

        hero = Gtk.Box(spacing=12)
        hero.add_css_class("hero")
        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        intro.append(label("Developer cleanup", "headline"))
        detail = label("Review generated files before clearing them.", "muted")
        detail.set_wrap(True)
        intro.append(detail)
        hero.append(intro)
        self.scan = Gtk.Button(label="Scan location", valign=Gtk.Align.CENTER)
        self.scan.add_css_class("scan")
        self.scan.connect("clicked", self.start_scan)
        hero.append(self.scan)
        main.append(hero)

        self.progress_row = Gtk.Box(spacing=8, visible=False)
        self.progress = Gtk.ProgressBar(hexpand=True, show_text=True, valign=Gtk.Align.CENTER)
        self.progress_row.append(self.progress)
        self.cancel_scan = Gtk.Button(label="Cancel scan")
        self.cancel_scan.connect("clicked", self.stop_scan)
        self.progress_row.append(self.cancel_scan)
        main.append(self.progress_row)

        stats = Gtk.Box(spacing=9, homogeneous=True)
        self.metric = self.add_stat(stats, "Estimated reclaimable · folders", "disk", "drive-harddisk-symbolic")
        self.folder_count = self.add_stat(stats, "Folders found", None, "folder-symbolic")
        self.image_count = self.add_stat(stats, "Docker images", None, "package-x-generic-symbolic")
        self.selected_count = self.add_stat(stats, "Selected items", "selection", "object-select-symbolic")
        main.append(stats)

        results_heading = Gtk.Box(spacing=8)
        self.results_title = label("Scan results", "section")
        self.results_title.set_hexpand(True)
        results_heading.append(self.results_title)
        self.select_category = Gtk.Button(label="Select all in category", visible=False)
        self.select_category.connect("clicked", self.select_all_category)
        results_heading.append(self.select_category)
        main.append(results_heading)

        table = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        table.add_css_class("results")
        columns = Gtk.Box(spacing=9)
        columns.add_css_class("table-head")
        self.select_visible = Gtk.CheckButton(width_request=23)
        self.select_visible.set_tooltip_text("Select all visible results")
        self.select_visible.update_property([Gtk.AccessibleProperty.LABEL], ["Select all visible results"])
        self.header_handler = self.select_visible.connect("toggled", self.select_all_visible)
        columns.append(self.select_visible)
        self.sort_buttons = []
        for index, (title, _, width) in enumerate(SORTS):
            button = Gtk.Button(label=title, width_request=width, hexpand=index == 0)
            button.add_css_class("column-button")
            if index == 2:
                button.set_tooltip_text("Newest change inside each folder. Docker uses the image creation date.")
            button.connect("clicked", self.change_sort, index)
            self.sort_buttons.append(button)
            columns.append(button)
        self.update_sort_labels()
        table.append(columns)
        scroller = Gtk.ScrolledWindow(vexpand=True, min_content_height=120)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results.set_filter_func(self.visible_row)
        self.results.set_sort_func(self.compare_rows)
        self.results.connect("row-activated", self.activate_row)
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, valign=Gtk.Align.CENTER)
        empty.set_size_request(-1, 105)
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

        self.status = label(self.settings_error or "Folders move to Trash after you confirm cleanup.", "muted")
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
        for category, icon in zip((None, *CATEGORIES), FILTER_ICONS):
            title = category or "All results"
            button = Gtk.ToggleButton()
            row = Gtk.Box(spacing=9)
            image = Gtk.Image.new_from_icon_name(icon)
            image.set_pixel_size(16)
            row.append(image)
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
        self.scope = label(str(self.home), "path", "muted", "scope")
        self.scope.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.scope.set_tooltip_text(str(self.home))
        sidebar.append(self.scope)
        return sidebar

    @staticmethod
    def add_stat(container, title, style, symbol):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("stat")
        if style:
            card.add_css_class(style)
        top = Gtk.Box(spacing=8)
        icon = Gtk.Image.new_from_icon_name(symbol)
        icon.set_pixel_size(16)
        icon.set_valign(Gtk.Align.START)
        top.append(icon)
        caption = label(title, "stat-label")
        caption.set_wrap(True)
        top.append(caption)
        card.append(top)
        value = label("—", "stat-value")
        card.append(value)
        container.append(card)
        return value

    def change_category(self, button, category):
        if button.get_active():
            self.category = category
            self.results_title.set_text(category or "Scan results")
            self.update_filter()

    def set_busy(self, busy):
        self.busy = busy
        self.update_empty()
        self.update_controls()

    def run_task(self, work, finish):
        self.set_busy(True)
        self.hold()

        def receive(future):
            try:
                finish(future.result())
            except ScanCancelled:
                finish(None)
            except Exception as error:
                self.status.set_text(f"Operation failed. {error}")
            finally:
                if self.scan_cancel is not None:
                    self.scan_cancel = None
                    GLib.source_remove(self.scan_pulse)
                    self.progress_row.set_visible(False)
                self.set_busy(False)
                self.release()
            return GLib.SOURCE_REMOVE

        self.pool.submit(work).add_done_callback(lambda future: GLib.idle_add(receive, future))

    def start_scan(self, _button):
        self.status.set_text("Scanning selected location…")
        self.scan_cancel = token = Event()
        self.progress.set_text("Starting scan…")
        self.progress_row.set_visible(True)
        self.cancel_scan.set_sensitive(True)

        def pulse():
            self.progress.pulse()
            return GLib.SOURCE_CONTINUE

        self.scan_pulse = GLib.timeout_add(100, pulse)

        def report(visited, found):
            if self.scan_cancel is token and not token.is_set():
                self.progress.set_text(f"{visited:,} folders checked · {found:,} candidates")
            return GLib.SOURCE_REMOVE

        def work():
            items, skipped = scan_home(self.home, ignore=self.ignore, cancel=token,
                                       progress=lambda n, count: GLib.idle_add(report, n, count),
                                       cache=self.size_cache)
            try:
                engine, images = docker_images(token)
                return items + images, skipped, engine, ""
            except FileNotFoundError:
                return items, skipped, None, "Docker CLI unavailable."
            except (OSError, RuntimeError, ValueError, KeyError, TimeoutExpired):
                return items, skipped, None, "Docker scan unavailable."

        def finish(result):
            if token.is_set() or result is None:
                self.status.set_text("Scan cancelled. Previous results are still available.")
                return
            items, skipped, self.engine, message = result
            self.scanned = True
            self.selected.clear()
            self.show_items(items)
            status = f"{len(items)} total results"
            if skipped:
                status += f" · {skipped} folders could not be read"
            self.status.set_text(f"{status}. {message}".strip())

        self.run_task(work, finish)

    def stop_scan(self, _button):
        self.scan_cancel.set()
        self.cancel_scan.set_sensitive(False)
        self.progress.set_text("Cancelling…")

    @staticmethod
    def display_path(item):
        return os.fsencode(item.location).decode("utf-8", "replace") if item.identity is not None else ""

    @staticmethod
    def display_name(item):
        return os.fsencode(item.name).decode("utf-8", "replace")

    @staticmethod
    def date_text(item):
        return time.strftime("%Y-%m-%d", time.localtime(item.modified)) if item.modified else "—"

    def compare_rows(self, left, right):
        key = SORTS[self.sort_column][1]
        x, y = key(left.item), key(right.item)
        if self.sort_column == 2 and bool(x) != bool(y):
            return -1 if x else 1
        order = (x > y) - (x < y)
        if self.descending:
            order = -order
        return order or ((left.item.location > right.item.location) - (left.item.location < right.item.location))

    def change_sort(self, _button, column):
        self.descending = not self.descending if column == self.sort_column else column == 3
        self.sort_column = column
        self.update_sort_labels()
        self.results.invalidate_sort()

    def update_sort_labels(self):
        for index, (title, _, _) in enumerate(SORTS):
            suffix = (" ↓" if self.descending else " ↑") if index == self.sort_column else ""
            button = self.sort_buttons[index]
            button.set_label(title + suffix)
            if index == self.sort_column:
                button.add_css_class("sorted")
            else:
                button.remove_css_class("sorted")

    def show_items(self, items):
        for row, _check in self.rows.values():
            self.results.remove(row)
        self.rows.clear()
        self.items = list(items)
        for item in self.items:
            row = Gtk.ListBoxRow()
            row.item = item
            row.search_text = f"{item.name} {self.display_path(item)} {item.category}".casefold()
            content = Gtk.Box(spacing=9)
            content.add_css_class("result")
            if item in self.selected:
                content.add_css_class("picked")
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER, width_request=23)
            check.set_active(item in self.selected)
            path = self.display_path(item)
            name = self.display_name(item)
            check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {path or name}"])
            check.connect("toggled", self.toggle, item)
            content.append(check)
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            project = label(name, "project-name")
            project.set_ellipsize(Pango.EllipsizeMode.END)
            details.append(project)
            if path:
                location = label(path, "path", "muted", "item-path")
                location.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                location.set_tooltip_text(path)
                details.append(location)
            content.append(details)
            for text, width, style in (
                (item.category, 148, "kind"), (self.date_text(item), 120, "path"),
                (pretty(item.size), 99, "size"),
            ):
                cell = label(text, style)
                cell.set_size_request(width, -1)
                cell.set_ellipsize(Pango.EllipsizeMode.END)
                if style == "size":
                    cell.set_xalign(1)
                content.append(cell)
            row.set_child(content)
            self.rows[item] = (row, check)
            self.results.append(row)
        folders = [item for item in items if item.identity is not None]
        self.metric.set_text(pretty(sum(item.size for item in folders)) if self.scanned else "—")
        self.folder_count.set_text(str(len(folders)) if self.scanned else "—")
        self.image_count.set_text(str(len(items) - len(folders)) if self.engine else "—")
        self.update_empty()
        self.update_controls()

    def visible_row(self, row):
        return (self.category is None or row.item.category == self.category) and self.query in row.search_text

    def update_filter(self, *_args):
        self.query = self.search.get_text().strip().casefold()
        self.update_empty()
        self.results.invalidate_filter()
        self.update_controls()

    def update_empty(self):
        if self.busy and not self.scanned:
            title, detail = "Scanning selected location…", "This may take a moment on large drives."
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
        if not self.bulk:
            self.update_controls()

    def update_controls(self):
        selected = len(self.selected)
        size = sum(item.size for item in self.selected if item.identity is not None)
        self.summary.set_text(f"{selected} selected · {pretty(size)} in folders" if selected else "0 selected")
        self.scan.set_label("Scan again" if self.scanned else "Scan location")
        self.scan.set_sensitive(not self.busy)
        self.results.set_sensitive(not self.busy)
        self.search.set_sensitive(bool(self.items))
        self.selected_count.set_text(str(selected))
        self.clear.set_sensitive(bool(selected) and not self.busy)
        self.remove.set_sensitive(bool(selected) and not self.busy)
        self.settings.set_sensitive(not self.busy)
        visible = self.visible_items()
        count = len(self.selected.intersection(visible))
        with self.select_visible.handler_block(self.header_handler):
            self.select_visible.set_active(bool(visible) and count == len(visible))
        self.select_visible.set_inconsistent(0 < count < len(visible))
        self.select_visible.set_sensitive(bool(visible) and not self.busy)
        self.select_category.set_visible(self.category is not None)
        self.select_category.set_sensitive(not self.busy and any(
            item.category == self.category and item not in self.selected for item in self.items
        ))

    def visible_items(self):
        return [item for item, (row, _) in self.rows.items() if self.visible_row(row)]

    def select_items(self, items, active):
        self.bulk = True
        try:
            for item in items:
                self.rows[item][1].set_active(active)
        finally:
            self.bulk = False
        self.update_controls()

    def select_all_visible(self, button):
        self.select_items(self.visible_items(), button.get_active())

    def select_all_category(self, _button):
        self.select_items([item for item in self.items if item.category == self.category], True)

    def clear_selection(self, _button):
        self.select_items(tuple(self.selected), False)

    @staticmethod
    def parse_settings(root, ignored):
        if not isinstance(root, str) or not isinstance(ignored, list) or not all(isinstance(path, str) for path in ignored):
            raise ValueError("Invalid scan location or ignore list.")
        if not root.strip():
            raise ValueError("Enter a scan location.")
        location = Path(os.path.abspath(Path(root.strip()).expanduser()))
        with open_absolute(location):
            pass
        rules = []
        for value in ignored:
            if value.strip():
                path = Path(value.strip()).expanduser()
                rules.append(Path(os.path.abspath(location / path)))
        return location, tuple(dict.fromkeys(rules))

    def show_settings(self, _button):
        dialog = Gtk.Dialog(title="Scan settings", transient_for=self.window, modal=True)
        dialog.add_css_class("cleaner")
        dialog.set_default_size(520, 300)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        content.append(label("Scan location", "section"))
        root = Gtk.Entry(text=str(self.home))
        root.update_property([Gtk.AccessibleProperty.LABEL], ["Scan location"])
        content.append(root)
        content.append(label("Ignored paths", "section"))
        content.append(label("Enter one absolute or scan-relative path per line.", "muted"))
        view = Gtk.TextView(wrap_mode=Gtk.WrapMode.CHAR)
        view.update_property([Gtk.AccessibleProperty.LABEL], ["Ignored paths"])
        buffer = view.get_buffer()
        buffer.set_text("\n".join(map(str, self.ignore)))
        content.append(Gtk.ScrolledWindow(child=view, vexpand=True, min_content_height=90))
        error = label("")
        error.set_wrap(True)
        content.append(error)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save settings", Gtk.ResponseType.OK)

        def response(_widget, answer):
            if answer == Gtk.ResponseType.OK:
                try:
                    rules = buffer.get_text(*buffer.get_bounds(), False).splitlines()
                    home, ignore = self.parse_settings(root.get_text(), rules)
                    self.config.parent.mkdir(parents=True, exist_ok=True)
                    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.config.parent,
                                            delete=False) as stream:
                        temporary = Path(stream.name)
                        try:
                            json.dump({"root": str(home), "ignore": list(map(str, ignore))}, stream)
                            stream.flush()
                            temporary.replace(self.config)
                        finally:
                            temporary.unlink(missing_ok=True)
                except (OSError, RuntimeError, ValueError) as exc:
                    error.set_text(f"Cannot save settings. {exc}")
                    return
                if (home, ignore) != (self.home, self.ignore):
                    self.home, self.ignore = home, ignore
                    self.scope.set_text(str(home))
                    self.scope.set_tooltip_text(str(home))
                    self.scanned = False
                    self.selected.clear()
                    self.engine = None
                    self.size_cache.clear()
                    self.show_items([])
                    self.status.set_text("Settings saved. Scan to refresh the results.")
            dialog.destroy()

        dialog.connect("response", response)
        dialog.present()

    def confirm(self, _button):
        selected = [item for item in self.items if item in self.selected]
        folders = [item for item in selected if item.identity is not None]
        images = [item for item in selected if item.identity is None]
        recent = [item for item in folders if item.modified > time.time() - RECENT_AGE]
        dialog = Gtk.Dialog(title="Review cleanup", transient_for=self.window, modal=True)
        dialog.add_css_class("cleaner")
        dialog.set_default_size(650, 410)
        panel = dialog.get_content_area()
        panel.set_spacing(9)
        for side in ("top", "bottom", "start", "end"):
            getattr(panel, f"set_margin_{side}")(16)
        panel.append(label("Review cleanup", "headline"))
        panel.append(label(f"{len(selected)} items · {pretty(sum(item.size for item in selected))} listed total", "size"))
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for title, group in (("Folders to Trash", folders), ("Docker images to remove permanently", images)):
            if not group:
                continue
            details.append(label(title, "section"))
            for item in group:
                row = Gtk.Box(spacing=14)
                path = self.display_path(item) or self.display_name(item)
                suffix = "  ·  Modified within 7 days" if item in recent else ""
                name = label(path + suffix, "path")
                name.set_wrap(True)
                name.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                name.set_selectable(True)
                name.set_hexpand(True)
                row.append(name)
                row.append(label(pretty(item.size), "size"))
                details.append(row)
        scroll = Gtk.ScrolledWindow(child=details, vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        panel.append(scroll)
        allow_recent = Gtk.CheckButton(label="Include folders modified within the last 7 days")
        if recent:
            panel.append(allow_recent)
        panel.append(label("Dry run checks eligibility without moving folders or removing images.", "muted"))
        cancel = dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Dry run", Gtk.ResponseType.APPLY)
        apply = dialog.add_button("Clean up selected" if images else "Move to Trash", Gtk.ResponseType.OK)
        apply.add_css_class("destructive-action")
        if recent:
            apply.set_sensitive(False)
            allow_recent.connect("toggled", lambda check: apply.set_sensitive(check.get_active()))
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def response(widget, answer):
            widget.destroy()
            if answer in (Gtk.ResponseType.OK, Gtk.ResponseType.APPLY):
                approved = recent if allow_recent.get_active() else ()
                self.start_cleanup(selected, dry_run=answer == Gtk.ResponseType.APPLY, recent=approved)

        dialog.connect("response", response)
        dialog.present()
        cancel.grab_focus()

    def write_audit(self, action, item, size):
        self.log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"time": time.time(), "action": action,
                                     "path": item.location, "bytes": size}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def start_cleanup(self, selected, *, dry_run=False, recent=()):
        self.status.set_text("Checking selected items…" if dry_run else "Cleaning up selected items…")

        def trash(path):
            Gio.File.new_for_path(path).trash(None)

        def finish(result):
            removed, failures, folder_bytes, image_bytes, audit_errors = result
            if failures:
                failed_paths = {Path(item.location) for item, _ in failures if item.identity is not None}
                self.size_cache = {key: value for key, value in self.size_cache.items()
                                   if key[0] not in failed_paths}
            if not dry_run:
                self.selected.difference_update(removed)
                self.show_items([item for item in self.items if item not in removed])
            summary = f"Dry run · {len(removed)} eligible · {len(failures)} blocked" if dry_run else (
                f"Cleanup complete · {len(removed)} processed · {len(failures)} failed"
            )
            if folder_bytes:
                summary += f" · {pretty(folder_bytes)} {'eligible for' if dry_run else 'moved to'} Trash"
            if image_bytes:
                summary += f" · {pretty(image_bytes)} Docker {'eligible' if dry_run else 'removed'} (listed size)"
            if audit_errors:
                summary += " · Trash log could not be fully written"
            self.status.set_text(summary)
            dialog = Gtk.Dialog(title="Dry run results" if dry_run else "Cleanup results",
                                transient_for=self.window, modal=True)
            dialog.add_css_class("cleaner")
            dialog.set_default_size(600, 260)
            panel = dialog.get_content_area()
            panel.set_spacing(10)
            for side in ("top", "bottom", "start", "end"):
                getattr(panel, f"set_margin_{side}")(16)
            headline = label(summary, "section")
            headline.set_wrap(True)
            panel.append(headline)
            messages = []
            if folder_bytes and not dry_run:
                messages.append("Empty Trash to reclaim the folder space.")
            if image_bytes:
                messages.append("Docker layers may be shared. Actual space recovered can vary.")
            for item, error in failures:
                messages.append(f"{self.display_path(item) or self.display_name(item)}\n{error}")
            messages.extend(audit_errors)
            if messages:
                report = label("\n\n".join(messages))
                report.set_wrap(True)
                report.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                report.set_selectable(True)
                panel.append(Gtk.ScrolledWindow(child=report, vexpand=True))
            dialog.add_button("Close", Gtk.ResponseType.CLOSE)
            dialog.connect("response", lambda widget, _answer: widget.destroy())
            dialog.present()

        self.run_task(lambda: cleanup(selected, self.home, self.engine, trash, dry_run=dry_run,
                                      recent=recent, ignore=self.ignore, audit=self.write_audit), finish)

    def do_shutdown(self):
        self.pool.shutdown(wait=False)
        Gtk.Application.do_shutdown(self)


if __name__ == "__main__":
    if Gdk.Display.get_default() is None:
        sys.exit("devCleaner requires a graphical Linux desktop session.")
    raise SystemExit(CleanerApp().run())
