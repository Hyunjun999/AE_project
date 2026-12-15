"""Smoke test of the offline demo desk: every GET the dashboard makes, and the main POSTs.

    python3 scripts/smoke_demo.py http://127.0.0.1:8001 any-name:demo

Only for the demo desk (backend/demo_server.py): it approves and rejects drafts. Exits 1 if any check fails.
"""
import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1]
AUTH = sys.argv[2] if len(sys.argv) > 2 else None


def call(path, body=None):
    headers = {}
    if AUTH:
        headers["Authorization"] = "Basic " + base64.b64encode(AUTH.encode()).decode()
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        r = urllib.request.urlopen(req, timeout=60)
        code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    try:
        out = json.loads(raw)
    except ValueError:
        out = raw[:60].decode("utf-8", "replace")
    return code, out


def short(x, n=150):
    return json.dumps(x, ensure_ascii=False)[:n]


results = []
def check(label, path, body=None, expect=200, show=None):
    code, out = call(path, body)
    ok = code == expect
    results.append(ok)
    print(f"{'OK ' if ok else 'BAD'} {code} {label:42s} {short(show(out) if show and isinstance(out, (dict, list)) else out)}")
    return out


q = urllib.parse.quote
check("GET /", "/", show=None)
check("GET /js/app.js", "/js/app.js")
o = check("overview", "/api/overview", show=lambda o: {"orders": o["orders"]["count"], "drafts": o["drafts"],
          "tokens": o["tokens"], "store": o["store"].get("count_by_status", o["store"].get("error")), "ads": o["ads"].get("week")})
for s in ("pending", "approved", "rejected", "published"):
    check(f"drafts {s}", f"/api/drafts?status={s}", show=lambda l: [(d["id"], d["price"], d["margin_pct"]) for d in l])
check("activity", "/api/activity?limit=6", show=lambda l: [r["action"] for r in l])
check("sourcing runs", "/api/sourcing", show=lambda l: [(r["keyword"], r["created"]) for r in l])
check("price check", "/api/price?cost=2900&shipping=3000&target=8900", show=lambda r: r)
check("ads report", "/api/ads?range=week", show=lambda r: {"running": r.get("running"), "total": r.get("total"), "err": r.get("error")})
check("ads report month", "/api/ads?range=month", show=lambda r: r.get("total"))
check("social", "/api/social", show=lambda r: {"products": len(r["products"]), "ready": r["ready"]["platforms"]})
check("adgroups", "/api/ads/campaigns/cmp-demo-001/adgroups", show=lambda r: [(g["name"], g["bid"], len(g["ads"])) for g in r["result"]])
check("keywords", "/api/ads/adgroups/grp-demo-001/keywords", show=lambda r: [k["keyword"] for k in r["result"]])
check("keyword tool", "/api/ads/keyword-tool?hint=" + q("수면바지"), show=lambda r: [(k["keyword"], k["competition"]) for k in r["result"][:5]])
check("product suggestions", "/api/ads/product-suggestions?channels=9900000101,9900000201", show=lambda r: [(s["group_name"], s["keywords"]) for s in r["result"]])
check("product read", "/api/products/900000101", show=lambda r: {k: r[k] for k in ("name", "price", "floor", "draft_id")})
check("product read hidden", "/api/products/900000104", show=lambda r: {k: r[k] for k in ("display", "cost", "floor")})
check("categories draft 6", "/api/drafts/6/categories", show=lambda r: r)
check("egress ip", "/api/egress-ip", show=lambda r: r)
check("unknown api path", "/api/nope", expect=404, show=lambda r: r)
check("healthz", "/healthz", show=lambda r: r)

print("--- POST")
check("ask", "/api/ask", {"question": "Which draft has the lowest margin?"}, show=lambda r: r)
check("describe draft 7", "/api/drafts/7/describe", {}, show=lambda r: r)
check("approve 6 below floor", "/api/drafts/6/approve", {"price": 100, "category_id": "90000105"}, expect=409, show=lambda r: r)
check("approve 6 with category", "/api/drafts/6/approve", {"price": 12900, "category_id": "90000105", "show": True}, show=lambda r: r)
check("register 5 (ready to list)", "/api/drafts/5/list", {"category_id": "90000104", "show": True}, expect=409, show=lambda r: r)
check("reject 7", "/api/drafts/7/reject", {}, show=lambda r: r)
check("source (supplier stand-in)", "/api/source", {"keyword": "귀도리", "market": "dome", "picks": 2, "look": 20, "max_moq": 10, "use_llm": True},
      show=lambda r: {"created": r["created"], "events": r["events"], "items": [(i["name"], i["outcome"]) for i in r["items"]]})
check("source already carried", "/api/source", {"keyword": "넥워머", "use_llm": False}, show=lambda r: r["events"])
check("agent keywords", "/api/ads/agent-keywords", {"channel": "9900000201"}, show=lambda r: r)
check("ad change refused", "/api/ads/campaigns/cmp-demo-001", {"action": "budget", "amount": 3000}, expect=409, show=lambda r: r)
check("campaign create refused", "/api/ads/campaigns", {"type": "WEB_SITE"}, expect=409, show=lambda r: r)
check("product edit refused", "/api/products/900000101/update", {"price": 9900}, expect=409, show=lambda r: r)
check("product delete refused", "/api/products/900000101/delete", {"confirm": "9900000101"}, expect=409, show=lambda r: r)
check("generate drafts stub", "/api/drafts/generate", {}, show=lambda r: r)
check("overview after", "/api/overview", show=lambda o: {"drafts": o["drafts"], "tokens": o["tokens"]["used"], "model": o["tokens"]["model"]})
print("ALL OK" if all(results) else f"{results.count(False)} FAILED")
sys.exit(0 if all(results) else 1)
