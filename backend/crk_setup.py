"""Glue Daily Tracker → modul standar crk_activity, mode "log" (15 Des 2026).

Yang baru & pengumuman tetap memakai changelog + announcements milik app ini; modul standar hanya untuk Log aktivitas
(masuk, gagal masuk, keluar, bagian yang dibuka). Akses log sama dengan Report Direksi: Manager dan PIN panel.
"""
from .crk_activity import CRKActivity

KIND_LABELS = {"member": "Anggota", "leader": "Leader", "manager": "Manager", "panel": "PIN panel", "hr": "HR"}
PAGES = {"/": "Beranda", "/sec-form": "Isi laporan", "/sec-status": "Status tim", "/sec-rank": "Peringkat",
         "/sec-mine": "Laporan saya", "/sec-panel": "Panel", "/sec-wla": "WLA", "/sec-guide": "Panduan",
         "/sec-direksi": "Report Direksi", "/sec-welcome": "Selamat datang"}


def make_crk(db, user_dep) -> CRKActivity:
    return CRKActivity(
        app_name="Daily Tracker", db=lambda: getattr(db, "db", None), user_dep=user_dep, mode="log",
        ident=lambda a: (a.get("id"), a.get("name"), a.get("kind")),
        is_admin=lambda a: a.get("kind") in ("manager", "panel"),
        can_view_log=lambda a: a.get("kind") in ("manager", "panel"),
        roles=KIND_LABELS, page_labels=PAGES)
