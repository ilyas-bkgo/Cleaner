"""Home-folder inventory and selected cleanup operations."""

import json
import os
import re
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

CATEGORIES = ("Node modules", "Virtual environments", "Python bytecode", "Old caches", "Docker images")
CACHE_PATHS = {
    Path(".npm/_cacache"), Path(".cache/pip"), Path(".cache/uv"),
    Path(".cache/yarn"), Path(".cache/pnpm"), Path(".cache/pre-commit"),
}
PROJECT_CACHES = {".pytest_cache", ".mypy_cache", ".ruff_cache"}
CACHE_AGE = 30 * 86400


@dataclass(frozen=True)
class Item:
    category: str
    location: str
    size: int
    identity: tuple[int, int] | None = None


def directories(path, errors):
    try:
        with os.scandir(path) as entries:
            yield from entries
    except OSError:
        errors.append(path)


def measure(path, device, errors):
    """Count allocated file bytes, deduplicating hard links within an item."""
    stack = [path]
    links = set()
    size = 0
    newest = 0
    while stack:
        current = stack.pop()
        try:
            info = current.lstat()
        except OSError:
            errors.append(current)
            continue
        if info.st_dev != device:
            errors.append(current)
            continue
        newest = max(newest, info.st_mtime)
        if stat.S_ISDIR(info.st_mode):
            stack.extend(Path(entry.path) for entry in directories(current, errors))
        elif stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            if info.st_ino in links:
                continue
            links.add(info.st_ino)
        size += info.st_blocks * 512
    return size, newest


def scan_home(home):
    errors = []
    items = []
    cutoff = time.time() - CACHE_AGE
    root = home.stat()
    stack = [home]
    excluded = {home / ".local/share/Trash", home / ".local/share/containers", home / ".docker"}
    while stack:
        current = stack.pop()
        for entry in directories(current, errors):
            path = Path(entry.path)
            if path in excluded or entry.name == ".git":
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                errors.append(path)
                continue
            if not stat.S_ISDIR(info.st_mode) or info.st_dev != root.st_dev:
                continue
            if path.relative_to(home) in CACHE_PATHS or entry.name in PROJECT_CACHES:
                category = "Old caches"
            elif entry.name == "node_modules":
                category = "Node modules"
            elif entry.name == "__pycache__":
                category = "Python bytecode"
            elif (path / "pyvenv.cfg").is_file():
                category = "Virtual environments"
            else:
                stack.append(path)
                continue

            previous_errors = len(errors)
            size, newest = measure(path, root.st_dev, errors)
            if len(errors) != previous_errors or (category == "Old caches" and newest > cutoff):
                continue
            items.append(Item(category, str(path), size, (info.st_dev, info.st_ino)))

    return items, len(errors)


def validate_path(item, home):
    path = Path(item.location)
    if not path.is_relative_to(home) or path == home or path.resolve(strict=True) != path:
        raise ValueError("Path changed since scan")
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != item.identity:
        raise ValueError("Folder changed since scan")
    if item.category == "Old caches":
        errors = []
        _, newest = measure(path, info.st_dev, errors)
        if errors or newest > time.time() - CACHE_AGE:
            raise ValueError("Cache changed since scan")


def docker(*args):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=12)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Docker command failed")
    return result.stdout.strip()


def docker_size(value):
    units = {"B": 1, "kB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4, "PB": 1000**5}
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(B|kB|MB|GB|TB|PB)", value)
    return int(float(match[1]) * units[match[2]]) if match else 0


def docker_images():
    engine = docker("info", "--format", "{{.ID}}")
    if not engine:
        raise RuntimeError("Docker engine ID is unavailable")
    rows = docker("image", "ls", "--filter", "dangling=true", "--no-trunc", "--format", "{{json .}}")
    items = {}
    for line in rows.splitlines():
        row = json.loads(line)
        image_id = row["ID"]
        if re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            items[image_id] = Item("Docker images", image_id, docker_size(row["Size"]))
    return engine, list(items.values())


def cleanup(items, home, engine, trash):
    failures = []
    removed = []
    current_images = set()
    docker_error = None
    if any(item.identity is None for item in items):
        try:
            current_engine, images = docker_images()
            if current_engine != engine:
                raise ValueError("Docker engine changed since scan")
            current_images = {item.location for item in images}
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            docker_error = str(error)
    for item in items:
        try:
            if item.identity is None:
                if docker_error:
                    raise ValueError(docker_error)
                if item.location not in current_images:
                    raise ValueError("Image is no longer listed as dangling")
                docker("image", "rm", "--no-prune", item.location)
            else:
                validate_path(item, home)
                trash(item.location)
            removed.append(item)
        except Exception as error:
            failures.append((item, str(error)))
    return removed, failures
