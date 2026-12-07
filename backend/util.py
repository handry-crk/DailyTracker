"""Date/time helpers (WIB), hashing, tokens, text normalisation."""
import hashlib, hmac, os, re, secrets, unicodedata
from datetime import datetime, timedelta, timezone, date as date_cls
from zoneinfo import ZoneInfo
from .config import TZ_NAME, ENV

WIB = ZoneInfo(TZ_NAME)


class Clock:
    """Injectable clock so tests can freeze time."""
    _override = None

    @classmethod
    def now(cls):
        return cls._override or datetime.now(timezone.utc)

    @classmethod
    def set(cls, dt):
        cls._override = dt

    @classmethod
    def reset(cls):
        cls._override = None


def now_utc():
    return Clock.now()


def now_wib():
    return Clock.now().astimezone(WIB)


def now_iso():
    return Clock.now().isoformat()


def today_str():
    return now_wib().strftime("%Y-%m-%d")


def hhmm_now():
    return now_wib().strftime("%H:%M")


def parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def fmt_date(d):
    return d.strftime("%Y-%m-%d")


def add_days(iso, n):
    return fmt_date(parse_date(iso) + timedelta(days=n))


def dow(iso):
    """1=Mon..7=Sun (ISO)."""
    return parse_date(iso).isoweekday()


def is_workday(iso, work_days):
    return dow(iso) in set(int(x) for x in work_days)


def prev_workday(iso, work_days):
    d = iso
    for _ in range(14):
        d = add_days(d, -1)
        if is_workday(d, work_days):
            return d
    return add_days(iso, -1)


def workdays_back(iso, n, work_days):
    """n previous workdays before iso, nearest first."""
    out, d = [], iso
    while len(out) < n:
        d = prev_workday(d, work_days)
        out.append(d)
    return out


def iso_week_key(iso):
    y, w, _ = parse_date(iso).isocalendar()
    return f"{y}-W{w:02d}"


def week_monday(iso):
    d = parse_date(iso)
    return fmt_date(d - timedelta(days=d.isoweekday() - 1))


def to_wib_hhmm(ts):
    """ISO timestamp -> 'HH:MM' in WIB."""
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(WIB).strftime("%H:%M")
    except Exception:
        return ""


def minutes(hhmm):
    try:
        h, m = str(hhmm).split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


ID_DAYS = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
ID_DAYS_SHORT = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
ID_MONTHS = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
ID_MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def fmt_id(iso, short=False):
    d = parse_date(iso)
    if short:
        return f"{ID_DAYS_SHORT[d.isoweekday()-1]} {d.day} {ID_MONTHS_SHORT[d.month-1]}"
    return f"{ID_DAYS[d.isoweekday()-1]}, {d.day} {ID_MONTHS[d.month-1]} {d.year}"


# ------------------------------------------------------------------ hashing
def pin_hash(pin):
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2$120000${salt}${dk}"


def legacy_candidates(stored, pin, legacy_salt):
    """Hash variants used by earlier versions (Apps Script / Emergent import)."""
    pin = str(pin)
    if re.fullmatch(r"[0-9a-f]{64}", stored or ""):
        yield hashlib.sha256(f"{pin}|{legacy_salt}".encode()).hexdigest()
    elif stored and "$" in stored and len(stored) == 97:
        salt, _ = stored.split("$", 1)
        yield salt + "$" + hashlib.sha256((salt + pin).encode()).hexdigest()
        yield salt + "$" + hashlib.sha256((pin + salt).encode()).hexdigest()
        yield salt + "$" + hashlib.sha256(f"{salt}|{pin}".encode()).hexdigest()
        yield salt + "$" + hashlib.sha256(f"{pin}|{salt}".encode()).hexdigest()
        yield salt + "$" + hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()
        for it in (1000, 10_000, 100_000, 120_000, 260_000, 600_000):
            yield salt + "$" + hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), it).hex()
            yield salt + "$" + hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), it).hex()
        yield salt + "$" + hmac.new(salt.encode(), pin.encode(), hashlib.sha256).hexdigest()
        yield salt + "$" + hmac.new(pin.encode(), salt.encode(), hashlib.sha256).hexdigest()


def pin_verify(stored, pin, legacy_salt=""):
    if not stored:
        return False
    if stored.startswith("pbkdf2$"):
        try:
            _, it, salt, dk = stored.split("$")
            calc = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), salt.encode(), int(it)).hex()
            return hmac.compare_digest(calc, dk)
        except Exception:
            return False
    return any(hmac.compare_digest(c, stored) for c in legacy_candidates(stored, pin, legacy_salt))


def sign(payload):
    return hmac.new(ENV["SECRET_KEY"].encode(), payload.encode(), hashlib.sha256).hexdigest()


def member_token(member):
    return f"m.{member['id']}.{sign('m|' + member['id'] + '|' + str(member.get('pinHash') or ''))}"


def panel_token(settings):
    return f"p.{sign('p|' + str(settings.get('panelPinHash') or ''))}"


def hr_token(settings):
    return f"h.{sign('h|' + str(settings.get('hrPinHash') or ''))}"


def view_token():
    return "v.view"


# ------------------------------------------------------------------ text
def norm_text(s):
    s = unicodedata.normalize("NFKD", str(s or "")).lower()
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def split_items(text):
    out = []
    for line in str(text or "").splitlines():
        line = re.sub(r"^\s*(?:[-•*·]|\d+[.)])\s*", "", line).strip()
        if line:
            out.append(line)
    return out


def clean_lines(text):
    return "\n".join(split_items(text))


def slug(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "m" + secrets.token_hex(3)


def parse_int(raw):
    """'18.400' -> 18400; '' -> None; 'abc' -> ValueError."""
    if raw is None or str(raw).strip() == "":
        return None
    s = re.sub(r"[.\s,]", "", str(raw))
    if not re.fullmatch(r"-?\d+", s):
        raise ValueError(f"'{raw}' bukan angka")
    return int(s)


def new_id(n=12):
    return secrets.token_urlsafe(n).replace("-", "").replace("_", "")[:n].lower()


def tokens_overlap(a, b):
    ta, tb = set(norm_text(a).split()), set(norm_text(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(1, min(len(ta), len(tb)))


def add_days_iso_minutes(iso_ts, minutes_delta):
    """ISO timestamp shifted by minutes (used for throttling)."""
    dt = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
    return (dt + timedelta(minutes=minutes_delta)).isoformat()


def days_since(iso_ts, today_iso):
    """Whole days between a timestamp (UTC/ISO) and today's WIB date; None when missing."""
    if not iso_ts: return None
    try:
        dt = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
        return (parse_date(today_iso) - dt.astimezone(WIB).date()).days
    except Exception:
        return None
