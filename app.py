"""Desktop Cleaner. Run `python3 app.py` (`py app.py` on Windows) and it opens in your browser."""
from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import computer
from scanner import FileInfo, Progress, ScanCancelled, ScanResult, scan
from trash import TrashError, move_to_trash

UI = Path(__file__).resolve().parent / "ui"
PORT = 8765
PREVIEW_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".heic": "image/heic",
}
MAX_BODY = 5 * 1024 * 1024


class UserError(Exception):
    """A problem to show to the user as is."""


class Cleaner:
    """Holds the latest scan. Only files found by that scan can be previewed or trashed."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status = "idle"  # idle, scanning, done, cancelled, failed
        self.error = ""
        self.progress = Progress()
        self.result: Optional[ScanResult] = None
        self._cancel = threading.Event()

    def start_scan(self, folders: List[str], min_mb: float, min_days: int) -> None:
        paths = [check_folder(f) for f in folders]
        if not paths:
            raise UserError("Pick at least one folder.")
        if min_mb < 0 or min_days < 0:
            raise UserError("Size and age can't be negative.")
        with self.lock:
            if self.status == "scanning":
                raise UserError("A scan is already running.")
            self.status, self.error, self.result = "scanning", "", None
            self.progress = Progress()
            self._cancel = threading.Event()
        threading.Thread(
            target=self._scan, args=(paths, int(min_mb * 1_000_000), min_days), daemon=True
        ).start()

    def _scan(self, paths: List[Path], min_bytes: int, min_days: int) -> None:
        try:
            result = scan(paths, min_bytes, min_days, self.progress, self._cancel.is_set)
            with self.lock:
                self.status, self.result = "done", result
        except ScanCancelled:
            with self.lock:
                self.status = "cancelled"
        except Exception as e:
            with self.lock:
                self.status, self.error = "failed", str(e)

    def cancel(self) -> None:
        self._cancel.set()

    def file(self, file_id: str) -> FileInfo:
        with self.lock:
            if self.result is None or file_id not in self.result.files:
                raise UserError("That file isn't in the current results. Scan again.")
            return self.result.files[file_id]

    def trash(self, ids: List[str]) -> Dict[str, Any]:
        with self.lock:
            result = self.result
            if result is None:
                raise UserError("Scan first.")
            chosen = set(ids)
            if not chosen or not chosen <= set(result.files):
                raise UserError("Some files aren't in the current results. Scan again.")

            for group in result.groups:
                if chosen & set(group):
                    keepers = [i for i in group if i not in chosen]
                    if not any(result.files[i].is_unchanged() for i in keepers):
                        name = Path(result.files[group[0]].path).name
                        raise UserError(
                            f"Nothing was moved. This would remove every copy of {name}. "
                            "Keep at least one."
                        )

            moved, failed = [], []
            for file_id in dict.fromkeys(ids):
                f = result.files[file_id]
                if not f.is_unchanged():
                    failed.append({"path": f.path, "reason": "It changed since the scan, so it was left alone."})
                    continue
                try:
                    move_to_trash(f.path)
                    moved.append(file_id)
                except TrashError as e:
                    failed.append({"path": f.path, "reason": str(e)})

            freed = sum(result.files[i].size for i in moved)
            gone = set(moved)
            result.groups = [
                g for g in ([i for i in g if i not in gone] for g in result.groups) if len(g) > 1
            ]
            result.big_old = [i for i in result.big_old if i not in gone]
            listed = set(result.big_old).union(*result.groups)
            result.files = {i: f for i, f in result.files.items() if i in listed}
            return {"moved": len(moved), "bytes": freed, "failed": failed}

    def state(self) -> Dict[str, Any]:
        with self.lock:
            p = self.progress
            out: Dict[str, Any] = {
                "status": self.status, "error": self.error, "phase": p.phase,
                "filesSeen": p.files_seen, "bytesDone": p.bytes_done, "bytesTotal": p.bytes_total,
            }
            if self.result is not None:
                r = self.result
                out["result"] = {
                    "filesSeen": r.files_seen, "unreadable": r.unreadable,
                    "groups": r.groups, "bigOld": r.big_old,
                    "files": {
                        i: {
                            "name": Path(f.path).name,
                            "folder": short_folder(f.path),
                            "size": f.size, "changed": f.changed,
                            "preview": Path(f.path).suffix.lower() in PREVIEW_TYPES,
                        }
                        for i, f in r.files.items()
                    },
                }
            return out


def check_folder(text: str) -> Path:
    """Only folders inside the user's home, and never the one where apps keep their data."""
    path = Path(text).expanduser().resolve()
    if not path.is_dir():
        raise UserError(f"Can't find the folder {text}")
    if not computer.is_inside(path, computer.home()):
        raise UserError("Only folders inside your home folder can be scanned.")
    protected = computer.protected_folder()
    if computer.is_inside(path, protected):
        raise UserError(f"The {protected.name} folder holds app data, so it can't be scanned.")
    return path


