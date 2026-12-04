# devCleaner

A native GTK 4 desktop app for reviewing generated development files in your Linux home folder.

## Screenshots

**Scan results** with sample folders, a Docker image, and selected items.

![devCleaner dashboard showing the category sidebar, pastel summary cards, and selected scan results](docs/screenshots/scan-results.png)

**Cleanup review** showing sizes and separate sections for folders and Docker images.

![devCleaner cleanup review dialog listing selected folders and a Docker image with their sizes](docs/screenshots/cleanup-review.png)

## Install on Linux

Install Python 3.10 or newer, PyGObject and GTK 4. On Fedora the packages are
`python3-gobject` and `gtk4`. On Debian or Ubuntu they are `python3-gi` and
`gir1.2-gtk-4.0`. Use your system Python to install the app for your account.

```sh
python3 install.py
```

Open **devCleaner** from your application menu. Run the installer again to
update an existing installation. Use `python3 install.py --uninstall` to
remove it, or run `python3 devcleaner.py` from the checkout to try it without
installing.

## Scan and clean up

1. Open **Settings** to change the scan location or add ignored paths. The
   default location is your home folder. Ignored paths may be absolute or
   relative to the scan location.
2. Click **Scan location**. You can cancel the scan while it runs. The table
   starts with the oldest results first. Click any column heading to change
   the sort. Folder dates show the newest modification found inside the
   generated folder. Docker dates show image creation time.
3. Select individual rows, use the header checkbox to select visible
   results, or use **Select all in category** to select that entire category
   regardless of search. Changing filters keeps previous selections.
4. Open **Review cleanup** to see each item's size and the total. **Dry run**
   checks eligibility without moving or deleting items. Folders modified
   within the last seven days require explicit approval.
5. Confirm cleanup. Folders go to Trash, and selected dangling Docker images
   are removed through Docker. The result shows completed actions and any
   failures. Empty Trash to reclaim the folder space. Docker images may
   share layers, so listed sizes are estimates of potential recovery.

The per-user Trash audit log is at
`$XDG_STATE_HOME/devcleaner/trash.jsonl` (defaults to
`~/.local/state/devcleaner/trash.jsonl`).

### What the scanner finds

- `node_modules`, Python environments with `pyvenv.cfg`, and `__pycache__`.
- Known npm, pip, uv, Yarn, pnpm, pre-commit, pytest, mypy, and Ruff caches
  whose newest modification was at least 30 days ago.
- `.next`, `dist`, and `build` beside recognized project manifests,
  Rust `target` beside `Cargo.toml`, project Gradle caches, standard user
  Gradle cache subfolders, and the standard Go build cache.
- Dangling images when Docker and its daemon are accessible.

The scanner skips symlinks, other filesystems, ignored paths, Git internals,
and Trash. Nested matches are included in the parent row. Rescans can reuse cached folder measurements for up to
five minutes. Cleanup measures the selected folders again and checks their
identity, location, and latest modification.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
