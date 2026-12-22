import json
from unittest.mock import MagicMock

import httplib2
import pytest
from fastapi.testclient import TestClient
from googleapiclient.errors import HttpError

from app.core.config import settings
from app.db.models import SystemSetting
from app.db.session import SessionLocal
from app.main import app
from app.services.storage.base import StorageAuthError, StorageError, StorageUnavailable
from app.services.storage.gdrive import GoogleDriveStorage, _map_error
from app.services.storage.local import LocalFolderStorage
from tests.helpers import FakeFaces, jpeg, make_wedding, run_worker, upload


@pytest.fixture
def photo(ph, monkeypatch):
    monkeypatch.setattr("app.workers.worker.get_face_service", lambda: FakeFaces())
    w = make_wedding(ph)
    pid = upload(ph, w["id"], [("secret.jpg", jpeg("A", 101))]).json()["results"][0]["photo_id"]
    run_worker()
    return w["id"], pid


# ---- support access ----------------------------------------------------------------------------
def test_admin_needs_audited_grant_for_photos(photo, admin, ph):
    wid, pid = photo
    url = f"/api/weddings/{wid}/photos/{pid}/thumb"
    assert admin.get(url).status_code == 404
    assert admin.get(f"/api/weddings/{wid}/photos/{pid}/original").status_code == 404
    assert admin.get(f"/api/weddings/{wid}/photo-access").json()["level"] is None
    assert admin.post(f"/api/weddings/{wid}/support-access", json={"reason": "short"}).status_code == 422
    assert admin.post(f"/api/weddings/{wid}/support-access", json={"reason": "Photographer asked me to recover failed uploads"}).status_code == 201
    assert admin.get(url).status_code == 200
    assert admin.get(f"/api/weddings/{wid}/photo-access").json()["level"] == "grant"
    seen = ph.get(f"/api/weddings/{wid}/support-access").json()          # the photographer can see it
    assert seen[0]["self_granted"] and "recover failed uploads" in seen[0]["reason"]
    assert ph.post(f"/api/weddings/{wid}/support-access/{seen[0]['id']}/revoke").status_code == 200
    assert admin.get(url).status_code == 404
    logs = [l["action"] for l in admin.get("/api/admin/audit-logs").json()]
    assert "support_access.granted" in logs and "support_access.revoked" in logs


def test_developer_cannot_self_grant_but_can_be_granted(photo, dev, ph, ph2):
    wid, pid = photo
    assert dev.post(f"/api/weddings/{wid}/support-access", json={"reason": "I want to look at photos"}).status_code == 403
    cands = ph.get(f"/api/weddings/{wid}/support-access/candidates").json()
    dev_id = [c["id"] for c in cands if c["role"] == "developer"][0]
    assert ph2.get(f"/api/weddings/{wid}/support-access/candidates").status_code == 404
    assert ph.post(f"/api/weddings/{wid}/support-access", json={"reason": "Debugging a face processing bug", "hours": 1, "grantee_id": dev_id}).status_code == 201
    assert dev.get(f"/api/weddings/{wid}/photos/{pid}/thumb").status_code == 200
    assert upload(dev, wid, [("x.jpg", jpeg("", 102))]).status_code == 403    # view/maintain only, never upload


def test_admin_with_grant_can_delete_photographer_cannot_grant_to_photographer(photo, admin, ph, ph2):
    wid, pid = photo
    assert ph.post(f"/api/weddings/{wid}/support-access", json={"reason": "Giving access to a friend", "grantee_id": "nope"}).status_code == 422
    assert ph2.post(f"/api/weddings/{wid}/support-access", json={"reason": "I am not the owner of this"}).status_code == 403
    admin.post(f"/api/weddings/{wid}/support-access", json={"reason": "Operational recovery of the event"})
    assert admin.delete(f"/api/weddings/{wid}/photos/{pid}").status_code == 200


def test_failures_endpoint_hides_filenames(photo, dev):
    assert "secret.jpg" not in json.dumps(dev.get("/api/developer/failures").json())


