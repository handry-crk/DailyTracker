"""'Isi data contoh' — demo members and two weeks of reports (only via the panel button)."""
import random
from .util import today_str, add_days, is_workday, pin_hash, now_iso, new_id, norm_text
from .config import ROLE_PREFIX, ROLE_KPIS

SAMPLE = [("Agoy", "KOL Lead"), ("Rani", "KOL Officer"), ("Bima", "Socmed"), ("Sari", "Creative Production"),
          ("Dewi", "Customer Service"), ("Rizky", "Marketplace"), ("Handry", "Marketing Manager")]
ACTS = ["Follow up KOL batch Desember", "Brief konten TikTok kuah keju", "Rekap komplain outlet", "Upload katalog Shopee",
        "Edit video daily posting", "Meeting alignment promo Braga", "Balas DM Instagram", "Cek review Google outlet"]


async def seed(svc):
    if await svc.db.count("members") > 0:
        return {"ok": False, "msg": "Data contoh hanya bisa diisi saat database kosong"}
    today = today_str(); s = await svc.settings(); wd = s["workDays"]
    counters = {}
    members = []
    for name, role in SAMPLE:
        m = {"id": name.lower(), "name": name, "nameLower": name.lower(), "role": role, "email": f"{name.lower()}@example.com", "phone": "",
             "pinHash": pin_hash("1234"), "active": True, "mustReport": role not in ("Marketing Manager", "Brand Manager"),
             "createdAt": add_days(today, -20) + "T08:00:00+07:00", "failedAttempts": 0, "lockedUntil": None}
        members.append(m)
    await svc.db.insert_many("members", members)
    reports, blockers = [], []
    random.seed(7)
    for i in range(14, -1, -1):
        d = add_days(today, -i)
        if not is_workday(d, wd): continue
        for m in members:
            if not m["mustReport"] or random.random() < 0.15: continue
            prefix = ROLE_PREFIX[m["role"]]; counters[prefix] = counters.get(prefix, 0) + 1
            kpi = {k: random.randint(0, 12) for k, _ in ROLE_KPIS.get(m["role"], [])}
            st = random.choice(["ontrack"] * 8 + ["delay", "blocked"])
            blocker = "Menunggu approval POSM" if st == "blocked" else ""
            hour = random.choice([14, 16, 18, 19, 20, 21, 22])
            r = {"id": f"{d}_{m['id']}", "date": d, "memberId": m["id"], "name": m["name"], "role": m["role"],
                 "activity": "\n".join(random.sample(ACTS, 3)), "status": st, "kpi": kpi, "metrics": "", "blocker": blocker,
                 "tomorrow": random.choice(ACTS), "program": "", "capacity": random.choice(["longgar", "pas", "pas", "padat", "overload"]),
                 "hours": random.choice([7, 8, 8.5, 9, 10, 11]), "submittedAt": f"{d}T{hour-7:02d}:30:00+00:00", "editedAt": None,
                 "code": f"{prefix} {counters[prefix]:03d}", "codePrefix": prefix, "codeNum": counters[prefix], "createdVia": "sample"}
            reports.append(r)
            if blocker and not any(b["memberId"] == m["id"] and b["status"] == "open" for b in blockers):
                blockers.append({"id": new_id(), "memberId": m["id"], "openedDate": d, "text": blocker, "norm": norm_text(blocker), "status": "open",
                                 "resolvedAt": None, "resolvedBy": "", "note": "", "createdAt": now_iso()})
    await svc.db.insert_many("reports", reports); await svc.db.insert_many("blockers", blockers)
    return {"ok": True, "members": len(members), "reports": len(reports), "pin": "1234"}
