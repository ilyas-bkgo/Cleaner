# devCleaner

A native GTK 4 desktop app for reviewing generated development files in your Linux home folder.

## Screenshots

**Scan results** with sample folders, a Docker image, and two selected items.

![devCleaner dashboard showing the category sidebar, pastel summary cards, and selected scan results](docs/screenshots/scan-results.png)

**Cleanup review** showing the selected folders before they move to Trash.

![devCleaner cleanup review dialog listing two selected folders and a Move to Trash button](docs/screenshots/cleanup-review.png)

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

Click **Scan home**. Search by path or choose a category in the sidebar, then review the per-item
sizes and select what to remove. Selections stay checked while you change filters.
**Review cleanup** lists every selected item before moving folders to your desktop
Trash or permanently removing selected images.
Folders in Trash still occupy disk space until you empty the Trash.

- Detects `node_modules`, Python virtual environments through `pyvenv.cfg`,
  and `__pycache__`.
- Finds known npm, pip, uv, Yarn, pnpm, pre-commit, pytest, mypy, and Ruff caches
  whose newest modification was at least 30 days ago.
- Lists dangling images from the active Docker engine when the CLI and daemon
  are available. Docker image sizes include shared layers, so the space
  recovered can be smaller. Cleanup uses individual image IDs.
- Folder sizes estimate allocated bytes. The scan skips symbolic links, other
  filesystems, Git internals, desktop Trash, and Docker's home-folder data.
  A matched folder includes its contents in its size, so nested matches are
  represented by their parent.
