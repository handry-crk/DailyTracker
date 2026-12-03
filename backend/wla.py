"""WLA (Workload Analysis) for HR: per-member task inventory (process → activities with frequency, minutes, period),
FTE computation, suggestions from daily reports, and export to HR's 'Task Individu per Function Form' xlsx."""
import io, os, re, zipfile
from collections import Counter
from .util import now_iso, today_str, add_days, split_items, norm_text, new_id, fmt_id
from .service import ApiError

PERIODS = ["Daily", "Weekly", "Monthly", "Quarterly", "Semesterly", "Yearly"]
DEFAULT_WLA = {
    "daysPerYear": 264, "periodDays": {"Daily": 1, "Weekly": 5, "Monthly": 22, "Quarterly": 52, "Semesterly": 132, "Yearly": 264},
    "minutesPerDay": 480, "allowancePct": 10,   # effective = 480 × (1 − 10%) = 432 min/day
    "thUnder": 1.0, "thOver": 1.28,            # FTE < 1.00 underload · 1.00–1.28 normal · > 1.28 overload (Permendagri 12/2008)
    "department": "Marketing & Branding", "category": "Marketing/Brand & Creative", "deadline": "2026-12-01",
}
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "wla_template.xlsx")


def params(settings):
    p = dict(DEFAULT_WLA); p.update(settings.get("wla") or {})
    pd = dict(DEFAULT_WLA["periodDays"]); pd.update((settings.get("wla") or {}).get("periodDays") or {}); p["periodDays"] = pd
    return p


def annual_minutes(task, p):
    days = p["periodDays"].get(task.get("period") or "Daily", 1) or 1
    return float(task.get("freq") or 0) * float(task.get("minutes") or 0) * (p["daysPerYear"] / days)


def fte(tasks, p):
    total = sum(annual_minutes(t, p) for t in tasks)
    avail = p["daysPerYear"] * p["minutesPerDay"] * (1 - p["allowancePct"] / 100)
    v = total / avail if avail else 0
    label = "Underload" if v < p["thUnder"] else ("Normal" if v <= p["thOver"] else "Overload")
    return {"annualMinutes": round(total), "availableMinutes": round(avail), "fte": round(v, 2), "label": label if tasks else "Belum diisi",
            "hoursPerDay": round(total / p["daysPerYear"] / 60, 1) if tasks else 0}


def validate_tasks(raw):
    out = []
    for i, t in enumerate(raw or []):
        proc = str(t.get("process") or "").strip(); act = str(t.get("activity") or "").strip()
        if not proc or not act: raise ApiError(f"Baris {i + 1}: Process Description dan Activities wajib diisi")
        try: freq = float(str(t.get("freq") or "0").replace(",", ".")); minutes = float(str(t.get("minutes") or "0").replace(",", "."))
        except ValueError: raise ApiError(f"Baris {i + 1}: Frekuensi dan Time harus angka")
        if freq <= 0 or minutes <= 0: raise ApiError(f"Baris {i + 1}: Frekuensi dan Time harus lebih dari 0")
        period = t.get("period") or "Daily"
        if period not in PERIODS: raise ApiError(f"Baris {i + 1}: Periode tidak dikenal")
        out.append({"id": t.get("id") or new_id(8), "process": proc, "activity": act, "deliverable": str(t.get("deliverable") or "").strip(),
                    "freq": freq, "minutes": minutes, "period": period, "remark": str(t.get("remark") or "").strip()})
    return out


