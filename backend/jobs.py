"""Scheduled jobs: pre-deadline reminder, daily recap, morning reminder, weekly recap, backup.
Each slot sends at most once per day (ReminderLog). `tick()` runs every few minutes."""
import logging
from .config import LEADER_ROLES, MONITOR_ROLES, ENV, KPI_LABELS
from .util import today_str, hhmm_now, now_iso, now_wib, minutes, add_days, is_workday, prev_workday, fmt_id, to_wib_hhmm, parse_date, week_monday, dow, iso_week_key
from . import logic, emails

log = logging.getLogger("tracker.jobs")


class Jobs:
    def __init__(self, svc, push=None):
        self.svc = svc
        self.push = push

    # ------------------------------------------------------------ helpers
    async def logged(self, date, slot):
        return await self.svc.db.find_one("reminder_logs", {"date": date, "slot": slot}) is not None

    async def log(self, date, slot, count, recipients, manual=False):
        await self.svc.db.insert("reminder_logs", {"date": date, "slot": slot, "sentAt": now_iso(), "count": count, "recipients": recipients, "manual": manual})

    def app_url(self, s):
        from .links import public_url
        return public_url(s)

    async def leaders(self, team, include_managers=False):
        roles = set(LEADER_ROLES) | (set(MONITOR_ROLES) if include_managers else set())
        return [m for m in team if m.get("active", True) and m["role"] in roles and m.get("email")]

    async def due(self, slot_time, slot, date):
        if not slot_time: return False
        if await self.logged(date, slot): return False
        return (minutes(hhmm_now()) or 0) >= (minutes(slot_time) or 0)

    # ------------------------------------------------------------ tick
    async def tick(self):
        s = await self.svc.settings()
        today = today_str(); wd = s.get("workDays", [1, 2, 3, 4, 5])
        try:
            if is_workday(today, wd):
                if await self.due(s.get("preReminderTime"), "pre", today): await self.pre_reminders(manual=False)
                if await self.due(s.get("adminReminderTime"), "daily", today): await self.daily_recap(manual=False)
                if await self.due(s.get("teamReminderTime"), "morning", today): await self.morning_reminders(manual=False)
            if is_workday(today, wd) and await self.due((s.get("alerts") or {}).get("time", "09:00"), "alert", today):
                await self.attention_alert(manual=False)
            if dow(today) == int(s.get("weeklyRecapDay", 1)) and await self.due(s.get("weeklyRecapTime"), "weekly", today):
                await self.weekly_recap(manual=False)
            if dow(today) == 7 and await self.due("02:00", "backup", today):
                await self.svc.backup("mingguan"); await self.log(today, "backup", 1, [])
        except Exception as e:
            log.exception("tick error: %s", e)

    # ------------------------------------------------------------ jobs
    async def pre_reminders(self, manual=True):
        s = await self.svc.settings(); today = today_str()
        team = await self.svc.team(); leaves = await self.svc.db.find("leaves")
        reps = await self.svc.reports_range(today, today)
        st = logic.status_summary(team, reps, leaves, today)
        sent = []
        for m in st["missingMembers"]:
            if not m.get("email"): continue
            body = f"<p>Halo {emails.esc(m['name'])},</p><p>Laporan harian <b>{fmt_id(today)}</b> belum diisi. Batas pengisian <b>{s['deadline']} WIB</b>. Setelah lewat batas, tanggal ini tidak bisa diisi lagi.</p>"
            if await emails.send(m["email"], f"[{s['appName']}] Laporan hari ini belum diisi — batas {s['deadline']}", emails.layout("Pengingat sebelum batas waktu", body, self.app_url(s), "Isi laporan sekarang")):
                sent.append(m["email"])
        pushed = 0
        if self.push and st["missingMembers"]:
            pushed = await self.push.send([m["id"] for m in st["missingMembers"]], "Laporan hari ini belum diisi",
                                          f"Batas {s['deadline']} WIB. Ketuk untuk mengisi sekarang.", url="/#sec-form", tag="pre")
        await self.log(today, "pre", len(sent) + pushed, sent + [f"push×{pushed}"] if pushed else sent, manual)
        return {"sent": len(sent), "pushed": pushed, "missing": len(st["missingMembers"])}

    async def daily_recap(self, manual=True):
        s = await self.svc.settings(); today = today_str()
        team = await self.svc.team(); leaves = await self.svc.db.find("leaves")
        reps = await self.svc.reports_range(today, today)
        st = logic.status_summary(team, reps, leaves, today)
        open_bl = await self.svc.db.find("blockers", {"status": "open"})
        names = {m["id"]: m["name"] for m in team}
        caps = {c: sum(1 for r in reps if r.get("capacity") == c) for c in ("overload", "padat", "pas", "longgar")}
        body = f"<p>Rekap pengisian <b>{fmt_id(today)}</b>: <b>{st['filled']} dari {st['total']}</b> anggota wajib lapor sudah mengisi."
        if st["onLeave"]: body += f" Cuti/izin: {', '.join(emails.esc(m['name']) for m in st['onLeave'])}."
        body += "</p>"
        body += "<h3 style='margin:16px 0 4px'>Belum mengisi</h3>" + (emails.table(["Nama", "Email"], [[m["name"], m.get("email", "")] for m in st["missingMembers"]]) if st["missingMembers"] else "<p>Semua sudah mengisi 🎉</p>")
        dl = [r for r in reps if r.get("status") in ("delay", "blocked")]
        if dl: body += "<h3 style='margin:16px 0 4px'>Delay / Blocked</h3>" + emails.table(["Nama", "Status", "Blocker"], [[r.get("name"), r["status"], r.get("blocker", "")] for r in dl])
        if open_bl:
            rows = [[names.get(b["memberId"], b["memberId"]), b["text"], f"{(parse_date(today) - parse_date(b['openedDate'])).days} hari"] for b in sorted(open_bl, key=lambda b: b["openedDate"])]
            body += "<h3 style='margin:16px 0 4px'>Blocker terbuka</h3>" + emails.table(["Nama", "Blocker", "Umur"], rows)
        if any(caps.values()):
            body += f"<p>Kapasitas hari ini: {caps['overload']} overload, {caps['padat']} padat, {caps['pas']} pas, {caps['longgar']} longgar.</p>"
        to = [m["email"] for m in await self.leaders(team)] + ([s["adminEmail"]] if s.get("adminEmail") else [])
        ok = await emails.send(to, f"[{s['appName']}] Rekap {today}: {st['filled']}/{st['total']} mengisi", emails.layout("Rekap harian", body, self.app_url(s)))
        pushed = 0
        if self.push:
            lead_ids = [m["id"] for m in team if m.get("active", True) and m["role"] in LEADER_ROLES]
            miss = ", ".join(m["name"] for m in st["missingMembers"][:6]) + ("…" if len(st["missingMembers"]) > 6 else "")
            pushed = await self.push.send(lead_ids, f"Rekap {fmt_id(today, True)}: {st['filled']}/{st['total']} mengisi",
                                          ("Belum: " + miss) if miss else "Semua sudah mengisi 🎉", url="/#sec-status", tag="daily")
        await self.log(today, "daily", (len(to) if ok else 0) + pushed, to + ([f"push×{pushed}"] if pushed else []), manual)
        return {"sent": len(to) if ok else 0, "pushed": pushed, "filled": st["filled"], "total": st["total"]}

    async def morning_reminders(self, manual=True):
        s = await self.svc.settings(); today = today_str(); wd = s.get("workDays", [1, 2, 3, 4, 5])
        prev = prev_workday(today, wd)
        team = await self.svc.team(); leaves = await self.svc.db.find("leaves")
        reps = await self.svc.reports_range(prev, prev)
        st = logic.status_summary(team, reps, leaves, prev)
        lmap = logic.leave_map(leaves)
        missing = [m for m in st["missingMembers"] if not logic.on_leave(lmap, m["id"], prev)]
        # members created after prev are not chased
        created = {m["id"]: logic.member_start(m) for m in team}
        missing = [m for m in missing if created.get(m["id"], "") <= prev]
        sent = []
        for m in missing:
            if not m.get("email"): continue
            body = f"<p>Halo {emails.esc(m['name'])},</p><p>Laporan <b>{fmt_id(prev)}</b> tidak terisi dan tanggal tersebut sudah tidak bisa diisi lagi. Mohon isi laporan <b>hari ini</b> sebelum <b>{s['deadline']} WIB</b>.</p>"
            if await emails.send(m["email"], f"[{s['appName']}] Laporan {prev} terlewat", emails.layout("Laporan kemarin terlewat", body, self.app_url(s), "Isi laporan hari ini")):
                sent.append(m["email"])
        cc = [m["email"] for m in await self.leaders(team)] + ([s["adminEmail"]] if s.get("adminEmail") else [])
        if missing and cc:
            body = f"<p>Anggota yang tidak mengisi laporan <b>{fmt_id(prev)}</b>:</p>" + emails.table(["Nama", "Email"], [[m["name"], m.get("email", "")] for m in missing])
            await emails.send(cc, f"[{s['appName']}] {len(missing)} anggota tidak mengisi {prev}", emails.layout("Tembusan pengingat pagi", body, self.app_url(s)))
        pushed = 0
        if self.push and missing:
            pushed = await self.push.send([m["id"] for m in missing], f"Laporan {fmt_id(prev, True)} terlewat",
                                          f"Tanggal itu tidak bisa diisi lagi. Isi laporan hari ini sebelum {s['deadline']} WIB.", url="/#sec-form", tag="morning")
        await self.log(today, "morning", len(sent) + pushed, sent + ([f"push×{pushed}"] if pushed else []), manual)
        return {"sent": len(sent), "pushed": pushed, "missing": len(missing), "for": prev}

    async def weekly_recap(self, manual=True):
        s = await self.svc.settings(); today = today_str()
        this_mon = week_monday(today)
        start, end = add_days(this_mon, -7), add_days(this_mon, -1)   # previous Mon–Sun
        team = await self.svc.team(); leaves = await self.svc.db.find("leaves"); blockers = await self.svc.db.find("blockers")
        reps = await self.svc.reports_range(add_days(start, -70), end)
        rk = logic.ranking(team, reps, leaves, s, end, 7, today, hhmm_now())
        tr = logic.trends(team, reps, end, 2)
        wl = logic.workload(team, reps, blockers, leaves, s, end, 2)
        names = {m["id"]: m["name"] for m in team}
        due = sum(r["due"] for r in rk); filled = sum(r["filled"] for r in rk)
        body = f"<p>Periode <b>{fmt_id(start)} – {fmt_id(end)}</b>. Kedisiplinan tim: <b>{round(100*filled/due) if due else 0}%</b> ({filled} dari {due} hari kerja).</p>"
        body += "<h3 style='margin:16px 0 4px'>Peringkat kedisiplinan</h3>" + emails.table(["#", "Nama", "Fungsi", "Terisi", "Skor", "Tepat waktu", "Streak"], [[r["rank"] or "baru", r["name"], r["role"], f"{r['filled']}/{r['due']}", f"{r['score']} ({r['pct']}%)", f"{r['onTimePct']}%", r["streak"]] for r in rk]) + "<p style='font-size:12px;color:#8a7f7f'>Skor = % terisi berbobot (7 hari terakhir 1,5×), diredam ke rata-rata tim selama 30 hari pertama; anggota &lt; 10 hari dinilai ditandai 'baru'.</p>"
        rows = []
        for row in tr["rows"]:
            for k in row["kpis"]:
                prev_v, cur_v = k["values"][0], k["values"][1]
                rows.append([row["role"], k["label"], cur_v, prev_v, f"{cur_v - prev_v:+d}"])
            rows.append([row["role"], "Laporan / Delay-Blocked", f"{row['reports'][1]} / {row['delay'][1]}", f"{row['reports'][0]} / {row['delay'][0]}", ""])
        if rows: body += "<h3 style='margin:16px 0 4px'>KPI per fungsi (minggu ini vs minggu lalu)</h3>" + emails.table(["Fungsi", "KPI", "Minggu ini", "Minggu lalu", "Δ"], rows)
        open_bl = [b for b in blockers if b["status"] == "open"]
        if open_bl: body += "<h3 style='margin:16px 0 4px'>Blocker terbuka</h3>" + emails.table(["Nama", "Blocker", "Umur"], [[names.get(b["memberId"]), b["text"], f"{(parse_date(end) - parse_date(b['openedDate'])).days} hari"] for b in open_bl])
        done = [b for b in blockers if b["status"] == "done" and (b.get("resolvedAt") or "")[:10] >= start and (b.get("resolvedAt") or "")[:10] <= end]
        if done: body += "<h3 style='margin:16px 0 4px'>Blocker selesai minggu ini</h3>" + emails.table(["Nama", "Blocker", "Oleh"], [[names.get(b["memberId"]), b["text"], b.get("resolvedBy", "")] for b in done])
        sm = wl["summary"]
        if sm["teamAvg"] is not None:
            body += f"<h3 style='margin:16px 0 4px'>Beban kerja</h3><p>Rata-rata tim <b>{sm['teamAvg']}</b>" + (f" (minggu lalu {sm['teamAvgPrev']})" if sm["teamAvgPrev"] is not None else "") + f". Overload {sm['counts']['Overload']}, Padat {sm['counts']['Padat']}, Seimbang {sm['counts']['Seimbang']}, Longgar {sm['counts']['Longgar']}.</p>"
            if sm["attention"]: body += "<p>Perlu perhatian: " + ", ".join(f"{emails.esc(a['name'])} ({a['score']})" for a in sm["attention"]) + "</p>"
            if sm["available"]: body += "<p>Kapasitas tersedia: " + ", ".join(f"{emails.esc(a['name'])} ({a['score']})" for a in sm["available"]) + "</p>"
        to = [m["email"] for m in await self.leaders(team, include_managers=True)] + ([s["adminEmail"]] if s.get("adminEmail") else [])
        ok = await emails.send(to, f"[{s['appName']}] Rekap mingguan {start} – {end}", emails.layout("Rekap mingguan", body, self.app_url(s)))
        pushed = 0
        if self.push:
            ids = [m["id"] for m in team if m.get("active", True) and m["role"] in set(LEADER_ROLES) | set(MONITOR_ROLES)]
            pushed = await self.push.send(ids, "Rekap mingguan siap", f"Kedisiplinan tim {round(100*filled/due) if due else 0}% ({filled}/{due}). Buka Peringkat untuk rinciannya.", url="/#sec-ranking", tag="weekly")
        await self.log(today, "weekly", (len(to) if ok else 0) + pushed, to + ([f"push×{pushed}"] if pushed else []), manual)
        return {"sent": len(to) if ok else 0, "pushed": pushed, "period": [start, end]}


    # ------------------------------------------------------------ attention alert (low fill / inactive) to Leaders & Managers
    async def attention_data(self):
        s = await self.svc.settings(); today = today_str()
        team = await self.svc.team(); leaves = await self.svc.db.find("leaves")
        reps = await self.svc.reports_range(add_days(today, -40), today)
        pc = await self.push.counts() if self.push else {}
        return s, today, team, logic.attention(team, reps, leaves, s, today, hhmm_now(), pc)

    async def attention_alert(self, manual=True):
        s, today, team, att = await self.attention_data()
        rows = att["rows"]
        if not rows:
            await self.log(today, "alert", 0, [], manual); return {"sent": 0, "pushed": 0, "count": 0}
        ids = [m["id"] for m in team if m.get("active", True) and m["role"] in set(LEADER_ROLES) | set(MONITOR_ROLES)]
        to = [m["email"] for m in team if m["id"] in ids and m.get("email")] + ([s["adminEmail"]] if s.get("adminEmail") else [])
        body = f"<p>{len(rows)} anggota perlu perhatian per <b>{fmt_id(today)}</b> (ambang: &lt; {att['params']['lowPct']}% terisi, {att['params']['missStreak']} hari berturut tidak lapor, tidak membuka app ≥ {att['params']['inactiveDays']} hari).</p>"
        body += emails.table(["Nama", "Fungsi", "Alasan", "Terakhir buka", "Pengingat HP"], [[r["name"], r["role"], "; ".join(r["reasons"]), (r["lastSeenAt"] or "—")[:10], "aktif" if r["push"] else "belum"] for r in rows])
        ok = await emails.send(to, f"[{s['appName']}] {len(rows)} anggota perlu perhatian", emails.layout("Perlu perhatian", body, self.app_url(s) + "/#sec-status"))
        pushed = 0
        if self.push:
            names = ", ".join(r["name"] for r in rows[:5]) + ("…" if len(rows) > 5 else "")
            pushed = await self.push.send(ids, f"{len(rows)} anggota perlu perhatian", names + " — pengisian rendah / tidak aktif. Ketuk untuk rincian.", url="/#sec-status", tag="alert")
        await self.log(today, "alert", (len(to) if ok else 0) + pushed, to + ([f"push×{pushed}"] if pushed else []), manual)
        return {"sent": len(to) if ok else 0, "pushed": pushed, "count": len(rows)}

    # ------------------------------------------------------------ copy-paste texts (WhatsApp group)
    async def texts(self):
        s = await self.svc.settings(); today = today_str(); wd = s.get("workDays", [1, 2, 3, 4, 5])
        team = await self.svc.team(); leaves = await self.svc.db.find("leaves")
        reps = await self.svc.reports_range(today, today)
        st = logic.status_summary(team, reps, leaves, today)
        url = self.app_url(s)
        names = {m["id"]: m["name"] for m in team}
        missing = "\n".join(f"• {m['name']}" for m in st["missingMembers"]) or "• (semua sudah mengisi 🎉)"
        reminder = f"⏰ *Daily Tracker — {fmt_id(today)}*\nBatas isi *{s['deadline']} WIB*. Belum mengisi:\n{missing}\n\nIsi di {url}"
        dl = [r for r in reps if r.get("status") in ("delay", "blocked")]
        open_bl = await self.svc.db.find("blockers", {"status": "open"})
        recap = f"📋 *Rekap Daily Tracker — {fmt_id(today)}*\nSudah mengisi: *{st['filled']}/{st['total']}*\nBelum:\n{missing}"
        if st["onLeave"]: recap += "\nCuti/izin: " + ", ".join(m["name"] for m in st["onLeave"])
        if dl: recap += "\n\n⚠️ Delay/Blocked:\n" + "\n".join(f"• {r.get('name')} — {r['status']}" + (f": {r.get('blocker')}" if r.get("blocker") else "") for r in dl)
        if open_bl: recap += "\n\n🧱 Blocker terbuka:\n" + "\n".join(f"• {names.get(b['memberId'], '')} ({(parse_date(today) - parse_date(b['openedDate'])).days} hari): {b['text']}" for b in sorted(open_bl, key=lambda b: b["openedDate"]))
        prev = prev_workday(today, wd)
        reps_prev = await self.svc.reports_range(prev, prev)
        stp = logic.status_summary(team, reps_prev, leaves, prev)
        morning = f"🌅 *Daily Tracker — pengingat pagi*\nTidak mengisi laporan {fmt_id(prev)}:\n" + ("\n".join(f"• {m['name']}" for m in stp["missingMembers"]) or "• (tidak ada)") + f"\nTanggal itu sudah tidak bisa diisi. Mohon isi laporan hari ini sebelum {s['deadline']} WIB: {url}"
        this_mon = week_monday(today); start, end = add_days(this_mon, -7), add_days(this_mon, -1)
        blockers = await self.svc.db.find("blockers")
        allr = await self.svc.reports_range(add_days(start, -70), end)
        rk = logic.ranking(team, allr, leaves, s, end, 7, today, hhmm_now())
        due = sum(r["due"] for r in rk); filled = sum(r["filled"] for r in rk)
        top = [r for r in rk if r["rank"]][:5]
        weekly = f"🏆 *Rekap mingguan {fmt_id(start, True)} – {fmt_id(end, True)}*\nKedisiplinan tim: *{round(100*filled/due) if due else 0}%* ({filled}/{due} hari kerja)\n\nTop 5:\n" + "\n".join(f"{r['rank']}. {r['name']} — skor {r['score']} ({r['filled']}/{r['due']})" for r in top)
        low = [r for r in rk if r["rank"] and r["pct"] < 60]
        if low: weekly += "\n\nPerlu perhatian (< 60%):\n" + "\n".join(f"• {r['name']} — {r['filled']}/{r['due']}" for r in low)
        ob = [b for b in blockers if b["status"] == "open"]
        if ob: weekly += f"\n\n🧱 Blocker terbuka: {len(ob)}"
        weekly += f"\n\nRincian: {url}"
        _, _, _, att = await self.attention_data()
        attention = f"🚩 *Perlu perhatian — {fmt_id(today)}*\n" + ("\n".join(f"• {r['name']} ({r['role']}): " + "; ".join(r["reasons"]) for r in att["rows"]) or "• (tidak ada)") + f"\n\nRincian: {url}"
        return {"reminder": reminder, "recap": recap, "morning": morning, "weekly": weekly, "attention": attention, "missing": len(st["missingMembers"])}
