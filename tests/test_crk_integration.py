"""Integrasi Log aktivitas (mode log) di Daily Tracker."""
import os

os.environ.update({"USE_MOCK_DB": "1", "MOCK_PERSIST": "0", "SCHEDULER": "0", "SECRET_KEY": "test-secret", "DEFAULT_PANEL_PIN": "1234"})

from fastapi.testclient import TestClient  # noqa: E402

from backend.server import app  # noqa: E402


def H(t):
    return {"Authorization": f"Bearer {t}"}


def test_login_logged_and_access():
    with TestClient(app) as c:
        r = c.post("/api/auth/register", json={"name": "Rani Uji", "role": "KOL Officer", "email": "rani.uji@example.com", "pin": "1234"}).json()
        m = c.post("/api/auth/register", json={"name": "Handry Uji", "role": "Marketing Manager", "email": "h.uji@example.com", "pin": "1234"}).json()
        rid = r["member"]["id"]
        assert c.post("/api/auth/login", json={"memberId": rid, "pin": "9999"}).status_code == 401
        rt = c.post("/api/auth/login", json={"memberId": rid, "pin": "1234"}).json()["token"]
        assert c.post("/api/auth/panel-login", json={"pin": "0000"}).status_code == 401
        c.post("/api/crk/view", json={"page": "/sec-form"}, headers=H(rt))
        c.post("/api/crk/logout", headers=H(rt))
        assert c.get("/api/crk/activity", headers=H(rt)).status_code == 403
        assert c.get("/api/crk/config").status_code == 401  # pengunjung tanpa token
        v = c.post("/api/auth/view").json()["token"]
        assert c.get("/api/crk/config", headers=H(v)).status_code == 401
        got = {(x["user"], x["kind"]) for x in c.get("/api/crk/activity", headers=H(m["token"])).json()}
        assert {("Rani Uji", "gagal masuk"), ("Rani Uji", "masuk"), ("Rani Uji", "halaman"), ("Rani Uji", "keluar"),
                ("Panel", "gagal masuk")} <= got
