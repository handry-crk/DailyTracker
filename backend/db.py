"""Tiny repository layer: MongoDB (motor) or in-memory mock with the same async API."""
import copy, json, os, asyncio
from .config import ENV

COLLECTIONS = ["members", "reports", "report_history", "blockers", "leaves", "settings",
               "reminder_logs", "audit_logs", "comments", "wla", "push_subs", "leave_requests", "direksi_notes"]
OPS = {"$gte", "$lte", "$gt", "$lt", "$in", "$ne", "$nin", "$exists"}


def _match(doc, filt):
    for k, cond in (filt or {}).items():
        v = doc.get(k)
        if isinstance(cond, dict) and any(o in OPS for o in cond):
            for op, val in cond.items():
                if op == "$gte" and not (v is not None and v >= val): return False
                if op == "$lte" and not (v is not None and v <= val): return False
                if op == "$gt" and not (v is not None and v > val): return False
                if op == "$lt" and not (v is not None and v < val): return False
                if op == "$in" and v not in val: return False
                if op == "$nin" and v in val: return False
                if op == "$ne" and v == val: return False
                if op == "$exists" and (v is not None) != bool(val): return False
        elif v != cond:
            return False
    return True


class MockDB:
    kind = "mock"

    def __init__(self, persist_path=None):
        self.data = {c: [] for c in COLLECTIONS}
        self.persist_path = persist_path
        self._lock = asyncio.Lock()
        if persist_path and os.path.exists(persist_path):
            try:
                with open(persist_path, encoding="utf-8") as f:
                    loaded = json.load(f)
                for c in COLLECTIONS:
                    self.data[c] = loaded.get(c, [])
            except Exception:
                pass

    def _save(self):
        if self.persist_path:
            tmp = self.persist_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False)
            os.replace(tmp, self.persist_path)

    async def find(self, coll, filt=None, sort=None, limit=None):
        rows = [copy.deepcopy(d) for d in self.data[coll] if _match(d, filt)]
        if sort:
            for key, direction in reversed(sort):
                rows.sort(key=lambda d: (d.get(key) is None, d.get(key)), reverse=direction < 0)
        return rows[:limit] if limit else rows

    async def find_one(self, coll, filt=None):
        r = await self.find(coll, filt, limit=1)
        return r[0] if r else None

    async def insert(self, coll, doc):
        self.data[coll].append(copy.deepcopy(doc)); self._save(); return doc

    async def insert_many(self, coll, docs):
        self.data[coll].extend(copy.deepcopy(d) for d in docs); self._save()

    async def update(self, coll, filt, setdoc):
        n = 0
        for d in self.data[coll]:
            if _match(d, filt):
                d.update(copy.deepcopy(setdoc)); n += 1
        self._save(); return n

    async def replace(self, coll, filt, doc):
        for i, d in enumerate(self.data[coll]):
            if _match(d, filt):
                self.data[coll][i] = copy.deepcopy(doc); self._save(); return 1
        self.data[coll].append(copy.deepcopy(doc)); self._save(); return 1

    async def delete(self, coll, filt):
        before = len(self.data[coll])
        self.data[coll] = [d for d in self.data[coll] if not _match(d, filt)]
        self._save(); return before - len(self.data[coll])

    async def count(self, coll, filt=None):
        return len([1 for d in self.data[coll] if _match(d, filt)])

    async def ping(self):
        return True

    async def clear(self):
        self.data = {c: [] for c in COLLECTIONS}; self._save()


class MongoDB:
    kind = "mongo"

    def __init__(self, url, name):
        from motor.motor_asyncio import AsyncIOMotorClient
        self.client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=8000)
        self.db = self.client[name]

    async def ensure_indexes(self):
        await self.db.members.create_index("id", unique=True)
        await self.db.reports.create_index("id", unique=True)
        await self.db.reports.create_index([("date", 1), ("memberId", 1)])
        await self.db.blockers.create_index("id", unique=True)
        await self.db.leaves.create_index("id", unique=True)
        await self.db.reminder_logs.create_index([("date", 1), ("slot", 1)])

    async def find(self, coll, filt=None, sort=None, limit=None):
        cur = self.db[coll].find(filt or {}, {"_id": 0})
        if sort: cur = cur.sort(sort)
        if limit: cur = cur.limit(limit)
        return await cur.to_list(length=None)

    async def find_one(self, coll, filt=None):
        return await self.db[coll].find_one(filt or {}, {"_id": 0})

    async def insert(self, coll, doc):
        await self.db[coll].insert_one(dict(doc)); return doc

    async def insert_many(self, coll, docs):
        if docs: await self.db[coll].insert_many([dict(d) for d in docs])

    async def update(self, coll, filt, setdoc):
        r = await self.db[coll].update_many(filt, {"$set": setdoc}); return r.modified_count

    async def replace(self, coll, filt, doc):
        await self.db[coll].replace_one(filt, dict(doc), upsert=True); return 1

    async def delete(self, coll, filt):
        r = await self.db[coll].delete_many(filt); return r.deleted_count

    async def count(self, coll, filt=None):
        return await self.db[coll].count_documents(filt or {})

    async def ping(self):
        await self.client.admin.command("ping"); return True

    async def clear(self):
        for c in COLLECTIONS:
            await self.db[c].delete_many({})


def make_db():
    if ENV["USE_MOCK_DB"]:
        path = None
        if os.getenv("MOCK_PERSIST", "1") != "0" and os.getenv("PYTEST_CURRENT_TEST") is None:
            os.makedirs(ENV["DATA_DIR"], exist_ok=True)
            path = os.path.join(ENV["DATA_DIR"], "mockdb.json")
        return MockDB(path)
    return MongoDB(ENV["MONGO_URL"], ENV["DB_NAME"])
