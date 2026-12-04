"""Linux scan inventory and selected cleanup operations."""

import json
import os
import re
import stat
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

CATEGORIES = (
    "Node modules", "Virtual environments", "Python bytecode", "Old caches",
    "Build output", "Gradle caches", "Go build cache", "Docker images",
)
CACHE_PATHS = {Path(path) for path in (
    ".npm/_cacache", ".cache/pip", ".cache/uv", ".cache/yarn", ".cache/pnpm", ".cache/pre-commit",
)}
PROJECT_CACHES = {".pytest_cache", ".mypy_cache", ".ruff_cache"}
CACHE_AGE = 30 * 86400
RECENT_AGE = 7 * 86400
SIZE_CACHE_AGE = 300
OPEN_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass(frozen=True)
class Item:
    category: str
    location: str
    size: int
    identity: tuple[int, int] | None = None
    modified: float = 0
    image_name: str = ""

    @property
    def name(self):
        if self.identity is None:
            return self.image_name or "dangling"
        path = Path(self.location)
        if self.category == "Old caches" and path.name not in PROJECT_CACHES:
            return f"{path.parent.name}/{path.name}"
        if self.category == "Go build cache":
            return path.name
        return "/".join(path.parent.parts[-2:]).lstrip("/") or path.name


class ScanCancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel and cancel.is_set():
        raise ScanCancelled


