"""WedSnap Laptop Processor — standalone zero-secret Windows uploader & face indexer.

Runs locally on a helper's laptop with NO Python, NO Node.js, NO DATABASE_URL, NO SECRET_KEY,
and NO Google OAuth credentials:
1. Connects to the WedSnap API with a single-wedding `wsp_...` Processor Token.
2. Resizes thumb (480px) + preview (1600px) and runs YuNet+SFace face detection on the laptop CPU.
3. Uploads original, thumb, and preview directly to Google Drive via one-time resumable URLs.
4. Sends only Drive file IDs + normalized face vectors to the VPS, which encrypts them with SECRET_KEY.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

import cv2
import numpy as np
import requests
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif", ".mpo"}
THUMB_EDGE = 480
PREVIEW_EDGE = 1600
FACE_MAX_EDGE = 1600
FACE_MIN_SCORE = 0.7
FACE_MIN_SIZE_PX = 16
MAX_FACES = 100
FACE_WORKERS = 3
UPLOAD_WORKERS = 6
DEFAULT_SERVER = "https://129.203.119.174.nip.io"
STATE_FILE = Path.home() / ".wedsnap" / "processor_state.json"

DET_FILE = "face_detection_yunet_2023mar.onnx"
REC_FILE = "face_recognition_sface_2021dec.onnx"


def resource_dir() -> Path:
    """Locate bundled ONNX models in both source and PyInstaller --onefile modes."""
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "models"
    here = Path(__file__).resolve().parent
    for cand in (here / "models", here.parent / "backend" / "models"):
        if (cand / DET_FILE).exists() and (cand / REC_FILE).exists():
            return cand
    return here / "models"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def extract_taken_at(path: Path) -> str | None:
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            for tag in (36867, 36868, 306):  # DateTimeOriginal, DateTimeDigitized, DateTime
                val = exif.get(tag)
                if val:
                    dt = datetime.strptime(str(val).strip()[:19], "%Y:%m:%d %H:%M:%S")
                    return dt.isoformat()
    except Exception:
        pass
    return None


def make_derivatives(path: Path) -> tuple[int, int, str, bytes, bytes]:
    """Decode once locally -> (width, height, mime_type, thumb_bytes, preview_bytes)."""
    with Image.open(path) as im:
        fmt = (im.format or "JPEG").upper()
        mime_map = {
            "JPEG": "image/jpeg",
            "MPO": "image/jpeg",
            "PNG": "image/png",
            "WEBP": "image/webp",
            "HEIC": "image/heif",
            "HEIF": "image/heif",
            "AVIF": "image/avif",
        }
        mime_type = mime_map.get(fmt, "image/jpeg")
        im = ImageOps.exif_transpose(im)
        orig_w, orig_h = im.size
        if im.mode != "RGB":
            im = im.convert("RGB")

        preview = im.copy()
        preview.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE), Image.LANCZOS)
        pbuf = io.BytesIO()
        preview.save(pbuf, format="JPEG", quality=85, optimize=True)
        preview_bytes = pbuf.getvalue()

        thumb = preview
        thumb.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.LANCZOS)
        tbuf = io.BytesIO()
        thumb.save(tbuf, format="JPEG", quality=80, optimize=True)
        thumb_bytes = tbuf.getvalue()

        return orig_w, orig_h, mime_type, thumb_bytes, preview_bytes


class LocalFaceEngine:
    def __init__(self):
        mdir = resource_dir()
        self.det_path = mdir / DET_FILE
        self.rec_path = mdir / REC_FILE
        self._det = None
        self._rec = None
        self._lock = threading.Lock()

    def _ensure(self):
        if self._det is not None:
            return
        with self._lock:
            if self._det is not None:
                return
            if not self.det_path.exists() or not self.rec_path.exists():
                raise RuntimeError(f"Face models not found in {self.det_path.parent}")
            self._det = cv2.FaceDetectorYN.create(str(self.det_path), "", (320, 320), 0.6, 0.3, 500)
            self._rec = cv2.FaceRecognizerSF.create(str(self.rec_path), "")

    def detect_from_jpeg(self, jpeg_bytes: bytes) -> list[dict]:
        self._ensure()
        with Image.open(io.BytesIO(jpeg_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((FACE_MAX_EDGE, FACE_MAX_EDGE), Image.LANCZOS)
            bgr = np.ascontiguousarray(np.asarray(im)[:, :, ::-1])
        h, w = bgr.shape[:2]
        out: list[dict] = []
        with self._lock:
            self._det.setInputSize((w, h))
            _, rows = self._det.detect(bgr)
            for row in ([] if rows is None else rows):
                score = float(row[-1])
                fw, fh = float(row[2]), float(row[3])
                if score < FACE_MIN_SCORE or min(fw, fh) < FACE_MIN_SIZE_PX:
                    continue
                vec = self._rec.feature(self._rec.alignCrop(bgr, row)).flatten().astype(np.float32)
                n = float(np.linalg.norm(vec))
                if n == 0.0:
                    continue
                out.append({
                    "bbox": [float(row[0]) / w, float(row[1]) / h, fw / w, fh / h],
                    "quality": score,
                    "embedding": (vec / n).tolist(),
                })
        out.sort(key=lambda f: -f["quality"])
        return out[:MAX_FACES]


def upload_to_drive_url(url: str, data: bytes | Path, mime_type: str):
    """PUT raw file bytes directly to a single-file Google Drive resumable upload URL."""
    headers = {"Content-Type": mime_type}
    if isinstance(data, Path):
        size = data.stat().st_size
        headers["Content-Length"] = str(size)
        with open(data, "rb") as f:
            resp = requests.put(url, data=f, headers=headers, timeout=180)
    else:
        headers["Content-Length"] = str(len(data))
        resp = requests.put(url, data=data, headers=headers, timeout=120)
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Drive upload failed (HTTP {resp.status_code}): {resp.text[:200]}")
    body = resp.json()
    fid = body.get("id")
    if not fid:
        raise RuntimeError("Drive upload did not return a file ID.")
    return fid


def load_state() -> set[str]:
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return set(data.get("uploaded_hashes", []))
    except Exception:
        pass
    return set()


def save_state(hashes: set[str]):
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({"uploaded_hashes": sorted(hashes)}), encoding="utf-8")
    except Exception:
        pass


class WedSnapProcessorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("WedSnap Laptop Processor")
        root.geometry("680x540")

        self.server_var = tk.StringVar(value=DEFAULT_SERVER)
        self.token_var = tk.StringVar()
        self.folder_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Not connected")
        self.counts_var = tk.StringVar(value="Ready: 0  |  Duplicates: 0  |  Failed: 0")

        self.wedding_info = None
        self.running = False
        self.stop_event = threading.Event()
        self.log_q: queue.Queue[str] = queue.Queue()
        self.upload_q: queue.Queue[dict] = queue.Queue()
        self.face_q: queue.Queue[Path] = queue.Queue()
        self._state_lock = threading.Lock()
        self._queued_paths: set[Path] = set()
        self._pipeline_started = False
        self.faces = LocalFaceEngine()
        self.seen_hashes = load_state()
        self.counts = {"ready": 0, "dup": 0, "failed": 0}
        self._build_ui()
        self.root.after(150, self._drain_logs)

    def _build_ui(self):
        pad = {"padx": 10, "pady": 4}
        frm = ttk.Frame(self.root, padding=10)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="WedSnap Server URL").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=self.server_var, width=52).grid(row=0, column=1, sticky="ew", **pad)

        ttk.Label(frm, text="Processor Token (wsp_...)").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=self.token_var, width=52, show="*").grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Connect", command=self.connect).grid(row=1, column=2, **pad)

        ttk.Label(frm, textvariable=self.status_var, foreground="#2d6a4f").grid(
            row=2, column=0, columnspan=3, sticky="w", padx=10, pady=(2, 8)
        )

        ttk.Label(frm, text="Watch Folder").grid(row=3, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=self.folder_var, width=52).grid(row=3, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Browse…", command=self.pick_folder).grid(row=3, column=2, **pad)

        btns = ttk.Frame(frm)
        btns.grid(row=4, column=0, columnspan=3, sticky="w", padx=10, pady=6)
        self.start_btn = ttk.Button(btns, text="Start Watching Folder", command=self.toggle_watch)
        self.start_btn.pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Pick Photos Now", command=self.pick_files).pack(side="left")

        ttk.Label(frm, textvariable=self.counts_var, font=("Segoe UI", 10, "bold")).grid(
            row=5, column=0, columnspan=3, sticky="w", padx=10, pady=(6, 4)
        )

        self.log_box = scrolledtext.ScrolledText(frm, height=16, state="disabled", font=("Consolas", 9))
        self.log_box.grid(row=6, column=0, columnspan=3, sticky="nsew", padx=10, pady=6)
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(6, weight=1)

    def _log(self, text: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_q.put(f"[{ts}] {text}")

    def _drain_logs(self):
        while not self.log_q.empty():
            line = self.log_q.get_nowait()
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.counts_var.set(
            f"Ready: {self.counts['ready']}  |  Duplicates: {self.counts['dup']}  |  Failed: {self.counts['failed']}"
        )
        self.root.after(150, self._drain_logs)

    def _headers(self) -> dict[str, str]:
        return {"X-Processor-Token": self.token_var.get().strip()}

    def _base(self) -> str:
        return self.server_var.get().strip().rstrip("/")

    def connect(self):
        tok = self.token_var.get().strip()
        if not tok:
            messagebox.showwarning("Missing token", "Paste the Processor Token (wsp_...) from the wedding page.")
            return
        try:
            r = requests.get(f"{self._base()}/api/processor/wedding", headers=self._headers(), timeout=15)
            if r.status_code != 200:
                raise RuntimeError(r.json().get("detail", f"HTTP {r.status_code}"))
            self.wedding_info = r.json()
            self.status_var.set(f"Connected to wedding: {self.wedding_info['wedding_name']}")
            self._log(f"Connected to '{self.wedding_info['wedding_name']}' (token: {self.wedding_info['token_label']})")
        except Exception as e:
            self.wedding_info = None
            self.status_var.set("Connection failed")
            messagebox.showerror("Connection failed", str(e))

    def pick_folder(self):
        d = filedialog.askdirectory(title="Select wedding incoming photos folder")
        if d:
            self.folder_var.set(d)

    def pick_files(self):
        if not self.wedding_info:
            messagebox.showwarning("Not connected", "Click Connect first with a valid Processor Token.")
            return
        files = filedialog.askopenfilenames(
            title="Choose photos to process & upload",
            filetypes=[("Photos", "*.jpg *.jpeg *.png *.webp *.heic *.heif *.avif *.mpo")],
        )
        if files:
            self._enqueue_files([Path(f) for f in files])

    def toggle_watch(self):
        if self.running:
            self.stop_event.set()
            self.running = False
            self.start_btn.configure(text="Start Watching Folder")
            self._log("Stopped watching folder.")
            return
        if not self.wedding_info:
            messagebox.showwarning("Not connected", "Click Connect first with a valid Processor Token.")
            return
        folder = Path(self.folder_var.get().strip())
        if not folder.is_dir():
            messagebox.showwarning("Invalid folder", "Choose a valid folder to watch.")
            return
        self.stop_event.clear()
        self.running = True
        self.start_btn.configure(text="Stop Watching")
        self._log(f"Watching folder: {folder}")
        threading.Thread(target=self._watch_loop, args=(folder,), daemon=True).start()

    def _ensure_pipeline(self):
        if self._pipeline_started:
            return
        self._pipeline_started = True
        for i in range(FACE_WORKERS):
            threading.Thread(target=self._face_worker, name=f"face-{i+1}", daemon=True).start()
        for i in range(UPLOAD_WORKERS):
            threading.Thread(target=self._upload_worker, name=f"upload-{i+1}", daemon=True).start()
        self._log(f"Pipeline started ({FACE_WORKERS} face threads + {UPLOAD_WORKERS} upload threads)")

    def _enqueue_files(self, paths: list[Path]):
        self._ensure_pipeline()
        with self._state_lock:
            for p in paths:
                rp = p.resolve()
                if rp not in self._queued_paths:
                    self._queued_paths.add(rp)
                    self.face_q.put(p)

    def _watch_loop(self, folder: Path):
        sizes: dict[Path, int] = {}
        while not self.stop_event.is_set():
            try:
                ready_files: list[Path] = []
                for p in sorted(folder.iterdir()):
                    if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTS:
                        continue
                    sz = p.stat().st_size
                    if sz > 0 and sizes.get(p) == sz:
                        ready_files.append(p)
                    else:
                        sizes[p] = sz
                if ready_files:
                    self._enqueue_files(ready_files)
            except Exception as e:
                self._log(f"Watch error: {e}")
            time.sleep(2.0)

    def _face_worker(self):
        while True:
            path = self.face_q.get()
            try:
                digest = sha256_file(path)
                with self._state_lock:
                    if digest in self.seen_hashes:
                        continue
                self._log(f"Detecting faces: {path.name} …")
                w, h, mime_type, thumb_bytes, preview_bytes = make_derivatives(path)
                faces = self.faces.detect_from_jpeg(preview_bytes)
                taken_at = extract_taken_at(path)
                self.upload_q.put({
                    "path": path,
                    "digest": digest,
                    "size_bytes": path.stat().st_size,
                    "width": w,
                    "height": h,
                    "mime_type": mime_type,
                    "thumb_bytes": thumb_bytes,
                    "preview_bytes": preview_bytes,
                    "faces": faces,
                    "taken_at": taken_at,
                })
            except Exception as e:
                with self._state_lock:
                    self.counts["failed"] += 1
                    self._queued_paths.discard(path.resolve())
                self._log(f"FAILED {path.name}: {e}")
            finally:
                self.face_q.task_done()

    def _upload_worker(self):
        while True:
            item = self.upload_q.get()
            path: Path = item["path"]
            digest: str = item["digest"]
            try:
                init_resp = requests.post(
                    f"{self._base()}/api/processor/init-upload",
                    headers=self._headers(),
                    json={
                        "filename": path.name,
                        "content_hash": digest,
                        "size_bytes": item["size_bytes"],
                        "mime_type": item["mime_type"],
                        "width": item["width"],
                        "height": item["height"],
                        "taken_at": item["taken_at"],
                        "thumb_size_bytes": len(item["thumb_bytes"]),
                        "preview_size_bytes": len(item["preview_bytes"]),
                    },
                    timeout=30,
                )
                if init_resp.status_code != 200:
                    raise RuntimeError(init_resp.json().get("detail", f"init-upload HTTP {init_resp.status_code}"))
                info = init_resp.json()
                if info.get("status") == "duplicate":
                    with self._state_lock:
                        self.seen_hashes.add(digest)
                        save_state(self.seen_hashes)
                        self.counts["dup"] += 1
                    self._log(f"Skipped duplicate: {path.name}")
                    continue

                urls = info["upload_urls"]
                orig_id = upload_to_drive_url(urls["original"], path, item["mime_type"])
                thumb_id = upload_to_drive_url(urls["thumb"], item["thumb_bytes"], "image/jpeg")
                preview_id = upload_to_drive_url(urls["preview"], item["preview_bytes"], "image/jpeg")

                done_resp = requests.post(
                    f"{self._base()}/api/processor/complete-upload",
                    headers=self._headers(),
                    json={
                        "photo_id": info["photo_id"],
                        "drive_file_id": orig_id,
                        "thumbnail_file_id": thumb_id,
                        "preview_file_id": preview_id,
                        "model_version": "yunet-2023mar+sface-2021dec",
                        "faces": item["faces"],
                    },
                    timeout=30,
                )
                if done_resp.status_code != 200:
                    raise RuntimeError(done_resp.json().get("detail", f"complete-upload HTTP {done_resp.status_code}"))
                with self._state_lock:
                    self.seen_hashes.add(digest)
                    save_state(self.seen_hashes)
                    self.counts["ready"] += 1
                self._log(f"Ready for guests: {path.name} ({len(item['faces'])} faces)")
            except Exception as e:
                with self._state_lock:
                    self.counts["failed"] += 1
                    self._queued_paths.discard(path.resolve())
                self._log(f"FAILED {path.name}: {e}")
            finally:
                self.upload_q.task_done()


def main():
    root = tk.Tk()
    WedSnapProcessorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
