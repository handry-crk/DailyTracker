"""Test modul standar crk_activity. Salinan file ini ikut ke setiap repo (tests/test_crk_activity.py)."""
import importlib.util
import pathlib
import sys

import pytest
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.testclient import TestClient

_here = pathlib.Path(__file__).resolve()
_cands = [p for p in _here.parents[1].rglob("crk_activity.py") if "node_modules" not in str(p)]
_spec = importlib.util.spec_from_file_location("crk_activity_under_test", _cands[0])
crk_mod = importlib.util.module_from_spec(_spec)
sys.modules["crk_activity_under_test"] = crk_mod
_spec.loader.exec_module(crk_mod)

USERS = {"tA": {"id": "u1", "name": "Ani Admin", "role": "admin"},
         "tM": {"id": "u2", "name": "Mira Manager", "role": "manager"},
         "tS": {"id": "u3", "name": "Sari Staf", "role": "staff"}}


def current(authorization: str = Header(None)):
    u = USERS.get((authorization or "").replace("Bearer ", ""))
    if not u:
        raise HTTPException(401, "Belum masuk")
    return u


def make(db_kind: str, mode="full"):
    db = None
    if db_kind == "mongomock_motor":
        AsyncMongoMockClient = pytest.importorskip("mongomock_motor").AsyncMongoMockClient
        db = AsyncMongoMockClient()["t"]
    elif db_kind == "mongomock_sync":
        mongomock = pytest.importorskip("mongomock")
        db = mongomock.MongoClient()["t"]
    crk = crk_mod.CRKActivity(
        app_name="Test App", db=lambda: db, user_dep=current, ident=lambda u: (u["id"], u["name"], u["role"]),
        is_admin=lambda u: u["role"] == "admin", can_view_log=lambda u: u["role"] in ("admin", "manager"),
        roles={"admin": "Admin", "manager": "Manager", "staff": "Staf"}, mode=mode,
        updates=[{"id": f"u{i}", "date": f"2026-12-{i:02d}", "title": f"Fitur {i}", "body": "isi", "link": None,
                  "roles": None} for i in range(1, 8)] + [{"id": "rahasia", "date": "2026-12-14", "title": "Khusus admin",
                                                          "body": "x", "link": "/x", "roles": ["admin"]}],
        page_labels={"/": "Beranda"})
    app = FastAPI()
    app.include_router(crk.router)

    @app.post("/login/{tok}")
    async def login(tok: str, request: Request):
        u = USERS.get(tok)
        if not u:
            await crk.record("gagal masuk", None, request, name=tok, detail="PIN salah")
            raise HTTPException(401, "PIN salah")
        await crk.record("masuk", u, request)
        return {"ok": True}

    return TestClient(app, headers={"user-agent": "Mozilla/5.0 (iPhone) Safari/604.1"}), crk


