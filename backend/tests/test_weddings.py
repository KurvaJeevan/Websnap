from fastapi.testclient import TestClient

from app.main import app
from app.core.rate_limit import RateLimiter
from tests.conftest import login


def make(c, **kw):
    r = c.post("/api/weddings", json={"name": "Asha & Ravi", "bride": "Asha", "groom": "Ravi",
                                      "welcome_message": "Welcome!", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def token_of(c, wid):
    return c.get(f"/api/weddings/{wid}/qr").json()["url"].rsplit("/", 1)[-1]


def guest(token):
    return TestClient(app).get(f"/api/guest/{token}")


def test_create_numbers_folders_and_qr(ph):
    a, b = make(ph), make(ph)
    assert a["folder_name"].startswith("Wedding_") and a["folder_name"] != b["folder_name"]
    assert a["qr_active"] is True and a["photographer"]["name"] == "Test Photographer"


def test_developer_cannot_create_or_read_weddings(dev, ph):
    assert dev.post("/api/weddings", json={"name": "X"}).status_code == 403
    assert dev.get("/api/weddings").status_code == 403
    wid = make(ph)["id"]
    assert dev.get(f"/api/weddings/{wid}").status_code == 403
    assert dev.get(f"/api/weddings/{wid}/qr.png").status_code == 403


def test_developer_metadata_has_no_private_fields(dev, ph):
    make(ph, name="Secret Names")
    rows = dev.get("/api/developer/weddings").json()
    assert rows and "Secret Names" not in str(rows)
    assert not {"name", "bride", "groom", "venue"} & set(rows[0])


def test_photographer_isolation(ph, ph2):
    wid = make(ph)["id"]
    assert wid not in [w["id"] for w in ph2.get("/api/weddings").json()]
    for method, path in [("GET", ""), ("PATCH", ""), ("GET", "/qr"), ("GET", "/qr.png"),
                         ("POST", "/qr/regenerate"), ("POST", "/qr/revoke")]:
        r = ph2.request(method, f"/api/weddings/{wid}{path}", json={"name": "hijack"} if method == "PATCH" else None)
        assert r.status_code == 404, (method, path)
    assert ph.get(f"/api/weddings/{wid}").json()["name"] == "Asha & Ravi"


def test_admin_must_pick_photographer_and_sees_all(admin, ph):
    assert admin.post("/api/weddings", json={"name": "X"}).status_code == 422
    pid = [p for p in admin.get("/api/admin/photographers").json() if p["email"] == "ph@t.io"][0]["id"]
    w = make(admin, photographer_id=pid)
    assert w["photographer"]["id"] == pid
    assert w["id"] in [x["id"] for x in ph.get("/api/weddings").json()]
    assert w["id"] in [x["id"] for x in admin.get(f"/api/weddings?photographer_id={pid}").json()]


def test_photographer_cannot_use_admin_suspend(ph):
    wid = make(ph)["id"]
    assert ph.post(f"/api/weddings/{wid}/suspend").status_code == 403


def test_qr_png_and_download(ph):
    wid = make(ph)["id"]
    r = ph.get(f"/api/weddings/{wid}/qr.png?download=1")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG" and "attachment" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "private, no-store"


def test_guest_landing_and_unknown_token():
    assert guest("nope").status_code == 404


def test_guest_sees_only_public_fields(ph):
    wid = make(ph)["id"]
    r = guest(token_of(ph, wid))
    assert r.status_code == 200 and r.json()["name"] == "Asha & Ravi"
    assert not {"id", "folder_name", "photographer", "drive_root_folder_id"} & set(r.json())


def test_regenerate_revokes_old_token(ph):
    wid = make(ph)["id"]
    old = token_of(ph, wid)
    ph.post(f"/api/weddings/{wid}/qr/regenerate")
    new = token_of(ph, wid)
    assert old != new and guest(old).status_code == 404 and guest(new).status_code == 200


def test_revoke_then_regenerate(ph):
    wid = make(ph)["id"]
    t = token_of(ph, wid)
    assert ph.post(f"/api/weddings/{wid}/qr/revoke").json()["active"] is False
    assert guest(t).status_code == 404 and ph.get(f"/api/weddings/{wid}/qr.png").status_code == 404
    ph.post(f"/api/weddings/{wid}/qr/regenerate")
    assert guest(token_of(ph, wid)).status_code == 200


def test_guest_access_toggle_close_and_expiry(ph):
    wid = make(ph)["id"]; t = token_of(ph, wid)
    ph.patch(f"/api/weddings/{wid}", json={"guest_access_enabled": False})
    assert guest(t).status_code == 410
    ph.patch(f"/api/weddings/{wid}", json={"guest_access_enabled": True})
    assert guest(t).status_code == 200
    ph.patch(f"/api/weddings/{wid}", json={"expires_on": "2020-01-01"})
    assert guest(t).status_code == 410
    ph.patch(f"/api/weddings/{wid}", json={"expires_on": "2999-01-01", "status": "closed"})
    assert guest(t).status_code == 410


def test_suspend_blocks_guests_and_photographer_cannot_undo(ph, admin):
    wid = make(ph)["id"]; t = token_of(ph, wid)
    assert admin.post(f"/api/weddings/{wid}/suspend").json()["status"] == "suspended"
    assert guest(t).status_code == 410
    assert ph.patch(f"/api/weddings/{wid}", json={"status": "active"}).status_code == 403
    admin.post(f"/api/weddings/{wid}/unsuspend")
    assert guest(t).status_code == 200


def test_validation_and_audit(ph, admin):
    assert ph.post("/api/weddings", json={"name": ""}).status_code == 422
    wid = make(ph)["id"]
    assert ph.patch(f"/api/weddings/{wid}", json={"retention_days": 0}).status_code == 422
    assert ph.patch(f"/api/weddings/{wid}", json={"status": "suspended"}).status_code == 422
    actions = [l["action"] for l in admin.get("/api/admin/audit-logs").json()]
    assert "wedding.created" in actions


def test_guest_rate_limit(monkeypatch):
    from app.api import guest as g
    monkeypatch.setattr(g, "ip_limiter", RateLimiter(3, 60))
    codes = [TestClient(app).get("/api/guest/x").status_code for _ in range(5)]
    assert codes[:3] == [404] * 3 and codes[3:] == [429] * 2
