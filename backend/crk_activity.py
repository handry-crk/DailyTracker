"""CRK standar "Yang baru" + "Log aktivitas" untuk semua app crkgroup.app.

Pola sama dengan SEO Article Studio v0.3.1 dan Promo Calculator (12 Des 2026):
- Yang baru: pop-up pembaruan yang belum dibaca setelah masuk (per peran), lonceng + angka, halaman semua pembaruan,
  pengumuman dari Admin (judul, isi, tautan, peran tujuan).
- Log aktivitas: masuk, aktivasi, gagal masuk, keluar, halaman dibuka (orang + halaman yang sama 1x per 30 menit),
  rekap per orang, filter, CSV, retensi ACTIVITY_KEEP_DAYS (bawaan 180 hari). IP hanya untuk Admin.

Modul ini berdiri sendiri: tidak mengubah koleksi lama app. Koleksi baru: crk_activity, crk_announcements, crk_reads.
Satu file yang sama dipakai di semua app (salinan di tiap repo); perbedaan per app ada di glue `crk_setup`.

Pemakaian:
    from .crk_activity import CRKActivity
    crk = CRKActivity(app_name=..., db=lambda: get_db(), user_dep=current_user,
                      ident=lambda u: (u["id"], u["name"], u["role"]), is_admin=..., can_view_log=...,
                      roles={"admin": "Admin", ...}, updates=[...])
    app.include_router(crk.router)
    await crk.record("masuk", user, request)          # di endpoint login
    await crk.record("gagal masuk", None, request, name=nama, detail="PIN salah")
"""
from __future__ import annotations

import csv
import inspect
import io
import os
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response

WIB = timezone(timedelta(hours=7))
NEW_ACCOUNT_SHOWS = 5
VIEW_DEDUP_MINUTES = 30
KINDS = ("masuk", "aktivasi", "gagal masuk", "keluar", "halaman", "pengumuman")
PAGE_RX = re.compile(r"^/[A-Za-z0-9/_:.-]{0,79}$")
LINK_RX = re.compile(r"^/[A-Za-z0-9/_:.?=&#-]{0,119}$")
C_LOG, C_ANN, C_READ = "crk_activity", "crk_announcements", "crk_reads"


