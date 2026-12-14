import io, os, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_rules import c, reg, H, submit, at, MON, TUE, WED, THU, FRI, NEXT_MON  # noqa: F401 (fixtures)
import openpyxl

TASKS = [
    {"process": "Brief", "activity": "Menyusun brief konten mingguan", "deliverable": "Google Drive/Brief", "freq": 1, "minutes": 60, "period": "Weekly"},
    {"process": "Brief", "activity": "Review brief dengan Leader", "deliverable": "Notulen", "freq": 1, "minutes": 30, "period": "Weekly"},
    {"process": "Produksi Konten", "activity": "Edit video daily posting", "deliverable": "Drive/Video", "freq": 1, "minutes": 180, "period": "Daily"},
    {"process": "Laporan", "activity": "Rekap bulanan", "deliverable": "Sheet", "freq": 1, "minutes": 120, "period": "Monthly"},
]


def test_wla_fte_and_save(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Hamdi", "Creative Production")
    me = c.get("/api/wla/me", headers=H(r["token"])).json()
    assert me["tasks"] == [] and me["fte"]["label"] == "Belum diisi" and me["params"]["daysPerYear"] == 264
    # draft is lenient: half-filled rows are kept, fully empty rows dropped, nothing is lost
    half = [{"process": "x", "activity": "", "freq": 1, "minutes": 10}, {"process": "", "activity": "", "deliverable": ""}, {"process": "Konten", "activity": "Edit video", "freq": "abc", "minutes": 30}]
    dr = c.put("/api/wla/me", json={"tasks": half, "status": "draft"}, headers=H(r["token"]))
    assert dr.status_code == 200 and dr.json()["status"] == "draft" and len(dr.json()["tasks"]) == 2 and dr.json()["incomplete"] == [1, 2]
    assert len(c.get("/api/wla/me", headers=H(r["token"])).json()["tasks"]) == 2
    # submitting the same rows is strict
    bad = c.put("/api/wla/me", json={"tasks": half, "status": "submitted"}, headers=H(r["token"]))
    assert bad.status_code == 400 and "Baris 1" in bad.json()["error"]
    assert c.get("/api/wla/me", headers=H(r["token"])).json()["status"] == "draft"
    doc = c.put("/api/wla/me", json={"tasks": TASKS, "status": "submitted"}, headers=H(r["token"])).json()
    # annual minutes: 60*52.8 + 30*52.8 + 180*264 + 120*12 = 3168+1584+47520+1440 = 53712 ; available 264*480*0.9 = 114048 → 0.47
    assert doc["fte"]["annualMinutes"] == 53712 and doc["fte"]["availableMinutes"] == 114048 and doc["fte"]["fte"] == 0.47
    assert doc["fte"]["label"] == "Underload" and doc["status"] == "submitted" and doc["submittedAt"]
    # member cannot set reviewed, cannot read others
    assert c.put("/api/wla/me", json={"tasks": TASKS, "status": "reviewed"}, headers=H(r["token"])).status_code == 400
    assert c.get("/api/wla/members/hamdi", headers=H(r["token"])).status_code == 200
    assert c.get("/api/wla/summary", headers=H(r["token"])).status_code == 403
    assert c.put("/api/wla/members/agoy", json={"tasks": TASKS}, headers=H(r["token"])).status_code == 403
    # leader summary + review
    sm = c.get("/api/wla/summary", headers=H(a["token"])).json()
    row = next(x for x in sm["rows"] if x["memberId"] == "hamdi")
    assert row["fte"] == 0.47 and row["processes"] == 3 and row["tasks"] == 4 and sm["stats"]["filled"] == 1
    heavy = [dict(t, minutes=t["minutes"] * 3) for t in TASKS]
    d2 = c.put("/api/wla/members/hamdi", json={"tasks": heavy, "status": "reviewed"}, headers=H(a["token"])).json()
    assert d2["status"] == "reviewed" and d2["reviewedBy"] == "Agoy"
    sm = c.get("/api/wla/summary", headers=H(a["token"])).json()
    assert next(x for x in sm["rows"] if x["memberId"] == "hamdi")["label"] == "Overload"
    # thresholds editable
    c.put("/api/settings", json={"wla": {"thOver": 2.0, "allowancePct": 0}}, headers=H(a["token"]))
    sm = c.get("/api/wla/summary", headers=H(a["token"])).json()
    assert sm["params"]["thOver"] == 2.0 and next(x for x in sm["rows"] if x["memberId"] == "hamdi")["label"] == "Normal"


def test_wla_suggest_and_export(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Hamdi", "Creative Production")
    for d in (MON, TUE, WED, THU, FRI):
        at(d, "15:00"); submit(c, r["token"], activity="Edit video daily posting\nCollect file website" + ("\nMeeting mingguan" if d == WED else ""))
    at(FRI, "16:00")
    sg = c.get("/api/wla/suggest?days=30", headers=H(r["token"])).json()
    acts = {s["activity"]: s for s in sg["suggestions"]}
    assert acts["Edit video daily posting"]["period"] == "Daily" and acts["Edit video daily posting"]["count"] == 5
    assert "Meeting mingguan" not in acts  # appears once only
    c.put("/api/wla/me", json={"tasks": TASKS}, headers=H(r["token"]))
    x = c.get("/api/wla/export", headers=H(r["token"]))
    assert x.status_code == 200 and "WLA_Hamdi" in x.headers["content-disposition"]
    ws = openpyxl.load_workbook(io.BytesIO(x.content)).active
    assert ws["C4"].value == "Hamdi" and ws["C3"].value == "Creative Production" and ws["A8"].value == "Category"
    assert ws["D9"].value == "Brief" and ws["E9"].value == "1.1" and ws["E10"].value == "1.2" and ws["D10"].value is None
    assert ws["D11"].value == "Produksi Konten" and ws["C11"].value == 2 and ws["J11"].value == "Daily" and ws["I11"].value == 180
    assert ws["D12"].value == "Laporan" and ws["A13"].value is None  # placeholders cleared
    assert ws["F14"].value == "Total menit per tahun" and ws["I14"].value == 53712
    # leader: zip of all + recap
    z = c.get("/api/wla/export", headers=H(a["token"]))
    assert z.status_code == 200 and z.headers["content-type"].startswith("application/zip")
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "WLA_Hamdi.xlsx" in names and any(n.startswith("00_Rekap_WLA") for n in names)
    one = c.get("/api/wla/export?memberId=hamdi", headers=H(a["token"]))
    assert one.status_code == 200 and "xlsx" in one.headers["content-disposition"]
    assert c.get("/api/wla/export?memberId=agoy", headers=H(r["token"])).status_code == 403


def test_changelog_and_announcements(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    st = c.get("/api/state", headers=H(r["token"])).json()
    assert st["changelogSeen"] == 0 and len(st["changelog"]) >= 5 and all(not x["kinds"] or "member" in x["kinds"] for x in st["changelog"])
    lead = c.get("/api/state", headers=H(a["token"])).json()
    assert any("leader" in x["kinds"] for x in lead["changelog"])
    top = max(x["id"] for x in st["changelog"])
    assert c.post("/api/auth/changelog-seen", json={"id": top}, headers=H(r["token"])).status_code == 200
    assert c.get("/api/state", headers=H(r["token"])).json()["changelogSeen"] == top
    assert c.post("/api/announcements", json={"text": "Besok libur"}, headers=H(r["token"])).status_code == 403
    assert c.post("/api/announcements", json={"text": "ab"}, headers=H(a["token"])).status_code == 400
    res = c.post("/api/announcements", json={"title": "Libur", "text": "Besok libur bersama, tidak perlu lapor."}, headers=H(a["token"])).json()
    aid = res["announcements"][0]["id"]
    st = c.get("/api/state", headers=H(r["token"])).json()
    assert len(st["announcements"]) == 1 and st["announceSeenAt"] == ""
    c.post("/api/auth/changelog-seen", json={"announceAt": st["announcements"][0]["publishedAt"]}, headers=H(r["token"]))
    assert c.get("/api/state", headers=H(r["token"])).json()["announceSeenAt"] == st["announcements"][0]["publishedAt"]
    assert c.delete(f"/api/announcements/{aid}", headers=H(a["token"])).status_code == 200
    assert c.get("/api/state", headers=H(r["token"])).json()["announcements"] == []
    assert c.get("/api/state").json()["changelog"] == []


def test_push_and_texts(c):
    import asyncio
    from backend.server import push, jobs
    from backend import push as pushmod
    pushmod.SENT.clear()
    delivered = []
    async def fake(sub, payload): delivered.append((sub["memberId"], payload)); return True
    push.transport = fake
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); m = reg(c, "Handry", "Marketing Manager")
    assert c.get("/api/push/vapid").json()["publicKey"]
    bad = c.post("/api/push/subscribe", json={"subscription": {"endpoint": ""}}, headers=H(r["token"])); assert bad.status_code == 400
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}
    assert c.post("/api/push/subscribe", json={"subscription": sub}, headers=H(r["token"])).status_code == 200
    assert c.post("/api/push/subscribe", json={"subscription": sub}, headers=H(r["token"])).status_code == 200  # same endpoint replaces
    assert c.post("/api/push/subscribe", json={"subscription": {"endpoint": "https://push.example/lead", "keys": {"p256dh": "k", "auth": "a"}}}, headers=H(a["token"])).status_code == 200
    st = c.get("/api/state", headers=H(a["token"])).json(); assert st["pushCounts"] == {"rani": 1, "agoy": 1}
    assert c.post("/api/push/test", headers=H(r["token"])).json()["sent"] == 1
    assert c.post("/api/push/test", headers=H(m["token"])).status_code == 400
    at(MON, "15:00"); submit(c, a["token"])
    loop = asyncio.new_event_loop()
    at(MON, "20:01"); loop.run_until_complete(jobs.tick())
    pre = [d for d in delivered if "belum diisi" in d[1]]; assert len(pre) == 1 and pre[0][0] == "rani"
    at(MON, "21:16"); loop.run_until_complete(jobs.tick())
    daily = [d for d in delivered if "Rekap Sen" in d[1]]; assert len(daily) == 1 and daily[0][0] == "agoy" and "Rani" in daily[0][1]
    at(TUE, "08:02"); loop.run_until_complete(jobs.tick())
    morning = [d for d in delivered if "terlewat" in d[1]]; assert len(morning) == 1 and morning[0][0] == "rani"
    logs = loop.run_until_complete(push.svc.db.find("reminder_logs"))
    assert any(l["slot"] == "pre" and "push×1" in l["recipients"] for l in logs)
    # unsubscribe
    assert c.delete("/api/push/subscribe", headers=H(r["token"])).json()["removed"] == 1
    # WA texts for the panel
    assert c.get("/api/texts", headers=H(r["token"])).status_code == 403
    t = c.get("/api/texts", headers=H(a["token"])).json()
    assert "Rani" in t["reminder"] and "21:00" in t["reminder"] and t["missing"] == 2 and "Rekap mingguan" in t["weekly"] and "Rani" in t["morning"]
    push.transport = None


def test_attention_alert_and_last_seen(c):
    import asyncio
    from backend.server import push, jobs
    delivered = []
    async def fake(sub, payload): delivered.append((sub["memberId"], payload)); return True
    push.transport = fake
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); b = reg(c, "Bima", "Socmed"); m = reg(c, "Handry", "Marketing Manager")
    c.post("/api/push/subscribe", json={"subscription": {"endpoint": "https://push.example/m", "keys": {"p256dh": "k", "auth": "a"}}}, headers=H(m["token"]))
    st = c.get("/api/state", headers=H(a["token"])).json()
    me = next(x for x in st["team"] if x["id"] == "agoy"); assert me["lastLoginAt"] and me["lastSeenAt"]
    for d in (MON, TUE, WED, THU):
        at(d, "15:00"); submit(c, a["token"]); submit(c, b["token"])   # Rani never reports, never opens the app again
    at(FRI, "09:05")
    st = c.get("/api/state", headers=H(a["token"])).json()
    rows = {x["memberId"]: x for x in st["attention"]["rows"]}
    assert "rani" in rows and rows["rani"]["missStreak"] == 3 and any("berturut" in x for x in rows["rani"]["reasons"]) and any("7 hari" in x for x in rows["rani"]["reasons"])
    assert "agoy" not in rows and "bima" not in rows
    loop = asyncio.new_event_loop(); loop.run_until_complete(jobs.tick())
    al = [d for d in delivered if "perlu perhatian" in d[1]]; assert len(al) == 1 and al[0][0] == "handry" and "Rani" in al[0][1]
    loop.run_until_complete(jobs.tick()); assert len([d for d in delivered if "perlu perhatian" in d[1]]) == 1   # once per day
    t = c.get("/api/texts", headers=H(a["token"])).json(); assert "Rani" in t["attention"]
    # inactive: Bima reports via API but hasn't opened the dashboard for 6 days → flagged for inactivity only
    at("2026-12-04", "09:05")
    st = c.get("/api/state", headers=H(a["token"])).json()
    rows = {x["memberId"]: x for x in st["attention"]["rows"]}
    assert "bima" in rows and any("terakhir aktif" in x for x in rows["bima"]["reasons"])
    # thresholds editable
    c.put("/api/settings", json={"alerts": {"inactiveDays": 30, "missStreak": 10, "lowPct": 10}}, headers=H(a["token"]))
    st = c.get("/api/state", headers=H(a["token"])).json()
    rows = {x["memberId"]: x for x in st["attention"]["rows"]}
    assert "bima" not in rows or not any("terakhir aktif" in x for x in rows["bima"]["reasons"])
    push.transport = None


