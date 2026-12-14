"""Pure business logic (no I/O): discipline ranking, trends, workload, leave map, plan matching."""
from collections import defaultdict
from statistics import median
from .config import ROLE_KPIS, KPI_LABELS, MONITOR_ROLES, LEADER_ROLES
from .util import (add_days, parse_date, fmt_date, is_workday, iso_week_key, week_monday, to_wib_hhmm,
                   minutes, split_items, tokens_overlap, dow)


def role_kind(role):
    if role in MONITOR_ROLES: return "manager"
    if role in LEADER_ROLES: return "leader"
    return "member"


def reporters(team):
    return [m for m in team if m.get("active", True) and m.get("mustReport", True)]


def leave_map(leaves):
    """memberId -> set of dates on leave."""
    out = defaultdict(set)
    for lv in leaves:
        d, end = lv["from"], lv["to"]
        for _ in range(0, 120):
            out[lv["memberId"]].add(d)
            if d >= end: break
            d = add_days(d, 1)
    return out


def on_leave(lmap, member_id, date):
    return date in lmap.get(member_id, set())


def member_start(m, skip_join_day=False):
    """first due date for a member = startDate set by Leader when added (counted as is), else createdAt (WIB date),
    +1 day when the registration day is excluded."""
    if m.get("startDate"): return str(m["startDate"])[:10]
    c = str(m.get("createdAt") or "")[:10]
    if len(c) != 10: return "2000-01-01"
    return add_days(c, 1) if skip_join_day else c


def due_days(m, start, end, work_days, lmap, today, now_hhmm, deadline, score_start="", skip_join_day=False):
    first = max(start, member_start(m, skip_join_day), score_start or "")
    days, d = [], first
    while d <= end:
        if is_workday(d, work_days) and not on_leave(lmap, m["id"], d):
            if d == today:
                days.append(d)  # caller decides whether today counts
            elif d < today:
                days.append(d)
        d = add_days(d, 1)
    return days


def ranking(team, reports, leaves, settings, end_date, days, today, now_hhmm):
    """Discipline ranking for the N-day window ending at end_date.
    Fairness (settings.fair): recent days weigh more (recentBoost within recentDays), the registration day is skipped,
    the score is shrunk toward the team average with pseudo-count k that fades to 0 over fadeDays rated days
    (score = (wFilled + k'·avg) / (wDue + k'), k' = k·(1 − due/fadeDays)), so a long perfect record stays 100,
    and members with fewer than minDays rated days are listed separately as newcomers (rank = None)."""
    work_days = settings.get("workDays", [1, 2, 3, 4, 5])
    deadline = settings.get("deadline", "21:00")
    score_start = settings.get("scoreStartDate") or ""
    fair = dict({"k": 10, "minDays": 10, "recentBoost": 1.5, "recentDays": 7, "skipJoinDay": True}, **(settings.get("fair") or {}))
    k = float(fair["k"]); min_days = int(fair["minDays"]); boost = float(fair["recentBoost"]); recent_from = add_days(end_date, -(int(fair["recentDays"]) - 1))
    lmap = leave_map(leaves)
    start = add_days(end_date, -(days - 1))
    by_member = defaultdict(dict)
    for r in reports:
        if start <= r["date"] <= end_date and r["date"] >= score_start:
            by_member[r["memberId"]][r["date"]] = r
    rows = []
    dl = minutes(deadline) or 21 * 60
    w_of = lambda d: boost if d >= recent_from else 1.0
    for m in reporters(team):
        dd = due_days(m, start, end_date, work_days, lmap, today, now_hhmm, deadline, score_start, bool(fair.get("skipJoinDay", True)))
        mine = by_member.get(m["id"], {})
        if today in dd and today not in mine and (minutes(now_hhmm) or 0) < dl:
            dd = [d for d in dd if d != today]
        filled = [d for d in dd if d in mine]
        ontime = 0; times = []
        for d in filled:
            tm = minutes(to_wib_hhmm(mine[d].get("submittedAt")))
            if tm is not None:
                times.append(tm)
                if tm <= dl: ontime += 1
        streak = 0
        for d in reversed(dd):
            if d in mine: streak += 1
            else: break
        due_n = len(dd)
        w_due = sum(w_of(d) for d in dd); w_filled = sum(w_of(d) for d in filled)
        pct = round(100 * len(filled) / due_n) if due_n else 0
        on_pct = round(100 * ontime / len(filled)) if filled else 0
        avg = round(sum(times) / len(times)) if times else None
        rows.append({
            "memberId": m["id"], "name": m["name"], "role": m["role"], "due": due_n, "filled": len(filled),
            "pct": pct, "wDue": w_due, "wFilled": w_filled, "onTimePct": on_pct, "streak": streak, "missed": due_n - len(filled),
            "avgTime": f"{avg // 60:02d}:{avg % 60:02d}" if avg is not None else "", "avgMin": avg,
            "delayBlocked": sum(1 for d in filled if mine[d].get("status") in ("delay", "blocked")),
            "isNew": due_n < min_days,
        })
    full = [r for r in rows if not r["isNew"] and r["wDue"] > 0]
    base = full or [r for r in rows if r["wDue"] > 0]
    team_avg = (sum(r["wFilled"] for r in base) / sum(r["wDue"] for r in base)) if base else 0.85
    fade = int(fair.get("fadeDays", 30))   # shrinkage fades out linearly; after fadeDays the score is the member's own weighted %
    for r in rows:
        kk = k * max(0.0, 1 - r["due"] / fade) if fade else k
        r["score"] = round(100 * (r["wFilled"] + kk * team_avg) / (r["wDue"] + kk)) if (r["wDue"] + kk) > 0 else 0
        r["teamAvg"] = round(100 * team_avg)
        del r["wDue"]; del r["wFilled"]
    key = lambda r: (-r["score"], -r["pct"], -r["onTimePct"], -r["streak"], r["avgMin"] if r["avgMin"] is not None else 9999, r["name"].lower())
    rows.sort(key=lambda r: (r["isNew"], ) + key(r))
    n = 0
    for r in rows:
        if r["isNew"]: r["rank"] = None
        else: n += 1; r["rank"] = n
    return rows


