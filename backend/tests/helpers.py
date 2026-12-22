import io
import zlib

import numpy as np
from PIL import Image

from app.db.session import SessionLocal
from app.services.faces.base import Face, MultipleFacesError, NoFaceError
from app.services.storage.base import PhotoStorage, StorageUnavailable


def jpeg(people: str = "", seed: int = 0, size=(64, 64)) -> bytes:
    """Noise image (unique per seed). `people` is stored as a JPEG comment: the fake face service reads it."""
    arr = np.random.default_rng(seed).integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", comment=people.encode())
    return buf.getvalue()


class FakeFaces:
    """Stands in for YuNet+SFace: 'A,B' in the JPEG comment means persons A and B appear in the image."""
    version = "fake-1"

    def available(self):
        return True, "ok"

    @staticmethod
    def vec(name: str):
        v = np.random.default_rng(zlib.crc32(name.encode())).standard_normal(128).astype(np.float32)
        return v / np.linalg.norm(v)

    def _names(self, source):
        with Image.open(source if isinstance(source, (str,)) else io.BytesIO(source)) as im:
            return [n for n in (im.info.get("comment", b"") or b"").decode().split(",") if n]

    def process_image(self, path):
        return [Face((0.1, 0.1, 0.2, 0.2), 0.99, self.vec(n)) for n in self._names(str(path))]

    def embed_selfie(self, data):
        names = self._names(data)
        if not names:
            raise NoFaceError()
        if len(names) > 1:
            raise MultipleFacesError()
        return Face((0.3, 0.3, 0.4, 0.4), 0.99, self.vec(names[0]))


class FakeDrive(PhotoStorage):
    name = "drive"

    def __init__(self):
        self.files, self.up, self.n = {}, True, 0

    def _check(self):
        if not self.up:
            raise StorageUnavailable("Cannot reach Google Drive (network problem).")

    def ensure_wedding_folders(self, wedding):
        self._check()
        return {"drive_root_folder_id": "r", "drive_originals_folder_id": "o", "drive_thumbnails_folder_id": "t", "drive_assets_folder_id": "a"}

    def upload_original(self, wedding, src_path, stored_name):
        self._check()
        self.n += 1
        ref = f"drive-{self.n}"
        self.files[ref] = open(src_path, "rb").read()
        return ref

    def upload_thumbnail(self, wedding, data, stored_name):
        self._check()
        return "thumb"

    def read_original(self, ref):
        self._check()
        return self.files[ref]

    def delete(self, ref):
        self._check()
        self.files.pop(ref, None)


def run_worker():
    from app.workers.worker import run_once
    n = 0
    with SessionLocal() as db:
        while run_once(db):
            n += 1
    return n


def make_wedding(c, **kw):
    r = c.post("/api/weddings", json={"name": "Test Wedding", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def upload(c, wid, items):
    files = [("files", (n, d, "image/jpeg")) for n, d in items]
    return c.post(f"/api/weddings/{wid}/photos", files=files)


def qr_token(c, wid):
    return c.get(f"/api/weddings/{wid}/qr").json()["url"].rsplit("/", 1)[-1]
