"""CRK Daily Tracker — FastAPI backend serving the API and the static frontend."""
import asyncio, json, logging, os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Depends, Header, Query
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, Any

from .links import public_url
from .config import ENV, ROLES, ROLE_KPIS, ROLE_PREFIX, LEAVE_TYPES, CAPACITIES, STATUSES, KPI_LABELS, LEADER_ROLES, MONITOR_ROLES
from .db import make_db
from .service import Service, ApiError
from .jobs import Jobs
from .wla import WLA, PERIODS, params as wla_params, fte as wla_fte, incomplete_rows
from .changelog import for_kind, LATEST
from .push import Push, keys as vapid_keys
from .util import (new_id as new_id_, hr_token, today_str, hhmm_now, add_days, parse_date, member_token, panel_token, view_token, sign, pin_verify, fmt_id,
                   workdays_back, is_workday, Clock, now_iso)
from . import logic

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("tracker")
FRONTEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")

db = make_db()
svc = Service(db)
push = Push(svc)
jobs = Jobs(svc, push)
wla = WLA(svc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if db.kind == "mongo":
        await db.ensure_indexes()
    await svc.settings()
    if ENV["SECRET_KEY"] == "change-me-secret": log.warning("SECRET_KEY masih nilai bawaan")
    if ENV["DEFAULT_PANEL_PIN"] == "1234": log.warning("DEFAULT_PANEL_PIN masih 1234")
    task = None
    if ENV["SCHEDULER"]:
        async def loop():
            while True:
                try: await jobs.tick()
                except Exception as e: log.exception(e)
                await asyncio.sleep(300)
        task = asyncio.create_task(loop())
    yield
    if task: task.cancel()


app = FastAPI(title="CRK Daily Tracker", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; script-src 'self'"
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return resp


@app.exception_handler(ApiError)
async def api_error(_, e: ApiError):
    return JSONResponse({"error": e.msg}, status_code=e.status)


@app.exception_handler(HTTPException)
async def http_error(_, e: HTTPException):
    return JSONResponse({"error": e.detail}, status_code=e.status_code)


# ------------------------------------------------------------------ auth
async def actor_from(authorization: Optional[str] = Header(None)):
    """Returns {kind: member|leader|manager|panel|view|anon, ...}."""
    tok = (authorization or "").replace("Bearer ", "").strip()
    if not tok: return {"kind": "anon", "name": "Pengunjung"}
    if tok.startswith("m."):
        _, mid, sig = tok.split(".", 2)
        m = await svc.member(mid)
        if m and m.get("active", True) and member_token(m) == tok:
            d = dict(m); d["kind"] = logic.role_kind(m["role"]); return d
        raise ApiError("Sesi tidak valid. Silakan masuk lagi.", 401)
    if tok.startswith("p."):
        s = await svc.settings()
        if panel_token(s) == tok: return {"kind": "panel", "name": "Panel", "id": "panel"}
        raise ApiError("Sesi panel tidak valid", 401)
    if tok.startswith("h."):
        s = await svc.settings()
        if s.get("hrPinHash") and hr_token(s) == tok: return {"kind": "hr", "name": "HR", "id": "hr"}
        raise ApiError("Sesi HR tidak valid", 401)
    if tok == view_token(): return {"kind": "view", "name": "Pengunjung"}
    raise ApiError("Sesi tidak valid", 401)


async def crk_actor(a=Depends(actor_from)):
    if a.get("kind") in ("anon", "view"):
        raise HTTPException(401, "Silakan masuk terlebih dahulu")
    return a


from .crk_setup import make_crk  # noqa: E402

crk = make_crk(db, crk_actor)
app.include_router(crk.router)


def privileged(a): return a.get("kind") in ("leader", "manager", "panel")
def is_hr(a): return a.get("kind") == "hr"
def wla_reader(a): return privileged(a) or is_hr(a)
def is_member(a): return a.get("kind") in ("member", "leader", "manager")


def require_priv(a):
    if not privileged(a): raise ApiError("Hanya Leader/Manager atau PIN panel", 403)


def require_member(a):
    if not is_member(a): raise ApiError("Silakan masuk terlebih dahulu", 401)


def no_hr(a):
    if is_hr(a): raise ApiError("Akses HR hanya untuk WLA", 403)


class RegisterIn(BaseModel):
    name: str; role: str; email: str = ""; pin: str


class LoginIn(BaseModel):
    memberId: str; pin: str


class PinIn(BaseModel):
    pin: str


@app.get("/api/health")
async def health():
    ok = True
    try: await db.ping()
    except Exception: ok = False
    return {"ok": ok, "db": db.kind, "time": now_iso(), "today": today_str()}


@app.get("/api/meta")
async def meta():
    team = await svc.team(include_inactive=False)
    return {"roles": ROLES, "prefix": ROLE_PREFIX, "kpis": {r: [{"key": k, "label": l} for k, l in v] for r, v in ROLE_KPIS.items()},
            "kpiLabels": KPI_LABELS, "leaveTypes": LEAVE_TYPES, "capacities": CAPACITIES, "statuses": STATUSES,
            "leaderRoles": LEADER_ROLES, "managerRoles": MONITOR_ROLES, "publicUrl": public_url(await svc.settings()),
            "members": [{"id": m["id"], "name": m["name"], "role": m["role"], "needsPin": not m.get("pinHash")} for m in team],
            "appName": (await svc.settings()).get("appName"), "today": today_str()}


@app.post("/api/auth/register")
async def register(p: RegisterIn):
    m = await svc.register(p.name, p.role, p.email, p.pin)
    svc.notify()
    return {"token": member_token(m), "member": svc.public_member(m)}


@app.post("/api/auth/login")
async def login(p: LoginIn, request: Request):
    try:
        m, created = await svc.login(p.memberId, p.pin)
    except ApiError as e:
        who = await svc.member(p.memberId)
        await crk.record("gagal masuk", dict(who, kind=logic.role_kind(who["role"])) if who else None, request,
                         name=str(p.memberId)[:60], detail="Akun terkunci" if e.status == 423 else ("PIN salah" if who else "Nama tidak dikenal"))
        raise
    await crk.record("aktivasi" if created else "masuk", dict(m, kind=logic.role_kind(m["role"])), request,
                     detail="PIN dibuat" if created else "")
    return {"token": member_token(m), "member": svc.public_member(m), "pinCreated": created}


@app.post("/api/auth/panel-login")
async def panel_login(p: PinIn, request: Request):
    s = await svc.settings()
    if not pin_verify(s.get("panelPinHash"), p.pin):
        await crk.record("gagal masuk", None, request, name="Panel", detail="PIN panel salah")
        raise ApiError("PIN panel salah", 401)
    await crk.record("masuk", {"kind": "panel", "name": "Panel", "id": "panel"}, request)
    return {"token": panel_token(s)}


@app.post("/api/auth/hr-login")
async def hr_login(p: PinIn, request: Request):
    s = await svc.settings()
    if not s.get("hrPinHash"): raise ApiError("Akses HR belum diaktifkan. Minta Leader/Manager mengatur PIN HR di Panel.", 403)
    if not pin_verify(s.get("hrPinHash"), p.pin):
        await crk.record("gagal masuk", None, request, name="HR", detail="PIN HR salah")
        raise ApiError("PIN HR salah", 401)
    await crk.record("masuk", {"kind": "hr", "name": "HR", "id": "hr"}, request)
    await svc.audit({"name": "HR", "id": "hr"}, "Masuk HR", "akses WLA")
    return {"token": hr_token(s)}


@app.post("/api/auth/view")
async def view_login():
    return {"token": view_token()}


@app.post("/api/auth/changelog-seen")
async def changelog_seen(p: dict, actor=Depends(actor_from)):
    require_member(actor)
    upd = {}
    if p.get("id") is not None: upd["changelogSeen"] = max(int(actor.get("changelogSeen") or 0), int(p["id"]))
    if p.get("announceAt"): upd["announceSeenAt"] = max(str(actor.get("announceSeenAt") or ""), str(p["announceAt"]))
    if upd: await svc.db.update("members", {"id": actor["id"]}, upd)
    return {"ok": True}


@app.post("/api/announcements")
async def add_announcement(p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    text = str(p.get("text") or "").strip()
    if len(text) < 5: raise ApiError("Isi pengumuman minimal 5 karakter")
    s = await svc.settings(); lst = list(s.get("announcements") or [])
    lst.append({"id": new_id_(), "text": text[:600], "title": str(p.get("title") or "").strip()[:80], "publishedAt": now_iso(), "createdBy": actor.get("name", ""), "active": True})
    s["announcements"] = lst[-20:]
    await svc.db.replace("settings", {"id": "main"}, s)
    await svc.audit(actor, "Pengumuman", text[:80]); svc.notify()
    return {"ok": True, "announcements": s["announcements"]}


@app.delete("/api/announcements/{aid}")
async def del_announcement(aid: str, actor=Depends(actor_from)):
    require_priv(actor)
    s = await svc.settings(); s["announcements"] = [a for a in (s.get("announcements") or []) if a.get("id") != aid]
    await svc.db.replace("settings", {"id": "main"}, s); svc.notify()
    return {"ok": True}


# ------------------------------------------------------------------ state
def redact(r):
    return {k: r.get(k) for k in ("id", "date", "memberId", "name", "role", "code", "status", "submittedAt", "editedAt", "capacity")}


@app.get("/api/state")
async def state(date: Optional[str] = None, actor=Depends(actor_from)):
    s = await svc.settings(); today = today_str()
    date = date or today
    try: parse_date(date)
    except Exception: raise ApiError("Tanggal tidak valid")
    if date > today: raise ApiError("Tanggal di masa depan")
    if date != today and not privileged(actor): raise ApiError("Hanya Leader/Manager yang bisa melihat laporan hari lain", 403)
    if is_member(actor): await svc.touch(actor)
    team = await svc.team()
    leaves = await svc.db.find("leaves")
    blockers = await svc.db.find("blockers", None, sort=[("openedDate", 1)])
    reps_window = await svc.reports_range(add_days(date, -6), date)
    reps_date = [r for r in reps_window if r["date"] == date]
    reps_today = reps_date if date == today else await svc.reports_range(today, today)
    all_reps = await svc.reports_range(add_days(date, -97), date)
    rk = logic.ranking(team, all_reps, leaves, s, date, 30, today, hhmm_now())
    if not privileged(actor): rk = logic.limit_ranking(rk, actor.get("id"))
    wd = s.get("workDays", [1, 2, 3, 4, 5])
    quick = [today] + workdays_back(today, 3, wd)
    visitor = not (is_member(actor) or privileged(actor) or is_hr(actor))
    out = {
        "today": today, "date": date, "dateLabel": fmt_id(date), "now": hhmm_now(), "isWorkday": is_workday(date, wd),
        "settings": svc.public_settings(s),
        "actor": {"kind": actor["kind"], "id": actor.get("id"), "name": actor.get("name"), "role": actor.get("role")},
        "team": [] if visitor else ([{"id": m["id"], "name": m["name"], "role": m["role"], "active": m.get("active", True), "mustReport": m.get("mustReport", True), "kind": logic.role_kind(m["role"])} for m in team] if is_hr(actor) else [svc.public_member(m) for m in team]),
        "status": (lambda st: {**st, "filledMembers": [], "missingMembers": [], "onLeave": []} if visitor else st)(logic.status_summary(team, reps_today, leaves, today)),
        "statusForDate": logic.status_summary(team, reps_date, leaves, date) if date != today else None,
        "reports": [] if (visitor or is_hr(actor)) else reps_date,
        "blockersOpen": [b for b in blockers if b["status"] == "open"] if is_member(actor) or privileged(actor) else [],
        "blockersDone": [b for b in blockers if b["status"] == "done" and (b.get("resolvedAt") or "")[:10] >= add_days(today, -14)] if privileged(actor) or is_member(actor) else [],
        "leaves": leaves if privileged(actor) else [l for l in leaves if l["memberId"] == actor.get("id")],
        "grid": {"days": [], "rows": []} if (visitor or is_hr(actor)) else logic.grid7(team, reps_window, leaves, s, date, today),
        "ranking": [] if (visitor or is_hr(actor)) else rk, "trends": logic.trends(team, all_reps, date, 8),
        "quickDates": [{"date": d, "label": "Hari ini" if d == today else f"H-{i}", "sub": fmt_id(d, short=True)} for i, d in enumerate(quick)],
        "nextCode": None,
        "changelog": for_kind(actor["kind"]) if actor["kind"] != "anon" else [],
        "changelogSeen": int(actor.get("changelogSeen") or 0) if is_member(actor) else LATEST,
        "announcements": [a for a in (s.get("announcements") or []) if a.get("active", True)],
        "announceSeenAt": actor.get("announceSeenAt") or "" if is_member(actor) else now_iso(),
        "pushCounts": await push.counts() if (privileged(actor) or is_member(actor)) else {},
        "leaveRequests": (await svc.db.find("leave_requests", {"status": "pending"}, sort=[("createdAt", 1)])) if privileged(actor) else ((await svc.db.find("leave_requests", {"memberId": actor["id"]}, sort=[("createdAt", -1)], limit=10)) if is_member(actor) else []),
    }
    if is_member(actor) and actor.get("mustReport", True):
        prefix = ROLE_PREFIX.get(actor["role"], "LN")
        mine_today = next((r for r in reps_today if r["memberId"] == actor["id"]), None)
        out["nextCode"] = mine_today["code"] if mine_today else (await svc.next_code(prefix))[0]
        out["myKpis"] = logic.kpi_fields_for(actor["role"])
    if privileged(actor):
        out["workload"] = logic.workload(team, all_reps, blockers, leaves, s, date, 8)
        out["attention"] = logic.attention(team, all_reps, leaves, s, today, hhmm_now(), out["pushCounts"])
        out["auditLogs"] = await svc.db.find("audit_logs", None, sort=[("at", -1)], limit=30)
        out["reminderLogs"] = await svc.db.find("reminder_logs", {"date": {"$gte": add_days(today, -7)}}, sort=[("sentAt", -1)], limit=40)
    elif is_member(actor):
        wl = logic.workload(team, all_reps, blockers, leaves, s, date, 8)
        out["workload"] = {"weeks": wl["weeks"], "rows": [r for r in wl["rows"] if r["memberId"] == actor["id"]], "summary": None}
    if is_member(actor) and actor.get("mustReport", True):
        att = logic.attention(team, all_reps, leaves, s, today, hhmm_now(), out["pushCounts"])
        mine_att = next((r for r in att["rows"] if r["memberId"] == actor["id"]), None)
        wdoc = await wla.get(actor["id"])
        wp = wla_params(s)
        out["selfAlert"] = {
            "lowFill": {k: mine_att[k] for k in ("reasons", "missStreak", "pct7", "pct30")} if mine_att and any(("tidak lapor" in x or "hari:" in x) for x in mine_att["reasons"]) else None,
            "wla": {"status": wdoc.get("status") if wdoc["tasks"] else "empty", "tasks": len(wdoc["tasks"]), "deadline": wp.get("deadline", "")},
            "params": att["params"],
        }
    return out


# ------------------------------------------------------------------ reports
@app.post("/api/reports")
async def submit_report(p: dict, actor=Depends(actor_from)):
    require_member(actor)
    doc, edited = await svc.submit(actor, p)
    svc.notify()
    return {"report": doc, "edited": edited}


@app.get("/api/reports")
async def reports_for(date: str, actor=Depends(actor_from)):
    no_hr(actor); today = today_str()
    if date != today and not privileged(actor): raise ApiError("Hanya Leader/Manager yang bisa melihat laporan hari lain", 403)
    if not is_member(actor) and not privileged(actor): raise ApiError("Silakan masuk", 401)
    return {"date": date, "reports": await svc.reports_range(date, date)}


@app.get("/api/reports/mine")
async def my_reports(days: int = 30, actor=Depends(actor_from)):
    require_member(actor)
    today = today_str(); days = max(7, min(365, days))
    start = add_days(today, -(days - 1))
    s = await svc.settings()
    reps = await svc.reports_range(start, today, actor["id"])
    leaves = await svc.db.find("leaves", {"memberId": actor["id"]})
    rk = logic.ranking([actor], reps, leaves, s, today, days, today, hhmm_now())
    lmap = logic.leave_map(leaves)
    leave_days = sum(1 for d in lmap.get(actor["id"], set()) if start <= d <= today)
    totals = {}
    for r in reps:
        for k, v in (r.get("kpi") or {}).items(): totals[k] = totals.get(k, 0) + (v or 0)
    return {"days": days, "reports": list(reversed(reps)), "stats": (rk[0] if rk else None), "leaveDays": leave_days,
            "kpiTotals": [{"key": k, "label": KPI_LABELS.get(k, k), "value": v} for k, v in totals.items()]}


@app.get("/api/members/{member_id}/window")
async def member_window(member_id: str, days: int = 3, actor=Depends(actor_from)):
    no_hr(actor)
    if not privileged(actor) and actor.get("id") != member_id: raise ApiError("Hanya Leader/Manager atau pemilik laporan", 403)
    m = await svc.member(member_id)
    if not m: raise ApiError("Anggota tidak ditemukan", 404)
    s = await svc.settings(); today = today_str(); wd = s.get("workDays", [1, 2, 3, 4, 5])
    days = max(2, min(10, days))
    dates = list(reversed(workdays_back(today, days - 1, wd))) + [today]
    reps = await svc.reports_range(dates[0], today, member_id)
    by = {r["date"]: r for r in reps}
    leaves = await svc.db.find("leaves", {"memberId": member_id})
    lmap = logic.leave_map(leaves)
    win = logic.member_window(m, by, dates)
    for c in win["columns"]:
        c["label"] = fmt_id(c["date"], short=True)
        c["state"] = "report" if c["report"] else ("leave" if logic.on_leave(lmap, member_id, c["date"]) else ("na" if c["date"] < logic.member_start(m) else ("pending" if c["date"] == today else "missed")))
    return {"member": svc.public_member(m), **win}


@app.get("/api/ranking")
async def ranking(days: int = 30, actor=Depends(actor_from)):
    if is_hr(actor): raise ApiError("Akses HR hanya untuk WLA", 403)
    s = await svc.settings(); today = today_str(); days = days if days in (7, 30, 90) else 30
    team = await svc.team(); leaves = await svc.db.find("leaves")
    reps = await svc.reports_range(add_days(today, -(days - 1)), today)
    rk = logic.ranking(team, reps, leaves, s, today, days, today, hhmm_now())
    if not privileged(actor): rk = logic.limit_ranking(rk, actor.get("id"))
    return {"days": days, "ranking": rk, "limited": not privileged(actor), "scoreStartDate": s.get("scoreStartDate", "")}


@app.get("/api/workload")
async def workload(weeks: int = 8, actor=Depends(actor_from)):
    require_priv(actor)
    s = await svc.settings(); today = today_str(); weeks = max(2, min(16, weeks))
    team = await svc.team(); leaves = await svc.db.find("leaves"); blockers = await svc.db.find("blockers")
    reps = await svc.reports_range(add_days(today, -7 * weeks - 7), today)
    return logic.workload(team, reps, blockers, leaves, s, today, weeks)


@app.get("/api/export")
async def export(from_: str = Query(alias="from"), to: str = Query(...), memberId: Optional[str] = None, actor=Depends(actor_from)):
    if not privileged(actor):
        if not is_member(actor): raise ApiError("Silakan masuk", 401)
        memberId = actor["id"]
    parse_date(from_); parse_date(to)
    csv = await svc.export_csv(from_, to, memberId)
    return Response(csv, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="daily-tracker_{from_}_{to}.csv"'})


# ------------------------------------------------------------------ blockers / leaves
@app.post("/api/blockers/{bid}/resolve")
async def resolve(bid: str, p: dict = None, actor=Depends(actor_from)):
    if not is_member(actor) and not privileged(actor): raise ApiError("Silakan masuk", 401)
    b = await svc.resolve_blocker(bid, actor, (p or {}).get("note", ""))
    svc.notify(); return b


@app.post("/api/blockers/{bid}/reopen")
async def reopen(bid: str, actor=Depends(actor_from)):
    b = await svc.resolve_blocker(bid, actor, reopen=True)
    svc.notify(); return b


@app.post("/api/leaves")
async def add_leave(p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    lv = await svc.add_leave(p, actor); svc.notify(); return lv


@app.delete("/api/leaves/{lid}")
async def del_leave(lid: str, actor=Depends(actor_from)):
    require_priv(actor)
    await svc.delete_leave(lid, actor); svc.notify(); return {"ok": True}


# ------------------------------------------------------------------ leave requests
@app.get("/api/leave-requests")
async def leave_requests(actor=Depends(actor_from)):
    if privileged(actor):
        rows = await svc.db.find("leave_requests", None, sort=[("createdAt", -1)], limit=200)
    elif is_member(actor):
        rows = await svc.db.find("leave_requests", {"memberId": actor["id"]}, sort=[("createdAt", -1)], limit=50)
    else: raise ApiError("Silakan masuk", 401)
    return {"requests": rows, "pending": sum(1 for r in rows if r["status"] == "pending")}


@app.post("/api/leave-requests")
async def leave_request_new(p: dict, actor=Depends(actor_from)):
    require_member(actor)
    rq = await svc.request_leave(actor, p)
    team = await svc.team()
    ids = [m["id"] for m in team if m.get("active", True) and m["role"] in set(LEADER_ROLES) | set(MONITOR_ROLES) and m["id"] != actor["id"]]
    await push.send(ids, f"Pengajuan {rq['type'].lower()}: {actor['name']}", f"{fmt_id(rq['from'], True)}" + (f" – {fmt_id(rq['to'], True)}" if rq["to"] != rq["from"] else "") + (f" · {rq['note']}" if rq.get("note") else "") + " — ketuk untuk menyetujui.", url="/#sec-panel", tag="leave")
    svc.notify(); return rq


@app.post("/api/leave-requests/{rid}/cancel")
async def leave_request_cancel(rid: str, actor=Depends(actor_from)):
    require_member(actor)
    rq = await svc.cancel_leave_request(rid, actor); svc.notify(); return rq


@app.post("/api/leave-requests/{rid}/decide")
async def leave_request_decide(rid: str, p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    rq = await svc.decide_leave_request(rid, actor, bool(p.get("approve")), p.get("note", ""))
    when = fmt_id(rq["from"], True) + (f" – {fmt_id(rq['to'], True)}" if rq["to"] != rq["from"] else "")
    await push.send([rq["memberId"]], f"{rq['type']} {when} {'disetujui ✅' if rq['status'] == 'approved' else 'ditolak'}", (rq.get("decisionNote") or ("Hari tersebut tidak perlu mengisi laporan." if rq["status"] == "approved" else "Hubungi Leader bila perlu penjelasan.")), url="/#sec-form", tag="leave")
    svc.notify(); return rq


# ------------------------------------------------------------------ panel
@app.put("/api/settings")
async def put_settings(p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    s = await svc.save_settings(p)
    await svc.audit(actor, "Ubah pengaturan", ", ".join(k for k in p.keys() if k != "panelPin") + (" + PIN panel" if p.get("panelPin") else ""))
    svc.notify(); return svc.public_settings(s)


@app.post("/api/members")
async def add_member(p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    m = await svc.add_member(p, actor); svc.notify(); return svc.public_member(m)


@app.put("/api/members/{member_id}")
async def put_member(member_id: str, p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    m = await svc.update_member(member_id, p, actor); svc.notify(); return svc.public_member(m)


@app.post("/api/members/replace-email-domain")
async def replace_email_domain(p: dict, actor=Depends(actor_from)):
    """Bulk: every member email ending with @{from} becomes @{to} (e.g. after a company domain change)."""
    require_priv(actor)
    old = str(p.get("from") or "").strip().lower().lstrip("@"); new = str(p.get("to") or "").strip().lower().lstrip("@")
    import re as _re
    if not _re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", old) or not _re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", new): raise ApiError("Domain tidak valid")
    if old == new: raise ApiError("Domain lama dan baru sama")
    changed = []
    for m in await svc.team():
        em = (m.get("email") or "").lower()
        if em.endswith("@" + old):
            await svc.db.update("members", {"id": m["id"]}, {"email": em[: -len(old)] + new})
            changed.append(m["name"])
    await svc.audit(actor, "Ganti domain email", f"@{old} → @{new}: {len(changed)} anggota" + (f" ({', '.join(changed[:8])}{'…' if len(changed) > 8 else ''})" if changed else ""))
    svc.notify(); return {"changed": len(changed), "names": changed}


@app.post("/api/jobs/{slot}/run")
async def run_job(slot: str, actor=Depends(actor_from)):
    require_priv(actor)
    fn = {"pre": jobs.pre_reminders, "daily": jobs.daily_recap, "morning": jobs.morning_reminders, "weekly": jobs.weekly_recap, "alert": jobs.attention_alert}.get(slot)
    if slot == "backup":
        path = await svc.backup("manual"); return {"ok": True, "file": os.path.basename(path)}
    if not fn: raise ApiError("Job tidak dikenal", 404)
    r = await fn(manual=True); await svc.audit(actor, f"Jalankan job {slot}", json.dumps(r)); return {"ok": True, **r}


@app.post("/api/reset-scoring")
async def reset_scoring(p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    r = await svc.reset_scoring(p, actor); svc.notify(); return r


@app.get("/api/backup")
async def download_backup(actor=Depends(actor_from)):
    require_priv(actor)
    data = await svc.dump()
    return Response(json.dumps(data, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="backup_{today_str()}.json"'})


@app.get("/api/backups")
async def list_backups(actor=Depends(actor_from)):
    require_priv(actor)
    d = os.path.join(ENV["DATA_DIR"], "backups")
    files = sorted(os.listdir(d)) if os.path.isdir(d) else []
    return {"files": files[-ENV["BACKUP_KEEP"]:]}


@app.post("/api/import")
async def import_backup(p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    data = p.get("data") or p
    counts = await svc.import_backup(data, actor, replace=bool(p.get("replace")))
    svc.notify(); return counts


@app.post("/api/sample-data")
async def sample_data(actor=Depends(actor_from)):
    require_priv(actor)
    from .sample import seed
    r = await seed(svc); svc.notify(); return r


# ------------------------------------------------------------------ push notifications
@app.get("/api/push/vapid")
async def push_vapid():
    k = await vapid_keys(svc); return {"publicKey": k["public"]}


@app.post("/api/push/subscribe")
async def push_subscribe(p: dict, request: Request, actor=Depends(actor_from)):
    require_member(actor)
    try: doc = await push.subscribe(actor, p.get("subscription"), request.headers.get("user-agent", ""))
    except ValueError as e: raise ApiError(str(e))
    return {"ok": True, "id": doc["id"]}


@app.delete("/api/push/subscribe")
async def push_unsubscribe(p: dict = None, actor=Depends(actor_from)):
    require_member(actor)
    n = await push.unsubscribe(actor, (p or {}).get("endpoint")); return {"ok": True, "removed": n}


@app.post("/api/push/test")
async def push_test(actor=Depends(actor_from)):
    require_member(actor)
    n = await push.send([actor["id"]], "Pengingat aktif ✅", "Notifikasi Daily Tracker akan muncul seperti ini.", url="/", tag="test")
    if not n: raise ApiError("Belum ada perangkat yang mengaktifkan pengingat (atau pengiriman gagal)")
    return {"ok": True, "sent": n}


@app.get("/api/push/status")
async def push_status(actor=Depends(actor_from)):
    require_priv(actor)
    return {"counts": await push.counts()}


@app.get("/api/texts")
async def wa_texts(actor=Depends(actor_from)):
    require_priv(actor)
    return await jobs.texts()


# ------------------------------------------------------------------ WLA (HR workload analysis)
@app.get("/api/wla/me")
async def wla_me(actor=Depends(actor_from)):
    require_member(actor)
    s = await svc.settings(); doc = await wla.get(actor["id"])
    return {**doc, "periods": PERIODS, "params": wla_params(s), "fte": wla_fte(doc["tasks"], wla_params(s)), "incomplete": incomplete_rows(doc["tasks"])}


@app.get("/api/wla/suggest")
async def wla_suggest(days: int = 30, memberId: Optional[str] = None, actor=Depends(actor_from)):
    mid = memberId if (memberId and privileged(actor)) else actor.get("id")
    if not mid: raise ApiError("Silakan masuk", 401)
    return await wla.suggest(mid, max(7, min(90, days)))


@app.put("/api/wla/me")
async def wla_save_me(p: dict, actor=Depends(actor_from)):
    require_member(actor)
    status = p.get("status")
    if status not in (None, "draft", "submitted"): raise ApiError("Status tidak dikenal")
    doc = await wla.save(actor["id"], p.get("tasks"), actor, status)
    s = await svc.settings(); svc.notify()
    return {**doc, "fte": wla_fte(doc["tasks"], wla_params(s)), "incomplete": incomplete_rows(doc["tasks"])}


@app.get("/api/wla/summary")
async def wla_summary(actor=Depends(actor_from)):
    if not wla_reader(actor): raise ApiError("Hanya Leader/Manager atau HR", 403)
    return await wla.summary(await svc.team(), await svc.settings())


@app.put("/api/wla/params")
async def wla_set_params(p: dict, actor=Depends(actor_from)):
    """Parameter rumus FTE — boleh diubah Leader/Manager/panel dan HR."""
    if not wla_reader(actor): raise ApiError("Hanya Leader/Manager atau HR", 403)
    allowed = {k: p[k] for k in ("daysPerYear", "minutesPerDay", "allowancePct", "thUnder", "thOver", "deadline", "periodDays", "department", "category") if k in p}
    if not allowed: raise ApiError("Tidak ada parameter yang diubah")
    for k in ("daysPerYear", "minutesPerDay"):
        if k in allowed and not (1 <= float(allowed[k]) <= 1000): raise ApiError(f"{k} di luar batas")
    if "allowancePct" in allowed and not (0 <= float(allowed["allowancePct"]) <= 60): raise ApiError("Allowance 0–60%")
    if "thUnder" in allowed or "thOver" in allowed:
        cur = wla_params(await svc.settings()); u = float(allowed.get("thUnder", cur["thUnder"])); o = float(allowed.get("thOver", cur["thOver"]))
        if not (0 < u < o <= 5): raise ApiError("Batas harus 0 < underload < overload ≤ 5")
    if "periodDays" in allowed:
        pdm = allowed["periodDays"]
        if not isinstance(pdm, dict) or any(k not in PERIODS or not (0.5 <= float(v) <= 400) for k, v in pdm.items()): raise ApiError("Hari per periode tidak valid")
    s = await svc.save_settings({"wla": allowed})
    await svc.audit(actor, "Ubah parameter WLA", ", ".join(f"{k}={v}" for k, v in allowed.items()))
    svc.notify(); return wla_params(s)


@app.get("/api/wla/members/{member_id}")
async def wla_member(member_id: str, actor=Depends(actor_from)):
    if not wla_reader(actor) and actor.get("id") != member_id: raise ApiError("Hanya Leader/Manager atau HR", 403)
    s = await svc.settings(); doc = await wla.get(member_id)
    return {**doc, "periods": PERIODS, "params": wla_params(s), "fte": wla_fte(doc["tasks"], wla_params(s)), "incomplete": incomplete_rows(doc["tasks"])}


@app.put("/api/wla/members/{member_id}")
async def wla_save_member(member_id: str, p: dict, actor=Depends(actor_from)):
    require_priv(actor)
    status = p.get("status")
    if status not in (None, "draft", "submitted", "reviewed"): raise ApiError("Status tidak dikenal")
    doc = await wla.save(member_id, p.get("tasks"), actor, status)
    await svc.audit(actor, "Ubah WLA", f"{member_id} · {len(doc['tasks'])} aktivitas · {doc['status']}")
    svc.notify(); return {**doc, "incomplete": incomplete_rows(doc["tasks"])}


@app.get("/api/wla/export")
async def wla_export(memberId: Optional[str] = None, actor=Depends(actor_from)):
    if memberId and not wla_reader(actor) and actor.get("id") != memberId: raise ApiError("Hanya Leader/Manager atau HR", 403)
    s = await svc.settings()
    if is_hr(actor): await svc.audit(actor, "HR unduh WLA", memberId or "semua")
    if memberId or not wla_reader(actor):
        if not memberId and not is_member(actor): raise ApiError("Silakan masuk", 401)
        name, data = await wla.export_member(memberId or actor["id"], s)
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}"'})
    name, data = await wla.export_all(await svc.team(), s)
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ Report Direksi (menu standar crkgroup.app)
# Tidak ada rumus baru: kepatuhan lapor dari logic.ranking() (dipakai menu Peringkat), daftar perlu perhatian dari logic.attention()
# (dipakai panel Leader). Endpoint publik memakai env REPORT_HUB_API_KEY; tanpa env ini endpoint tertutup.
DK_FIELDS = ("highlights", "issues", "decisions")


def dk_month(m):
    m = m or today_str()[:7]
    if not (len(m) == 7 and m[4] == "-" and m[:4].isdigit() and m[5:].isdigit() and 2020 <= int(m[:4]) <= 2100 and 1 <= int(m[5:]) <= 12):
        raise ApiError("Format bulan harus YYYY-MM", 422)
    return m


async def dk_build(m, detail=False):
    import calendar
    today = today_str()
    y, mo = int(m[:4]), int(m[5:])
    first, last = f"{m}-01", f"{m}-{calendar.monthrange(y, mo)[1]:02d}"
    is_current = m == today[:7]
    end = min(last, today) if is_current else last
    plast = add_days(first, -1); pfirst = plast[:8] + "01"
    s = await svc.settings(); team = await svc.team(); leaves = await svc.db.find("leaves")

    async def agg(a, b):
        if a > today:
            return None, [], []
        reps = await svc.reports_range(a, b)
        rows = logic.ranking(team, reps, leaves, s, b, int(b[8:]) - int(a[8:]) + 1, today, hhmm_now())
        due, filled = sum(r["due"] for r in rows), sum(r["filled"] for r in rows)
        ot = [r["onTimePct"] for r in rows if r["due"]]
        return ({"due": due, "filled": filled, "pct": round(100 * filled / due, 1) if due else None, "missed": due - filled,
                 "onTime": round(sum(ot) / len(ot), 1) if ot else None, "members": sum(1 for r in rows if r["due"]),
                 "delayBlocked": sum(r["delayBlocked"] for r in rows)}, rows, reps)

    cur, rows, reps = await agg(first, end)
    prev, _, _ = await agg(pfirst, plast)
    cur = cur or {}; prev = prev or {}

    def M(k, label, unit, better, value, prv=None, agg_="avg", partial=False, note=None):
        return {"key": k, "label": label, "unit": unit, "agg": agg_, "better": better, "value": value, "prev": prv, "target": None,
                "partial": bool(partial and is_current), "note": note}

    att, need, open_blockers = [], None, None
    if is_current:
        reps30 = await svc.reports_range(add_days(today, -29), today)
        arows = logic.attention(team, reps30, leaves, s, today, hhmm_now())["rows"]
        need = len(arows)
        for r in arows[:12]:
            att.append({"level": "bad" if r["missStreak"] >= 5 else "warn", "title": f"{r['name']} ({r['role']})", "detail": "; ".join(r["reasons"]) + "."})
        open_blockers = sum(1 for b in await svc.db.find("blockers") if b.get("status") == "open")
    metrics = [
        M("reportPct", "Kepatuhan lapor harian", "%", "up", cur.get("pct"), prev.get("pct"), note="Laporan terisi dibanding hari wajib lapor seluruh tim"),
        M("onTimePct", "Lapor tepat waktu", "%", "up", cur.get("onTime"), prev.get("onTime"), note="Rata-rata per anggota"),
        M("reportsFilled", "Laporan harian terisi", "laporan", "up", cur.get("filled"), prev.get("filled"), "sum", True),
        M("reportsMissed", "Hari tidak lapor", "hari", "down", cur.get("missed"), prev.get("missed"), "sum", True),
        M("delayBlocked", "Laporan berstatus delay / blocked", "laporan", "down", cur.get("delayBlocked"), prev.get("delayBlocked"), "sum", True),
        M("members", "Anggota wajib lapor", "orang", "none", cur.get("members"), prev.get("members"), "last"),
        M("needAttention", "Anggota perlu perhatian", "orang", "down", need, None, "last"),
        M("openBlockers", "Blocker terbuka", "blocker", "down", open_blockers, None, "last"),
    ]
    n = await svc.db.find_one("direksi_notes", {"month": m}) or {}
    out = {"app": "dailytracker", "month": m, "prevMonth": pfirst[:7], "isCurrent": is_current, "today": today,
           "period": {"from": first, "to": end, "running": is_current}, "prev": {"from": pfirst, "to": plast}, "metrics": metrics, "attention": att,
           "needCount": need, "notes": {**{f: n.get(f, "") for f in DK_FIELDS}, "updatedAt": n.get("updatedAt"), "updatedBy": n.get("updatedBy")}}
    if detail:      # rincian per anggota hanya untuk halaman di dalam app, tidak ikut endpoint publik
        per_day = {}
        for r in reps:
            per_day[r["date"]] = per_day.get(r["date"], 0) + 1
        days, d = [], first
        while d <= end:
            days.append({"date": d, "reports": per_day.get(d, 0)}); d = add_days(d, 1)
        roles = {}
        for r in rows:
            if not r["due"]: continue
            g = roles.setdefault(r["role"], {"role": r["role"], "members": 0, "due": 0, "filled": 0})
            g["members"] += 1; g["due"] += r["due"]; g["filled"] += r["filled"]
        for g in roles.values():
            g["pct"] = round(100 * g["filled"] / g["due"], 1)
        out["days"] = days
        out["members"] = sorted([{k: r[k] for k in ("name", "role", "due", "filled", "pct", "onTimePct", "missed", "streak")} for r in rows if r["due"]],
                                key=lambda r: (r["pct"], r["name"].lower()))
        out["roles"] = sorted(roles.values(), key=lambda g: (g["pct"], g["role"]))
    return out


def dk_access(a):
    if a.get("kind") not in ("manager", "panel"): raise ApiError("Report Direksi hanya untuk Manager atau PIN panel", 403)


@app.get("/api/direksi/report")
async def direksi_report(month: str = "", actor=Depends(actor_from)):
    dk_access(actor)
    return {**await dk_build(dk_month(month), True), "canEdit": True}


@app.put("/api/direksi/notes")
async def direksi_notes(request: Request, month: str = "", actor=Depends(actor_from)):
    dk_access(actor)
    m = dk_month(month)
    b = await request.json()
    old = await svc.db.find_one("direksi_notes", {"month": m}) or {}
    data = {}
    for f in DK_FIELDS:
        v = b.get(f, old.get(f, "")) if isinstance(b, dict) else None
        if not isinstance(v, str) or len(v) > 4000: raise ApiError("Catatan maksimal 4.000 karakter per kolom", 422)
        data[f] = v.strip()
    doc = {"month": m, **data, "updatedAt": now_iso(), "updatedBy": actor.get("name") or "Panel"}
    if old: await svc.db.update("direksi_notes", {"month": m}, doc)
    else: await svc.db.insert("direksi_notes", {"id": "dkn-" + m, **doc})
    return {k: doc[k] for k in (*DK_FIELDS, "updatedAt", "updatedBy")}


@app.get("/api/public-metrics/direksi")
async def public_direksi(month: str = "", to: str = "", x_api_key: str = Header("")):
    """Bentuk standar semua app crkgroup.app untuk report.crkgroup.app; tanpa rincian per anggota selain daftar perlu perhatian."""
    import hmac
    key = os.getenv("REPORT_HUB_API_KEY", "")
    if not key or not x_api_key or not hmac.compare_digest(x_api_key, key):
        raise ApiError("API key tidak valid", 401)
    r = await dk_build(dk_month(month or to[:7]))
    return {"app": "dailytracker", "granularity": "month", "period": r["period"], "prev": r["prev"], "metrics": r["metrics"],
            "attention": r["attention"], "notes": r["notes"], "asOf": now_iso()}


# ------------------------------------------------------------------ realtime (SSE)
@app.get("/api/events")
async def events(request: Request):
    q = asyncio.Queue(maxsize=20); svc.listeners.add(q)

    async def gen():
        try:
            yield "retry: 5000\nevent: hello\ndata: ok\n\n"
            while True:
                if await request.is_disconnected(): break
                try:
                    kind = await asyncio.wait_for(q.get(), timeout=25)
                    yield f"event: {kind}\ndata: {now_iso()}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            svc.listeners.discard(q)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ static
if os.path.isdir(FRONTEND):
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

    import time as _time
    ASSET_V = os.getenv("RAILWAY_GIT_COMMIT_SHA", "")[:8] or str(int(_time.time()))

    @app.get("/")
    async def index():
        with open(os.path.join(FRONTEND, "index.html"), encoding="utf-8") as f:
            html_doc = f.read().replace("?v=1", "?v=" + ASSET_V)
        return Response(html_doc, media_type="text/html", headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    async def sw():
        with open(os.path.join(FRONTEND, "sw.js"), encoding="utf-8") as f:
            js = f.read().replace("__V__", ASSET_V)
        return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    @app.get("/manifest.webmanifest")
    async def manifest():
        return FileResponse(os.path.join(FRONTEND, "manifest.webmanifest"), media_type="application/manifest+json")
