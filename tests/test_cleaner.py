import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from cleaner import CACHE_AGE, Item, ScanCancelled, cleanup, docker_images, scan_home


class CleanerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "projects"
        self.root.mkdir()
        self.trash = self.base / "trash"
        self.trash.mkdir()

    def folder(self, relative, *, old=False):
        path = self.root / relative
        path.mkdir(parents=True)
        data = path / "data"
        data.write_bytes(b"x" * 8000)
        if old:
            stamp = time.time() - CACHE_AGE - 86400
            for entry in (path, data):
                os.utime(entry, (stamp, stamp))
        return path

    def test_scan_categories_ignore_and_nested_symlinks(self):
        node = self.folder("studio/web/node_modules", old=True)
        outside = self.folder("studio/hidden/node_modules")
        (self.root / "symlink").symlink_to(outside.parent)
        self.folder("studio/rust/target")
        (self.root / "studio/rust/Cargo.toml").touch()
        self.folder("studio/assets/dist")
        self.folder("studio/web/.next")
        (node.parent / "package.json").touch()
        self.folder(".cache/go-build")
        self.folder("studio/gradle/.gradle")
        (self.root / "studio/gradle/build.gradle").touch()
        self.folder("studio/project/.pytest_cache", old=True)
        self.folder("studio/project/.ruff_cache")
        self.folder("studio/inner/node_modules/keep")
        items, skipped = scan_home(self.root, ignore=(outside.parent, self.root / "studio/inner/node_modules/keep"))
        self.assertEqual(skipped, 0)
        self.assertEqual({item.category for item in items},
                         {"Node modules", "Build output", "Go build cache", "Gradle caches", "Old caches"})
        locations = {Path(item.location).relative_to(self.root).as_posix() for item in items}
        self.assertEqual(locations, {"studio/web/node_modules", "studio/rust/target", "studio/web/.next",
                                     ".cache/go-build", "studio/gradle/.gradle", "studio/project/.pytest_cache"})
        result = next(item for item in items if item.location == str(node))
        self.assertEqual(result.name, "studio/web")
        self.assertLess(result.modified, time.time() - CACHE_AGE)
        self.assertGreaterEqual(result.size, 8000)

    def test_size_cache_rescan_and_cancel(self):
        self.folder("project/node_modules")
        cache = {}
        items, _ = scan_home(self.root, cache=cache)
        with patch("cleaner.measure", side_effect=AssertionError("cached result should be reused")):
            self.assertEqual(scan_home(self.root, cache=cache)[0], items)
        token = Event()
        with self.assertRaises(ScanCancelled):
            scan_home(self.root, cancel=token, progress=lambda *_: token.set())

    def test_dry_run_recent_approval_audit_and_partial_failure(self):
        old = self.folder("old/node_modules", old=True)
        recent = self.folder("recent/__pycache__")
        denied = self.folder("denied/node_modules", old=True)
        items, _ = scan_home(self.root)
        recent_item = next(item for item in items if item.location == str(recent))
        records = []

        def trash(path):
            if Path(path) == denied:
                raise PermissionError("denied")
            Path(path).rename(self.trash / Path(path).name)

        preview = cleanup(items, self.root, None, trash, dry_run=True, audit=lambda *row: records.append(row))
        self.assertEqual(len(preview[0]), 2)
        self.assertEqual(preview[1][0][0], recent_item)
        self.assertTrue(old.exists() and recent.exists() and denied.exists())
        self.assertEqual(records, [])
        removed, failed, amount, _, _ = cleanup(
            items, self.root, None, trash, recent=(recent_item,), audit=lambda *row: records.append(row)
        )
        self.assertEqual(len(removed), 2)
        self.assertEqual(failed[0][0].location, str(denied))
        self.assertEqual(len([row for row in records if row[0] == "trashed"]), 2)
        self.assertGreater(amount, 0)
        self.assertFalse(old.exists() or recent.exists())
        self.assertTrue(denied.exists())

    def test_cleanup_rejects_replaced_path_outside_root_and_newer_folder(self):
        swapped = self.folder("swapped/node_modules", old=True)
        newer = self.folder("newer/node_modules")
        items, _ = scan_home(self.root)
        swapped.rename(self.base / "archived")
        swapped.symlink_to(self.base / "archived")
        future = time.time() + 10
        os.utime(newer / "data", (future, future))
        outside = Item("Node modules", str(self.base / "archived"), 0, items[0].identity)
        result = cleanup([*items, outside], self.root, None, lambda _: self.fail("unsafe item reached Trash"),
                         recent=items)
        self.assertEqual(len(result[1]), 3)
        self.assertTrue((self.base / "archived").is_dir())

    def test_docker_metadata_and_targeted_cleanup(self):
        image = "sha256:" + "a" * 64
        row = json.dumps({"ID": image, "Size": "1.5GB", "Repository": "<none>",
                          "Tag": "<none>", "CreatedAt": "2024-08-16 14:50:01 +0000 UTC"})
        with patch("cleaner.docker", side_effect=["engine", row, "engine", row, "removed"]) as cli:
            engine, items = docker_images()
            self.assertEqual(items[0].name, "dangling")
            self.assertGreater(items[0].modified, 0)
            self.assertEqual(cleanup(items, self.root, engine, None)[3], 1500000000)
            cli.assert_called_with("image", "rm", "--no-prune", image)


if __name__ == "__main__":
    unittest.main()