class WLA:
    def __init__(self, svc):
        self.svc = svc

    async def get(self, member_id):
        doc = await self.svc.db.find_one("wla", {"memberId": member_id})
        return doc or {"memberId": member_id, "tasks": [], "updatedAt": None, "updatedBy": "", "status": "draft"}

    async def save(self, member_id, tasks, actor, status=None):
        m = await self.svc.member(member_id)
        if not m: raise ApiError("Anggota tidak ditemukan", 404)
        tasks = validate_tasks(tasks)
        cur = await self.get(member_id)
        doc = {"memberId": member_id, "tasks": tasks, "updatedAt": now_iso(), "updatedBy": actor.get("name", ""),
               "status": status or cur.get("status") or "draft", "submittedAt": cur.get("submittedAt")}
        if status == "submitted": doc["submittedAt"] = now_iso()
        if status == "reviewed": doc["reviewedAt"] = now_iso(); doc["reviewedBy"] = actor.get("name", "")
        await self.svc.db.replace("wla", {"memberId": member_id}, doc)
        return doc

    async def suggest(self, member_id, days=30):
        """Recurring activity lines from the member's daily reports → candidate tasks with observed frequency."""
        today = today_str(); start = add_days(today, -(days - 1))
        reps = await self.svc.reports_range(start, today, member_id)
        cnt, sample = Counter(), {}
        for r in reps:
            for line in split_items(r.get("activity")):
                key = re.sub(r"\d+", "#", norm_text(line))[:80]
                cnt[key] += 1; sample.setdefault(key, line)
        n_reports = max(1, len(reps))
        out = []
        for key, c in cnt.most_common(25):
            per_week = c / n_reports * 5
            if c >= 2:
                period, freq = ("Daily", round(c / n_reports, 1)) if c >= 0.6 * n_reports else ("Weekly", round(per_week, 1)) if per_week >= 1 else ("Monthly", c)
                out.append({"activity": sample[key], "count": c, "reports": len(reps), "period": period, "freq": max(1, freq)})
        return {"days": days, "reports": len(reps), "suggestions": out}

    async def summary(self, team, settings):
        p = params(settings)
        rows = []
        for m in team:
            if not m.get("active", True) or not m.get("mustReport", True): continue
            doc = await self.get(m["id"])
            f = fte(doc["tasks"], p)
            rows.append({"memberId": m["id"], "name": m["name"], "role": m["role"], "tasks": len(doc["tasks"]),
                         "processes": len({t["process"] for t in doc["tasks"]}), "status": doc.get("status") if doc["tasks"] else "empty",
                         "updatedAt": doc.get("updatedAt"), **f})
        rows.sort(key=lambda r: (-r["fte"], r["name"]))
        done = [r for r in rows if r["tasks"]]
        return {"rows": rows, "params": p, "stats": {
            "members": len(rows), "filled": len(done), "submitted": sum(1 for r in rows if r["status"] in ("submitted", "reviewed")),
            "avgFte": round(sum(r["fte"] for r in done) / len(done), 2) if done else 0,
            "counts": {k: sum(1 for r in done if r["label"] == k) for k in ("Underload", "Normal", "Overload")}}}

    # ------------------------------------------------------------ export
    def _xlsx(self, member, doc, settings):
        import openpyxl
        from openpyxl.styles import Alignment
        p = params(settings)
        wb = openpyxl.load_workbook(TEMPLATE); ws = wb.active
        ws["C3"] = member["role"]; ws["C4"] = member["name"]; ws["C5"] = p["department"]; ws["C6"] = fmt_id(today_str())
        wrap = Alignment(wrap_text=True, vertical="top")
        row = 9; proc_no = 0; last_proc = None
        tasks = doc["tasks"]
        for t in tasks:
            if t["process"] != last_proc:
                proc_no += 1; act_no = 0; last_proc = t["process"]
            act_no += 1
            ws.cell(row, 1, p["category"]); ws.cell(row, 2, member["role"])
            ws.cell(row, 3, proc_no if act_no == 1 else None); ws.cell(row, 4, t["process"] if act_no == 1 else None)
            ws.cell(row, 5, f"{proc_no}.{act_no}"); ws.cell(row, 6, t["activity"]); ws.cell(row, 7, t["deliverable"])
            ws.cell(row, 8, t["freq"]); ws.cell(row, 9, t["minutes"]); ws.cell(row, 10, t["period"]); ws.cell(row, 11, t.get("remark") or None)
            for c in (4, 6, 7, 11): ws.cell(row, c).alignment = wrap
            row += 1
        for r in range(row, 246):   # clear template placeholders
            for c in range(1, 12): ws.cell(r, c).value = None
        f = fte(tasks, p)
        r = row + 1
        ws.cell(r, 6, "Total menit per tahun"); ws.cell(r, 9, f["annualMinutes"])
        ws.cell(r + 1, 6, f"Menit tersedia per tahun ({p['daysPerYear']} hari × {p['minutesPerDay']} menit − {p['allowancePct']}% allowance)"); ws.cell(r + 1, 9, f["availableMinutes"])
        ws.cell(r + 2, 6, "FTE (beban kerja)"); ws.cell(r + 2, 9, f["fte"]); ws.cell(r + 2, 10, f["label"])
        ws.cell(r + 3, 6, f"Sumber: CRK Daily Tracker · {doc.get('status', 'draft')} · diperbarui {str(doc.get('updatedAt') or '')[:10]}")
        buf = io.BytesIO(); wb.save(buf); return buf.getvalue()

    async def export_member(self, member_id, settings):
        m = await self.svc.member(member_id)
        if not m: raise ApiError("Anggota tidak ditemukan", 404)
        doc = await self.get(member_id)
        return f"WLA_{re.sub(r'[^A-Za-z0-9]+', '_', m['name'])}_{today_str()}.xlsx", self._xlsx(m, doc, settings)

    async def export_all(self, team, settings):
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        buf = io.BytesIO()
        summ = await self.summary(team, settings)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for m in team:
                if not m.get("active", True) or not m.get("mustReport", True): continue
                doc = await self.get(m["id"])
                if not doc["tasks"]: continue
                z.writestr(f"WLA_{re.sub(r'[^A-Za-z0-9]+', '_', m['name'])}.xlsx", self._xlsx(m, doc, settings))
            wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Rekap WLA"
            head = ["Nama", "Job Title", "Jumlah proses", "Jumlah aktivitas", "Menit/tahun", "Menit tersedia", "FTE", "Kategori", "Jam/hari", "Status", "Diperbarui"]
            ws.append(head)
            for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="B32E26")
            for r in summ["rows"]:
                ws.append([r["name"], r["role"], r["processes"], r["tasks"], r["annualMinutes"], r["availableMinutes"], r["fte"], r["label"], r["hoursPerDay"], r["status"], str(r["updatedAt"] or "")[:10]])
            p = summ["params"]
            ws.append([]); ws.append(["Parameter", f"{p['daysPerYear']} hari/tahun · {p['minutesPerDay']} menit/hari · allowance {p['allowancePct']}% · Underload < {p['thUnder']} · Normal {p['thUnder']}–{p['thOver']} · Overload > {p['thOver']}"])
            for col, w in zip("ABCDEFGHIJK", (28, 22, 14, 16, 14, 14, 8, 12, 10, 12, 12)): ws.column_dimensions[col].width = w
            b2 = io.BytesIO(); wb.save(b2); z.writestr(f"00_Rekap_WLA_{today_str()}.xlsx", b2.getvalue())
        return f"WLA_Marketing_{today_str()}.zip", buf.getvalue()