def short_folder(path: str) -> str:
    """The file's folder for display, with the home folder shortened to ~ except on Windows."""
    folder, home = Path(path).parent, computer.home()
    if computer.IS_WINDOWS or (folder != home and home not in folder.parents):
        return str(folder)
    return str(Path("~") / folder.relative_to(home))


class Handler(BaseHTTPRequestHandler):
    cleaner: Cleaner
    token: str
    server_version = "DesktopCleaner"

    def log_message(self, *args: Any) -> None:
        pass

    def _host_ok(self) -> bool:
        # Refuses other websites that point their own domain name at this computer.
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _token_ok(self, given: Optional[str]) -> bool:
        return secrets.compare_digest((given or "").encode(), self.token.encode())

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: Any, code: int = 200) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if not self._host_ok():
            return self._json({"error": "Not allowed"}, 403)
        if url.path == "/":
            page = (UI / "index.html").read_text("utf-8").replace("{{TOKEN}}", self.token)
            return self._send(200, page.encode(), "text/html; charset=utf-8")
        if url.path == "/app.js":
            return self._send(200, (UI / "app.js").read_bytes(), "text/javascript; charset=utf-8")
        if url.path == "/style.css":
            return self._send(200, (UI / "style.css").read_bytes(), "text/css; charset=utf-8")

        query = parse_qs(url.query)
        if not self._token_ok(self.headers.get("X-Token") or query.get("token", [""])[0]):
            return self._json({"error": "This page is out of date. Reload it."}, 403)
        if url.path == "/api/computer":
            return self._json({
                "details": computer.details(),
                "folders": computer.common_folders(),
                "words": computer.words(),
            })
        if url.path == "/api/state":
            return self._json(self.cleaner.state())
        if url.path == "/preview":
            return self._preview(query.get("id", [""])[0])
        self._json({"error": "Not found"}, 404)

    def _preview(self, file_id: str) -> None:
        try:
            f = self.cleaner.file(file_id)
            if Path(f.path).suffix.lower() not in PREVIEW_TYPES or not f.is_unchanged():
                raise UserError("No preview")
            body = Path(f.path).read_bytes()
        except (UserError, OSError):
            return self._json({"error": "No preview"}, 404)
        self._send(200, body, PREVIEW_TYPES[Path(f.path).suffix.lower()])

    def do_POST(self) -> None:
        if not self._host_ok() or not self._token_ok(self.headers.get("X-Token")):
            return self._json({"error": "This page is out of date. Reload it."}, 403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length) or b"{}")
            route = urlparse(self.path).path
            if route == "/api/scan":
                self.cleaner.start_scan(
                    [str(f) for f in data["folders"]], float(data["minMb"]), int(data["minDays"])
                )
                self._json({"ok": True})
            elif route == "/api/cancel":
                self.cleaner.cancel()
                self._json({"ok": True})
            elif route == "/api/trash":
                self._json(self.cleaner.trash([str(i) for i in data["ids"]]))
            elif route == "/api/reveal":
                f = self.cleaner.file(str(data["id"]))
                try:
                    computer.reveal(f.path)
                except OSError as e:
                    raise UserError(str(e))
                self._json({"ok": True})
            else:
                self._json({"error": "Not found"}, 404)
        except UserError as e:
            self._json({"error": str(e)}, 400)
        except (KeyError, TypeError, ValueError, OverflowError):
            self._json({"error": "That request didn't make sense."}, 400)


class Server(ThreadingHTTPServer):
    # On Windows this option would let two copies of the app share one port.
    allow_reuse_address = not computer.IS_WINDOWS


def make_server(port: int) -> Server:
    handler = type("BoundHandler", (Handler,), {"cleaner": Cleaner(), "token": secrets.token_urlsafe(24)})
    # 127.0.0.1 means only this computer can reach the app.
    return Server(("127.0.0.1", port), handler)


def main() -> None:
    try:
        server = make_server(PORT)
    except OSError:
        server = make_server(0)  # the usual port is busy, so take any free one
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Desktop Cleaner is running at {url}\nPress Control+C here to stop it.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