def limit_ranking(rows, member_id):
    ranked = [r for r in rows if not r["isNew"]]
    top = ranked[:3]
    own = [r for r in rows if r["memberId"] == member_id and r not in top]
    return top + own


def trends(team, reports, end_date, weeks=8):
    """function -> kpi key -> {week: sum}; weeks list newest last."""
    monday = week_monday(end_date)
    week_keys = []
    d = monday
    for _ in range(weeks):
        week_keys.append(iso_week_key(d)); d = add_days(d, -7)
    week_keys.reverse()
    first = add_days(monday, -7 * (weeks - 1))
    roles_present = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    counts = defaultdict(lambda: defaultdict(lambda: {"reports": 0, "delay": 0}))
    for r in reports:
        if r["date"] < first or r["date"] > end_date: continue
        wk = iso_week_key(r["date"]); role = r.get("role") or "Lainnya"
        counts[role][wk]["reports"] += 1
        if r.get("status") in ("delay", "blocked"): counts[role][wk]["delay"] += 1
        for k, v in (r.get("kpi") or {}).items():
            if isinstance(v, (int, float)): roles_present[role][k][wk] += int(v)
    out = []
    for role in sorted(set(list(roles_present.keys()) + list(counts.keys()))):
        kpis = []
        keys = [k for k, _ in ROLE_KPIS.get(role, [])]
        for k in roles_present[role]:
            if k not in keys: keys.append(k)
        for k in keys:
            series = [roles_present[role][k].get(w, 0) for w in week_keys]
            if any(series):
                kpis.append({"key": k, "label": KPI_LABELS.get(k, k), "values": series})
        rep = [counts[role][w]["reports"] for w in week_keys]
        if any(rep):
            out.append({"role": role, "reports": rep, "delay": [counts[role][w]["delay"] for w in week_keys], "kpis": kpis})
    return {"weeks": week_keys, "rows": out}