def H(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(params=["memory", "mongomock_motor", "mongomock_sync"])
def env(request):
    return make(request.param)


def test_needs_login(env):
    c, _ = env
    for m, p in (("get", "/api/crk/config"), ("get", "/api/crk/updates"), ("get", "/api/crk/activity"),
                 ("get", "/api/crk/activity.csv"), ("get", "/api/crk/activity/summary")):
        assert getattr(c, m)(p).status_code == 401


def test_updates_new_account_role_filter_and_read(env):
    c, _ = env
    d = c.get("/api/crk/updates", headers=H("tS")).json()
    assert all(i["id"] != "rahasia" for i in d["items"])       # per peran
    assert d["unread"] == 5 and len(d["popup"]) == 5            # akun baru: 5 terbaru
    c.post("/api/crk/updates/read", json={"ids": d["popup"][:2]}, headers=H("tS"))
    assert c.get("/api/crk/updates", headers=H("tS")).json()["unread"] == 3
    a = c.get("/api/crk/updates", headers=H("tA")).json()
    assert any(i["id"] == "rahasia" for i in a["items"])


def test_snooze_until_next_login(env):
    c, _ = env
    assert c.get("/api/crk/updates", headers=H("tM")).json()["popup"]
    c.post("/api/crk/updates/snooze", headers=H("tM"))
    d = c.get("/api/crk/updates", headers=H("tM")).json()
    assert d["popup"] == [] and d["unread"] == 5                # lonceng tetap menghitung
    c.post("/login/tM")
    assert len(c.get("/api/crk/updates", headers=H("tM")).json()["popup"]) == 5


def test_announcements_admin_only_and_logged(env):
    c, _ = env
    body = {"title": "Rapat Rabu", "body": "Isi angka sebelum Rabu 10.00", "link": "/report", "roles": ["staff"]}
    assert c.post("/api/crk/announcements", json=body, headers=H("tM")).status_code == 403
    r = c.post("/api/crk/announcements", json=body, headers=H("tA"))
    assert r.status_code == 201
    aid = r.json()["id"]
    s = c.get("/api/crk/updates", headers=H("tS")).json()
    assert s["items"][0]["kind"] == "Pengumuman" and aid in s["popup"]
    assert all(i["id"] != aid for i in c.get("/api/crk/updates", headers=H("tM")).json()["items"])
    assert c.post("/api/crk/announcements", json={**body, "link": "https://x.com"}, headers=H("tA")).status_code == 422
    assert c.delete(f"/api/crk/announcements/{aid}", headers=H("tA")).status_code == 200
    assert c.delete(f"/api/crk/announcements/{aid}", headers=H("tA")).status_code == 404
    log = c.get("/api/crk/activity?kind=pengumuman", headers=H("tA")).json()
    assert [x["detail"] for x in log] == ["hapus: Rapat Rabu", "buat: Rapat Rabu"]


def test_activity_log_access_ip_dedup_summary_csv(env):
    c, _ = env
    c.post("/login/tS")
    c.post("/login/salah")
    for _ in range(3):
        c.post("/api/crk/view", json={"page": "/promo/65f1a2b3c4d5"}, headers=H("tS"))
    c.post("/api/crk/view", json={"page": "/"}, headers=H("tS"))
    assert c.post("/api/crk/view", json={"page": "javascript:alert(1)"}, headers=H("tS")).status_code == 422
    assert c.get("/api/crk/activity", headers=H("tS")).status_code == 403
    rows = c.get("/api/crk/activity", headers=H("tM")).json()
    kinds = [r["kind"] for r in rows]
    assert kinds.count("halaman") == 2 and "gagal masuk" in kinds and "masuk" in kinds
    assert all("ip" not in r for r in rows)
    assert {r["page"] for r in rows if r["kind"] == "halaman"} == {"/promo/:id", "/"}
    assert rows[0]["device"] == "HP · Safari"
    assert "ip" in c.get("/api/crk/activity", headers=H("tA")).json()[0]
    s = c.get("/api/crk/activity/summary", headers=H("tM")).json()
    sari = next(p for p in s if p["user"] == "Sari Staf")
    assert sari["logins"] == 1 and sari["active_days"] == 1 and "Beranda" in sari["top_pages"]
    assert next(p for p in s if p["user"] == "salah")["failed"] == 1
    csv_m = c.get("/api/crk/activity.csv", headers=H("tM")).text
    assert "waktu_wib" in csv_m and ",ip" not in csv_m.splitlines()[0]
    assert c.get("/api/crk/activity.csv", headers=H("tA")).text.splitlines()[0].endswith(",ip")
    assert c.get("/api/crk/activity?from=2026-12-10&to=2026-12-01", headers=H("tM")).status_code == 422
    assert c.get("/api/crk/activity?user=Sari%20Staf&kind=masuk", headers=H("tM")).json()[0]["user"] == "Sari Staf"
    c.post("/api/crk/logout", headers=H("tS"))
    c.post("/api/crk/logout", headers=H("tS"))  # klik ganda dalam 1 menit dicatat sekali
    assert len(c.get("/api/crk/activity?kind=keluar", headers=H("tM")).json()) == 1


def test_config_and_log_mode(env):
    c, _ = env
    cfg = c.get("/api/crk/config", headers=H("tM")).json()
    assert cfg["can_view_log"] and not cfg["is_admin"] and cfg["mode"] == "full"
    c2, _ = make("memory", mode="log")
    assert c2.get("/api/crk/updates", headers=H("tS")).json()["popup"] == []


def test_prune_and_record_never_raises():
    import asyncio
    _, crk = make("memory")

    async def run():
        await crk.store.insert("crk_activity", {"_id": "old", "at": "2020-01-01T00:00:00.000000Z", "kind": "masuk"})
        assert await crk.prune() == 1
        crk.store._get = lambda: 1 / 0  # DB rusak → record tetap diam
        await crk.record("masuk", USERS["tA"], None)
    asyncio.run(run())


def test_motor_style_cursor_to_list_not_coroutinefunction():
    """Regresi 15 Des: motor asli membungkus to_list (iscoroutinefunction False) → dulu 500 di produksi."""
    import asyncio

    class Cur:
        def __init__(self, rows):
            self.rows = rows

        def sort(self, *a):
            return self

        def to_list(self, n):  # fungsi biasa yang mengembalikan awaitable, seperti motor
            async def go():
                return self.rows[:n]
            return go()

        def __iter__(self):
            raise TypeError("'AsyncIOMotorCursor' object is not iterable")

    class Col:
        def find(self, flt):
            return Cur([{"_id": "a", "at": "2026-12-15T00:00:00Z", "kind": "masuk"}])

    store = crk_mod._Store(lambda: {"crk_activity": Col()})
    assert asyncio.run(store.find("crk_activity", {}, 10))[0]["_id"] == "a"
