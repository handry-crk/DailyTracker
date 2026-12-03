import io, os, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_rules import c, reg, H, submit, at, MON, TUE, WED, THU, FRI  # noqa: F401 (fixtures)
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
    bad = c.put("/api/wla/me", json={"tasks": [{"process": "x", "activity": "", "freq": 1, "minutes": 10}]}, headers=H(r["token"]))
    assert bad.status_code == 400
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
    assert st["changelogSeen"] == 0 and len(st["changelog"]) >= 5 and all("leader" not in x["kinds"] for x in st["changelog"])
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