# ---- admin settings ----------------------------------------------------------------------------
def test_platform_settings(admin, ph, dev):
    assert ph.get("/api/admin/settings").status_code == 403 and dev.get("/api/admin/settings").status_code == 403
    assert admin.put("/api/admin/settings", json={"max_upload_mb": 0}).status_code == 422
    assert admin.put("/api/admin/settings", json={"max_upload_mb": "10"}).status_code == 422
    assert admin.put("/api/admin/settings", json={"bogus": 1}).status_code == 422
    assert admin.put("/api/admin/settings", json={"announcement": "x" * 301}).status_code == 422
    assert admin.put("/api/admin/settings", json={"announcement": "Maintenance on Sunday", "default_retention_days": 120}).json()["default_retention_days"] == "120"
    assert ph.get("/api/photographer/overview").json()["announcement"] == "Maintenance on Sunday"
    w = make_wedding(ph, wedding_date="2030-01-01")
    assert w["retention_days"] == 120 and w["expires_at"].startswith("2030-05-01")   # new events use the new default
    admin.put("/api/admin/settings", json={"announcement": "", "default_retention_days": 90})


def test_storage_and_reports(admin, ph, dev, photo):
    s = admin.get("/api/admin/storage").json()
    assert s["events"] and s["drive"]["connected"] is False
    assert "failures" in admin.get("/api/admin/reports").json()
    assert ph.get("/api/admin/storage").status_code == 403 and dev.get("/api/admin/storage").status_code == 403


# ---- Drive OAuth -------------------------------------------------------------------------------
class FakeFlow:
    code_verifier = "verifier"
    credentials = MagicMock(refresh_token="1//refresh-token-secret")

    def authorization_url(self, **kw):
        return "https://accounts.google.com/o/oauth2/auth?x=1", "state123"

    def fetch_token(self, code):
        assert code == "good-code"


@pytest.fixture
def drive_cfg(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "csecret")
    monkeypatch.setattr("app.api.developer_ops._flow", lambda state=None: FakeFlow())
    q = MagicMock()
    q.return_value.quota.return_value = {"used": 5 * 10**9, "limit": 100 * 10**9, "email": "me@gmail.com"}
    monkeypatch.setattr("app.api.developer_ops.GoogleDriveStorage", q)
    monkeypatch.setattr("app.core.status._quota_mem", {})
    monkeypatch.setattr("app.api.developer_ops.requests.post", MagicMock())


def test_drive_connect_flow(dev, ph, admin, drive_cfg):
    assert ph.post("/api/developer/drive/connect").status_code == 403 and admin.post("/api/developer/drive/connect").status_code == 403
    assert dev.post("/api/developer/storage-mode", json={"mode": "drive"}).status_code == 409    # not connected yet
    assert dev.post("/api/developer/drive/connect").json()["auth_url"].startswith("https://accounts.google.com")
    bad = dev.get("/api/developer/drive/callback?code=good-code&state=WRONG", follow_redirects=False)
    assert bad.headers["location"].endswith("drive=error")
    dev.post("/api/developer/drive/connect")                                                    # state is single use
    ok = dev.get("/api/developer/drive/callback?code=good-code&state=state123", follow_redirects=False)
    assert ok.headers["location"].endswith("drive=connected")
    with SessionLocal() as db:
        row = db.get(SystemSetting, "drive_token")
        assert row.is_secret and "refresh-token-secret" not in row.value                      # encrypted at rest
    ov = dev.get("/api/developer/overview").json()
    assert ov["drive"]["connected"] and ov["drive"]["account_email"] == "me@gmail.com"
    assert "refresh" not in json.dumps(ov)                                                     # no secrets in responses
    assert dev.post("/api/developer/storage-mode", json={"mode": "drive"}).status_code == 200
    assert dev.post("/api/developer/storage-mode", json={"mode": "local_test"}).status_code == 200
    assert dev.post("/api/developer/storage-mode", json={"mode": "s3"}).status_code == 422     # no other cloud, ever
    assert dev.post("/api/developer/drive/disconnect").status_code == 200
    assert dev.get("/api/developer/overview").json()["drive"]["connected"] is False
    assert dev.get("/api/developer/drive/callback?code=good-code&state=state123", follow_redirects=False).headers["location"].endswith("drive=error")


def test_callback_requires_developer(drive_cfg):
    assert TestClient(app).get("/api/developer/drive/callback?code=x&state=y").status_code == 401


# ---- Google Drive client (mocked) --------------------------------------------------------------
def http_error(status, body=b""):
    return HttpError(httplib2.Response({"status": status}), body)


