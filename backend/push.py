"""Web Push notifications (VAPID) — no third-party account needed.
Keys come from env VAPID_PRIVATE_KEY/VAPID_PUBLIC_KEY (base64url raw) or are generated once and kept in Settings."""
import base64, json, logging, os
from .util import now_iso, new_id

log = logging.getLogger("tracker.push")
SENT = []          # test hook: (memberId, title, body)
_KEYS = {}


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def generate_keys():
    from py_vapid import Vapid
    from cryptography.hazmat.primitives import serialization
    v = Vapid(); v.generate_keys()
    priv = v.private_key.private_numbers().private_value.to_bytes(32, "big")
    pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {"private": _b64(priv), "public": _b64(pub)}


async def keys(svc):
    """Return {'private','public'}; env wins, otherwise persisted in settings.vapid (generated on first use)."""
    if _KEYS: return _KEYS
    if os.getenv("VAPID_PRIVATE_KEY") and os.getenv("VAPID_PUBLIC_KEY"):
        _KEYS.update({"private": os.getenv("VAPID_PRIVATE_KEY"), "public": os.getenv("VAPID_PUBLIC_KEY")}); return _KEYS
    s = await svc.settings()
    if not (s.get("vapid") or {}).get("private"):
        s["vapid"] = generate_keys()
        await svc.db.replace("settings", {"id": "main"}, s)
    _KEYS.update(s["vapid"]); return _KEYS


class Push:
    def __init__(self, svc):
        self.svc = svc
        self.transport = None   # tests inject a fake

    async def subscribe(self, member, sub, ua=""):
        if not isinstance(sub, dict) or not sub.get("endpoint") or not (sub.get("keys") or {}).get("p256dh"):
            raise ValueError("Subscription tidak valid")
        await self.svc.db.delete("push_subs", {"endpoint": sub["endpoint"]})
        doc = {"id": new_id(), "memberId": member["id"], "endpoint": sub["endpoint"], "keys": sub["keys"], "ua": ua[:160], "createdAt": now_iso(), "failures": 0}
        await self.svc.db.insert("push_subs", doc); return doc

    async def unsubscribe(self, member, endpoint=None):
        f = {"memberId": member["id"]}
        if endpoint: f["endpoint"] = endpoint
        return await self.svc.db.delete("push_subs", f)

    async def subs_for(self, member_ids):
        return await self.svc.db.find("push_subs", {"memberId": {"$in": list(member_ids)}})

    async def counts(self):
        out = {}
        for s in await self.svc.db.find("push_subs"):
            out[s["memberId"]] = out.get(s["memberId"], 0) + 1
        return out

    async def send(self, member_ids, title, body, url="/", tag=None):
        """Send to every subscription of the given members. Returns number of deliveries."""
        subs = await self.subs_for(member_ids)
        if not subs: return 0
        k = await keys(self.svc)
        payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag or "crk-dt"})
        n = 0
        for s in subs:
            SENT.append((s["memberId"], title, body))
            if self.transport:
                ok = await self.transport(s, payload)
            else:
                ok = await self._deliver(s, payload, k)
            if ok: n += 1
        return n

    async def _deliver(self, s, payload, k):
        import asyncio
        from pywebpush import webpush, WebPushException
        def _go():
            try:
                webpush(subscription_info={"endpoint": s["endpoint"], "keys": s["keys"]}, data=payload, ttl=6 * 3600,
                        vapid_private_key=k["private"], vapid_claims={"sub": os.getenv("VAPID_SUBJECT", "mailto:handry@citarasakuliner.com")})
                return True, None
            except WebPushException as e:
                code = getattr(getattr(e, "response", None), "status_code", None)
                return False, code
            except Exception as e:
                log.warning("push error: %s", e); return False, None
        ok, code = await asyncio.get_event_loop().run_in_executor(None, _go)
        if not ok:
            if code in (404, 410):
                await self.svc.db.delete("push_subs", {"id": s["id"]})
            else:
                await self.svc.db.update("push_subs", {"id": s["id"]}, {"failures": int(s.get("failures") or 0) + 1})
        return ok
