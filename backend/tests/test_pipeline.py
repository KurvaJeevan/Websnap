import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func

from app.core import signing
from app.core.config import settings
from app.core.privacy import CONSENT_VERSION
from app.db.models import AuditLog, FaceEmbedding, Photo, UploadJob, Wedding
from app.db.session import SessionLocal, utcnow
from app.main import app
from tests.helpers import FakeDrive, FakeFaces, jpeg, make_wedding, qr_token, run_worker, upload

H = {"X-Consent-Version": CONSENT_VERSION}


@pytest.fixture
def faces(monkeypatch):
    f = FakeFaces()
    monkeypatch.setattr("app.workers.worker.get_face_service", lambda: f)
    monkeypatch.setattr("app.api.guest.get_face_service", lambda: f)
    return f


def guest_search(token, who, headers=H):
    return TestClient(app).post(f"/api/guest/{token}/search", content=jpeg(who, seed=999), headers=headers)


@pytest.fixture
def event(ph, faces):
    """A wedding with three processed photos: p1 has A and B, p2 has B, p3 has C."""
    w = make_wedding(ph)
    r = upload(ph, w["id"], [("p1.jpg", jpeg("A,B", 1)), ("p2.jpg", jpeg("B", 2)), ("p3.jpg", jpeg("C", 3))])
    assert r.json()["queued"] == 3
    run_worker()
    ids = {x["filename"]: x["photo_id"] for x in r.json()["results"]}
    return {"w": w, "id": w["id"], "token": qr_token(ph, w["id"]), "photos": ids}


# ---- ingestion ---------------------------------------------------------------------------------
def test_upload_validation(ph):
    wid = make_wedding(ph)["id"]
    from PIL import Image
    png = io.BytesIO()
    Image.new("RGB", (8, 8)).save(png, "PNG")
    res = upload(ph, wid, [("a.png", png.getvalue()), ("fake.jpg", png.getvalue()), ("empty.jpg", b""), ("junk.jpg", b"not an image"),
                           ("../../evil.jpg", jpeg("", 5))]).json()["results"]
    assert [r["status"] for r in res] == ["rejected"] * 4 + ["queued"]
    with SessionLocal() as db:
        assert db.query(Photo).filter_by(wedding_id=wid).one().filename == "evil.jpg"  # path stripped


def test_upload_size_limit(ph, admin):
    wid = make_wedding(ph)["id"]
    assert admin.put("/api/admin/settings", json={"max_upload_mb": 1}).status_code == 200
    try:
        big = jpeg("", 7, size=(1400, 1400))
        assert len(big) > 1 << 20
        assert upload(ph, wid, [("big.jpg", big)]).json()["results"][0]["status"] == "rejected"
    finally:
        admin.put("/api/admin/settings", json={"max_upload_mb": 25})


def test_duplicate_detection(ph):
    wid = make_wedding(ph)["id"]
    data = jpeg("", 11)
    assert upload(ph, wid, [("a.jpg", data)]).json()["results"][0]["status"] == "queued"
    assert upload(ph, wid, [("renamed.jpg", data)]).json()["results"][0]["status"] == "duplicate"


def test_upload_permissions(ph, ph2, admin, dev):
    wid = make_wedding(ph)["id"]
    assert upload(dev, wid, [("a.jpg", jpeg("", 21))]).status_code == 404     # developers have no photo access by default
    assert upload(admin, wid, [("a.jpg", jpeg("", 22))]).status_code == 404   # no grant: looks like it does not exist
    assert upload(ph2, wid, [("a.jpg", jpeg("", 23))]).status_code == 404
    assert upload(ph, wid, [("a.jpg", jpeg("", 24))]).status_code == 200


def test_closed_and_suspended_block_uploads(ph, admin):
    wid = make_wedding(ph)["id"]
    ph.patch(f"/api/weddings/{wid}", json={"status": "closed"})
    assert upload(ph, wid, [("a.jpg", jpeg("", 31))]).status_code == 409
    ph.patch(f"/api/weddings/{wid}", json={"status": "active"})
    admin.post(f"/api/weddings/{wid}/suspend")
    assert upload(ph, wid, [("a.jpg", jpeg("", 32))]).status_code == 403


