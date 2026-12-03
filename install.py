"""Install or remove devCleaner's per-user Linux app launcher."""

import argparse
import os
import shutil
from pathlib import Path

APP_ID = "io.github.ilyas_bkgo.DevCleaner"
FILES = ("cleaner.py", "devcleaner.py")
SOURCE = Path(__file__).resolve().parent


def desktop_argument(path):
    # Desktop Entry values and Exec quoting each have their own escape rules.
    argument = "".join(f"\\{char}" if char in '\\"$`' else char for char in str(path))
    value = f'"{argument}"'.replace("\\", "\\\\").replace("%", "%%")
    return value.replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true", help="Remove the installed application")
    args = parser.parse_args()

    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not data.is_absolute():
        data = Path.home() / ".local/share"
    target = data / APP_ID
    launcher = data / "applications" / f"{APP_ID}.desktop"

    if args.uninstall:
        launcher.unlink(missing_ok=True)
        for filename in FILES:
            (target / filename).unlink(missing_ok=True)
        try:
            target.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            print(f"Left remaining files in {target}")
        print("Removed devCleaner from your application menu.")
        return

    target.mkdir(parents=True, exist_ok=True)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        if (SOURCE / filename).resolve() != (target / filename).resolve():
            shutil.copyfile(SOURCE / filename, target / filename)
    launcher.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=devCleaner\n"
        "Comment=Review generated development files and clean up selected items\n"
        f"Exec=python3 -B {desktop_argument(target / 'devcleaner.py')}\n"
        "Icon=drive-harddisk\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "Keywords=storage;cleanup;cache;development;\n"
        f"StartupWMClass={APP_ID}\n",
        encoding="utf-8",
    )
    print("Installed devCleaner in your application menu.")


if __name__ == "__main__":
    main()
