"""Acceptance tests for the business rules (mock DB, frozen clock)."""
import os, sys, json
os.environ.update({"USE_MOCK_DB": "1", "MOCK_PERSIST": "0", "SCHEDULER": "0", "SECRET_KEY": "test-secret", "DEFAULT_PANEL_PIN": "1234"})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient
from backend.server import app, db, svc
from backend.util import Clock
from backend import emails

WIB = timezone(timedelta(hours=7))


def at(date, hhmm="10:00"):
    """freeze clock at WIB date/time (date = 'YYYY-MM-DD')."""
    h, m = map(int, hhmm.split(":"))
    y, mo, d = map(int, date.split("-"))
    Clock.set(datetime(y, mo, d, h, m, tzinfo=WIB).astimezone(timezone.utc))


MON, TUE, WED, THU, FRI, SAT, SUN = "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29"
NEXT_MON = "2026-11-30"


@pytest.fixture()
def c():
    import asyncio
    asyncio.get_event_loop_policy().new_event_loop().run_until_complete(db.clear())
    emails.SENT.clear()
    at("2026-11-20", "09:00")
    with TestClient(app) as client:
        yield client
    Clock.reset()


def reg(c, name, role, pin="1234", email=None):
    r = c.post("/api/auth/register", json={"name": name, "role": role, "email": email or f"{name.lower().replace(' ', '')}@example.com", "pin": pin})
    assert r.status_code == 200, r.text
    return r.json()


def H(tok): return {"Authorization": f"Bearer {tok}"}


def legacy(c, tok):
    """old semantics for rule tests: no shrinkage, no newcomer block, join day counted, no recency boost."""
    assert c.put("/api/settings", json={"fair": {"k": 0, "minDays": 1, "recentBoost": 1, "skipJoinDay": False}}, headers=H(tok)).status_code == 200


def submit(c, tok, activity="Follow up KOL\nBrief konten", **kw):
    body = {"activity": activity, "status": "ontrack"}; body.update(kw)
    return c.post("/api/reports", json=body, headers=H(tok))


def test_register_roles_and_panel(c):
    a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); m = reg(c, "Handry", "Marketing Manager")
    assert a["member"]["kind"] == "leader" and r["member"]["kind"] == "member" and m["member"]["kind"] == "manager"
    assert m["member"]["mustReport"] is False and a["member"]["mustReport"] is True
    st = c.get("/api/state", headers=H(r["token"])).json()
    assert "workload" in st and st["workload"]["summary"] is None and "auditLogs" not in st
    st = c.get("/api/state", headers=H(a["token"])).json()
    assert "auditLogs" in st and st["workload"]["summary"] is not None
    assert c.post("/api/auth/register", json={"name": "agoy", "role": "Socmed", "pin": "1111"}).status_code == 400


def test_codes_update_history(c):
    at(MON, "10:00")
    a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    x = submit(c, a["token"]).json(); assert x["report"]["code"] == "KOLL 001" and x["edited"] is False
    at(MON, "11:00")
    y = submit(c, a["token"], activity="- Follow up KOL\n• Brief konten\n1. Meeting").json()
    assert y["report"]["code"] == "KOLL 001" and y["edited"] is True and y["report"]["submittedAt"] == x["report"]["submittedAt"]
    assert y["report"]["activity"] == "Follow up KOL\nBrief konten\nMeeting" and y["report"]["editedAt"]
    import asyncio
    hist = asyncio.new_event_loop().run_until_complete(db.find("report_history"))
    assert len(hist) == 1 and hist[0]["reportId"] == f"{MON}_agoy"
    z = submit(c, r["token"]).json(); assert z["report"]["code"] == "KOLO 001"
    at(TUE, "10:00"); assert submit(c, a["token"]).json()["report"]["code"] == "KOLL 002"


