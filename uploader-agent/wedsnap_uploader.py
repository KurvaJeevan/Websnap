#!/usr/bin/env python3
"""WedSnap Uploader Agent: watches a folder on the photographer's computer and sends new JPEGs to WedSnap.

Camera -> (Canon/other transfer software saves JPEGs to a folder) -> this agent -> WedSnap -> Google Drive.
The agent never talks to the camera and never sees Google credentials. It signs in as the photographer.

  python wedsnap_uploader.py --server https://photos.example.com --email me@example.com \\
         --wedding-id <id from the wedding page URL> --folder "C:\\Wedding\\Incoming"
"""
import argparse
import getpass
import hashlib
import json
import logging
import os
import sys
import time
from pathlib import Path

import requests
from PIL import Image

log = logging.getLogger("wedsnap.uploader")
JPEG_EXT = {".jpg", ".jpeg"}


class UploadError(Exception):
    def __init__(self, msg, retryable=True):
        super().__init__(msg)
        self.retryable = retryable


class Api:
    """Signs in with the photographer's account and re-signs-in automatically when the session expires."""

    def __init__(self, server, email, password):
        self.server, self.email, self.password = server.rstrip("/"), email, password
        self.s, self.csrf = requests.Session(), None

    def login(self):
        r = self.s.post(f"{self.server}/api/auth/login", json={"email": self.email, "password": self.password}, timeout=30)
        if r.status_code in (401, 403, 423, 429):
            raise SystemExit(f"Sign-in failed: {r.json().get('detail', r.status_code)}")
        r.raise_for_status()
        self.csrf = r.json()["csrf_token"]

    def upload(self, wedding_id: str, path: Path) -> dict:
        for attempt in (1, 2):
            try:
                with open(path, "rb") as fh:
                    r = self.s.post(f"{self.server}/api/weddings/{wedding_id}/photos", timeout=300,
                                    files=[("files", (path.name, fh, "image/jpeg"))], headers={"X-CSRF-Token": self.csrf or ""})
            except requests.RequestException as e:
                raise UploadError(f"network problem: {e.__class__.__name__}")
            if r.status_code == 401 and attempt == 1:
                self.login()
                continue
            break
        if r.status_code == 200:
            return r.json()["results"][0]
        detail = (r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None) or r.status_code
        # 409 (event closed) / 403 (suspended) can be fixed by the photographer, so keep retrying slowly
        raise UploadError(f"server said {r.status_code}: {detail}", retryable=r.status_code in (403, 409, 429) or r.status_code >= 500)