# ---- worker ------------------------------------------------------------------------------------
def test_worker_processes_end_to_end(ph, event):
    items = ph.get(f"/api/weddings/{event['id']}/photos").json()
    assert items["counts"] == {"processed": 3}
    assert ph.get(f"/api/weddings/{event['id']}/photos/{event['photos']['p1.jpg']}/thumb").headers["content-type"] == "image/jpeg"
    assert ph.get(f"/api/weddings/{event['id']}/photos/{event['photos']['p1.jpg']}/original").content[:2] == b"\xff\xd8"
    from pathlib import Path
    assert not list(Path(settings.staging_dir, event["id"]).glob("*.jpg"))        # staging cleaned
    assert list(Path(settings.local_storage_dir).rglob("Originals/*.jpg"))        # stored (test mode)
    with SessionLocal() as db:
        row = db.query(FaceEmbedding).filter_by(wedding_id=event["id"]).first()
        assert len(row.embedding) > 512 and row.embedding[:2] != b"\x00\x00"   # encrypted, not a raw float32 vector
        assert db.query(func.count(FaceEmbedding.id)).filter_by(wedding_id=event["id"]).scalar() == 4


def test_drive_outage_queues_then_recovers(ph, faces, monkeypatch):
    drive = FakeDrive()
    drive.up = False
    monkeypatch.setattr("app.workers.worker.get_storage", lambda db, mode=None: drive)
    wid = make_wedding(ph)["id"]
    pid = upload(ph, wid, [("a.jpg", jpeg("A", 41))]).json()["results"][0]["photo_id"]
    run_worker()
    with SessionLocal() as db:
        job = db.query(UploadJob).filter_by(photo_id=pid).one()
        assert (job.state, job.attempts, job.next_retry_at is not None) == ("queued", 0, True)   # waiting, nothing lost
        assert db.get(Photo, pid).status == "pending"
        job.next_retry_at = None
        db.commit()
    drive.up = True
    run_worker()
    with SessionLocal() as db:
        p = db.get(Photo, pid)
        assert (p.status, p.storage_backend, p.drive_file_id) == ("processed", "drive", "drive-1")
        assert db.get(Wedding, wid).drive_originals_folder_id == "o"
    assert drive.files["drive-1"][:2] == b"\xff\xd8"


def test_failures_back_off_then_fail_then_retry(ph, monkeypatch):
    class Broken(FakeFaces):
        def process_image(self, path):
            raise RuntimeError("boom")
    broken, good = Broken(), FakeFaces()
    svc = {"s": broken}
    monkeypatch.setattr("app.workers.worker.get_face_service", lambda: svc["s"])
    monkeypatch.setattr(settings, "max_attempts", 2)
    wid = make_wedding(ph)["id"]
    pid = upload(ph, wid, [("a.jpg", jpeg("A", 51))]).json()["results"][0]["photo_id"]
    run_worker()
    from app.db.models import ProcessingJob
    with SessionLocal() as db:
        j = db.query(ProcessingJob).filter_by(photo_id=pid).one()
        assert (j.state, j.attempts) == ("queued", 1) and j.next_retry_at > utcnow()
        j.next_retry_at = None
        db.commit()
    run_worker()
    with SessionLocal() as db:
        assert db.get(Photo, pid).status == "failed"
    items = ph.get(f"/api/weddings/{wid}/photos?status=failed").json()["items"]
    assert items[0]["note"] == "boom"
    svc["s"] = good
    assert ph.post(f"/api/weddings/{wid}/photos/{pid}/retry").status_code == 200
    run_worker()
    with SessionLocal() as db:
        assert db.get(Photo, pid).status == "processed"


def test_missing_models_wait_without_failing(ph, monkeypatch):
    class NoModels(FakeFaces):
        def available(self):
            return False, "Face models not installed"
    monkeypatch.setattr("app.workers.worker.get_face_service", lambda: NoModels())
    wid = make_wedding(ph)["id"]
    pid = upload(ph, wid, [("a.jpg", jpeg("A", 61))]).json()["results"][0]["photo_id"]
    run_worker()
    with SessionLocal() as db:
        from app.db.models import ProcessingJob
        j = db.query(ProcessingJob).filter_by(photo_id=pid).one()
        assert (j.state, j.attempts) == ("queued", 0) and "not installed" in j.last_error
        assert db.get(Photo, pid).status == "uploaded"


