"""Run with: python3 -m unittest discover tests"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app
import trash
from scanner import ScanCancelled, scan


class TempHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.desk = self.home / "Desktop"
        self.desk.mkdir()

    def put(self, name, data=b"same", age_days=0):
        path = self.desk / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        when = time.time() - age_days * 86400
        os.utime(path, (when, when))
        return path


class ScannerTest(TempHome):
    def groups(self, *folders):
        r = scan(list(folders) or [self.desk], 10**9, 0)
        return [[Path(r.files[i].path).name for i in g] for g in r.groups]

    def test_finds_duplicates_and_suggests_the_original(self):
        self.put("report copy.pdf", age_days=9)
        self.put("report.pdf", age_days=1)
        self.put("other.pdf", b"diff")
        self.assertEqual(self.groups(), [["report.pdf", "report copy.pdf"]])

    def test_same_start_but_different_end_is_not_a_duplicate(self):
        self.put("a.bin", b"x" * 100_000 + b"1")
        self.put("b.bin", b"x" * 100_000 + b"2")
        self.put("c.bin", b"x" * 100_000 + b"2")
        self.assertEqual([sorted(g) for g in self.groups()], [["b.bin", "c.bin"]])

    def test_skips_links_hidden_empty_packages_and_projects(self):
        real = self.put("real.txt")
        os.symlink(real, self.desk / "link.txt")
        os.link(real, self.desk / "hard.txt")
        for name in (".hidden", "My.app/x", "code/x", "node_modules/x"):
            self.put(name)
        self.put("code/pom.xml", b"<project/>")
        self.put("empty1", b"")
        self.put("empty2", b"")
        self.assertEqual(self.groups(), [])

    def test_overlapping_folders_do_not_list_a_file_twice(self):
        self.put("sub/a.txt")
        self.assertEqual(self.groups(self.desk, self.desk / "sub"), [])

    def test_library_is_skipped_when_scanning_home(self):
        self.put("a.txt")
        (self.home / "Library").mkdir()
        (self.home / "Library" / "a.txt").write_bytes(b"same")
        self.assertEqual(self.groups(self.home), [])

    def test_big_old_needs_both(self):
        self.put("big-old", b"a" * 2000, 100)
        self.put("big-new", b"b" * 2000, 1)
        self.put("small-old", b"c", 100)
        # Files made on a Mac carry today's creation date, so ignore it for this test.
        real = os.lstat

        def no_birthtime(p):
            st = real(p)
            return mock.Mock(spec_set=["st_mode", "st_size", "st_mtime", "st_mtime_ns", "st_ino", "st_dev"],
                             **{k: getattr(st, k) for k in ("st_mode", "st_size", "st_mtime", "st_mtime_ns", "st_ino", "st_dev")})

        with mock.patch("scanner.os.lstat", no_birthtime):
            r = scan([self.desk], 1000, 30)
        self.assertEqual([Path(r.files[i].path).name for i in r.big_old], ["big-old"])

    def test_cancel(self):
        with self.assertRaises(ScanCancelled):
            scan([self.desk], 1, 1, cancelled=lambda: True)


class TrashTest(TempHome):
    def setUp(self):
        super().setUp()
        self.moved = []

        def fake(path):
            self.moved.append(Path(path).name)
            os.remove(path)

        patch = mock.patch("app.move_to_trash", fake)
        patch.start()
        self.addCleanup(patch.stop)
        self.a = self.put("a.txt")
        self.b = self.put("a copy.txt")
        self.cleaner = app.Cleaner()
        self.cleaner.result = scan([self.desk], 1, 0)
        self.ids = {Path(f.path).name: i for i, f in self.cleaner.result.files.items()}

    def test_moves_a_copy_and_updates_results(self):
        done = self.cleaner.trash([self.ids["a copy.txt"]])
        self.assertEqual((done["moved"], self.moved), (1, ["a copy.txt"]))
        self.assertEqual(self.cleaner.result.groups, [])
        self.assertTrue(self.a.exists())

    def test_refuses_to_remove_every_copy(self):
        with self.assertRaises(app.UserError):
            self.cleaner.trash(list(self.ids.values()))
        self.assertEqual(self.moved, [])

    def test_refuses_when_the_kept_copy_changed(self):
        self.a.write_bytes(b"edited since the scan")
        with self.assertRaises(app.UserError):
            self.cleaner.trash([self.ids["a copy.txt"]])
        self.assertEqual(self.moved, [])

    def test_leaves_a_file_that_changed_after_the_scan(self):
        self.b.write_bytes(b"new content")
        done = self.cleaner.trash([self.ids["a copy.txt"]])
        self.assertEqual((done["moved"], len(done["failed"])), (0, 1))
        self.assertTrue(self.b.exists())

    def test_refuses_unknown_ids(self):
        with self.assertRaises(app.UserError):
            self.cleaner.trash(["999"])


class FinderTest(unittest.TestCase):
    def test_path_is_an_argument_not_script_text(self):
        nasty = '/tmp/a" & (do shell script "x") & ".txt'
        with mock.patch("trash.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stderr="")
            trash._finder_trash(nasty)
        command = run.call_args[0][0]
        self.assertEqual(command[-1], nasty)
        self.assertNotIn(nasty, command[2])

    def test_blocked_permission_is_explained(self):
        with mock.patch("trash.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=1, stderr="Not authorized (-1743)")
            with self.assertRaisesRegex(trash.TrashError, "Automation"):
                trash._finder_trash("/tmp/x")


class ServerTest(TempHome):
    def setUp(self):
        super().setUp()
        self.server = app.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.token = self.server.RequestHandlerClass.token

    def call(self, path, body=None, **headers):
        req = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req) as res:
                return res.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def test_token_and_host_are_required(self):
        self.assertEqual(self.call("/api/state"), 403)
        self.assertEqual(self.call("/api/trash", {"ids": ["1"]}), 403)
        self.assertEqual(self.call("/api/state", **{"X-Token": self.token}), 200)
        self.assertEqual(self.call("/", Host="evil.example"), 403)

    def test_folders_outside_home_and_library_are_refused(self):
        (self.home / "Library").mkdir()
        os.symlink("/usr", self.home / "sneaky")
        for folder in ("/", "/usr", "~/..", "~/Library", "~/sneaky", "~/missing"):
            body = {"folders": [folder], "minMb": 1, "minDays": 1}
            self.assertEqual(self.call("/api/scan", body, **{"X-Token": self.token}), 400, folder)


if __name__ == "__main__":
    unittest.main()