class Watcher:
    def __init__(self, api, wedding_id, folder, state_path, stable_seconds=3.0, recursive=True, clock=time.time):
        self.api, self.wedding_id, self.folder = api, wedding_id, Path(folder)
        self.state_path, self.stable, self.recursive, self.clock = Path(state_path), stable_seconds, recursive, clock
        self.pending: dict[str, dict] = {}   # files still being copied
        self.retry: dict[str, tuple] = {}    # path -> (attempts, retry_at)
        self.state = {"done": [], "sigs": {}}
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text())
        self.done = set(self.state["done"])
        self.stats = {"uploaded": 0, "duplicate": 0, "rejected": 0, "failed_waiting": 0}

    def _save(self):
        self.state["done"] = sorted(self.done)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        os.replace(tmp, self.state_path)

    def _files(self):
        it = self.folder.rglob("*") if self.recursive else self.folder.glob("*")
        return sorted(p for p in it if p.is_file() and p.suffix.lower() in JPEG_EXT and not p.name.startswith("."))

    @staticmethod
    def _sha(path: Path) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        return h.hexdigest()

    def busy(self) -> bool:
        """True while anything is still being copied or waiting to retry."""
        return bool(self.pending or self.retry)

    def scan(self):
        now = self.clock()
        for p in self._files():
            key = str(p)
            try:
                st = p.stat()
            except OSError:
                continue
            sig = f"{st.st_size}:{st.st_mtime_ns}"
            if self.state["sigs"].get(key) == sig:
                continue                                    # already handled this exact file
            # 1. wait until the camera software has finished writing the file
            cur = self.pending.get(key)
            if cur is None or cur["sig"] != sig:
                self.pending[key] = {"sig": sig, "since": now}
                continue
            if now - cur["since"] < self.stable or st.st_size == 0:
                continue
            if key in self.retry and now < self.retry[key][1]:
                continue
            # 2. make sure it is a real, complete JPEG
            try:
                with Image.open(p) as im:
                    im.load()
            except Exception:  # noqa: BLE001
                log.warning("Skipping %s: not a complete JPEG (will recheck if it changes)", p.name)
                self.state["sigs"][key] = sig
                self.pending.pop(key, None)
                self.stats["rejected"] += 1
                self._save()
                continue
            digest = self._sha(p)
            if digest in self.done:
                self._finish(key, sig, "duplicate", p.name)
                continue
            # 3. upload
            try:
                result = self.api.upload(self.wedding_id, p)
            except UploadError as e:
                attempts = self.retry.get(key, (0, 0))[0] + 1
                if not e.retryable:
                    log.error("Giving up on %s: %s", p.name, e)
                    self.state["sigs"][key] = sig
                    self.pending.pop(key, None)
                    self.retry.pop(key, None)
                    self._save()
                    continue
                delay = min(5 * 2 ** (attempts - 1), 300)
                self.retry[key] = (attempts, now + delay)
                self.stats["failed_waiting"] = len(self.retry)
                log.warning("Could not upload %s (%s). Retrying in %ss.", p.name, e, delay)
                continue
            if result["status"] in ("queued", "duplicate"):
                self.done.add(digest)
                self._finish(key, sig, result["status"], p.name)
            else:
                log.warning("WedSnap did not accept %s: %s", p.name, result.get("reason"))
                self.state["sigs"][key] = sig
                self.pending.pop(key, None)
                self.retry.pop(key, None)
                self.stats["rejected"] += 1
                self._save()

    def _finish(self, key, sig, status, name):
        self.state["sigs"][key] = sig
        self.pending.pop(key, None)
        self.retry.pop(key, None)
        self.stats["uploaded" if status == "queued" else "duplicate"] += 1
        self.stats["failed_waiting"] = len(self.retry)
        self._save()
        log.info("%s %s", "Uploaded" if status == "queued" else "Already in WedSnap:", name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", required=True, help="WedSnap address, e.g. https://photos.example.com")
    ap.add_argument("--email", required=True)
    ap.add_argument("--wedding-id", required=True)
    ap.add_argument("--folder", required=True, help="Folder your camera transfer software saves JPEGs into")
    ap.add_argument("--stable-seconds", type=float, default=3.0, help="How long a file must stop growing before upload")
    ap.add_argument("--no-subfolders", action="store_true")
    ap.add_argument("--once", action="store_true", help="Upload what is there, then exit (for testing)")
    a = ap.parse_args()

    folder = Path(a.folder)
    if not folder.is_dir():
        sys.exit(f"Folder not found: {folder}")
    state_dir = Path.home() / ".wedsnap"
    state_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                        handlers=[logging.StreamHandler(), logging.FileHandler(state_dir / "uploader.log", encoding="utf-8")])
    password = os.environ.get("WEDSNAP_PASSWORD") or getpass.getpass(f"Password for {a.email}: ")
    api = Api(a.server, a.email, password)
    api.login()
    w = Watcher(api, a.wedding_id, folder, state_dir / f"{a.wedding_id}.json", a.stable_seconds, not a.no_subfolders)
    log.info("Watching %s. Press Ctrl+C to stop.", folder)
    try:
        while True:
            w.scan()
            if a.once and not w.busy():
                break
            time.sleep(1.5)
    except KeyboardInterrupt:
        log.info("Stopped.")
    log.info("Summary: %s", w.stats)


if __name__ == "__main__":
    main()