# ---- guest search ------------------------------------------------------------------------------
def test_guest_search_matches_right_photos(event):
    P = event["photos"]
    def ids(who):
        r = guest_search(event["token"], who)
        assert r.status_code == 200, r.text
        return {x["photo_id"] for x in r.json()["results"]}
    assert ids("A") == {P["p1.jpg"]}
    assert ids("B") == {P["p1.jpg"], P["p2.jpg"]}      # one entry per photo, multiple faces handled
    assert ids("C") == {P["p3.jpg"]}
    assert ids("Z") == set()


def test_consent_and_selfie_errors(event):
    assert guest_search(event["token"], "A", headers={}).status_code == 400
    assert guest_search(event["token"], "A", headers={"X-Consent-Version": "old"}).status_code == 400
    assert guest_search(event["token"], "").status_code == 422          # no face
    assert guest_search(event["token"], "A,B").status_code == 422       # two faces
    assert TestClient(app).post(f"/api/guest/{event['token']}/search", content=b"", headers=H).status_code == 422
    assert guest_search("bogus-token", "A").status_code == 404


def test_selfie_never_stored(event):
    from pathlib import Path
    snap = lambda: sorted(str(p) for p in Path(settings.data_dir).rglob("*") if p.is_file())
    before = snap()
    assert guest_search(event["token"], "A").status_code == 200
    assert snap() == before
    with SessionLocal() as db:
        from app.db.models import GuestSearchSession
        s = db.query(GuestSearchSession).filter_by(wedding_id=event["id"]).order_by(GuestSearchSession.consent_at.desc()).first()
        assert s.consent_version == CONSENT_VERSION and s.result_count == 1


def test_signed_photo_links(event):
    c = TestClient(app)
    r = guest_search(event["token"], "A").json()["results"][0]
    assert c.get(r["thumb_url"]).status_code == 200
    assert "attachment" in c.get(r["download_url"]).headers["content-disposition"]
    tampered = r["thumb_url"].replace("sig=", "sig=0")
    assert c.get(tampered).status_code == 403
    pid = r["photo_id"]
    old = int(time.time()) - 5
    url = f"/api/guest/{event['token']}/photo/{pid}?kind=thumb&exp={old}&sig={signing._mac(event['id'], pid, old)}"
    assert c.get(url).status_code == 403                                   # expired
    # a guest cannot reach photos they were not given, even with a valid-looking link for another photo
    other = event["photos"]["p3.jpg"]
    exp, sig = r["exp"], r["sig"]
    assert c.get(f"/api/guest/{event['token']}/photo/{other}?kind=thumb&exp={exp}&sig={sig}").status_code == 403


def test_cross_wedding_isolation(ph, event, faces):
    w2 = make_wedding(ph, name="Other wedding")
    t2 = qr_token(ph, w2["id"])
    r = guest_search(event["token"], "A").json()["results"][0]
    pid = r["photo_id"]
    c = TestClient(app)
    # token of wedding 2 + photo of wedding 1 + signature made for wedding 1 -> rejected
    assert c.get(f"/api/guest/{t2}/photo/{pid}?kind=thumb&exp={r['exp']}&sig={r['sig']}").status_code == 403
    # even a correctly signed link is refused when the photo belongs to a different wedding
    exp, sig = signing.sign(w2["id"], pid)
    assert c.get(f"/api/guest/{t2}/photo/{pid}?kind=thumb&exp={exp}&sig={sig}").status_code == 404
    # search in wedding 2 never returns wedding 1's photos
    assert guest_search(t2, "A").json()["count"] == 0


def test_original_download_gated(ph, event):
    c = TestClient(app)
    r = guest_search(event["token"], "A").json()["results"][0]
    url = r["thumb_url"].replace("kind=thumb", "kind=original")
    # Original downloads default to enabled; verify turning it off blocks access.
    assert c.get(url).status_code == 200
    ph.patch(f"/api/weddings/{event['id']}", json={"allow_original_download": False})
    assert c.get(url).status_code == 403
    ph.patch(f"/api/weddings/{event['id']}", json={"allow_original_download": True})
    got = c.get(url)
    assert got.status_code == 200 and got.content[:2] == b"\xff\xd8"


def test_zip_download(ph, event):
    c = TestClient(app)
    res = guest_search(event["token"], "B").json()["results"]
    body = {"items": [{"id": x["photo_id"], "exp": x["exp"], "sig": x["sig"]} for x in res]}
    r = c.post(f"/api/guest/{event['token']}/zip", json=body)
    assert r.status_code == 200 and len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 2
    ph.patch(f"/api/weddings/{event['id']}", json={"allow_original_download": False})
    assert c.post(f"/api/guest/{event['token']}/zip", json={**body, "original": True}).status_code == 403
    ph.patch(f"/api/weddings/{event['id']}", json={"allow_original_download": True})
    body["items"][0]["sig"] = "bad"
    assert c.post(f"/api/guest/{event['token']}/zip", json=body).status_code == 403


