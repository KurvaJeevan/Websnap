import pytest

# (client fixture name, method, path) combinations that MUST be refused with 403.
FORBIDDEN = [
    ("ph", "GET", "/api/developer/overview"), ("ph", "GET", "/api/developer/users"),
    ("ph", "GET", "/api/developer/logs"), ("ph", "GET", "/api/admin/overview"),
    ("ph", "GET", "/api/admin/photographers"), ("ph", "GET", "/api/admin/weddings"),
    ("ph", "GET", "/api/admin/audit-logs"),
    ("admin", "GET", "/api/developer/overview"), ("admin", "GET", "/api/developer/users"),
    ("admin", "GET", "/api/developer/logs"), ("admin", "GET", "/api/photographer/overview"),
    ("dev", "GET", "/api/admin/overview"), ("dev", "GET", "/api/admin/photographers"),
    ("dev", "GET", "/api/admin/audit-logs"), ("dev", "GET", "/api/photographer/overview"),
]
ALLOWED = [
    ("dev", "/api/developer/overview"), ("dev", "/api/developer/users"), ("dev", "/api/developer/logs"),
    ("admin", "/api/admin/overview"), ("admin", "/api/admin/photographers"),
    ("admin", "/api/admin/weddings"), ("admin", "/api/admin/audit-logs"),
    ("ph", "/api/photographer/overview"),
]


@pytest.mark.parametrize("who,method,path", FORBIDDEN)
def test_forbidden(request, who, method, path):
    assert request.getfixturevalue(who).request(method, path).status_code == 403


@pytest.mark.parametrize("who,path", ALLOWED)
def test_allowed(request, who, path):
    assert request.getfixturevalue(who).get(path).status_code == 200


def test_unauthenticated_is_401():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/admin/overview").status_code == 401


def test_photographer_cannot_create_photographer(ph):
    r = ph.post("/api/admin/photographers", json={"email": "x@t.io", "display_name": "X"})
    assert r.status_code == 403


def test_developer_cannot_create_photographer(dev):
    r = dev.post("/api/admin/photographers", json={"email": "x@t.io", "display_name": "X"})
    assert r.status_code == 403