def status_summary(team, reports_today, leaves, today):
    lmap = leave_map(leaves)
    reps = [m for m in reporters(team) if not on_leave(lmap, m["id"], today)]
    filled_ids = {r["memberId"] for r in reports_today}
    filled = [m for m in reps if m["id"] in filled_ids]
    missing = [m for m in reps if m["id"] not in filled_ids]
    on_leave_list = [m for m in reporters(team) if on_leave(lmap, m["id"], today)]
    delayed = [r for r in reports_today if r.get("status") in ("delay", "blocked")]
    return {
        "total": len(reps), "filled": len(filled), "missing": len(missing),
        "ontrack": sum(1 for r in reports_today if r.get("status") == "ontrack"),
        "delayBlocked": len(delayed),
        "filledMembers": [{"id": m["id"], "name": m["name"]} for m in filled],
        "missingMembers": [{"id": m["id"], "name": m["name"], "email": m.get("email", "")} for m in missing],
        "onLeave": [{"id": m["id"], "name": m["name"]} for m in on_leave_list],
    }


def grid7(team, reports, leaves, settings, end_date, today):
    work_days = settings.get("workDays", [1, 2, 3, 4, 5])
    lmap = leave_map(leaves)
    days = [add_days(end_date, -i) for i in range(6, -1, -1)]
    have = {(r["memberId"], r["date"]) for r in reports}
    rows = []
    for m in reporters(team):
        cells, due, filled = [], 0, 0
        for d in days:
            if d > today: cells.append("future"); continue
            if on_leave(lmap, m["id"], d): cells.append("leave"); continue
            if not is_workday(d, work_days): cells.append("off"); continue
            if d < member_start(m, bool((settings.get("fair") or {}).get("skipJoinDay", True))): cells.append("na"); continue
            due += 1
            if (m["id"], d) in have: cells.append("filled"); filled += 1
            elif d == today: cells.append("pending")
            else: cells.append("missed")
        rows.append({"memberId": m["id"], "name": m["name"], "cells": cells, "due": due, "filled": filled})
    return {"days": days, "rows": rows}


def plan_match(prev_tomorrow, next_activity):
    """For each planned line, whether it reappears in the next report's activity."""
    plans = split_items(prev_tomorrow)
    acts = split_items(next_activity)
    out = []
    for p in plans:
        ok = any(tokens_overlap(p, a) >= 0.8 for a in acts)
        out.append({"text": p, "done": ok})
    return out


def member_window(member, reports_by_date, dates):
    """dates: list oldest→newest (workdays). returns per-day report + plan check vs next day."""
    cols = []
    for i, d in enumerate(dates):
        r = reports_by_date.get(d)
        col = {"date": d, "report": r, "plan": []}
        if r and i + 1 < len(dates):
            nxt = reports_by_date.get(dates[i + 1])
            if nxt:
                col["plan"] = plan_match(r.get("tomorrow", ""), nxt.get("activity", ""))
        cols.append(col)
    done = sum(1 for c in cols for p in c["plan"] if p["done"])
    total = sum(len(c["plan"]) for c in cols)
    return {"columns": cols, "planDone": done, "planTotal": total}


# ------------------------------------------------------------------ workload
CAP_BASE = {"longgar": 15, "pas": 40, "padat": 65, "overload": 90}
NEUTRAL_BASE = 40