def test_drive_error_mapping():
    assert isinstance(_map_error(http_error(503)), StorageUnavailable)
    assert isinstance(_map_error(http_error(429)), StorageUnavailable)
    assert isinstance(_map_error(http_error(401)), StorageAuthError)
    assert isinstance(_map_error(http_error(403, b"storageQuotaExceeded")), StorageUnavailable)
    assert isinstance(_map_error(http_error(403, b"userRateLimitExceeded")), StorageUnavailable)
    assert isinstance(_map_error(http_error(404)), StorageError)
    assert isinstance(_map_error(ConnectionError("down")), StorageUnavailable)


def test_drive_creates_required_folder_structure(monkeypatch):
    with SessionLocal() as db:
        from app.core.settings_store import delete_setting, set_setting
        set_setting(db, "drive_token", json.dumps({"refresh_token": "r"}), secret=True)
        delete_setting(db, "drive_needs_reconnect")
        svc = MagicMock()
        svc.files().list().execute.return_value = {"files": []}
        created = []
        counter = iter(range(100))
        def create(body, fields):
            created.append(body)
            m = MagicMock(); m.execute.return_value = {"id": f"id{next(counter)}"}; return m
        svc.files().create.side_effect = create
        monkeypatch.setattr(GoogleDriveStorage, "_svc", lambda self: svc)
        wedding = MagicMock(folder_name="Wedding_001", drive_root_folder_id=None, drive_originals_folder_id=None,
                            drive_thumbnails_folder_id=None, drive_assets_folder_id=None)
        out = GoogleDriveStorage(db).ensure_wedding_folders(wedding)
        assert [c["name"] for c in created] == ["WedSnap", "Wedding_001", "Originals", "Thumbnails", "EventAssets"]
        assert all(c["mimeType"] == "application/vnd.google-apps.folder" for c in created)
        assert out["drive_originals_folder_id"] and out["drive_root_folder_id"]
        delete_setting(db, "drive_token")


def test_drive_auth_failure_flags_reconnect(monkeypatch):
    from app.core.settings_store import delete_setting, get_setting, set_setting
    with SessionLocal() as db:
        set_setting(db, "drive_token", json.dumps({"refresh_token": "r"}), secret=True)
        svc = MagicMock()
        svc.about().get().execute.side_effect = http_error(401)
        monkeypatch.setattr(GoogleDriveStorage, "_svc", lambda self: svc)
        with pytest.raises(StorageAuthError):
            GoogleDriveStorage(db).quota()
        assert get_setting(db, "drive_needs_reconnect") == "1"
        with pytest.raises(StorageAuthError):          # refuses to work until reconnected
            GoogleDriveStorage(db)
        delete_setting(db, "drive_needs_reconnect"); delete_setting(db, "drive_token")


def test_local_storage_blocks_path_traversal():
    s = LocalFolderStorage()
    with pytest.raises(StorageError):
        s.read_original("../../../etc/passwd")
    with pytest.raises(StorageError):
        s.upload_original(MagicMock(folder_name="W"), "x", "../evil.jpg")


# ---- maintenance -------------------------------------------------------------------------------
def test_backup_and_health(dev, ph, admin):
    assert ph.post("/api/developer/backups").status_code == 403 and admin.get("/api/developer/backups").status_code == 403
    r = dev.post("/api/developer/backups")
    assert r.status_code == 201 and r.json()["bytes"] > 0
    assert any(b["name"] == r.json()["name"] for b in dev.get("/api/developer/backups").json())
    checks = dev.get("/api/developer/health-check").json()
    assert {"Disk space", "Background worker", "Face models", "Storage"} <= {c["name"] for c in checks}
    assert ph.get("/api/developer/health-check").status_code == 403
    cfg = dev.get("/api/developer/config").json()
    assert "secret_key" not in json.dumps(cfg).lower() and "google_client_secret" not in cfg


# ---- photographer maintenance ------------------------------------------------------------------
def test_edit_photographer_and_no_admin_reset(admin, ph, dev):
    r = admin.post("/api/admin/photographers", json={"email": "edit@t.io", "display_name": "Edit Me"}).json()
    pid = r["id"]
    assert admin.patch(f"/api/admin/photographers/{pid}", json={"display_name": "New Name", "phone": "999"}).status_code == 200
    assert admin.patch(f"/api/admin/photographers/{pid}", json={"display_name": None}).status_code == 422
    assert ph.patch(f"/api/admin/photographers/{pid}", json={"display_name": "x"}).status_code == 403
    assert admin.post(f"/api/admin/photographers/{pid}/reset").status_code in (404, 405)   # admins do not reset passwords
    assert admin.post(f"/api/admin/photographers/{pid}/activate").status_code == 409        # cannot activate before a password exists
