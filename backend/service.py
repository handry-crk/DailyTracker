"""Operations on top of the repository (shared by API routes and scheduled jobs)."""
import json, os, glob, re
from .config import DEFAULT_SETTINGS, ENV, ROLE_PREFIX, ROLE_KPIS, MONITOR_ROLES, LEADER_ROLES, STATUSES, CAPACITIES, LEAVE_TYPES, ROLES
from .util import (add_days_iso_minutes, today_str, now_iso, now_wib, hhmm_now, add_days, parse_date, pin_hash, pin_verify, norm_text,
                   clean_lines, slug, parse_int, new_id, is_workday, prev_workday, workdays_back, to_wib_hhmm)
from . import logic


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg); self.msg = msg; self.status = status


class Service:
    def __init__(self, db):
        self.db = db
        self.listeners = set()

    # ------------------------------------------------------------ settings
    async def settings(self):
        s = await self.db.find_one("settings", {"id": "main"})
        merged = dict(DEFAULT_SETTINGS)
        if s: merged.update({k: v for k, v in s.items() if v is not None})
        merged["id"] = "main"
        if not merged.get("panelPinHash"):
            merged["panelPinHash"] = pin_hash(ENV["DEFAULT_PANEL_PIN"])
            await self.db.replace("settings", {"id": "main"}, merged)
        return merged

    async def save_settings(self, patch):
        s = await self.settings()
        for k in ("deadline", "preReminderTime", "adminReminderTime", "teamReminderTime", "weeklyRecapTime", "lateHour"):
            if k in patch:
                v = str(patch[k] or "").strip()
                if v and not re.fullmatch(r"\d{2}:\d{2}", v): raise ApiError(f"Format jam {k} harus HH:MM")
                if k == "deadline" and not v: raise ApiError("Batas waktu wajib diisi")
                s[k] = v
        if "weeklyRecapDay" in patch: s["weeklyRecapDay"] = int(patch["weeklyRecapDay"])
        if "workDays" in patch:
            wd = sorted({int(x) for x in patch["workDays"] if 1 <= int(x) <= 7})
            if not wd: raise ApiError("Pilih minimal satu hari kerja")
            s["workDays"] = wd
        if "adminEmail" in patch: s["adminEmail"] = str(patch["adminEmail"] or "").strip()
        if "appName" in patch and patch["appName"]: s["appName"] = str(patch["appName"]).strip()
        if "programs" in patch: s["programs"] = [str(p).strip() for p in patch["programs"] if str(p).strip()]
        if "editWindowDays" in patch: s["editWindowDays"] = max(0, min(30, int(patch["editWindowDays"])))
        if "workload" in patch and isinstance(patch["workload"], dict):
            w = dict(s.get("workload") or {}); w.update({k: int(v) for k, v in patch["workload"].items()}); s["workload"] = w
        if "hrPin" in patch:
            hp = str(patch.get("hrPin") or "").strip()
            if hp:
                if not re.fullmatch(r"\d{4,8}", hp): raise ApiError("PIN HR harus 4–8 digit angka")
                s["hrPinHash"] = pin_hash(hp)
            elif patch.get("hrPinClear"): s["hrPinHash"] = None
        if patch.get("panelPin"):
            p = str(patch["panelPin"]).strip()
            if not re.fullmatch(r"\d{4,6}", p): raise ApiError("PIN panel harus 4–6 digit angka")
            s["panelPinHash"] = pin_hash(p)
        if "wla" in patch and isinstance(patch["wla"], dict):
            w = dict(s.get("wla") or {})
            for k in ("daysPerYear", "minutesPerDay", "allowancePct", "thUnder", "thOver"):
                if k in patch["wla"]: w[k] = float(patch["wla"][k])
            for k in ("department", "category"):
                if k in patch["wla"]: w[k] = str(patch["wla"][k]).strip()
            if "deadline" in patch["wla"]:
                v = str(patch["wla"]["deadline"] or "").strip()
                if v: parse_date(v)
                w["deadline"] = v
            if isinstance(patch["wla"].get("periodDays"), dict): w["periodDays"] = {k: float(v) for k, v in patch["wla"]["periodDays"].items()}
            s["wla"] = w
        if "alerts" in patch and isinstance(patch["alerts"], dict):
            al = dict(s.get("alerts") or {})
            for key, cast, lo, hi in (("lowPct", int, 1, 100), ("missStreak", int, 1, 30), ("inactiveDays", int, 1, 90)):
                if key in patch["alerts"]: al[key] = max(lo, min(hi, cast(patch["alerts"][key])))
            if "time" in patch["alerts"]:
                v = str(patch["alerts"]["time"] or "").strip()
                if v and not re.fullmatch(r"\d{2}:\d{2}", v): raise ApiError("Format jam peringatan harus HH:MM")
                al["time"] = v
            s["alerts"] = al
        if "fair" in patch and isinstance(patch["fair"], dict):
            f = dict(s.get("fair") or {})
            for key, cast, lo, hi in (("k", float, 0, 100), ("minDays", int, 1, 60), ("recentBoost", float, 1, 3), ("recentDays", int, 1, 30), ("fadeDays", int, 0, 180)):
                if key in patch["fair"]: f[key] = max(lo, min(hi, cast(patch["fair"][key])))
            if "skipJoinDay" in patch["fair"]: f["skipJoinDay"] = bool(patch["fair"]["skipJoinDay"])
            s["fair"] = f
        if "scoreStartDate" in patch:
            v = str(patch["scoreStartDate"] or "").strip()
            if v: parse_date(v)
            s["scoreStartDate"] = v
        await self.db.replace("settings", {"id": "main"}, s)
        return s

    @staticmethod
    def public_settings(s):
        return {k: v for k, v in s.items() if k not in ("panelPinHash", "hrPinHash", "legacySalt", "vapid")} | {"hrEnabled": bool(s.get("hrPinHash"))}

    # ------------------------------------------------------------ members
    async def team(self, include_inactive=True):
        rows = await self.db.find("members", None, sort=[("name", 1)])
        return rows if include_inactive else [m for m in rows if m.get("active", True)]

    async def member(self, member_id):
        return await self.db.find_one("members", {"id": member_id})

    @staticmethod
    def public_member(m):
        return {"id": m["id"], "name": m["name"], "role": m["role"], "email": m.get("email", ""), "phone": m.get("phone", ""),
                "active": m.get("active", True), "mustReport": m.get("mustReport", True), "createdAt": m.get("createdAt"),
                "kind": logic.role_kind(m["role"]), "needsPin": not m.get("pinHash"),
                "lastLoginAt": m.get("lastLoginAt"), "lastSeenAt": m.get("lastSeenAt"),
                "startDate": m.get("startDate"), "addedBy": m.get("addedBy")}

    async def touch(self, member):
        """Record activity (throttled to once per 10 minutes)."""
        last = member.get("lastSeenAt") or ""
        now = now_iso()
        if not last or last[:16] < add_days_iso_minutes(now, -10)[:16]:
            await self.db.update("members", {"id": member["id"]}, {"lastSeenAt": now})

    async def register(self, name, role, email, pin):
        name = str(name or "").strip()
        if len(name) < 2: raise ApiError("Nama minimal 2 huruf")
        if role not in ROLES: raise ApiError("Job function tidak dikenal")
        email = str(email or "").strip().lower()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email): raise ApiError("Format email tidak valid")
        if not re.fullmatch(r"\d{4,6}", str(pin or "")): raise ApiError("PIN harus 4–6 digit angka")
        if await self.db.find_one("members", {"nameLower": name.lower()}): raise ApiError("Nama sudah terdaftar. Masuk dengan PIN, atau minta Leader mereset PIN.")
        mid = slug(name)
        if await self.db.find_one("members", {"id": mid}): mid = f"{mid}-{new_id(4)}"
        m = {"id": mid, "name": name, "nameLower": name.lower(), "role": role, "email": email, "phone": "",
             "pinHash": pin_hash(pin), "active": True, "mustReport": role not in MONITOR_ROLES,
             "createdAt": now_wib().strftime("%Y-%m-%dT%H:%M:%S%z"), "failedAttempts": 0, "lockedUntil": None,
             "lastLoginAt": now_iso(), "lastSeenAt": now_iso()}
        await self.db.insert("members", m)
        return m

    async def add_member(self, p, actor):
        """Leader/Manager/Panel adds a member. PIN optional: empty -> the member's first PIN at login becomes their PIN.
        startDate (YYYY-MM-DD, default today WIB) = first day counted for reporting (join day is NOT skipped)."""
        name = str(p.get("name") or "").strip()
        if len(name) < 2: raise ApiError("Nama minimal 2 huruf")
        role = p.get("role")
        if role not in ROLES: raise ApiError("Job function tidak dikenal")
        email = str(p.get("email") or "").strip().lower()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email): raise ApiError("Format email tidak valid")
        pin = str(p.get("pin") or "").strip()
        if pin and not re.fullmatch(r"\d{4,6}", pin): raise ApiError("PIN awal harus 4–6 digit angka (atau kosongkan)")
        today = now_wib().strftime("%Y-%m-%d")
        start = str(p.get("startDate") or today)[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start): raise ApiError("Tanggal mulai tidak valid")
        if start < add_days(today, -31) or start > add_days(today, 90): raise ApiError("Tanggal mulai harus antara 31 hari lalu dan 90 hari ke depan")
        if await self.db.find_one("members", {"nameLower": name.lower()}): raise ApiError("Nama sudah terdaftar — cari di daftar anggota (centang 'tampilkan nonaktif' bila perlu)")
        if email and await self.db.find_one("members", {"email": email}): raise ApiError("Email sudah dipakai anggota lain")
        mid = slug(name)
        if await self.db.find_one("members", {"id": mid}): mid = f"{mid}-{new_id(4)}"
        must = p.get("mustReport")
        m = {"id": mid, "name": name, "nameLower": name.lower(), "role": role, "email": email, "phone": str(p.get("phone") or "").strip(),
             "pinHash": pin_hash(pin) if pin else None, "active": True,
             "mustReport": (role not in MONITOR_ROLES) if must is None else bool(must),
             "createdAt": now_wib().strftime("%Y-%m-%dT%H:%M:%S%z"), "startDate": start, "addedBy": actor.get("name") if isinstance(actor, dict) else "",
             "failedAttempts": 0, "lockedUntil": None, "lastLoginAt": None, "lastSeenAt": None}
        await self.db.insert("members", m)
        await self.audit(actor, "Tambah anggota", f"{name} · {role} · mulai {start}" + (" · PIN awal diatur" if pin else " · PIN dibuat sendiri saat masuk"))
        return m

    async def login(self, member_id, pin):
        m = await self.member(member_id)
        if not m or not m.get("active", True): raise ApiError("Anggota tidak ditemukan atau nonaktif", 404)
        now = now_iso()
        if m.get("lockedUntil") and m["lockedUntil"] > now:
            raise ApiError("PIN salah 5 kali. Coba lagi dalam 15 menit atau minta Leader mereset PIN.", 423)
        if not re.fullmatch(r"\d{4,6}", str(pin or "")): raise ApiError("PIN harus 4–6 digit angka")
        s = await self.settings()
        if not m.get("pinHash"):
            # first login after reset / import without PIN: the PIN typed becomes the new PIN
            m["pinHash"] = pin_hash(pin); m["failedAttempts"] = 0; m["lockedUntil"] = None
            await self.db.update("members", {"id": m["id"]}, {"pinHash": m["pinHash"], "failedAttempts": 0, "lockedUntil": None, "lastLoginAt": now, "lastSeenAt": now})
            return m, True
        if pin_verify(m["pinHash"], pin, s.get("legacySalt", "")):
            if not m["pinHash"].startswith("pbkdf2$"):
                m["pinHash"] = pin_hash(pin)  # upgrade legacy hash
            await self.db.update("members", {"id": m["id"]}, {"failedAttempts": 0, "lockedUntil": None, "pinHash": m["pinHash"], "lastLoginAt": now, "lastSeenAt": now})
            return m, False
        fails = int(m.get("failedAttempts") or 0) + 1
        patch = {"failedAttempts": fails}
        if fails >= ENV["PIN_MAX_FAIL"]:
            from datetime import timedelta
            from .util import now_utc
            patch["lockedUntil"] = (now_utc() + timedelta(minutes=ENV["PIN_LOCK_MIN"])).isoformat(); patch["failedAttempts"] = 0
            await self.db.update("members", {"id": m["id"]}, patch)
            raise ApiError("PIN salah 5 kali. Akun dikunci 15 menit.", 423)
        await self.db.update("members", {"id": m["id"]}, patch)
        raise ApiError(f"PIN salah. Sisa percobaan: {ENV['PIN_MAX_FAIL'] - fails}", 401)

    async def update_member(self, member_id, patch, actor):
        m = await self.member(member_id)
        if not m: raise ApiError("Anggota tidak ditemukan", 404)
        upd, notes = {}, []
        if "name" in patch and str(patch["name"]).strip() and patch["name"] != m["name"]:
            nm = str(patch["name"]).strip()
            other = await self.db.find_one("members", {"nameLower": nm.lower()})
            if other and other["id"] != member_id: raise ApiError("Nama sudah dipakai anggota lain")
            upd["name"] = nm; upd["nameLower"] = nm.lower(); notes.append(f"Nama: {m['name']} → {nm}")
        if "role" in patch and patch["role"] != m["role"]:
            if patch["role"] not in ROLES: raise ApiError("Job function tidak dikenal")
            upd["role"] = patch["role"]; notes.append(f"Fungsi: {m['role']} → {patch['role']}")
        if "email" in patch and patch["email"] != m.get("email"):
            upd["email"] = str(patch["email"] or "").strip().lower(); notes.append("Email diubah")
        if "phone" in patch: upd["phone"] = str(patch["phone"] or "").strip()
        if "mustReport" in patch and bool(patch["mustReport"]) != bool(m.get("mustReport", True)):
            upd["mustReport"] = bool(patch["mustReport"]); notes.append("Wajib lapor" if upd["mustReport"] else "Pantau saja")
        if "active" in patch and bool(patch["active"]) != bool(m.get("active", True)):
            upd["active"] = bool(patch["active"]); notes.append("Diaktifkan" if upd["active"] else "Dinonaktifkan")
        if patch.get("startDate") and patch["startDate"] != m.get("startDate"):
            sd = str(patch["startDate"])[:10]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sd): raise ApiError("Tanggal mulai tidak valid")
            upd["startDate"] = sd; notes.append(f"Mulai dihitung: {sd}")
        if patch.get("resetPin"):
            upd["pinHash"] = None; upd["failedAttempts"] = 0; upd["lockedUntil"] = None; notes.append("PIN direset (buat PIN baru saat masuk)")
        if upd:
            await self.db.update("members", {"id": member_id}, upd)
            if upd.get("name") or upd.get("role"):
                await self.db.update("reports", {"memberId": member_id}, {k: v for k, v in (("name", upd.get("name")), ("role", upd.get("role"))) if v})
            await self.audit(actor, "Ubah data anggota", f"{m['name']} · " + "; ".join(notes))
        return await self.member(member_id)

    async def audit(self, actor, action, detail):
        await self.db.insert("audit_logs", {"at": now_iso(), "actor": actor.get("name") if isinstance(actor, dict) else str(actor),
                                            "actorId": actor.get("id") if isinstance(actor, dict) else "", "action": action, "detail": detail})

    # ------------------------------------------------------------ reports
    async def reports_range(self, start, end, member_id=None):
        f = {"date": {"$gte": start, "$lte": end}}
        if member_id: f["memberId"] = member_id
        return await self.db.find("reports", f, sort=[("date", 1), ("submittedAt", 1)])

    async def next_code(self, prefix):
        rows = await self.db.find("reports", {"codePrefix": prefix})
        n = max([int(r.get("codeNum") or 0) for r in rows] + [0]) + 1
        return f"{prefix} {n:03d}", n

    async def submit(self, member, payload):
        if member["role"] in MONITOR_ROLES and not member.get("mustReport"):
            raise ApiError("Manager hanya memantau; tidak perlu mengisi laporan", 403)
        s = await self.settings()
        today = today_str()
        date = str(payload.get("date") or today)
        try: parse_date(date)
        except Exception: raise ApiError("Tanggal tidak valid")
        if date > today: raise ApiError("Tanggal di masa depan tidak diizinkan")
        existing = await self.db.find_one("reports", {"id": f"{date}_{member['id']}"})
        window = int(s.get("editWindowDays", 3))
        if date != today:
            if not existing: raise ApiError("Backdate tidak diizinkan: laporan hanya bisa diisi untuk hari ini")
            if date < add_days(today, -window): raise ApiError(f"Laporan {date} sudah di luar jendela edit ({window} hari)")
        activity = clean_lines(payload.get("activity"))
        if not activity: raise ApiError("Activity wajib diisi (satu kegiatan per baris)")
        status = str(payload.get("status") or "ontrack").lower()
        if status not in STATUSES: raise ApiError("Status tidak dikenal")
        kpi = {}
        for k, _ in ROLE_KPIS.get(member["role"], []):
            try: v = parse_int((payload.get("kpi") or {}).get(k))
            except ValueError as e: raise ApiError(f"KPI {k}: {e}")
            if v is not None:
                if v < 0: raise ApiError(f"KPI {k} tidak boleh negatif")
                kpi[k] = v
        capacity = payload.get("capacity") or None
        if capacity and capacity not in CAPACITIES: raise ApiError("Kapasitas tidak dikenal")
        hours = payload.get("hours")
        if hours in ("", None): hours = None
        else:
            try: hours = float(str(hours).replace(",", "."))
            except ValueError: raise ApiError("Jam kerja harus angka")
            if not 0 <= hours <= 16: raise ApiError("Jam kerja 0–16")
        program = str(payload.get("program") or "").strip()
        doc = {
            "id": f"{date}_{member['id']}", "date": date, "memberId": member["id"], "name": member["name"], "role": member["role"],
            "activity": activity, "status": status, "kpi": kpi, "metrics": str(payload.get("metrics") or "").strip(),
            "blocker": str(payload.get("blocker") or "").strip(), "tomorrow": clean_lines(payload.get("tomorrow")),
            "program": program, "capacity": capacity, "hours": hours,
        }
        if existing:
            hist = dict(existing); hist.pop("_id", None)
            hist.update({"reportId": existing["id"], "changedAt": now_iso(), "changedBy": member["name"]})
            await self.db.insert("report_history", hist)
            doc.update({"code": existing.get("code"), "codePrefix": existing.get("codePrefix"), "codeNum": existing.get("codeNum"),
                        "submittedAt": existing.get("submittedAt"), "editedAt": now_iso(), "createdVia": existing.get("createdVia", "app")})
            if not doc["code"]:
                doc["code"], doc["codeNum"] = await self.next_code(ROLE_PREFIX.get(member["role"], "LN")); doc["codePrefix"] = ROLE_PREFIX.get(member["role"], "LN")
            await self.db.replace("reports", {"id": doc["id"]}, doc)
            edited = True
        else:
            prefix = ROLE_PREFIX.get(member["role"], "LN")
            doc["code"], doc["codeNum"] = await self.next_code(prefix); doc["codePrefix"] = prefix
            doc["submittedAt"] = now_iso(); doc["editedAt"] = None; doc["createdVia"] = "app"
            await self.db.insert("reports", doc)
            edited = False
        await self.sync_blocker(member, doc)
        return doc, edited

    async def sync_blocker(self, member, report):
        text = (report.get("blocker") or "").strip()
        if not text: return
        n = norm_text(text)
        if await self.db.find_one("blockers", {"memberId": member["id"], "status": "open", "norm": n}): return
        await self.db.insert("blockers", {"id": new_id(), "memberId": member["id"], "openedDate": report["date"], "text": text, "norm": n,
                                          "status": "open", "resolvedAt": None, "resolvedBy": "", "note": "", "createdAt": now_iso()})

    async def resolve_blocker(self, bid, actor, note="", reopen=False):
        b = await self.db.find_one("blockers", {"id": bid})
        if not b: raise ApiError("Blocker tidak ditemukan", 404)
        privileged = actor.get("kind") in ("leader", "manager", "panel")
        if reopen:
            if not privileged: raise ApiError("Hanya Leader/Manager yang bisa membuka lagi", 403)
            await self.db.update("blockers", {"id": bid}, {"status": "open", "resolvedAt": None, "resolvedBy": "", "note": ""})
        else:
            if not privileged and actor.get("id") != b["memberId"]: raise ApiError("Hanya pemilik atau Leader/Manager", 403)
            await self.db.update("blockers", {"id": bid}, {"status": "done", "resolvedAt": now_iso(), "resolvedBy": actor.get("name", ""), "note": str(note or "").strip()})
        return await self.db.find_one("blockers", {"id": bid})

    # ------------------------------------------------------------ leaves
    async def add_leave(self, p, actor):
        m = await self.member(p.get("memberId"))
        if not m: raise ApiError("Anggota tidak ditemukan", 404)
        f, t = str(p.get("from") or ""), str(p.get("to") or p.get("from") or "")
        try: parse_date(f); parse_date(t)
        except Exception: raise ApiError("Tanggal cuti tidak valid")
        if t < f: raise ApiError("Tanggal selesai harus ≥ tanggal mulai")
        if (parse_date(t) - parse_date(f)).days > 90: raise ApiError("Maksimal 90 hari per entri")
        typ = p.get("type") or "Cuti"
        if typ not in LEAVE_TYPES: raise ApiError("Jenis cuti tidak dikenal")
        lv = {"id": new_id(), "memberId": m["id"], "from": f, "to": t, "type": typ, "note": str(p.get("note") or "").strip(), "createdAt": now_iso(), "createdBy": actor.get("name", "")}
        await self.db.insert("leaves", lv)
        await self.audit(actor, "Tambah cuti/izin", f"{m['name']} {typ} {f}–{t}")
        return lv

    # ------------------------------------------------------------ leave requests (by members)
    async def request_leave(self, member, p):
        f, t = str(p.get("from") or ""), str(p.get("to") or p.get("from") or "")
        try: parse_date(f); parse_date(t)
        except Exception: raise ApiError("Tanggal tidak valid")
        if t < f: raise ApiError("Tanggal selesai harus ≥ tanggal mulai")
        if (parse_date(t) - parse_date(f)).days > 90: raise ApiError("Maksimal 90 hari per pengajuan")
        if f < add_days(today_str(), -3): raise ApiError("Pengajuan mundur maksimal 3 hari (mis. sakit)")
        typ = p.get("type") or "Cuti"
        if typ not in LEAVE_TYPES: raise ApiError("Jenis tidak dikenal")
        for lv in await self.db.find("leaves", {"memberId": member["id"]}):
            if lv["from"] <= t and lv["to"] >= f: raise ApiError(f"Sudah ada cuti tercatat {lv['from']}–{lv['to']}")
        for rq in await self.db.find("leave_requests", {"memberId": member["id"], "status": "pending"}):
            if rq["from"] <= t and rq["to"] >= f: raise ApiError("Masih ada pengajuan yang menunggu di tanggal itu")
        doc = {"id": new_id(), "memberId": member["id"], "name": member["name"], "from": f, "to": t, "type": typ,
               "note": str(p.get("note") or "").strip()[:300], "status": "pending", "createdAt": now_iso(),
               "decidedAt": None, "decidedBy": "", "decisionNote": "", "leaveId": None}
        await self.db.insert("leave_requests", doc)
        return doc

    async def cancel_leave_request(self, rid, member):
        rq = await self.db.find_one("leave_requests", {"id": rid})
        if not rq or rq["memberId"] != member["id"]: raise ApiError("Pengajuan tidak ditemukan", 404)
        if rq["status"] != "pending": raise ApiError("Hanya pengajuan yang masih menunggu yang bisa dibatalkan")
        await self.db.update("leave_requests", {"id": rid}, {"status": "cancelled", "decidedAt": now_iso()})
        return await self.db.find_one("leave_requests", {"id": rid})

    async def decide_leave_request(self, rid, actor, approve, note=""):
        rq = await self.db.find_one("leave_requests", {"id": rid})
        if not rq: raise ApiError("Pengajuan tidak ditemukan", 404)
        if rq["status"] != "pending": raise ApiError("Pengajuan sudah diputuskan")
        upd = {"status": "approved" if approve else "rejected", "decidedAt": now_iso(), "decidedBy": actor.get("name", ""), "decisionNote": str(note or "").strip()[:300]}
        if approve:
            lv = await self.add_leave({"memberId": rq["memberId"], "from": rq["from"], "to": rq["to"], "type": rq["type"], "note": (rq.get("note") or "")[:120]}, actor)
            upd["leaveId"] = lv["id"]
        else:
            await self.audit(actor, "Tolak cuti/izin", f"{rq['name']} {rq['type']} {rq['from']}–{rq['to']}")
        await self.db.update("leave_requests", {"id": rid}, upd)
        return await self.db.find_one("leave_requests", {"id": rid})

    async def delete_leave(self, lid, actor):
        lv = await self.db.find_one("leaves", {"id": lid})
        if not lv: raise ApiError("Cuti tidak ditemukan", 404)
        await self.db.delete("leaves", {"id": lid})
        await self.audit(actor, "Hapus cuti/izin", f"{lv['memberId']} {lv['from']}–{lv['to']}")

    # ------------------------------------------------------------ reset penilaian
    async def reset_scoring(self, p, actor):
        """Set scoreStartDate; optionally delete trial data before that date (after writing a backup)."""
        start = str(p.get("scoreStartDate") or today_str())
        parse_date(start)
        s = await self.settings(); s["scoreStartDate"] = start
        await self.db.replace("settings", {"id": "main"}, s)
        deleted = {}
        if p.get("deleteBefore"):
            path = await self.backup("sebelum-reset")
            deleted["reports"] = await self.db.delete("reports", {"date": {"$lt": start}})
            deleted["report_history"] = await self.db.delete("report_history", {"date": {"$lt": start}})
            deleted["blockers"] = await self.db.delete("blockers", {"openedDate": {"$lt": start}, "status": "done"})
            deleted["backup"] = os.path.basename(path)
        await self.audit(actor, "Reset penilaian", f"Mulai dihitung {start}" + (f"; hapus {deleted}" if deleted else ""))
        return {"scoreStartDate": start, "deleted": deleted}

    # ------------------------------------------------------------ backup / import
    async def dump(self):
        out = {"exportedAt": now_iso()}
        for c in ("members", "reports", "report_history", "blockers", "leaves", "settings", "reminder_logs", "comments", "audit_logs"):
            out[c] = await self.db.find(c)
        return out

    async def backup(self, label="auto"):
        d = os.path.join(ENV["DATA_DIR"], "backups"); os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"backup_{now_wib().strftime('%Y-%m-%d_%H%M%S')}_{label}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(await self.dump(), f, ensure_ascii=False)
        files = sorted(glob.glob(os.path.join(d, "backup_*.json")))
        for old in files[:-ENV["BACKUP_KEEP"]]:
            os.remove(old)
        return path

    async def import_backup(self, data, actor, replace=False):
        """Import the Emergent/legacy backup JSON format. Dedupe by id; keeps existing rows unless replace."""
        counts = {}
        if replace:
            await self.db.clear()
        legacy_salt = ""
        for s in data.get("settings") or []:
            legacy_salt = s.get("legacySalt") or legacy_salt
            cur = await self.settings()
            for k in ("adminEmail", "adminReminderTime", "appName", "deadline", "editWindowDays", "preReminderTime", "teamReminderTime",
                      "weeklyRecapDay", "weeklyRecapTime", "workDays", "appUrl", "programs"):
                if s.get(k) not in (None, ""): cur[k] = s[k]
            if legacy_salt: cur["legacySalt"] = legacy_salt
            await self.db.replace("settings", {"id": "main"}, cur)
        existing = {m["id"] for m in await self.team()}
        new_members = []
        for m in data.get("members") or []:
            if m["id"] in existing: continue
            doc = {"id": m["id"], "name": m["name"], "nameLower": (m.get("nameLower") or m["name"]).lower(), "role": m.get("role") or "Lainnya",
                   "email": (m.get("email") or "").lower(), "phone": m.get("phone") or "", "pinHash": m.get("pinHash") or None,
                   "active": bool(m.get("active", True)), "mustReport": bool(m.get("mustReport", m.get("role") not in MONITOR_ROLES)),
                   "createdAt": m.get("createdAt") or now_iso(), "failedAttempts": 0, "lockedUntil": None, "imported": True}
            new_members.append(doc); existing.add(m["id"])
        await self.db.insert_many("members", new_members); counts["members"] = len(new_members)
        have = {r["id"] for r in await self.db.find("reports")}
        new_reports = []
        for r in data.get("reports") or []:
            rid = r.get("id") or f"{r['date']}_{r['memberId']}"
            if rid in have: continue
            code = r.get("code") or ""
            mm = re.match(r"([A-Z]+)\s*(\d+)", code)
            doc = {"id": rid, "date": r["date"], "memberId": r["memberId"], "name": r.get("name") or "", "role": r.get("role") or "Lainnya",
                   "activity": r.get("activity") or "", "status": r.get("status") or "ontrack", "kpi": r.get("kpi") or {},
                   "metrics": r.get("metrics") or "", "blocker": r.get("blocker") or "", "tomorrow": r.get("tomorrow") or "",
                   "program": r.get("program") or "", "capacity": r.get("capacity"), "hours": r.get("hours"),
                   "submittedAt": r.get("submittedAt") or now_iso(), "editedAt": r.get("editedAt"),
                   "code": code, "codePrefix": r.get("codePrefix") or (mm.group(1) if mm else ""), "codeNum": r.get("codeNum") or (int(mm.group(2)) if mm else 0),
                   "imported": True}
            if not doc["name"]:
                mem = next((x for x in new_members if x["id"] == doc["memberId"]), None) or await self.member(doc["memberId"])
                if mem: doc["name"] = mem["name"]
            new_reports.append(doc); have.add(rid)
        await self.db.insert_many("reports", new_reports); counts["reports"] = len(new_reports)
        hist = [dict(h, imported=True) for h in (data.get("report_history") or [])]
        if hist and not await self.db.count("report_history"):
            await self.db.insert_many("report_history", hist)
        counts["report_history"] = len(hist)
        bl_ids = {b["id"] for b in await self.db.find("blockers")}
        new_bl = [dict(b, imported=True) for b in (data.get("blockers") or []) if b.get("id") and b["id"] not in bl_ids]
        await self.db.insert_many("blockers", new_bl); counts["blockers"] = len(new_bl)
        lv_ids = {l["id"] for l in await self.db.find("leaves")}
        new_lv = [dict(l, imported=True) for l in (data.get("leaves") or []) if l.get("id") and l["id"] not in lv_ids]
        await self.db.insert_many("leaves", new_lv); counts["leaves"] = len(new_lv)
        logs = [dict(l, imported=True) for l in (data.get("reminder_logs") or [])]
        if logs and not await self.db.count("reminder_logs"):
            await self.db.insert_many("reminder_logs", logs)
        counts["reminder_logs"] = len(logs)
        await self.audit(actor, "Impor backup", json.dumps(counts))
        return counts

    # ------------------------------------------------------------ export
    async def export_csv(self, start, end, member_id=None):
        rows = await self.reports_range(start, end, member_id)
        keys = []
        for r in rows:
            for k in (r.get("kpi") or {}):
                if k not in keys: keys.append(k)
        head = ["Tanggal", "Nama", "Fungsi", "Kode", "Status", "Activity", "Catatan angka", "Blocker", "Rencana besok", "Program",
                "Kapasitas", "Jam kerja", "Jam kirim", "Diedit"] + [f"KPI {k}" for k in keys]
        def cell(v):
            v = "" if v is None else str(v)
            return '"' + v.replace('"', '""') + '"' if any(c in v for c in ';"\n') else v
        lines = [";".join(head)]
        for r in rows:
            vals = [r["date"], r.get("name"), r.get("role"), r.get("code"), r.get("status"), r.get("activity"), r.get("metrics"), r.get("blocker"),
                    r.get("tomorrow"), r.get("program"), r.get("capacity") or "", r.get("hours") if r.get("hours") is not None else "",
                    to_wib_hhmm(r.get("submittedAt")), "ya" if r.get("editedAt") else ""] + [(r.get("kpi") or {}).get(k, "") for k in keys]
            lines.append(";".join(cell(v) for v in vals))
        return "﻿" + "\n".join(lines)

    # ------------------------------------------------------------ realtime
    def notify(self, kind="changed"):
        for q in list(self.listeners):
            try: q.put_nowait(kind)
            except Exception: pass