def workload(team, reports, blockers, leaves, settings, end_date, weeks=8):
    """Weekly workload score 0-100 per member for the last N ISO weeks.
    base = perceived capacity (longgar 15 / pas 40 / padat 65 / overload 90; 40 when never filled → "estimasi"),
    plus additive signals (max points from settings.workload): hours over 8, delay/blocked share, late submits,
    activity lines above function median, plans carried over; +10 per open blocker older than 3 days (max 20)."""
    w = settings.get("workload") or {}
    pts = {k: w.get(k, dflt) for k, dflt in (("hours", 15), ("delay", 10), ("late", 8), ("relItems", 10), ("carryover", 5))}
    th = (w.get("thLonggar", 40), w.get("thSeimbang", 60), w.get("thPadat", 80))
    late_min = minutes(settings.get("lateHour") or "20:00") or 20 * 60
    work_days = settings.get("workDays", [1, 2, 3, 4, 5])
    lmap = leave_map(leaves)
    monday = week_monday(end_date)
    week_keys = []
    d = monday
    for _ in range(weeks):
        week_keys.append(iso_week_key(d)); d = add_days(d, -7)
    week_keys.reverse()
    first = add_days(monday, -7 * (weeks - 1))
    by = defaultdict(lambda: defaultdict(list))   # member -> week -> reports
    for r in reports:
        if first <= r["date"] <= end_date and is_workday(r["date"], work_days) and not on_leave(lmap, r["memberId"], r["date"]):
            by[r["memberId"]][iso_week_key(r["date"])].append(r)
    role_lines = defaultdict(lambda: defaultdict(list))
    for mid, wk in by.items():
        role = next((m["role"] for m in team if m["id"] == mid), None)
        for wkey, rs in wk.items():
            role_lines[role][wkey].append(sum(len(split_items(r.get("activity"))) for r in rs) / len(rs))
    open_blockers = defaultdict(int)
    for b in blockers:
        if b.get("status") == "open" and (parse_date(end_date) - parse_date(b["openedDate"])).days > 3:
            open_blockers[b["memberId"]] += 1

    def label(score):
        if score is None: return ""
        if score < th[0]: return "Longgar"
        if score <= th[1]: return "Seimbang"
        if score <= th[2]: return "Padat"
        return "Overload"

    rows = []
    for m in reporters(team):
        cells = []
        for wkey in week_keys:
            rs = sorted(by[m["id"]].get(wkey, []), key=lambda r: r["date"])
            if not rs:
                cells.append({"week": wkey, "score": None, "label": "", "n": 0}); continue
            caps = [CAP_BASE[r["capacity"]] for r in rs if r.get("capacity") in CAP_BASE]
            hrs = [float(r["hours"]) for r in rs if isinstance(r.get("hours"), (int, float))]
            sig = {"perceived": round(sum(caps) / len(caps)) if caps else NEUTRAL_BASE}
            sig["hours"] = round(pts["hours"] * max(0, min(1, (sum(hrs) / len(hrs) - 8) / 3))) if hrs else 0
            late = sum(1 for r in rs if (minutes(to_wib_hhmm(r.get("submittedAt"))) or 0) > late_min)
            sig["late"] = round(pts["late"] * late / len(rs))
            sig["delay"] = round(pts["delay"] * sum(1 for r in rs if r.get("status") in ("delay", "blocked")) / len(rs))
            my_lines = sum(len(split_items(r.get("activity"))) for r in rs) / len(rs)
            med = median(role_lines[m["role"]][wkey]) if role_lines[m["role"]].get(wkey) else my_lines
            sig["relItems"] = round(pts["relItems"] * max(0, min(1, (my_lines / med - 1) if med else 0)))
            plans = done = 0
            for i in range(1, len(rs)):
                for p in plan_match(rs[i - 1].get("tomorrow", ""), rs[i].get("activity", "")):
                    plans += 1; done += 1 if p["done"] else 0
            sig["carryover"] = round(pts["carryover"] * (1 - done / plans)) if plans else 0
            penalty = min(20, 10 * open_blockers[m["id"]]) if wkey == week_keys[-1] else 0
            score = max(0, min(100, sum(sig.values()) + penalty))
            cells.append({"week": wkey, "score": score, "label": label(score), "n": len(rs), "estimasi": not caps,
                          "signals": sig, "penalty": penalty, "avgHours": round(sum(hrs) / len(hrs), 1) if hrs else None,
                          "capacityDays": len(caps)})
        over = under = 0
        for c in reversed(cells):
            if c["score"] is None: break
            if c["score"] > th[1]: over += 1
            else: break
        for c in reversed(cells):
            if c["score"] is None: break
            if c["score"] < th[0]: under += 1
            else: break
        rows.append({"memberId": m["id"], "name": m["name"], "role": m["role"], "cells": cells,
                     "overloadStreak": over, "underloadStreak": under,
                     "current": cells[-1]["score"], "currentLabel": cells[-1]["label"]})
    cur = [r["current"] for r in rows if r["current"] is not None]
    prev = [r["cells"][-2]["score"] for r in rows if len(r["cells"]) > 1 and r["cells"][-2]["score"] is not None]
    summary = {
        "teamAvg": round(sum(cur) / len(cur)) if cur else None,
        "teamAvgPrev": round(sum(prev) / len(prev)) if prev else None,
        "counts": {lbl: sum(1 for r in rows if r["currentLabel"] == lbl) for lbl in ("Longgar", "Seimbang", "Padat", "Overload")},
        "attention": [{"memberId": r["memberId"], "name": r["name"], "score": r["current"], "streak": r["overloadStreak"]}
                      for r in rows if r["overloadStreak"] >= 2 or (r["current"] is not None and r["current"] > th[2])],
        "available": [{"memberId": r["memberId"], "name": r["name"], "score": r["current"], "streak": r["underloadStreak"]}
                      for r in rows if r["underloadStreak"] >= 2],
        "thresholds": th, "points": pts,
    }
    return {"weeks": week_keys, "rows": rows, "summary": summary}


