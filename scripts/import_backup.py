"""Import a backup JSON into a running instance: python scripts/import_backup.py <base_url> <panel_pin> <backup.json>"""
import json, sys, urllib.request
base, pin, path = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
def post(p, body, tok=None):
    h = {"content-type": "application/json"}
    if tok: h["authorization"] = "Bearer " + tok
    r = urllib.request.Request(base + p, data=json.dumps(body).encode(), headers=h, method="POST")
    return json.load(urllib.request.urlopen(r))
tok = post("/api/auth/panel-login", {"pin": pin})["token"]
print(post("/api/import", {"data": json.load(open(path, encoding="utf-8"))}, tok))