@contextmanager
def directory(path, parent=None):
    fd = os.open(path, OPEN_DIRECTORY, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def measure(fd, device, cancel):
    """Read allocated bytes and newest mtime without following links."""
    links = set()

    def visit(current):
        check_cancel(cancel)
        info = os.fstat(current)
        if info.st_dev != device:
            raise ValueError("Folder contains another filesystem")
        size, newest = info.st_blocks * 512, info.st_mtime
        with os.scandir(current) as entries:
            for entry in entries:
                check_cancel(cancel)
                info = entry.stat(follow_symlinks=False)
                if info.st_dev != device:
                    raise ValueError("Folder contains another filesystem")
                if stat.S_ISDIR(info.st_mode):
                    with directory(entry.name, current) as child:
                        child_size, child_newest = visit(child)
                    size += child_size
                    newest = max(newest, child_newest)
                    continue
                newest = max(newest, info.st_mtime)
                if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
                    if info.st_ino in links:
                        continue
                    links.add(info.st_ino)
                size += info.st_blocks * 512
        return size, newest

    return visit(fd)


def classify(path, parent, fd, base, home):
    def marker(at, name):
        try:
            return stat.S_ISREG(os.stat(name, dir_fd=at, follow_symlinks=False).st_mode)
        except FileNotFoundError:
            return False

    name = path.name
    known_cache = path.relative_to(base) in CACHE_PATHS or (
        path.is_relative_to(home) and path.relative_to(home) in CACHE_PATHS
    )
    if known_cache or name in PROJECT_CACHES:
        return "Old caches"
    if name == "node_modules":
        return "Node modules"
    if name == "__pycache__":
        return "Python bytecode"
    if marker(fd, "pyvenv.cfg"):
        return "Virtual environments"
    user_gradle = home / ".gradle"
    if path in {user_gradle / "caches", user_gradle / "daemon", user_gradle / "wrapper/dists"}:
        return "Gradle caches"
    if name == ".gradle" and path != user_gradle and any(
        marker(parent, file) for file in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
    ):
        return "Gradle caches"
    if path in {home / ".cache/go-build", base / ".cache/go-build"}:
        return "Go build cache"
    if name == ".next" and marker(parent, "package.json"):
        return "Build output"
    if name == "target" and marker(parent, "Cargo.toml"):
        return "Build output"
    if name in {"dist", "build"} and any(marker(parent, file) for file in (
        "package.json", "pyproject.toml", "setup.py", "build.gradle", "build.gradle.kts", "build.zig",
    )):
        return "Build output"
    return None


def scan_home(home, *, ignore=(), cancel=None, progress=None, cache=None):
    home = Path(home)
    cache = cache if cache is not None else {}
    ignored = tuple(Path(path) for path in ignore)
    now = time.time()
    real_home = Path.home().resolve()
    excluded = {root / path for root in (home, real_home)
                for path in (".local/share/Trash", ".local/share/containers", ".docker")}
    data_home = Path(os.environ.get("XDG_DATA_HOME") or real_home / ".local/share")
    if data_home.is_absolute():
        excluded.add(data_home / "Trash")
    items = []
    skipped = visited = 0
    with open_absolute(home) as root:
        device = os.fstat(root).st_dev

        def walk(fd, current):
            nonlocal skipped, visited
            check_cancel(cancel)
            visited += 1
            if progress and (visited == 1 or visited % 128 == 0):
                progress(visited, len(items))
            with os.scandir(fd) as entries:
                for entry in entries:
                    check_cancel(cancel)
                    path = current / entry.name
                    if entry.name == ".git" or path in excluded or any(path.is_relative_to(rule) for rule in ignored):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if not stat.S_ISDIR(info.st_mode) or info.st_dev != device:
                            continue
                        with directory(entry.name, fd) as child:
                            info = os.fstat(child)
                            if info.st_dev != device:
                                continue
                            category = classify(path, fd, child, home, real_home)
                            protected = any(rule.is_relative_to(path) for rule in (*ignored, *excluded))
                            if not category or protected:
                                walk(child, path)
                                continue
                            key = (path, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
                            stored = cache.get(key)
                            if stored and now - stored[0] < SIZE_CACHE_AGE and category != "Old caches":
                                _, size, newest = stored
                            else:
                                size, newest = measure(child, device, cancel)
                                cache[key] = (now, size, newest)
                            if category != "Old caches" or newest <= now - CACHE_AGE:
                                items.append(Item(category, str(path), size, (info.st_dev, info.st_ino), newest))
                    except (OSError, ValueError, RecursionError):
                        skipped += 1

        if not any(home.is_relative_to(rule) for rule in (*ignored, *excluded)):
            walk(root, home)
    for key, value in list(cache.items()):
        if now - value[0] >= SIZE_CACHE_AGE:
            cache.pop(key, None)
    return items, skipped


@contextmanager
def open_absolute(path):
    """Open each component with O_NOFOLLOW, including root ancestors."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("An absolute path without parent traversal is required")

    def open_parts(fd, parts):
        if not parts:
            return os.dup(fd)
        with directory(parts[0], fd) as child:
            return open_parts(child, parts[1:])

    with directory("/") as fs:
        fd = open_parts(fs, path.parts[1:])
    try:
        yield fd
    finally:
        os.close(fd)


def validate_path(item, home, *, approved_recent=False, ignore=()):
    path = Path(item.location)
    if not path.is_relative_to(home) or path == home or ".." in path.parts:
        raise ValueError("Folder is outside the scan location")
    if any(path.is_relative_to(rule) or rule.is_relative_to(path) for rule in ignore):
        raise ValueError("Folder matches or contains an ignored path")
    with open_absolute(path) as fd:
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) != item.identity:
            raise ValueError("Folder changed since scan")
        with open_absolute(home) as root:
            if os.fstat(root).st_dev != info.st_dev:
                raise ValueError("Folder is on another filesystem")
        size, newest = measure(fd, info.st_dev, None)
        if item.category == "Old caches" and newest > time.time() - CACHE_AGE:
            raise ValueError("Cache is no longer old enough")
        if newest > time.time() - RECENT_AGE and (not approved_recent or newest > item.modified):
            raise ValueError("Recently modified. Rescan and explicitly approve this folder.")
        return size


def docker(*args, cancel=None):
    check_cancel(cancel)
    with subprocess.Popen(["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        deadline = time.monotonic() + 12
        try:
            while True:
                check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(process.args, 12)
                try:
                    stdout, stderr = process.communicate(timeout=min(0.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except (ScanCancelled, subprocess.TimeoutExpired):
            process.kill()
            process.communicate()
            raise
        if process.returncode:
            raise RuntimeError(stderr.strip() or "Docker command failed")
        return stdout.strip()


def docker_size(value):
    units = {"B": 1, "kB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4, "PB": 1000**5}
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(B|kB|MB|GB|TB|PB)", value)
    return int(float(match[1]) * units[match[2]]) if match else 0


def docker_images(cancel=None):
    engine = docker("info", "--format", "{{.ID}}", cancel=cancel)
    if not engine:
        raise RuntimeError("Docker engine ID is unavailable")
    rows = docker("image", "ls", "--filter", "dangling=true", "--no-trunc", "--format", "{{json .}}", cancel=cancel)
    items = {}
    for line in rows.splitlines():
        row = json.loads(line)
        image_id = row["ID"]
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            continue
        repo, tag = row.get("Repository"), row.get("Tag")
        name = f"{repo}:{tag}" if repo and tag and "<none>" not in (repo, tag) else "dangling"
        try:
            modified = datetime.strptime(" ".join(row.get("CreatedAt", "").split()[:3]),
                                         "%Y-%m-%d %H:%M:%S %z").timestamp()
        except ValueError:
            modified = 0
        items[image_id] = Item("Docker images", image_id, docker_size(row["Size"]),
                               modified=modified, image_name=name)
    return engine, list(items.values())


def cleanup(items, home, engine, trash, *, dry_run=False, recent=(), ignore=(), audit=None):
    failures, removed, audit_errors = [], [], []
    folder_bytes = image_bytes = 0
    current_images = {}
    docker_error = None
    if any(item.identity is None for item in items):
        try:
            current_engine, images = docker_images()
            if current_engine != engine:
                raise ValueError("Docker engine changed since scan")
            current_images = {item.location: item for item in images}
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            docker_error = str(error)
    for item in items:
        try:
            if item.identity is None:
                if docker_error:
                    raise ValueError(docker_error)
                if item.location not in current_images:
                    raise ValueError("Image is no longer listed as dangling")
                if not dry_run:
                    docker("image", "rm", "--no-prune", item.location)
                image_bytes += current_images[item.location].size
            else:
                size = validate_path(item, home, approved_recent=item in recent, ignore=ignore)
                if not dry_run:
                    if audit:
                        audit("trash_requested", item, size)
                    with open_absolute(Path(item.location)) as current:
                        info = os.fstat(current)
                        if (info.st_dev, info.st_ino) != item.identity:
                            raise ValueError("Folder changed before it could be moved")
                        trash(item.location)
                folder_bytes += size
                if not dry_run and audit:
                    try:
                        audit("trashed", item, size)
                    except OSError as error:
                        audit_errors.append(str(error))
            removed.append(item)
        except Exception as error:
            failures.append((item, str(error)))
    return removed, failures, folder_bytes, image_bytes, audit_errors