def test_guest_search_rate_limited(event, monkeypatch):
    from app.api import guest as g
    from app.core.rate_limit import RateLimiter
    monkeypatch.setattr(g, "search_ip_limiter", RateLimiter(2, 60))
    codes = [guest_search(event["token"], "A").status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_deletion_request_and_stats(ph, event):
    c = TestClient(app)
    assert c.post(f"/api/guest/{event['token']}/deletion-request", json={"message": "Please remove photo 3"}).status_code == 201
    c.get(f"/api/guest/{event['token']}")
    guest_search(event["token"], "A")
    reqs = ph.get(f"/api/weddings/{event['id']}/guest-requests").json()
    assert reqs[0]["message"] == "Please remove photo 3"
    assert ph.post(f"/api/weddings/{event['id']}/guest-requests/{reqs[0]['id']}/resolve").status_code == 200
    st = ph.get(f"/api/weddings/{event['id']}/stats").json()
    assert st["searches"] >= 1 and st["gallery_views"] >= 1
    assert "selfie" not in str(st).lower()


# ---- biometrics lifecycle ----------------------------------------------------------------------
def test_manual_purge_disables_search_and_processing(ph, event):
    assert ph.post(f"/api/weddings/{event['id']}/biometrics/purge").status_code == 200
    assert guest_search(event["token"], "A").status_code == 410
    with SessionLocal() as db:
        assert db.query(func.count(FaceEmbedding.id)).filter_by(wedding_id=event["id"]).scalar() == 0
    upload(ph, event["id"], [("new.jpg", jpeg("A", 77))])
    run_worker()
    with SessionLocal() as db:
        assert db.query(func.count(FaceEmbedding.id)).filter_by(wedding_id=event["id"]).scalar() == 0   # stays purged


def test_expiry_purges_biometrics(ph, event):
    from app.workers.worker import cleanup_expired
    ph.patch(f"/api/weddings/{event['id']}", json={"expires_on": "2020-01-01"})
    with SessionLocal() as db:
        assert cleanup_expired(db) >= 1
        assert db.get(Wedding, event["id"]).biometrics_purged_at is not None
        assert db.query(func.count(FaceEmbedding.id)).filter_by(wedding_id=event["id"]).scalar() == 0
        assert db.query(AuditLog).filter_by(action="wedding.biometrics_purged", target_id=event["id"]).count() == 1


def test_delete_photo_removes_everything(ph, event):
    pid = event["photos"]["p1.jpg"]
    assert ph.delete(f"/api/weddings/{event['id']}/photos/{pid}").status_code == 200
    assert ph.get(f"/api/weddings/{event['id']}/photos/{pid}/thumb").status_code == 404
    with SessionLocal() as db:
        assert db.query(FaceEmbedding).filter_by(photo_id=pid).count() == 0
    assert guest_search(event["token"], "A").json()["count"] == 0


# ---- performance -------------------------------------------------------------------------------
def test_search_speed_with_20k_faces(ph, faces):
    import numpy as np
    from app.services.faces import matcher
    w = make_wedding(ph)
    rng = np.random.default_rng(1)
    with SessionLocal() as db:
        db.add(Photo(id="perf-photo", wedding_id=w["id"], content_hash="x", filename="x.jpg", status="processed"))
        db.commit()
        now = utcnow()
        for i in range(20000):
            v = rng.standard_normal(128).astype(np.float32)
            db.add(FaceEmbedding(photo_id="perf-photo", wedding_id=w["id"], embedding=matcher.encode_embedding(v / np.linalg.norm(v)),
                                 model_version="fake-1", created_at=now))
        db.commit()
        q = FakeFaces.vec("A")
        t0 = time.perf_counter(); matcher.search(db, w["id"], q, 0.36, "fake-1"); cold = time.perf_counter() - t0
        t0 = time.perf_counter(); matcher.search(db, w["id"], q, 0.36, "fake-1"); warm = time.perf_counter() - t0
    print(f"\n20,000 faces: cold (decrypt+load) {cold:.2f}s, warm {warm * 1000:.1f} ms")
    assert warm < 0.2 and cold < 15