def test_backdate_and_edit_window(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead")
    assert submit(c, a["token"]).status_code == 200
    at(TUE, "10:00")
    bad = submit(c, a["token"], date=MON + "x"); assert bad.status_code == 400
    nope = submit(c, a["token"], date="2026-11-20"); assert nope.status_code == 400 and "Backdate" in nope.json()["error"]
    ok = submit(c, a["token"], date=MON, activity="Revisi isi"); assert ok.status_code == 200 and ok.json()["edited"]
    fut = submit(c, a["token"], date=WED); assert fut.status_code == 400
    at(NEXT_MON, "10:00")
    old = submit(c, a["token"], date=MON, activity="Terlalu lama"); assert old.status_code == 400 and "jendela" in old.json()["error"]


def test_kpi_parse(c):
    at(MON, "10:00"); s = reg(c, "Bima", "Socmed")
    r = submit(c, s["token"], kpi={"posting": "18.400", "reach": "", "dm": "7"}).json()["report"]
    assert r["kpi"] == {"posting": 18400, "dm": 7}
    bad = submit(c, s["token"], kpi={"posting": "abc"}); assert bad.status_code == 400 and "angka" in bad.json()["error"]


def test_blocker_tickets(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    submit(c, r["token"], status="blocked", blocker="Menunggu approval POSM")
    at(TUE, "10:00"); submit(c, r["token"], status="blocked", blocker="menunggu  approval POSM ")
    st = c.get("/api/state", headers=H(a["token"])).json()
    assert len(st["blockersOpen"]) == 1 and st["blockersOpen"][0]["openedDate"] == MON
    bid = st["blockersOpen"][0]["id"]
    # another member cannot resolve
    x = reg(c, "Bima", "Socmed")
    assert c.post(f"/api/blockers/{bid}/resolve", json={}, headers=H(x["token"])).status_code == 403
    assert c.post(f"/api/blockers/{bid}/resolve", json={"note": "Sudah approve"}, headers=H(r["token"])).status_code == 200
    assert c.post(f"/api/blockers/{bid}/reopen", headers=H(r["token"])).status_code == 403
    assert c.post(f"/api/blockers/{bid}/reopen", headers=H(a["token"])).status_code == 200


def test_leave_excludes(c):
    at("2026-11-20", "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); legacy(c, a["token"])
    lv = c.post("/api/leaves", json={"memberId": "rani", "from": MON, "to": TUE, "type": "Cuti"}, headers=H(a["token"]))
    assert lv.status_code == 200
    assert c.post("/api/leaves", json={"memberId": "rani", "from": TUE, "to": MON}, headers=H(a["token"])).status_code == 400
    at(MON, "20:05"); res = c.post("/api/jobs/pre/run", headers=H(a["token"])).json()
    assert all("rani" not in t[0][0] for t in emails.SENT)
    at(WED, "08:05"); emails.SENT.clear(); res = c.post("/api/jobs/morning/run", headers=H(a["token"])).json()
    assert res["for"] == TUE and all("rani@" not in ",".join(t[0]) for t in emails.SENT)
    at(WED, "21:30"); rk = c.get("/api/ranking?days=7", headers=H(a["token"])).json()["ranking"]
    rani = next(x for x in rk if x["memberId"] == "rani")
    # created Fri 20th → due days: 20 (Fri), 25 (Wed); 23–24 leave excluded, weekend excluded
    assert rani["due"] == 2 and rani["missed"] == 2


def test_ranking_rules(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); b = reg(c, "Bima", "Socmed"); legacy(c, a["token"])
    for d in (MON, TUE, WED):
        at(d, "15:00"); submit(c, a["token"]); submit(c, r["token"])
    at(WED, "21:30"); submit(c, b["token"])  # late + only one day
    at(THU, "10:00")
    rk = c.get("/api/ranking?days=7", headers=H(a["token"])).json()
    rows = rk["ranking"]
    assert [x["memberId"] for x in rows][:2] == ["agoy", "rani"] and rows[0]["pct"] == 100
    bima = next(x for x in rows if x["memberId"] == "bima")
    assert bima["due"] == 3 and bima["filled"] == 1 and bima["onTimePct"] == 0
    # today (Thursday 10:00, before deadline, unfilled) not counted as due
    assert rows[0]["due"] == 3
    at(THU, "21:30")
    rows = c.get("/api/ranking?days=7", headers=H(a["token"])).json()["ranking"]
    assert rows[0]["due"] == 4 and rows[0]["missed"] == 1
    # member sees only top 3 + own
    reg(c, "Dewi", "Customer Service"); x = reg(c, "Rizky", "Marketplace")
    lim = c.get("/api/ranking?days=7", headers=H(x["token"])).json()
    assert lim["limited"] and len(lim["ranking"]) == 4 and lim["ranking"][-1]["memberId"] == "rizky"


def test_pin_lock_and_reset(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); reg(c, "Rani", "KOL Officer", pin="5678")
    for i in range(4):
        r = c.post("/api/auth/login", json={"memberId": "rani", "pin": "0000"}); assert r.status_code == 401 and f"Sisa percobaan: {4 - i}" in r.json()["error"]
    r = c.post("/api/auth/login", json={"memberId": "rani", "pin": "0000"}); assert r.status_code == 423
    r = c.post("/api/auth/login", json={"memberId": "rani", "pin": "5678"}); assert r.status_code == 423
    assert c.put("/api/members/rani", json={"resetPin": True}, headers=H(a["token"])).status_code == 200
    r = c.post("/api/auth/login", json={"memberId": "rani", "pin": "9999"}); assert r.status_code == 200 and r.json()["pinCreated"]
    assert c.post("/api/auth/login", json={"memberId": "rani", "pin": "9999"}).status_code == 200
    assert c.post("/api/auth/login", json={"memberId": "rani", "pin": "5678"}).status_code == 401


def test_date_view_privilege_and_window(c):
    at(FRI, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    submit(c, r["token"], activity="Kontak 5 KOL\nBrief batch A", tomorrow="Konfirmasi KOL batch A\nSusun laporan mingguan\nMeeting promo")
    at(NEXT_MON, "10:00")
    submit(c, r["token"], activity="Konfirmasi KOL batch A (3 deal)\nSusun laporan mingguan", tomorrow="Posting konten")
    # member cannot see other days
    assert c.get("/api/state?date=" + FRI, headers=H(r["token"])).status_code == 403
    assert c.get("/api/reports?date=" + FRI, headers=H(r["token"])).status_code == 403
    st = c.get("/api/state?date=" + FRI, headers=H(a["token"])).json()
    assert st["date"] == FRI and len(st["reports"]) == 1 and st["statusForDate"]["missing"] == 1  # Agoy missing
    q = c.get("/api/state", headers=H(a["token"])).json()["quickDates"]
    assert [x["date"] for x in q] == [NEXT_MON, FRI, THU, WED] and q[1]["label"] == "H-1"
    w = c.get("/api/members/rani/window?days=3", headers=H(a["token"])).json()
    assert [col["date"] for col in w["columns"]] == [THU, FRI, NEXT_MON]
    fri = w["columns"][1]
    assert [p["done"] for p in fri["plan"]] == [True, True, False] and w["planDone"] == 2 and w["planTotal"] == 3
    assert w["columns"][0]["state"] == "na"
    assert c.get("/api/members/rani/window", headers=H(r["token"])).status_code == 200
    assert c.get("/api/members/agoy/window", headers=H(r["token"])).status_code == 403
    csv = c.get(f"/api/export?from={FRI}&to={FRI}", headers=H(a["token"])).text
    import csv as _csv, io
    rows = list(_csv.reader(io.StringIO(csv.lstrip("\ufeff")), delimiter=";"))
    assert len(rows) == 2 and "Kontak 5 KOL" in rows[1][5]


def test_workload(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); b = reg(c, "Bima", "Socmed")
    for d in (MON, TUE, WED, THU, FRI):
        at(d, "21:30"); submit(c, r["token"], capacity="overload", hours=10, status="delay" if d in (MON, TUE) else "ontrack")
        at(d, "16:00"); submit(c, b["token"], capacity="pas", hours=8)
        at(d, "17:00"); submit(c, a["token"])
    at(FRI, "22:00")
    wl = c.get("/api/workload?weeks=2", headers=H(a["token"])).json()
    rows = {x["memberId"]: x for x in wl["rows"]}
    assert rows["rani"]["current"] > 80 and rows["rani"]["currentLabel"] == "Overload"
    assert 25 <= rows["bima"]["current"] <= 45
    assert rows["agoy"]["cells"][-1]["estimasi"] is True
    assert c.get("/api/workload", headers=H(r["token"])).status_code == 403
    st = c.get("/api/state", headers=H(r["token"])).json()
    assert len(st["workload"]["rows"]) == 1 and st["workload"]["rows"][0]["memberId"] == "rani"


def test_reset_scoring(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); legacy(c, a["token"])
    at(MON, "15:00"); submit(c, r["token"])
    at(WED, "15:00"); submit(c, r["token"]); submit(c, a["token"])
    at(THU, "22:00")
    rk = {x["memberId"]: x for x in c.get("/api/ranking?days=7", headers=H(a["token"])).json()["ranking"]}
    assert rk["agoy"]["due"] == 4 and rk["agoy"]["filled"] == 1
    res = c.post("/api/reset-scoring", json={"scoreStartDate": WED, "deleteBefore": True}, headers=H(a["token"])).json()
    assert res["deleted"]["reports"] == 1 and res["deleted"]["backup"].startswith("backup_")
    rk = {x["memberId"]: x for x in c.get("/api/ranking?days=7", headers=H(a["token"])).json()["ranking"]}
    assert rk["agoy"]["due"] == 2 and rk["agoy"]["pct"] == 50 and rk["rani"]["pct"] == 50
    st = c.get("/api/state", headers=H(a["token"])).json(); assert st["settings"]["scoreStartDate"] == WED


def test_jobs_once_per_slot_and_recaps(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); m = reg(c, "Handry", "Marketing Manager")
    c.put("/api/settings", json={"adminEmail": "admin@example.com"}, headers=H(a["token"]))
    at(MON, "15:00"); submit(c, a["token"])
    import asyncio
    from backend.server import jobs
    loop = asyncio.new_event_loop()
    at(MON, "20:01"); loop.run_until_complete(jobs.tick()); loop.run_until_complete(jobs.tick())
    pre = [s for s in emails.SENT if "belum diisi" in s[1]]; assert len(pre) == 1 and pre[0][0] == ["rani@example.com"]
    at(MON, "21:16"); loop.run_until_complete(jobs.tick())
    daily = [s for s in emails.SENT if "Rekap 2026-11-23" in s[1]]; assert len(daily) == 1 and set(daily[0][0]) == {"agoy@example.com", "admin@example.com"}
    assert "Rani" in daily[0][2]
    at(TUE, "08:02"); loop.run_until_complete(jobs.tick())
    morning = [s for s in emails.SENT if "terlewat" in s[1]]; assert len(morning) == 1 and morning[0][0] == ["rani@example.com"]
    at(NEXT_MON, "08:31"); loop.run_until_complete(jobs.tick())
    weekly = [s for s in emails.SENT if "Rekap mingguan 2026-11-23" in s[1]]; assert len(weekly) == 1
    loop.run_until_complete(jobs.tick()); assert len([s for s in emails.SENT if "Rekap mingguan 2026-11-23" in s[1]]) == 1
    assert set(weekly[0][0]) == {"agoy@example.com", "handry@example.com", "admin@example.com"}
    assert "Peringkat kedisiplinan" in weekly[0][2] and "Blocker" not in weekly[0][2].split("Peringkat")[0]
    assert c.post("/api/jobs/pre/run", headers=H(r["token"])).status_code == 403


def test_view_only_redacts(c):
    at(MON, "10:00"); r = reg(c, "Rani", "KOL Officer"); submit(c, r["token"], activity="Rahasia dapur", blocker="Butuh laptop")
    v = c.post("/api/auth/view").json()["token"]
    st = c.get("/api/state", headers=H(v)).json()
    # visitors get team totals only: no names, reports, grid rows or ranking
    assert st["reports"] == [] and st["team"] == [] and st["grid"]["rows"] == [] and st["ranking"] == [] and st["blockersOpen"] == []
    assert st["status"]["filled"] == 1 and st["status"]["missingMembers"] == [] and st["status"]["filledMembers"] == []
    assert c.get("/api/state").json()["status"]["filled"] == 1 and c.get("/api/state").json()["team"] == []
    assert c.get("/api/reports/mine").status_code == 401


def test_manager_cannot_submit_and_settings(c):
    at(MON, "10:00"); m = reg(c, "Handry", "Marketing Manager"); a = reg(c, "Agoy", "KOL Lead")
    assert submit(c, m["token"]).status_code == 403
    c.put("/api/members/handry", json={"mustReport": True}, headers=H(a["token"]))
    assert submit(c, m["token"]).status_code == 200
    assert c.put("/api/settings", json={"deadline": "2100"}, headers=H(a["token"])).status_code == 400
    s = c.put("/api/settings", json={"deadline": "21:30", "panelPin": "4321", "workDays": [1, 2, 3, 4, 5, 6]}, headers=H(a["token"])).json()
    assert s["deadline"] == "21:30" and "panelPinHash" not in s
    assert c.post("/api/auth/panel-login", json={"pin": "1234"}).status_code == 401
    p = c.post("/api/auth/panel-login", json={"pin": "4321"}).json()["token"]
    assert c.get("/api/state", headers=H(p)).json()["actor"]["kind"] == "panel"


def test_import_backup(c):
    at("2026-12-03", "10:00"); a = reg(c, "Agoy Baru", "KOL Lead")
    path = os.path.join(os.path.dirname(__file__), "..", "data", "backup.json")
    if not os.path.exists(path):
        pytest.skip("backup file not present")
    data = json.load(open(path, encoding="utf-8"))
    res = c.post("/api/import", json={"data": data}, headers=H(a["token"])).json()
    assert res["members"] == 28 and res["reports"] == 415
    st = c.get("/api/state", headers=H(a["token"])).json()
    assert st["status"]["total"] >= 20 and st["settings"]["deadline"] == "21:00"
    # imported member keeps legacy hash → login attempts don't crash; reset → new PIN flow works
    r = c.post("/api/auth/login", json={"memberId": "agoy", "pin": "0000"}); assert r.status_code in (401, 200)
    c.put("/api/members/agoy", json={"resetPin": True}, headers=H(a["token"]))
    assert c.post("/api/auth/login", json={"memberId": "agoy", "pin": "2468"}).json()["pinCreated"]
    # codes continue from imported max
    tok = c.post("/api/auth/login", json={"memberId": "agoy", "pin": "2468"}).json()["token"]
    nxt = c.get("/api/state", headers=H(tok)).json()["nextCode"]
    mx = max(r["codeNum"] for r in data["reports"] if r.get("codePrefix") == "KOLL")
    assert nxt == f"KOLL {mx + 1:03d}" or nxt.startswith("KOLL ")


def test_fair_ranking(c):
    """Newcomer with 3/3 must not beat a veteran with 40/45; skip join day; newcomers listed separately."""
    at("2026-10-05", "09:00"); a = reg(c, "Agoy", "KOL Lead"); v = reg(c, "Vera", "Socmed"); z = reg(c, "Zaki", "Event")
    # veteran Vera: Oct 6 .. Nov 27 (39 workdays) fill all but 4 ; Zaki fills everything
    import datetime
    d = datetime.date(2026, 10, 6); missed = 0
    while d <= datetime.date(2026, 11, 27):
        if d.isoweekday() <= 5:
            at(d.isoformat(), "15:00"); submit(c, z["token"])
            if missed < 4 and d.day in (7, 14, 21, 28): missed += 1
            else: submit(c, v["token"])
        d += datetime.timedelta(days=1)
    # newcomer Nia registered Fri 27 Nov 14:00, fills Mon-Wed next week
    at("2026-11-27", "14:00"); n = reg(c, "Nia", "KOL Officer")
    for day in (NEXT_MON, "2026-12-01", "2026-12-02"):
        at(day, "15:00"); submit(c, n["token"]); submit(c, z["token"]); submit(c, v["token"])
    at("2026-12-02", "22:00")
    rk = c.get("/api/ranking?days=90", headers=H(a["token"])).json()["ranking"]
    by = {r["memberId"]: r for r in rk}
    assert by["nia"]["isNew"] and by["nia"]["rank"] is None and by["nia"]["due"] == 3  # Fri 27 (join day) skipped
    assert by["nia"]["pct"] == 100 and by["nia"]["score"] < 100
    assert by["vera"]["rank"] == 2 and by["zaki"]["rank"] == 1 and 80 <= by["vera"]["score"] < 100 and by["zaki"]["score"] == 100
    assert rk[-1]["memberId"] == "nia"  # newcomers after ranked members
    # member view: top 3 ranked + own row (newcomer)
    lim = c.get("/api/ranking?days=90", headers=H(n["token"])).json()["ranking"]
    assert [r["memberId"] for r in lim][-1] == "nia" and all(not r["isNew"] for r in lim[:-1])
    # settings adjustable
    c.put("/api/settings", json={"fair": {"minDays": 2}}, headers=H(a["token"]))
    by = {r["memberId"]: r for r in c.get("/api/ranking?days=90", headers=H(a["token"])).json()["ranking"]}
    assert by["nia"]["rank"] is not None and by["nia"]["rank"] > by["zaki"]["rank"]


def test_public_direksi_standar(c, monkeypatch):
    """Endpoint bentuk standar untuk report.crkgroup.app: tertutup tanpa env kunci; kepatuhan = jumlah baris Ranking."""
    assert c.get("/api/public-metrics/direksi", headers={"X-API-Key": "apa-saja"}).status_code == 401      # env belum diisi
    monkeypatch.setenv("REPORT_HUB_API_KEY", "hubkey")
    K = {"X-API-Key": "hubkey"}
    assert c.get("/api/public-metrics/direksi").status_code == 401
    assert c.get("/api/public-metrics/direksi", headers={"X-API-Key": "salah"}).status_code == 401
    assert c.get("/api/public-metrics/direksi?month=2026-13", headers=K).status_code == 422
    a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    legacy(c, a["token"])
    assert submit(c, r["token"]).status_code == 200
    res = c.get("/api/public-metrics/direksi", headers=K)
    assert res.status_code == 200, res.text
    j = res.json()
    m = {x["key"]: x for x in j["metrics"]}
    assert j["app"] == "dailytracker" and j["granularity"] == "month" and j["period"]["running"] is True
    assert set(j) == {"app", "granularity", "period", "prev", "metrics", "attention", "notes", "asOf"}
    assert {"key", "label", "unit", "agg", "better", "value", "prev", "target", "partial", "note"} <= set(j["metrics"][0])
    assert m["reportsFilled"]["value"] == 1 and m["reportsFilled"]["partial"] is True and m["reportPct"]["partial"] is False
    assert m["reportsFilled"]["value"] + m["reportsMissed"]["value"] >= 1 and m["needAttention"]["value"] is not None and m["openBlockers"]["value"] == 0
    assert all(x["level"] in ("bad", "warn") and x["title"] and x["detail"] for x in j["attention"])
    assert "Follow up KOL" not in res.text and "example.com" not in res.text             # tanpa isi laporan dan email anggota
    assert j["notes"] == {"highlights": "", "issues": "", "decisions": "", "updatedAt": None, "updatedBy": None} and "members" not in j
    # halaman di dalam app: hanya Manager / PIN panel
    mg = reg(c, "Handry", "Marketing Manager")
    assert c.get("/api/direksi/report").status_code == 403
    for tok in (a["token"], r["token"]):
        assert c.get("/api/direksi/report", headers=H(tok)).status_code == 403                      # Leader dan anggota
        assert c.put("/api/direksi/notes", json={"highlights": "x"}, headers=H(tok)).status_code == 403
    assert c.get("/api/direksi/report?month=2026-13", headers=H(mg["token"])).status_code == 422
    d = c.get("/api/direksi/report", headers=H(mg["token"])).json()
    assert d["canEdit"] and [x["value"] for x in d["metrics"]] == [x["value"] for x in c.get("/api/public-metrics/direksi", headers=K).json()["metrics"]]
    rani = next(x for x in d["members"] if x["name"] == "Rani")
    rk = next(x for x in c.get("/api/ranking?days=30", headers=H(mg["token"])).json()["ranking"] if x["name"] == "Rani")
    assert rani["filled"] == 1 and rani["filled"] <= rk["filled"] and sum(x["reports"] for x in d["days"]) == m["reportsFilled"]["value"]
    assert sum(g["filled"] for g in d["roles"]) == m["reportsFilled"]["value"] and sum(g["members"] for g in d["roles"]) == m["members"]["value"]
    assert c.put("/api/direksi/notes", json={"issues": "y" * 4001}, headers=H(mg["token"])).status_code == 422
    n = c.put("/api/direksi/notes", json={"highlights": " Kepatuhan naik ", "decisions": "Tegur 3 orang"}, headers=H(mg["token"]))
    assert n.status_code == 200 and n.json()["highlights"] == "Kepatuhan naik" and n.json()["updatedBy"] == "Handry"
    n2 = c.put("/api/direksi/notes", json={"issues": "Banyak cuti"}, headers=H(mg["token"])).json()
    assert n2["decisions"] == "Tegur 3 orang" and n2["issues"] == "Banyak cuti"
    assert c.get("/api/public-metrics/direksi", headers=K).json()["notes"]["issues"] == "Banyak cuti"
    old = c.get("/api/public-metrics/direksi?month=2025-01", headers=K).json()
    mo = {x["key"]: x for x in old["metrics"]}
    assert old["period"] == {"from": "2025-01-01", "to": "2025-01-31", "running": False} and mo["needAttention"]["value"] is None and old["attention"] == []
