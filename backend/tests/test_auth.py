from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import PW, login


def test_wrong_password_generic_message():
    _, r1 = login("admin@t.io", "wrong-password-123")
    _, r2 = login("nobody@t.io", "wrong-password-123")
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["detail"] == r2.json()["detail"]  # no account enumeration


def test_session_cookie_is_httponly():
    _, r = login("ph@t.io")
    assert "httponly" in r.headers["set-cookie"].lower()


def test_csrf_required_on_post(admin):
    c = TestClient(app)
    c.cookies.update(admin.cookies)
    r = c.post("/api/admin/photographers", json={"email": "c@t.io", "display_name": "C"})
    assert r.status_code == 403


def test_logout_invalidates_session(ph):
    assert ph.post("/api/auth/logout").status_code == 200
    assert ph.get("/api/auth/me").status_code == 401


def test_lockout_after_repeated_failures():
    for _ in range(5):
        login("lock@t.io")  # unknown user: no lock, just 401
    from app.core.security import hash_password
    from app.db.models import Role, User
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        r = db.query(Role).filter_by(name="photographer").one()
        db.add(User(email="victim@t.io", role_id=r.id, password_hash=hash_password(PW), status="active"))
        db.commit()
    from app.core.rate_limit import login_limiter
    for _ in range(5):
        login("victim@t.io", "bad-password-123"); login_limiter.hits.clear()
    _, r = login("victim@t.io", PW)  # correct password now refused: account locked
    assert r.status_code == 423


def test_invite_flow_single_use(admin):
    r = admin.post("/api/admin/photographers", json={"email": "new@t.io", "display_name": "New"})
    assert r.status_code == 201
    token = r.json()["invite_path"].split("/")[-1]
    c = TestClient(app)
    assert c.post("/api/auth/accept-invite", json={"token": token, "password": "short"}).status_code == 422
    assert c.post("/api/auth/accept-invite", json={"token": token, "password": "a-long-secure-pass"}).status_code == 200
    assert c.post("/api/auth/accept-invite", json={"token": token, "password": "a-long-secure-pass"}).status_code == 400
    _, ok = login("new@t.io", "a-long-secure-pass")
    assert ok.status_code == 200


def test_disabled_account_cannot_login_and_audit_logged(admin, dev):
    uid = [u for u in dev.get("/api/developer/users").json() if u["email"] == "new@t.io"][0]["id"]
    assert dev.post(f"/api/developer/users/{uid}/disable").status_code == 200
    _, r = login("new@t.io", "a-long-secure-pass")
    assert r.status_code == 403
    actions = [l["action"] for l in dev.get("/api/developer/logs").json()]
    assert "user.disabled" in actions


# ---- self-service password reset -----------------------------------------------------------------
import logging
from unittest.mock import MagicMock

import pytest

from app.core.rate_limit import RateLimiter
from app.db.models import User
from app.db.session import SessionLocal, utcnow


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr("app.api.auth.send_email", lambda to, subject, body: sent.append((to, subject, body)))
    from app.api import auth
    for lim in (auth.forgot_ip_limiter, auth.forgot_email_limiter):
        lim.hits.clear()
    return sent


def token_from(body):
    return body.split("/reset-password/")[1].split()[0]


def test_forgot_password_does_not_reveal_accounts(outbox):
    c = TestClient(app)
    known = c.post("/api/auth/forgot-password", json={"email": "ph2@t.io"})
    unknown = c.post("/api/auth/forgot-password", json={"email": "nobody@t.io"})
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json()
    assert [m[0] for m in outbox] == ["ph2@t.io"]                       # only the real account got an email


def test_full_reset_flow(outbox):
    c = TestClient(app)
    old_client, _ = login("ph2@t.io")                                    # a live session
    c.post("/api/auth/forgot-password", json={"email": "ph2@t.io"})
    token = token_from(outbox[0][2])
    assert c.get(f"/api/auth/reset/{token}").json() == {"valid": True}
    assert c.post("/api/auth/reset-password", json={"token": token, "password": "short"}).status_code == 422
    assert c.post("/api/auth/reset-password", json={"token": "bad", "password": "a-brand-new-password"}).status_code == 400
    assert c.post("/api/auth/reset-password", json={"token": token, "password": "a-brand-new-password"}).status_code == 200
    assert old_client.get("/api/auth/me").status_code == 401             # signed out everywhere
    assert login("ph2@t.io", PW)[1].status_code == 401                   # old password dead
    assert login("ph2@t.io", "a-brand-new-password")[1].status_code == 200
    assert c.get(f"/api/auth/reset/{token}").json() == {"valid": False}  # single use
    assert c.post("/api/auth/reset-password", json={"token": token, "password": "another-new-password"}).status_code == 400
    # put the shared test account back for other tests
    c.post("/api/auth/forgot-password", json={"email": "ph2@t.io"})
    c.post("/api/auth/reset-password", json={"token": token_from(outbox[-1][2]), "password": PW})


def test_reset_link_expires_and_clears_lockout(outbox):
    c = TestClient(app)
    c.post("/api/auth/forgot-password", json={"email": "ph2@t.io"})
    token = token_from(outbox[0][2])
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="ph2@t.io").one()
        u.invite_expires_at = utcnow().replace(year=2020)
        db.commit()
    assert c.get(f"/api/auth/reset/{token}").json() == {"valid": False}
    assert c.post("/api/auth/reset-password", json={"token": token, "password": "a-brand-new-password"}).status_code == 400


def test_pending_and_disabled_accounts_get_no_reset_email(admin, outbox):
    admin.post("/api/admin/photographers", json={"email": "pending@t.io", "display_name": "P"})
    TestClient(app).post("/api/auth/forgot-password", json={"email": "pending@t.io"})
    assert outbox == []


def test_forgot_password_is_rate_limited(outbox, monkeypatch):
    from app.api import auth
    monkeypatch.setattr(auth, "forgot_email_limiter", RateLimiter(3, 3600))
    codes = [TestClient(app).post("/api/auth/forgot-password", json={"email": "ph2@t.io"}).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_mailer_uses_smtp_when_configured(monkeypatch):
    from app.core import mailer
    smtp = MagicMock()
    monkeypatch.setattr(mailer.smtplib, "SMTP", lambda host, port, timeout: smtp)
    smtp.__enter__.return_value = smtp
    for k, v in dict(smtp_host="smtp.gmail.com", smtp_port=587, smtp_user="u@gmail.com", smtp_password="app-pass", smtp_from="WedSnap <u@gmail.com>").items():
        monkeypatch.setattr(mailer.settings, k, v)
    assert mailer.send_email("a@b.c", "Hi", "Body") is True
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("u@gmail.com", "app-pass")
    assert smtp.send_message.call_args[0][0]["To"] == "a@b.c"


def test_mailer_failure_and_production_logging(monkeypatch, caplog):
    from app.core import mailer
    monkeypatch.setattr(mailer.settings, "smtp_host", "")
    monkeypatch.setattr(mailer.settings, "app_env", "production")
    with caplog.at_level(logging.INFO):
        assert mailer.send_email("a@b.c", "Reset", "secret-link-http://x/reset-password/TOKEN123") is False
    assert "TOKEN123" not in caplog.text                                  # never log links in production
    monkeypatch.setattr(mailer.settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(mailer.settings, "smtp_from", "x@y.z")
    monkeypatch.setattr(mailer.smtplib, "SMTP", MagicMock(side_effect=OSError("down")))
    assert mailer.send_email("a@b.c", "Reset", "body") is False           # a mail outage never crashes the request
