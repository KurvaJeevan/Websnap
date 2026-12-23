"""Detection (YuNet) + recognition (SFace) through OpenCV. Models run locally; nothing is sent anywhere.
Licences: see docs/AI_MODELS.md. Embeddings from different models are NOT interchangeable."""
import io
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from app.core.config import settings
from app.services.faces.base import Face, FaceUnavailable, MultipleFacesError, NoFaceError

DET_FILE = "face_detection_yunet_2023mar.onnx"
REC_FILE = "face_recognition_sface_2021dec.onnx"
MAX_EDGE = 2048
MAX_FACES = 100


def _load_bgr(source, max_edge: int | None = None) -> np.ndarray:
    if max_edge is None:
        max_edge = settings.face_max_edge
    with Image.open(source if isinstance(source, (str, Path)) else io.BytesIO(source)) as im:
        # Ask libjpeg to decode at reduced resolution (huge RAM savings on 24-40 MP photos).
        try:
            im.draft("RGB", (max_edge, max_edge))
        except Exception:
            pass
        im = ImageOps.exif_transpose(im)
        if im.mode != "RGB":
            im = im.convert("RGB")
        im.thumbnail((max_edge, max_edge), Image.LANCZOS)
        return np.ascontiguousarray(np.asarray(im)[:, :, ::-1])


class OpenCVFaceService:
    version = "yunet-2023mar+sface-2021dec"

    def __init__(self, models_dir: str | None = None):
        d = Path(models_dir or settings.models_dir)
        self.det_path, self.rec_path = d / DET_FILE, d / REC_FILE
        self._det = self._rec = None
        self._lock = threading.Lock()

    def available(self) -> tuple[bool, str]:
        missing = [p.name for p in (self.det_path, self.rec_path) if not p.exists()]
        if missing:
            return False, "Face models not installed (" + ", ".join(missing) + "). Run: python -m app.scripts.download_models"
        return True, "ok"

    def _ensure(self):
        if self._det is None:
            with self._lock:
                if self._det is not None:
                    return
                ok, msg = self.available()
                if not ok:
                    raise FaceUnavailable(msg)
                import cv2
                try:
                    det = cv2.FaceDetectorYN.create(str(self.det_path), "", (320, 320), 0.6, 0.3, 500)
                    rec = cv2.FaceRecognizerSF.create(str(self.rec_path), "")
                    self._rec = rec
                    self._det = det
                except Exception as e:  # noqa: BLE001
                    raise FaceUnavailable(f"Could not load face models: {e}") from e

    def _faces(self, bgr: np.ndarray, min_score: float) -> list[Face]:
        self._ensure()
        h, w = bgr.shape[:2]
        with self._lock:
            self._det.setInputSize((w, h))
            _, rows = self._det.detect(bgr)
            out = []
            for row in ([] if rows is None else rows):
                score = float(row[-1])
                fw, fh = float(row[2]), float(row[3])
                if score < min_score or min(fw, fh) < settings.face_min_size_px:
                    continue
                vec = self._rec.feature(self._rec.alignCrop(bgr, row)).flatten().astype(np.float32)
                n = float(np.linalg.norm(vec))
                if n == 0:
                    continue
                out.append(Face((float(row[0]) / w, float(row[1]) / h, fw / w, fh / h), score, vec / n))
        out.sort(key=lambda f: -f.score)
        return out[:MAX_FACES]

    def process_image(self, path) -> list[Face]:
        """All usable faces in one photograph (multiple faces allowed)."""
        return self._faces(_load_bgr(path, settings.face_max_edge), settings.face_min_score)

    def embed_selfie(self, data: bytes) -> Face:
        """Exactly one main face. Raises NoFaceError / MultipleFacesError so the guest can retry."""
        faces = self._faces(_load_bgr(data, 1280), 0.8)
        if not faces:
            raise NoFaceError()
        faces.sort(key=lambda f: -(f.bbox[2] * f.bbox[3]))
        if len(faces) > 1 and faces[1].bbox[2] * faces[1].bbox[3] >= 0.5 * faces[0].bbox[2] * faces[0].bbox[3]:
            raise MultipleFacesError()
        return faces[0]


_service = None


def get_face_service():
    global _service
    if _service is None:
        _service = OpenCVFaceService()
    return _service
