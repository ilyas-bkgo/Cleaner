# devCleaner

A native GTK 4 desktop app for reviewing generated development files in your Linux home folder.

## Run locally

Install Python 3.10 or newer, PyGObject and GTK 4. On Fedora the packages are
`python3-gobject` and `gtk4`. On Debian or Ubuntu they are `python3-gi` and
`gir1.2-gtk-4.0`. Run from the checkout using your system Python.

```sh
python3 devcleaner.py
```

## Scan and clean up

Click **Scan home**, review the paths and per-item sizes, then tick the items
you want to remove. **Review cleanup** opens a confirmation before moving
selected folders to your desktop Trash or permanently removing selected images.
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
