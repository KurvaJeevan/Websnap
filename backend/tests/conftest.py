import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["COOKIE_SECURE"] = "false"
os.environ["DATA_DIR"] = f"{_tmp}/data"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import login_limiter
from app.core.security import hash_password
from app.db.models import PhotographerProfile, Role, User
from app.db.session import SessionLocal
from app.db.session import Base, engine
from app.main import app, init_db

PW = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
def seeded():
    Base.metadata.create_all(engine)
    init_db()
    with SessionLocal() as db:
        for email, role in [("dev@t.io", "developer"), ("admin@t.io", "admin"), ("ph@t.io", "photographer"), ("ph2@t.io", "photographer")]:
            r = db.query(Role).filter_by(name=role).one()
            u = User(email=email, role_id=r.id, password_hash=hash_password(PW), status="active")
            db.add(u)
            db.flush()
            if role == "photographer":
                db.add(PhotographerProfile(user_id=u.id, display_name="Test Photographer"))
        db.commit()


@pytest.fixture(autouse=True)
def reset_limiter():
    from app.api import guest as g, photos as ph_api
    for lim in (login_limiter, g.ip_limiter, g.token_limiter, g.search_ip_limiter, g.search_token_limiter,
                g.photo_ip_limiter, g.photo_token_limiter, g.request_limiter, ph_api.upload_limiter):
        lim.hits.clear()


def login(email, pw=PW):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": pw})
    return c, r


@pytest.fixture
def dev():
    c, r = login("dev@t.io"); c.headers["X-CSRF-Token"] = r.json()["csrf_token"]; return c


@pytest.fixture
def admin():
    c, r = login("admin@t.io"); c.headers["X-CSRF-Token"] = r.json()["csrf_token"]; return c


@pytest.fixture
def ph():
    c, r = login("ph@t.io"); c.headers["X-CSRF-Token"] = r.json()["csrf_token"]; return c


@pytest.fixture
def ph2():
    c, r = login("ph2@t.io"); c.headers["X-CSRF-Token"] = r.json()["csrf_token"]; return c
