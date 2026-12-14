import re
from .config import ENV


def public_url(settings=None):
    """Address used in every message people share (WA invites, HR text, push links): never an IP, localhost or *.railway.app."""
    for u in (ENV.get("PUBLIC_BASE_URL"), (settings or {}).get("appUrl")):
        u = str(u or "").strip().rstrip("/")
        if re.match(r"^https://[a-z0-9.-]+\.[a-z]{2,}(/.*)?$", u) and not re.search(r"railway\.app|localhost|^https://\d", u): return u
    return ENV.get("CANONICAL_URL") or "https://dailytracker.crkgroup.app"
