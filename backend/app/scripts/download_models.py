"""Download the two face models from the OpenCV Model Zoo into ./models and record their hashes.
Licences (check again before any commercial release): YuNet = MIT, SFace = Apache-2.0 (weights).
See docs/AI_MODELS.md for the training-data caveat."""
import hashlib
import json
from pathlib import Path

import requests

BASE = "https://github.com/opencv/opencv_zoo/raw/main/models"
FILES = {
    "face_detection_yunet_2023mar.onnx": f"{BASE}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx": f"{BASE}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}


def main():
    out = Path("models")
    out.mkdir(exist_ok=True)
    record = {}
    for name, url in FILES.items():
        dest = out / name
        print(f"Downloading {name} ...")
        r = requests.get(url, timeout=120, allow_redirects=True)
        r.raise_for_status()
        if len(r.content) < 100_000 or r.content[:20].startswith(b"version https://"):
            raise SystemExit(f"{name}: download looks wrong (got {len(r.content)} bytes). Try again or download manually.")
        dest.write_bytes(r.content)
        record[name] = {"sha256": hashlib.sha256(r.content).hexdigest(), "bytes": len(r.content), "source": url}
        print(f"  saved {len(r.content) // 1024} KB, sha256 {record[name]['sha256'][:16]}...")
    (out / "MODELS.json").write_text(json.dumps(record, indent=2))
    print("Done. Hashes recorded in models/MODELS.json")


if __name__ == "__main__":
    main()