def iso(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def wib_str(s: str) -> str:
    return parse_iso(s).astimezone(WIB).strftime("%Y-%m-%d %H:%M")


def device(ua: str | None) -> str:
    ua = ua or ""
    kind = "HP" if re.search(r"Mobi|Android|iPhone|iPad", ua) else "Komputer"
    for name, rx in (("Edge", r"Edg/"), ("Opera", r"OPR/"), ("Samsung Internet", r"SamsungBrowser"),
                     ("Chrome", r"Chrome/|CriOS/"), ("Firefox", r"Firefox/|FxiOS/"), ("Safari", r"Safari/")):
        if re.search(rx, ua):
            return f"{kind} · {name}"
    return kind


def client_ip(req: Request | None) -> str | None:
    if req is None:
        return None
    fwd = req.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (req.client.host if req.client else None)


def _match(doc: dict, flt: dict) -> bool:
    for k, v in flt.items():
        x = doc.get(k)
        if isinstance(v, dict):
            if "$gte" in v and (x is None or x < v["$gte"]):
                return False
            if "$lt" in v and (x is None or x >= v["$lt"]):
                return False
        elif x != v:
            return False
    return True


class _Store:
    """Lapisan tipis di atas motor (async), pymongo (sync), atau memori (lokal/test tanpa Mongo)."""

    def __init__(self, db_getter: Callable[[], Any]):
        self._get = db_getter
        self._mem: dict[str, list[dict]] = {}

    def _col(self, name):
        db = self._get()
        if db is None:
            return None
        try:
            return db[name]
        except Exception:  # noqa: BLE001 - mock DB tanpa akses dict
            return getattr(db, name, None)

    @staticmethod
    async def _r(x):
        return await x if inspect.isawaitable(x) else x

    async def insert(self, name: str, doc: dict) -> None:
        c = self._col(name)
        if c is None:
            self._mem.setdefault(name, []).append(dict(doc))
            return
        await self._r(c.insert_one(dict(doc)))

    async def find(self, name: str, flt: dict, limit: int, sort_desc: str = "at") -> list[dict]:
        c = self._col(name)
        if c is None:
            xs = [d for d in self._mem.get(name, []) if _match(d, flt)]
            xs.sort(key=lambda d: d.get(sort_desc) or "", reverse=True)
            return [dict(d) for d in xs[:limit]]
        cur = c.find(flt).sort(sort_desc, -1)
        if hasattr(cur, "to_list"):
            # motor membungkus to_list sehingga iscoroutinefunction() False; cukup await bila hasilnya awaitable
            return list(await self._r(cur.to_list(limit)))
        return list(cur.limit(limit))

    async def find_one(self, name: str, flt: dict) -> dict | None:
        c = self._col(name)
        if c is None:
            return next((dict(d) for d in self._mem.get(name, []) if _match(d, flt)), None)
        return await self._r(c.find_one(flt))

    async def put(self, name: str, _id: str, fields: dict) -> None:
        c = self._col(name)
        if c is None:
            rows = self._mem.setdefault(name, [])
            for d in rows:
                if d.get("_id") == _id:
                    d.update(fields)
                    return
            rows.append({"_id": _id, **fields})
            return
        await self._r(c.update_one({"_id": _id}, {"$set": fields}, upsert=True))

    async def delete_one(self, name: str, _id: str) -> None:
        c = self._col(name)
        if c is None:
            self._mem[name] = [d for d in self._mem.get(name, []) if d.get("_id") != _id]
            return
        await self._r(c.delete_one({"_id": _id}))

    async def delete_before(self, name: str, cut: str) -> int:
        c = self._col(name)
        if c is None:
            before = len(self._mem.get(name, []))
            self._mem[name] = [d for d in self._mem.get(name, []) if (d.get("at") or "") >= cut]
            return before - len(self._mem[name])
        r = await self._r(c.delete_many({"at": {"$lt": cut}}))
        return getattr(r, "deleted_count", 0) or 0


class CRKActivity:
    def __init__(self, *, app_name: str, db: Callable[[], Any], user_dep: Callable,
                 ident: Callable[[Any], tuple], is_admin: Callable[[Any], bool], can_view_log: Callable[[Any], bool],
                 roles: dict[str, str] | None = None, updates: list[dict] | None = None, mode: str = "full",
                 prefix: str = "/api/crk", page_labels: dict[str, str] | None = None):
        self.app_name = app_name
        self.store = _Store(db)
        self.user_dep = user_dep
        self.ident = ident
        self.is_admin = is_admin
        self.can_view_log = can_view_log
        self.roles = roles or {}
        self.updates = updates or []
        self.mode = mode  # "full" (Yang baru + Log) | "log" (app sudah punya Yang baru sendiri)
        self.page_labels = page_labels or {}
        self.keep_days = int(os.getenv("ACTIVITY_KEEP_DAYS", "180") or 180)
        self._last_prune: datetime | None = None
        self.router = self._build(prefix)

    # ---------- pencatatan ----------
    def _who(self, u) -> tuple[str | None, str | None, str | None]:
        if not u:
            return None, None, None
        uid, name, role = self.ident(u)
        return (str(uid) if uid is not None else None), name, role

    async def record(self, kind: str, user=None, request: Request | None = None, *, name: str | None = None,
                     detail: str = "", page: str | None = None) -> None:
        """kind: masuk | aktivasi | gagal masuk | keluar | halaman | pengumuman. Tidak pernah melempar error."""
        try:
            uid, uname, role = self._who(user)
            at = iso()
            await self.store.insert(C_LOG, {
                "_id": "act-" + secrets.token_hex(8), "at": at, "kind": kind, "user_id": uid,
                "user": uname or (name or "")[:80] or None, "role": role, "page": page, "detail": (detail or "")[:300],
                "device": device(request.headers.get("user-agent")) if request is not None else None,
                "ip": client_ip(request)})
            if uid and kind in ("masuk", "aktivasi"):
                await self.store.put(C_READ, uid, {"last_login_at": at})
            await self._maybe_prune()
        except Exception:  # noqa: BLE001 - log tidak boleh mengganggu login
            import logging
            logging.getLogger("crk_activity").warning("Gagal mencatat aktivitas", exc_info=True)

    def record_sync(self, kind: str, user=None, request: Request | None = None, **kw) -> None:
        """Untuk endpoint `def` (sync) yang berjalan di threadpool."""
        try:
            import anyio.from_thread
            anyio.from_thread.run(lambda: self.record(kind, user, request, **kw))
        except Exception:  # noqa: BLE001
            import asyncio
            import logging
            try:
                asyncio.run(self.record(kind, user, request, **kw))
            except Exception:  # noqa: BLE001
                logging.getLogger("crk_activity").warning("Gagal mencatat aktivitas (sync)", exc_info=True)

    async def _maybe_prune(self) -> None:
        now = datetime.now(UTC)
        if self._last_prune and now - self._last_prune < timedelta(hours=12):
            return
        self._last_prune = now
        await self.prune()

    async def prune(self) -> int:
        return await self.store.delete_before(C_LOG, iso(datetime.now(UTC) - timedelta(days=self.keep_days)))

    # ---------- Yang baru ----------
    def _visible(self, item: dict, role) -> bool:
        roles = item.get("roles")
        return not roles or role in roles

    async def items_for(self, role) -> list[dict]:
        items = [dict(u, kind="Pembaruan") for u in self.updates]
        for a in await self.store.find(C_ANN, {}, 200):
            items.append({"id": a["_id"], "date": parse_iso(a["at"]).astimezone(WIB).date().isoformat(),
                          "title": a["title"], "body": a["body"], "link": a.get("link"), "roles": a.get("roles"),
                          "kind": "Pengumuman", "by": a.get("by"), "at": a["at"]})
        items = [i for i in items if self._visible(i, role)]
        return sorted(items, key=lambda i: (i["date"], i.get("at") or i["id"]), reverse=True)

    async def _reads(self, uid: str, items: list[dict]) -> dict:
        doc = await self.store.find_one(C_READ, {"_id": uid})
        if not doc or "ids" not in doc:
            initial = [i["id"] for i in items[NEW_ACCOUNT_SHOWS:]]
            await self.store.put(C_READ, uid, {"ids": initial})
            doc = {**(doc or {}), "ids": initial}
        return doc

    # ---------- router ----------
    def _build(self, prefix: str) -> APIRouter:
        r = APIRouter(prefix=prefix, tags=["crk-activity"])
        dep = self.user_dep

        def need_log(u):
            if not self.can_view_log(u):
                raise HTTPException(403, "Log aktivitas hanya untuk Admin dan Manager.")

        def need_admin(u):
            if not self.is_admin(u):
                raise HTTPException(403, "Pengumuman hanya bisa dibuat Admin.")

        @r.get("/config")
        async def config(u=Depends(dep)):
            uid, name, role = self._who(u)
            return {"app": self.app_name, "mode": self.mode, "user": {"name": name, "role": role},
                    "role_label": self.roles.get(role, role), "is_admin": bool(self.is_admin(u)),
                    "can_view_log": bool(self.can_view_log(u)), "roles": self.roles, "page_labels": self.page_labels,
                    "kinds": list(KINDS)}

        @r.get("/updates")
        async def updates(u=Depends(dep)):
            uid, _, role = self._who(u)
            items = await self.items_for(role)
            rd = await self._reads(uid, items)
            read = set(rd.get("ids") or [])
            for i in items:
                i["read"] = i["id"] in read
            unread = [i["id"] for i in items if not i["read"]]
            snoozed, last_login = rd.get("snoozed_at"), rd.get("last_login_at")
            popup = bool(unread) and self.mode == "full" and (not snoozed or (last_login and last_login > snoozed))
            return {"items": items, "unread": len(unread), "popup": unread if popup else []}

        @r.post("/updates/read")
        async def mark_read(body: dict = Body(...), u=Depends(dep)):
            uid, _, role = self._who(u)
            ids = [str(x) for x in (body.get("ids") or [])][:300]
            items = await self.items_for(role)
            rd = await self._reads(uid, items)
            merged = list(dict.fromkeys((rd.get("ids") or []) + ids))
            await self.store.put(C_READ, uid, {"ids": merged})
            return {"ok": True}

        @r.post("/updates/snooze")
        async def snooze(u=Depends(dep)):
            uid, _, _ = self._who(u)
            await self.store.put(C_READ, uid, {"snoozed_at": iso()})
            return {"ok": True}

        @r.post("/announcements", status_code=201)
        async def create_ann(request: Request, body: dict = Body(...), u=Depends(dep)):
            need_admin(u)
            title = str(body.get("title") or "").strip()
            text = str(body.get("body") or "").strip()
            link = (str(body.get("link") or "").strip() or None)
            if not 3 <= len(title) <= 120:
                raise HTTPException(422, "Judul 3–120 karakter.")
            if not 3 <= len(text) <= 1500:
                raise HTTPException(422, "Isi pengumuman 3–1.500 karakter.")
            if link and not LINK_RX.match(link):
                raise HTTPException(422, "Tautan harus alamat halaman di app ini, diawali /. Contoh: /pengaturan")
            roles = [x for x in (body.get("roles") or []) if x in self.roles] or None
            _, name, _ = self._who(u)
            doc = {"_id": "ann-" + secrets.token_hex(6), "title": title, "body": text, "link": link, "roles": roles,
                   "by": name, "at": iso()}
            await self.store.insert(C_ANN, doc)
            await self.record("pengumuman", u, request, detail=f"buat: {title}")
            return {"id": doc["_id"]}

        @r.delete("/announcements/{aid}")
        async def delete_ann(aid: str, request: Request, u=Depends(dep)):
            need_admin(u)
            a = await self.store.find_one(C_ANN, {"_id": aid})
            if not a:
                raise HTTPException(404, "Pengumuman tidak ditemukan. Mungkin sudah dihapus; muat ulang halaman.")
            await self.store.delete_one(C_ANN, aid)
            await self.record("pengumuman", u, request, detail=f"hapus: {a['title']}")
            return {"ok": True}

        @r.post("/logout")
        async def logout(request: Request, u=Depends(dep)):
            """Dipanggil widget tepat sebelum tombol Keluar app menghapus sesi."""
            uid, _, _ = self._who(u)
            since = iso(datetime.now(UTC) - timedelta(minutes=1))
            if not await self.store.find(C_LOG, {"kind": "keluar", "user_id": uid, "at": {"$gte": since}}, 1):
                await self.record("keluar", u, request)
            return {"ok": True}

        @r.post("/view")
        async def view(request: Request, body: dict = Body(...), u=Depends(dep)):
            page = str(body.get("page") or "")[:80]
            page = re.sub(r"/(?=[^/]*\d)[A-Za-z0-9_-]{6,}", "/:id", page)  # id panjang → :id
            if not PAGE_RX.match(page):
                raise HTTPException(422, "Alamat halaman tidak dikenal.")
            uid, _, _ = self._who(u)
            since = iso(datetime.now(UTC) - timedelta(minutes=VIEW_DEDUP_MINUTES))
            recent = await self.store.find(C_LOG, {"kind": "halaman", "user_id": uid, "page": page,
                                                   "at": {"$gte": since}}, 1)
            if not recent:
                await self.record("halaman", u, request, page=page)
            return {"ok": True}

        def _flt(kind, user, frm, to) -> dict:
            f: dict = {}
            if kind:
                f["kind"] = kind
            if user:
                f["user"] = user
            rng = {}
            try:
                if frm:
                    rng["$gte"] = iso(datetime.fromisoformat(frm[:10]).replace(tzinfo=WIB))
                if to:
                    rng["$lt"] = iso(datetime.fromisoformat(to[:10]).replace(tzinfo=WIB) + timedelta(days=1))
            except ValueError as e:
                raise HTTPException(422, "Format tanggal harus YYYY-MM-DD.") from e
            if frm and to and rng["$gte"] >= rng["$lt"]:
                raise HTTPException(422, "Tanggal awal harus sebelum tanggal akhir.")
            if rng:
                f["at"] = rng
            return f

        def _row(x: dict, show_ip: bool) -> dict:
            out = {k: x.get(k) for k in ("at", "kind", "user", "role", "page", "detail", "device")}
            out["role_label"] = self.roles.get(out["role"], out["role"])
            out["page_label"] = self.page_labels.get(out["page"] or "", None)
            if show_ip:
                out["ip"] = x.get("ip")
            return out

        @r.get("/activity")
        async def activity(kind: str | None = None, user: str | None = None,
                           frm: str | None = Query(None, alias="from"), to: str | None = None,
                           limit: int = Query(300, ge=1, le=2000), u=Depends(dep)):
            need_log(u)
            xs = await self.store.find(C_LOG, _flt(kind, user, frm, to), limit)
            return [_row(x, bool(self.is_admin(u))) for x in xs]

        @r.get("/activity/summary")
        async def summary(frm: str | None = Query(None, alias="from"), to: str | None = None, u=Depends(dep)):
            need_log(u)
            xs = await self.store.find(C_LOG, _flt(None, None, frm, to), 50000)
            per: dict = {}
            for x in xs:
                name = x.get("user")
                if not name:
                    continue
                p = per.setdefault(name, {"user": name, "role": x.get("role"), "last": None, "logins": 0,
                                          "failed": 0, "days": set(), "pages": {}})
                at = x["at"]
                p["last"] = max(p["last"], at) if p["last"] else at
                p["days"].add(parse_iso(at).astimezone(WIB).date())
                k = x.get("kind")
                if k in ("masuk", "aktivasi"):
                    p["logins"] += 1
                elif k == "gagal masuk":
                    p["failed"] += 1
                elif k == "halaman" and x.get("page"):
                    p["pages"][x["page"]] = p["pages"].get(x["page"], 0) + 1
            out = []
            for p in per.values():
                top = [k for k, _ in sorted(p["pages"].items(), key=lambda kv: -kv[1])[:3]]
                out.append({"user": p["user"], "role": p["role"], "role_label": self.roles.get(p["role"], p["role"]),
                            "last": p["last"], "logins": p["logins"], "failed": p["failed"],
                            "active_days": len(p["days"]),
                            "top_pages": [self.page_labels.get(t, t) for t in top]})
            return sorted(out, key=lambda r_: r_["last"] or "", reverse=True)

        @r.get("/activity.csv")
        async def activity_csv(kind: str | None = None, user: str | None = None,
                               frm: str | None = Query(None, alias="from"), to: str | None = None, u=Depends(dep)):
            need_log(u)
            show_ip = bool(self.is_admin(u))
            xs = await self.store.find(C_LOG, _flt(kind, user, frm, to), 50000)
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["waktu_wib", "jenis", "nama", "peran", "halaman", "detail", "perangkat"] + (["ip"] if show_ip else []))
            for x in xs:
                rr = _row(x, show_ip)
                w.writerow([wib_str(rr["at"]), rr["kind"], rr["user"], rr["role_label"], rr["page_label"] or rr["page"],
                            rr["detail"], rr["device"]] + ([rr.get("ip")] if show_ip else []))
            return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="log-aktivitas.csv"'})

        return r

    # ---------- backup ----------
    async def export(self) -> dict:
        return {C_LOG: await self.store.find(C_LOG, {}, 200000), C_ANN: await self.store.find(C_ANN, {}, 5000),
                C_READ: await self.store.find(C_READ, {}, 5000, sort_desc="_id")}
