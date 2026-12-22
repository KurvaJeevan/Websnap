"""Per-wedding brute-force cosine search and People clustering over in-memory matrices.
Tens of thousands of faces search in milliseconds, so no vector database is needed. Never crosses weddings."""
import json
from collections import OrderedDict

import numpy as np
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.db.models import FaceEmbedding

_cache: "OrderedDict[str, tuple]" = OrderedDict()
_people_cache: "OrderedDict[str, tuple]" = OrderedDict()
MAX_CACHED_WEDDINGS = 8


def encode_embedding(vec: np.ndarray) -> bytes:
    return encrypt("embedding", vec.astype(np.float32).tobytes())


def _load(db: Session, wedding_id: str, model_version: str):
    q = db.query(FaceEmbedding).filter_by(wedding_id=wedding_id, model_version=model_version)
    count, newest = db.query(func.count(FaceEmbedding.id), func.max(FaceEmbedding.created_at)).filter(
        FaceEmbedding.wedding_id == wedding_id, FaceEmbedding.model_version == model_version).one()
    key = (count, newest)
    hit = _cache.get(wedding_id)
    if hit and hit[0] == key:
        _cache.move_to_end(wedding_id)
        return hit[1], hit[2]
    rows = q.with_entities(FaceEmbedding.photo_id, FaceEmbedding.embedding).all()
    ids = np.array([r[0] for r in rows], dtype=object)
    mat = (np.stack([np.frombuffer(decrypt("embedding", r[1]), dtype=np.float32) for r in rows])
           if rows else np.zeros((0, 1), dtype=np.float32))
    _cache[wedding_id] = (key, mat, ids)
    while len(_cache) > MAX_CACHED_WEDDINGS:
        _cache.popitem(last=False)
    return mat, ids


def forget(wedding_id: str):
    _cache.pop(wedding_id, None)
    _people_cache.pop(wedding_id, None)


def cluster_people(
    db: Session,
    wedding_id: str,
    model_version: str,
    threshold: float = 0.50,
    anchor_threshold: float = 0.44,
    max_people: int = 50,
) -> list[dict]:
    """Group faces into Google Photos-style people collections, most photos first.

    Uses three safeguards so different people are never mixed together:
    1. Same-photo guard: two faces in the same photo cannot merge into one person.
    2. Anchor check: every face must also match the cluster's cover portrait (>= anchor_threshold).
    3. Drift guard: only high-confidence, sharp faces refine the running centroid.
    """
    count, newest = db.query(func.count(FaceEmbedding.id), func.max(FaceEmbedding.created_at)).filter(
        FaceEmbedding.wedding_id == wedding_id, FaceEmbedding.model_version == model_version
    ).one()
    key = (count, newest, round(float(threshold), 3), round(float(anchor_threshold), 3))
    hit = _people_cache.get(wedding_id)
    if hit and hit[0] == key:
        _people_cache.move_to_end(wedding_id)
        return hit[1][:max_people]

    rows = (
        db.query(
            FaceEmbedding.id,
            FaceEmbedding.photo_id,
            FaceEmbedding.bbox,
            FaceEmbedding.quality,
            FaceEmbedding.embedding,
        )
        .filter_by(wedding_id=wedding_id, model_version=model_version)
        .all()
    )
    if not rows:
        _people_cache[wedding_id] = (key, [])
        return []

    # Sort sharpest/largest faces first so each person's cover portrait looks crisp.
    parsed = []
    for emb_id, pid, bbox_json, quality, blob in rows:
        try:
            bbox = json.loads(bbox_json) if bbox_json else [0.2, 0.2, 0.2, 0.2]
        except ValueError:
            bbox = [0.2, 0.2, 0.2, 0.2]
        area = float(bbox[2] * bbox[3]) if len(bbox) == 4 else 0.0
        vec = np.frombuffer(decrypt("embedding", blob), dtype=np.float32)
        parsed.append((float(quality or 0.0), area, emb_id, pid, bbox, vec))
    parsed.sort(key=lambda x: (-x[0], -x[1]))

    centroids: list[np.ndarray] = []
    anchors: list[np.ndarray] = []
    clusters: list[dict] = []
    for qual, _area, emb_id, pid, bbox, vec in parsed:
        best_idx, best_sim = -1, -1.0
        if centroids:
            sims = np.stack(centroids) @ vec
            for idx in np.argsort(-sims):
                s = float(sims[idx])
                if s < threshold:
                    break
                # Never merge two faces from the same photo, and never drift far from the cover face.
                if pid in clusters[idx]["photo_ids"]:
                    continue
                if float(anchors[idx] @ vec) < anchor_threshold:
                    continue
                best_idx, best_sim = int(idx), s
                break

        if best_idx >= 0:
            cl = clusters[best_idx]
            cl["photo_ids"].add(pid)
            if best_sim >= 0.58 and qual >= 0.80 and cl["cent_n"] < 10:
                updated = centroids[best_idx] * cl["cent_n"] + vec
                n = float(np.linalg.norm(updated))
                if n > 1e-6:
                    centroids[best_idx] = updated / n
                    cl["cent_n"] += 1
        else:
            centroids.append(vec.astype(np.float32).copy())
            anchors.append(vec.astype(np.float32).copy())
            clusters.append({
                "cover_embedding_id": emb_id,
                "cover_photo_id": pid,
                "cover_bbox": bbox,
                "cover_quality": qual,
                "photo_ids": {pid},
                "cent_n": 1,
            })

    # Sort by distinct photo count descending (faces with more photos first), then quality.
    clusters.sort(key=lambda c: (-len(c["photo_ids"]), -c["cover_quality"]))
    out = [
        {
            # Stable ID tied to the cover face embedding so live uploads never swap two people.
            "id": c["cover_embedding_id"],
            "count": len(c["photo_ids"]),
            "cover_embedding_id": c["cover_embedding_id"],
            "cover_photo_id": c["cover_photo_id"],
            "cover_bbox": c["cover_bbox"],
            "photo_ids": list(c["photo_ids"]),
        }
        for c in clusters
    ]
    _people_cache[wedding_id] = (key, out)
    while len(_people_cache) > MAX_CACHED_WEDDINGS:
        _people_cache.popitem(last=False)
    return out[:max_people]


def search(db: Session, wedding_id: str, query: np.ndarray, threshold: float, model_version: str,
           limit: int = 300) -> list[tuple[str, float]]:
    """Return [(photo_id, best_score)] one entry per photo, best first. Scores are similarity, not identity proof."""
    mat, ids = _load(db, wedding_id, model_version)
    if mat.shape[0] == 0 or mat.shape[1] != query.shape[0]:
        return []
    sims = mat @ query.astype(np.float32)
    best: dict[str, float] = {}
    for i in np.nonzero(sims >= threshold)[0]:
        pid = ids[i]
        if sims[i] > best.get(pid, -1.0):
            best[pid] = float(sims[i])
    return sorted(best.items(), key=lambda kv: -kv[1])[:limit]
