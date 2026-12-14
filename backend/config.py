"""Static configuration: job functions, roles, KPI map, defaults."""
import os

TZ_NAME = "Asia/Jakarta"

# job function -> code prefix
ROLE_PREFIX = {
    "Marketing Manager": "MM", "Brand Manager": "BM", "Marketing Lead": "ML", "Brand Lead": "BL",
    "KOL Lead": "KOLL", "KOL Officer": "KOLO", "CRM Lead": "CRML", "Brand Strategist": "BS",
    "Channel Development": "CD", "Socmed": "SM", "Admin Social Media": "ASM", "Advertiser": "ADV",
    "Creative Production": "CP", "Promo & Partnership": "PP", "Event": "EV", "Marketplace": "MP",
    "Customer Service": "CS", "Lainnya": "LN",
}
ROLES = list(ROLE_PREFIX.keys())
MONITOR_ROLES = ["Marketing Manager", "Brand Manager"]
LEADER_ROLES = ["Marketing Lead", "Brand Lead", "KOL Lead", "CRM Lead"]

# KPI keys are unique across functions (audit finding: `review` collided) – old keys kept for stored data.
ROLE_KPIS = {
    "Socmed": [("posting", "Posting terbit"), ("reach", "Reach"), ("dm", "DM/komentar dibalas")],
    "Admin Social Media": [("posting", "Posting terjadwal"), ("dm", "DM/komentar dibalas"), ("report", "Report/insight dikirim")],
    "Advertiser": [("ads_active", "Iklan aktif"), ("ads_spend", "Spend (Rp ribu)"), ("ads_lead", "Lead/order dari iklan")],
    "Creative Production": [("asset", "Asset selesai"), ("revisi", "Revisi dikerjakan")],
    "Promo & Partnership": [("redemption", "Redemption promo"), ("partner", "Partner dihubungi")],
    "Event": [("lead", "Lead/pengunjung booth"), ("booking", "Booking event")],
    "Marketplace": [("order", "Order"), ("chat", "Chat dibalas"), ("review", "Review dibalas")],
    "KOL Lead": [("kol_contact", "KOL dihubungi"), ("kol_confirm", "KOL konfirmasi"), ("kol_post", "Konten KOL tayang")],
    "KOL Officer": [("kol_contact", "KOL dihubungi"), ("kol_confirm", "KOL konfirmasi"), ("kol_post", "Konten KOL tayang")],
    "CRM Lead": [("member", "Member baru"), ("loyalty", "Redemption loyalty")],
    "Channel Development": [("lead_b2b", "Lead B2B"), ("deal", "Deal/kontrak")],
    "Customer Service": [("chat_cs", "Chat/telepon ditangani"), ("complaint", "Komplain diselesaikan"), ("csat", "Rating puas")],
    "Brand Strategist": [("brief", "Brief/strategi selesai"), ("review_materi", "Review materi")],
    "Marketing Lead": [("alignment", "Alignment/meeting")],
    "Brand Lead": [("approval", "Approval diputuskan")],
    "Marketing Manager": [], "Brand Manager": [], "Lainnya": [],
}
# labels for keys that may exist in old data under a different function
KPI_LABELS = {k: label for items in ROLE_KPIS.values() for k, label in items}
KPI_LABELS.setdefault("review", "Review dibalas")

LEAVE_TYPES = ["Cuti", "Sakit", "Izin", "Dinas luar", "Libur kantor"]
STATUSES = ["ontrack", "delay", "blocked"]
CAPACITIES = ["longgar", "pas", "padat", "overload"]

DEFAULT_SETTINGS = {
    "appName": "CRK Daily Tracker",
    "deadline": "21:00",
    "preReminderTime": "20:00",
    "adminReminderTime": "21:15",
    "teamReminderTime": "08:00",
    "weeklyRecapDay": 1,
    "weeklyRecapTime": "08:30",
    "workDays": [1, 2, 3, 4, 5],
    "adminEmail": "",
    "panelPinHash": None,
    "hrPinHash": None,           # PIN akses HR (hanya WLA, read-only); kosong = akses HR nonaktif          # set at startup from DEFAULT_PANEL_PIN if empty
    "editWindowDays": 3,
    "programs": [],
    "scoreStartDate": "",          # ranking/discipline ignore dates before this (Reset penilaian)
    "lateHour": "20:00",           # workload: submit after this = "kirim malam"
    "workload": {"hours": 15, "delay": 10, "late": 8, "relItems": 10, "carryover": 5,
                  "thLonggar": 40, "thSeimbang": 60, "thPadat": 80},
    "appUrl": "",
    "wla": {},
    "alerts": {"lowPct": 60, "missStreak": 3, "inactiveDays": 5, "time": "09:00"},
    "fair": {"k": 10, "minDays": 10, "recentBoost": 1.5, "recentDays": 7, "skipJoinDay": True, "fadeDays": 30},
}

ENV = {
    "MONGO_URL": os.getenv("MONGO_URL", ""),
    "DB_NAME": os.getenv("DB_NAME", "crk_daily_tracker"),
    "USE_MOCK_DB": os.getenv("USE_MOCK_DB", "").lower() in ("1", "true", "yes") or not os.getenv("MONGO_URL"),
    "SECRET_KEY": os.getenv("SECRET_KEY", "change-me-secret"),
    "DEFAULT_PANEL_PIN": os.getenv("DEFAULT_PANEL_PIN", "1234"),
    "PUBLIC_BASE_URL": os.getenv("PUBLIC_BASE_URL", ""),
    "CANONICAL_URL": os.getenv("CANONICAL_URL", "https://dailytracker.crkgroup.app"),
    "RESEND_API_KEY": os.getenv("RESEND_API_KEY", ""),
    "EMAIL_FROM": os.getenv("EMAIL_FROM", "CRK Daily Tracker <noreply@crkgroup.app>"),
    "SMTP_HOST": os.getenv("SMTP_HOST", ""),
    "SMTP_PORT": int(os.getenv("SMTP_PORT", "587") or 587),
    "SMTP_USER": os.getenv("SMTP_USER", ""),
    "SMTP_PASS": os.getenv("SMTP_PASS", ""),
    "DATA_DIR": os.getenv("DATA_DIR", "/data" if os.path.isdir("/data") else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")),
    "SCHEDULER": os.getenv("SCHEDULER", "1") != "0",
    "PIN_MAX_FAIL": 5,
    "PIN_LOCK_MIN": 15,
    "BACKUP_KEEP": 8,
}