def test_wla_vs_actual(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    # 4 weeks of overloaded daily reports, but a tiny WLA → verdict "under"
    import datetime
    d = datetime.date(2026, 11, 2)
    while d <= datetime.date(2026, 11, 27):
        if d.isoweekday() <= 5: at(d.isoformat(), "21:30"); submit(c, r["token"], capacity="overload", hours=11, activity="a\nb\nc\nd\ne\nf")
        d += datetime.timedelta(days=1)
    at(NEXT_MON, "10:00")
    c.put("/api/wla/members/rani", json={"tasks": [{"process": "Brief", "activity": "x", "freq": 1, "minutes": 30, "period": "Weekly"}]}, headers=H(a["token"]))
    sm = c.get("/api/wla/summary", headers=H(a["token"])).json()
    row = next(x for x in sm["rows"] if x["memberId"] == "rani")
    assert row["actualLabel"] == "Overload" and row["verdict"] == "under" and row["weeksRated"] >= 3 and sm["stats"]["verdicts"]["under"] == 1
    # huge WLA but light weeks → "over"
    heavy = [{"process": "P", "activity": f"t{i}", "freq": 1, "minutes": 480, "period": "Daily"} for i in range(2)]
    c.put("/api/wla/members/agoy", json={"tasks": heavy}, headers=H(a["token"]))
    d = datetime.date(2026, 11, 2)
    while d <= datetime.date(2026, 11, 27):
        if d.isoweekday() <= 5: at(d.isoformat(), "15:00"); submit(c, a["token"], capacity="longgar", hours=6, activity="a")
        d += datetime.timedelta(days=1)
    at(NEXT_MON, "10:00")
    row = next(x for x in c.get("/api/wla/summary", headers=H(a["token"])).json()["rows"] if x["memberId"] == "agoy")
    assert row["fte"] > 1.28 and row["verdict"] == "over"


def test_leave_requests(c):
    import asyncio
    from backend.server import push
    delivered = []
    async def fake(sub, payload): delivered.append((sub["memberId"], payload)); return True
    push.transport = fake
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    c.post("/api/push/subscribe", json={"subscription": {"endpoint": "https://push.example/a", "keys": {"p256dh": "k", "auth": "a"}}}, headers=H(a["token"]))
    c.post("/api/push/subscribe", json={"subscription": {"endpoint": "https://push.example/r", "keys": {"p256dh": "k", "auth": "a"}}}, headers=H(r["token"]))
    assert c.post("/api/leave-requests", json={"from": "2026-11-10", "to": "2026-11-11", "type": "Cuti"}, headers=H(r["token"])).status_code == 400  # too far back
    rq = c.post("/api/leave-requests", json={"from": WED, "to": THU, "type": "Cuti", "note": "Acara keluarga"}, headers=H(r["token"])).json()
    assert rq["status"] == "pending" and any(d[0] == "agoy" and "Pengajuan cuti" in d[1] for d in delivered)
    assert c.post("/api/leave-requests", json={"from": THU, "to": FRI, "type": "Izin"}, headers=H(r["token"])).status_code == 400  # overlaps pending
    st = c.get("/api/state", headers=H(a["token"])).json(); assert len(st["leaveRequests"]) == 1
    assert c.post(f"/api/leave-requests/{rq['id']}/decide", json={"approve": True}, headers=H(r["token"])).status_code == 403
    dec = c.post(f"/api/leave-requests/{rq['id']}/decide", json={"approve": True}, headers=H(a["token"])).json()
    assert dec["status"] == "approved" and dec["leaveId"] and any(d[0] == "rani" and "disetujui" in d[1] for d in delivered)
    st = c.get("/api/state", headers=H(a["token"])).json()
    assert any(l["memberId"] == "rani" and l["from"] == WED for l in st["leaves"]) and st["leaveRequests"] == []
    # on leave day: not in missing, pre-reminder skips her
    at(WED, "20:05"); from backend.server import jobs
    asyncio.new_event_loop().run_until_complete(jobs.pre_reminders(manual=True))
    assert not any(d[0] == "rani" and "belum diisi" in d[1] for d in delivered)
    assert "rani" in {m["id"] for m in c.get("/api/state", headers=H(a["token"])).json()["status"]["onLeave"]}
    # reject + cancel flows
    rq2 = c.post("/api/leave-requests", json={"from": NEXT_MON, "type": "Izin"}, headers=H(r["token"])).json()
    assert c.post(f"/api/leave-requests/{rq2['id']}/cancel", headers=H(r["token"])).json()["status"] == "cancelled"
    rq3 = c.post("/api/leave-requests", json={"from": NEXT_MON, "type": "Izin"}, headers=H(r["token"])).json()
    dec = c.post(f"/api/leave-requests/{rq3['id']}/decide", json={"approve": False, "note": "Ada event"}, headers=H(a["token"])).json()
    assert dec["status"] == "rejected" and any(d[0] == "rani" and "ditolak" in d[1] for d in delivered)
    mine = c.get("/api/leave-requests", headers=H(r["token"])).json(); assert len(mine["requests"]) == 3
    push.transport = None


def test_self_alert(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer"); m = reg(c, "Handry", "Marketing Manager")
    for d in (TUE, WED, THU): at(d, "15:00"); submit(c, a["token"])
    at(FRI, "10:00")
    st = c.get("/api/state", headers=H(r["token"])).json()
    sa = st["selfAlert"]; assert sa["lowFill"] and sa["lowFill"]["missStreak"] == 3 and sa["wla"]["status"] == "empty"
    st = c.get("/api/state", headers=H(a["token"])).json()
    assert st["selfAlert"]["lowFill"] is None and st["selfAlert"]["wla"]["status"] == "empty"
    c.put("/api/wla/me", json={"tasks": [{"process": "P", "activity": "x", "freq": 1, "minutes": 30, "period": "Daily"}], "status": "submitted"}, headers=H(a["token"]))
    assert c.get("/api/state", headers=H(a["token"])).json()["selfAlert"]["wla"]["status"] == "submitted"
    assert "selfAlert" not in c.get("/api/state", headers=H(m["token"])).json()


def test_replace_email_domain(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead", email="agoy@techdata.citarasakuliner.com"); r = reg(c, "Rani", "KOL Officer", email="rani@techdata.citarasakuliner.com"); x = reg(c, "Bima", "Socmed", email="bima@gmail.com")
    assert c.post("/api/members/replace-email-domain", json={"from": "techdata.citarasakuliner.com", "to": "citarasakuliner.com"}, headers=H(r["token"])).status_code == 403
    assert c.post("/api/members/replace-email-domain", json={"from": "x", "to": "citarasakuliner.com"}, headers=H(a["token"])).status_code == 400
    res = c.post("/api/members/replace-email-domain", json={"from": "@techdata.citarasakuliner.com", "to": "citarasakuliner.com"}, headers=H(a["token"])).json()
    assert res["changed"] == 2
    team = {m["id"]: m for m in c.get("/api/state", headers=H(a["token"])).json()["team"]}
    assert team["rani"]["email"] == "rani@citarasakuliner.com" and team["bima"]["email"] == "bima@gmail.com"


def test_hr_access(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    submit(c, r["token"], activity="Rahasia harian")
    c.put("/api/wla/me", json={"tasks": TASKS, "status": "submitted"}, headers=H(r["token"]))
    assert c.post("/api/auth/hr-login", json={"pin": "1234"}).status_code == 403          # not enabled yet
    assert c.put("/api/settings", json={"hrPin": "12"}, headers=H(a["token"])).status_code == 400
    s = c.put("/api/settings", json={"hrPin": "778899"}, headers=H(a["token"])).json(); assert s["hrEnabled"] and "hrPinHash" not in s
    assert c.post("/api/auth/hr-login", json={"pin": "000000"}).status_code == 401
    h = c.post("/api/auth/hr-login", json={"pin": "778899"}).json()["token"]
    st = c.get("/api/state", headers=H(h)).json()
    assert st["actor"]["kind"] == "hr" and st["reports"] == [] and st["ranking"] == [] and st["grid"]["rows"] == [] and "attention" not in st
    assert [m["id"] for m in st["team"]] and "email" not in st["team"][0]
    sm = c.get("/api/wla/summary", headers=H(h)).json(); assert any(x["memberId"] == "rani" and x["tasks"] == 4 for x in sm["rows"])
    assert c.get("/api/wla/members/rani", headers=H(h)).json()["tasks"][0]["activity"] == TASKS[0]["activity"]
    assert c.put("/api/wla/members/rani", json={"tasks": []}, headers=H(h)).status_code == 403     # read-only
    assert c.get("/api/wla/export?memberId=rani", headers=H(h)).status_code == 200
    assert c.get("/api/wla/export", headers=H(h)).headers["content-type"].startswith("application/zip")
    for path in ("/api/reports?date=" + MON, "/api/ranking", "/api/texts", "/api/push/status", "/api/leave-requests", "/api/backup"):
        assert c.get(path, headers=H(h)).status_code in (401, 403), path
    assert c.put("/api/settings", json={"deadline": "22:00"}, headers=H(h)).status_code == 403
    # disable
    c.put("/api/settings", json={"hrPin": "", "hrPinClear": True}, headers=H(a["token"]))
    assert c.get("/api/state", headers=H(h)).status_code == 401
    assert c.post("/api/auth/hr-login", json={"pin": "778899"}).status_code == 403


def test_hr_can_adjust_fte_params(c):
    at(MON, "10:00"); a = reg(c, "Agoy", "KOL Lead"); r = reg(c, "Rani", "KOL Officer")
    c.put("/api/wla/me", json={"tasks": TASKS}, headers=H(r["token"]))
    c.put("/api/settings", json={"hrPin": "778899"}, headers=H(a["token"]))
    h = c.post("/api/auth/hr-login", json={"pin": "778899"}).json()["token"]
    assert c.put("/api/wla/params", json={"daysPerYear": 250}, headers=H(r["token"])).status_code == 403
    assert c.put("/api/wla/params", json={"thUnder": 1.5, "thOver": 1.2}, headers=H(h)).status_code == 400
    assert c.put("/api/wla/params", json={"periodDays": {"Daily": 0}}, headers=H(h)).status_code == 400
    p = c.put("/api/wla/params", json={"daysPerYear": 250, "allowancePct": 0, "periodDays": {"Weekly": 5, "Monthly": 21}}, headers=H(h)).json()
    assert p["daysPerYear"] == 250 and p["allowancePct"] == 0 and p["periodDays"]["Monthly"] == 21 and p["periodDays"]["Daily"] == 1
    sm = c.get("/api/wla/summary", headers=H(h)).json()
    row = next(x for x in sm["rows"] if x["memberId"] == "rani")
    # 60*50 + 30*50 + 180*250 + 120*250/21 = 3000+1500+45000+1428.6 = 50929 ; avail 250*480 = 120000 → 0.42
    assert row["availableMinutes"] == 120000 and row["annualMinutes"] == 50929 and row["fte"] == 0.42
    assert c.put("/api/settings", json={"deadline": "22:00"}, headers=H(h)).status_code == 403   # still no general settings
    logs = c.get("/api/state", headers=H(a["token"])).json()["auditLogs"]
    assert any(l["action"] == "Ubah parameter WLA" and l["actor"] == "HR" for l in logs)


def test_admin_add_member(c):
    at(MON, "10:00")
    lt = reg(c, "Agoy", "KOL Lead")["token"]; mt = reg(c, "Rani", "KOL Officer")["token"]
    assert c.post("/api/members", json={"name": "X Y", "role": "KOL Officer"}, headers=H(mt)).status_code == 403
    a = c.post("/api/members", json={"name": "Rina Baru", "role": "KOL Officer", "email": "Rina@citarasakuliner.com", "startDate": TUE}, headers=H(lt))
    assert a.status_code == 200, a.text
    j = a.json(); assert j["needsPin"] and j["startDate"] == TUE and j["email"] == "rina@citarasakuliner.com" and j["mustReport"] and j["addedBy"] == "Agoy"
    assert c.post("/api/members", json={"name": "rina baru", "role": "KOL Officer"}, headers=H(lt)).status_code == 400
    assert c.post("/api/members", json={"name": "Rina Dua", "role": "KOL Officer", "email": "rina@citarasakuliner.com"}, headers=H(lt)).status_code == 400
    assert c.post("/api/members", json={"name": "Bad Pin", "role": "KOL Officer", "pin": "12"}, headers=H(lt)).status_code == 400
    assert c.post("/api/members", json={"name": "Jauh", "role": "KOL Officer", "startDate": "2027-12-01"}, headers=H(lt)).status_code == 400
    lg = c.post("/api/auth/login", json={"memberId": j["id"], "pin": "4321"}); assert lg.status_code == 200 and lg.json()["pinCreated"] is True
    assert c.post("/api/auth/login", json={"memberId": j["id"], "pin": "1111"}).status_code == 401
    b = c.post("/api/members", json={"name": "Budi Baru", "role": "KOL Officer", "pin": "5555"}, headers=H(lt)).json()
    assert not b["needsPin"] and c.post("/api/auth/login", json={"memberId": b["id"], "pin": "5555"}).json()["pinCreated"] is False
    from backend.logic import member_start
    assert member_start({"startDate": TUE, "createdAt": MON + "T10:00:00+0700"}, True) == TUE  # start day itself is counted
    assert c.put(f"/api/members/{j['id']}", json={"startDate": WED}, headers=H(lt)).json()["startDate"] == WED