def kpi_fields_for(role):
    return [{"key": k, "label": l} for k, l in ROLE_KPIS.get(role, [])]


def attention(team, reports, leaves, settings, today, now_hhmm, push_counts=None):
    """Members needing Leader/Manager attention: low 7-day fill, consecutive misses, inactive (no login/seen), push not enabled."""
    from .util import days_since
    f = dict({"lowPct": 60, "missStreak": 3, "inactiveDays": 5}, **(settings.get("alerts") or {}))
    work_days = settings.get("workDays", [1, 2, 3, 4, 5])
    lmap = leave_map(leaves)
    rk7 = {r["memberId"]: r for r in ranking(team, reports, leaves, settings, today, 7, today, now_hhmm)}
    rk30 = {r["memberId"]: r for r in ranking(team, reports, leaves, settings, today, 30, today, now_hhmm)}
    have = {(r["memberId"], r["date"]) for r in reports}
    last_sub = {}
    for r in reports:
        ts = r.get("editedAt") or r.get("submittedAt") or ""
        if ts > last_sub.get(r["memberId"], ""): last_sub[r["memberId"]] = ts
    skip = bool((settings.get("fair") or {}).get("skipJoinDay", True))
    out = []
    for m in reporters(team):
        if on_leave(lmap, m["id"], today): continue
        reasons = []
        r7 = rk7.get(m["id"]); r30 = rk30.get(m["id"])
        # consecutive missed due days counting back from the last due day (today only if past deadline)
        miss = 0; d = today
        dl = minutes(settings.get("deadline", "21:00")) or 21 * 60
        if (minutes(now_hhmm) or 0) < dl: d = add_days(d, -1)
        start = member_start(m, skip)
        checked = 0
        while checked < 20 and d >= start and d >= (settings.get("scoreStartDate") or ""):
            if is_workday(d, work_days) and not on_leave(lmap, m["id"], d):
                checked += 1
                if (m["id"], d) in have: break
                miss += 1
            d = add_days(d, -1)
        if miss >= f["missStreak"]: reasons.append(f"{miss} hari kerja berturut tidak lapor")
        if r7 and r7["due"] >= 3 and r7["pct"] < f["lowPct"]: reasons.append(f"7 hari: {r7['filled']}/{r7['due']} ({r7['pct']}%)")
        elif r30 and r30["due"] >= 10 and r30["pct"] < f["lowPct"]: reasons.append(f"30 hari: {r30['filled']}/{r30['due']} ({r30['pct']}%)")
        seen_ts = max([t for t in (m.get("lastSeenAt"), m.get("lastLoginAt"), last_sub.get(m["id"])) if t] or [""])
        seen = days_since(seen_ts, today)
        joined = days_since(m.get("createdAt"), today) or 0
        if seen is None:
            if joined >= f["inactiveDays"]: reasons.append("belum pernah membuka app")
        elif seen >= f["inactiveDays"]: reasons.append(f"terakhir aktif {seen} hari lalu")
        if reasons:
            out.append({"memberId": m["id"], "name": m["name"], "role": m["role"], "reasons": reasons, "missStreak": miss,
                        "pct7": r7["pct"] if r7 else None, "pct30": r30["pct"] if r30 else None,
                        "lastSeenAt": seen_ts or None, "lastSeenDays": seen,
                        "push": bool((push_counts or {}).get(m["id"]))})
    out.sort(key=lambda x: (-x["missStreak"], x["pct7"] if x["pct7"] is not None else 101, x["name"]))
    return {"rows": out, "params": f}
