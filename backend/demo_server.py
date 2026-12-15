"""Demo desk: the real web app with sample data and no outside connections.

    python demo_server.py                 # http://127.0.0.1:8001 with a fresh demo database
    python demo_server.py --port 8011     # another port
    python demo_server.py --keep          # keep what was done in the last demo session

It runs server.py's request handler unchanged, with these differences:

* The database is DESK_DB (default: <repo>/.demo/desk.db), built from schema.sql and seed/seed.sql on every
  start unless --keep is given. It refuses any database that was not built from the seed, so it can never
  overwrite backend/agent.db.
* backend/.env is never read and no key is used. The Naver Commerce API, the Naver Search Ad API, the Domeggook
  API and the LLM are replaced by small offline stand-ins: store products from seed/demo_store.json, an ad
  account from seed/demo_ads.json, a made-up supplier catalogue, and rule-based "agent" answers marked as such.
* It is a preview desk (LISTING_DRY_RUN=1): reviewers can approve, reject, price and delete drafts, but nothing
  is registered, edited or deleted in a store, ad changes are refused, and nothing is posted to social media.
  The GitHub Pages auto-publish never runs.

Set APP_PASSWORD to require a password (needed when HOST is not local, e.g. inside Docker).
"""
import argparse
import json
import os
import random
import re
import sqlite3
import sys
import time
import zlib
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
SEED = HERE / "seed"
LIVE_DB = HERE / "agent.db"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
SECRETS = ("NAVER_COMMERCE_CLIENT_ID", "NAVER_COMMERCE_CLIENT_SECRET", "NAVER_AD_API_KEY", "NAVER_AD_SECRET_KEY",
           "NAVER_AD_CUSTOMER_ID", "NAVER_ADS_URL", "DOMEGGOOK_API_KEY", "POSTECH_API_KEY", "LLM_BASE_URL",
           "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "IG_USER_ID", "IG_ACCESS_TOKEN", "STORE_URL",
           "LISTING_TEMPLATE_PRODUCT")


# ---------------------------------------------------------------- environment and database (before any app import)
def prepare(args):
    """Set the environment the app modules read when they are imported. Returns the demo database path."""
    for key in SECRETS:
        os.environ.pop(key, None)
    os.environ.update(AUTO_PUBLISH_MINUTES="0", LISTING_DRY_RUN="1", SOCIAL_AUTOPOST="0",
                      LLM_MODEL="offline demo stand-in")
    os.environ.setdefault("REVIEWER", "demo")
    if args.port:
        os.environ["PORT"] = str(args.port)
    os.environ.setdefault("PORT", "8001")
    if args.host:
        os.environ["HOST"] = args.host
    path = Path(os.getenv("DESK_DB") or HERE.parent / ".demo" / "desk.db").resolve()
    if path == LIVE_DB.resolve() or path.name.startswith("agent.db"):
        raise SystemExit(f"Refusing to use {path} for the demo: point DESK_DB at a scratch file.")
    os.environ["DESK_DB"] = str(path)
    return path


def is_demo_db(path):
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT value FROM settings WHERE key = 'demo_seed'").fetchone()
        finally:
            con.close()
        return bool(row and row[0] == "1")
    except sqlite3.Error:
        return False


def build_db(path, keep):
    """Create the demo database from schema.sql and seed/seed.sql. Returns what was done."""
    if path.exists():
        if not is_demo_db(path):
            raise SystemExit(f"{path} exists and was not built from the demo seed; choose another DESK_DB.")
        if keep:
            return "kept from the last session"
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
        con.executescript((SEED / "seed.sql").read_text(encoding="utf-8"))
    finally:
        con.close()
    return "built from schema.sql and seed/seed.sql"


# ---------------------------------------------------------------- offline stand-ins
def picture(label, seed_text):
    """A placeholder picture (inline SVG) for made-up supplier items."""
    hue = zlib.crc32(seed_text.encode()) % 360
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 120'><rect width='120' height='120' rx='16' "
           f"fill='hsl({hue},45%,42%)'/><text x='60' y='66' font-size='18' font-weight='700' text-anchor='middle' "
           f"fill='white' font-family='sans-serif'>{label[:5]}</text><text x='60' y='90' font-size='10' "
           f"text-anchor='middle' fill='white' font-family='sans-serif'>DEMO</text></svg>")
    return "data:image/svg+xml," + quote(svg, safe="=/:,.-")


CATEGORIES = [   # made-up ids; the real desk reads Naver's category list
    ("90000101", "패션잡화>겨울소품>넥워머"), ("90000102", "패션잡화>신발>실내화"), ("90000103", "가구/인테리어>침구>무릎담요"),
    ("90000104", "패션잡화>양말>수면양말"), ("90000105", "패션의류>잠옷/홈웨어>수면바지"), ("90000106", "생활/건강>주방용품>머그컵"),
    ("90000107", "패션잡화>장갑>털장갑"), ("90000108", "생활/건강>생활용품>손난로"), ("90000109", "패션잡화>겨울소품>귀마개"),
    ("90000110", "생활/건강>생활용품>핫팩"), ("90000111", "생활/건강>주방용품>텀블러"), ("90000112", "패션잡화>겨울소품>목도리"),
    ("90000113", "패션잡화>장갑>스마트폰장갑"), ("90000114", "패션잡화>신발>슬리퍼"),
]


class FakeAdAccount:
    """Answers the read calls ads.py and ads_manage.py make, from seed/demo_ads.json. Writes are refused."""

    def __init__(self, data, ads, last_day):
        self.data, self.ads, self.last_day = data, ads, last_day

    def _campaign(self, c):
        today = datetime.now(self.ads.KST).date()
        start = today - timedelta(days=c.get("started_days_ago", 0))
        out = {k: v for k, v in c.items() if k not in ("daily", "started_days_ago")}
        out.update(periodStartDt=self._utc(start), periodEndDt=self._utc(self.last_day + timedelta(days=1)))
        if today > self.last_day:   # Naver ends a campaign whose period is over
            out.update(status="PAUSED", statusReason="CAMPAIGN_ENDED")
        return out

    @staticmethod
    def _utc(day):
        return (datetime.combine(day, datetime.min.time()) - timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def _one(self, kind, key, value):
        for row in self.data[kind]:
            if row[key] == value:
                return self._campaign(row) if kind == "campaigns" else self._status(row)
        raise self.ads.AdsError("Naver Ads answered 404: no such object (demo account)")

    @staticmethod
    def _status(row):
        row = dict(row)
        if "keyword" in row:
            row.setdefault("status", "PAUSED" if row.get("userLock") else "ELIGIBLE")
            row.setdefault("inspectStatus", "APPROVED")
        return row

    def _stats(self, params):
        ids = set((params.get("ids") or "").split(","))
        span = json.loads(params.get("timeRange") or "{}")
        since, until = date.fromisoformat(span["since"]), date.fromisoformat(span["until"])
        today = datetime.now(self.ads.KST).date()
        rows = []
        for c in self.data["campaigns"]:
            if c["nccCampaignId"] not in ids:
                continue
            first = max(since, today - timedelta(days=c.get("started_days_ago", 0)))
            last = min(until, today, self.last_day)
            days = max(0, (last - first).days + 1)
            rows.append({"id": c["nccCampaignId"], **{k: round(v * days) for k, v in c["daily"].items()}})
        return {"data": rows}

    def _keyword_tool(self, params):
        rows = {}
        for hint in [h for h in (params.get("hintKeywords") or "").split(",") if h]:
            rnd = random.Random(zlib.crc32(hint.encode()))
            base = rnd.randint(2000, 30000)
            variants = [(hint, 1.0), (f"겨울{hint}", 0.45), (f"{hint}추천", 0.12), (f"여성{hint}", 0.2), (f"남자{hint}", 0.15),
                        (f"극세사{hint}", 0.08), (f"{hint}세트", 0.06), (f"따뜻한{hint}", 0.03), (f"기모{hint}", 0.05),
                        (f"사무실{hint}", 0.025), ("겨울", 9.0), ("방한용품", 1.6)]
            for word, share in variants:
                total = max(10, int(base * share * rnd.uniform(0.7, 1.3)))
                mobile = int(total * rnd.uniform(0.72, 0.9))
                comp = "높음" if total > 15000 else "중간" if total > 2500 else "낮음"
                rows.setdefault(word, {"relKeyword": word, "monthlyPcQcCnt": total - mobile, "monthlyMobileQcCnt": mobile,
                                       "compIdx": comp, "plAvgDepth": rnd.randint(3, 15),
                                       "monthlyAvePcClkCnt": round((total - mobile) * 0.004, 1),
                                       "monthlyAveMobileClkCnt": round(mobile * 0.006, 1)})
        return {"keywordList": list(rows.values())}

    def call(self, method, uri, params=None, body=None):
        params = params or {}
        if method != "GET":
            raise self.ads.AdsError("Demo desk: the ad account is not connected, so nothing was changed.")
        if uri == "/ncc/campaigns":
            return [self._campaign(c) for c in self.data["campaigns"]]
        if uri == "/ncc/adgroups":
            return [self._status(g) for g in self.data["adgroups"] if g["nccCampaignId"] == params.get("nccCampaignId")]
        if uri == "/ncc/ads":
            return [self._status(a) for a in self.data["ads"] if a["nccAdgroupId"] == params.get("nccAdgroupId")]
        if uri == "/ncc/keywords":
            return [self._status(k) for k in self.data["keywords"] if k["nccAdgroupId"] == params.get("nccAdgroupId")]
        if uri == "/ncc/channels":
            return self.data["channels"]
        if uri == "/billing/bizmoney":
            return {"bizmoney": self.data["bizmoney"]}
        if uri == "/stats":
            return self._stats(params)
        if uri == "/keywordstool":
            return self._keyword_tool(params)
        for kind, key in (("campaigns", "nccCampaignId"), ("adgroups", "nccAdgroupId"), ("ads", "nccAdId"),
                          ("keywords", "nccKeywordId")):
            m = re.fullmatch(rf"/ncc/{kind}/([\w-]+)", uri)
            if m:
                return self._one(kind, key, m[1])
        raise self.ads.AdsError(f"Demo desk: no stand-in for {uri}")


def fake_search(keyword, market="dome", size=10, max_moq=None):
    """A made-up supplier catalogue: the same keyword always gives the same items."""
    import sourcing
    rnd = random.Random(zlib.crc32(f"{market}|{keyword}".encode()))
    variants = [("기본형", 1, False), ("2개입 세트", 1, False), ("대용량", 1, False), ("남녀공용", 1, False),
                ("[도매몰] 당일출고", 1, False), ("사업자 전용 묶음", 1, True), ("프리미엄", 3, False), ("100개 대량", 100, False)]
    items = []
    for variant, moq, business in variants[:max(1, min(int(size), len(variants)))]:
        if max_moq and moq > int(max_moq):   # Domeggook filters on the minimum order itself
            continue
        cost, shipping = rnd.randrange(15, 95) * 100, rnd.choice([0, 2500, 3000, 3000])
        no = 800000 + rnd.randrange(99999)
        items.append({"no": no, "name": f"{keyword} {variant}", "cost": cost, "shipping": shipping,
                      "landed": cost + shipping, "floor": sourcing.price_floor(cost + shipping), "moq": moq,
                      "business_only": business, "adult_only": False, "thumb": picture(keyword, f"{keyword}{no}"), "url": ""})
    return rnd.randrange(80, 3000), items


def fake_detail(no):
    rnd = random.Random(int(no))
    return {"on_sale": rnd.random() > 0.1, "images_usable": rnd.random() > 0.15, "deny_market": rnd.random() < 0.1,
            "origin": "수입산_아시아_중국", "seller_type": "", "resale_min": 0, "certified": rnd.random() > 0.5,
            "category": "", "image": ""}


def fit(words, limit):
    out = ""
    for w in words:
        if len(f"{out} {w}".strip()) > limit:
            break
        out = f"{out} {w}".strip()
    return out


MARK = "(Offline demo: no LLM is connected. This answer is put together by a fixed rule from the data the agent would read.)"


def answer_chat(text):
    from price import price_floor
    try:
        data = json.loads(text.split("DATA:\n", 1)[1].split("\n\nQUESTION:", 1)[0])
    except (IndexError, ValueError):
        return MARK
    lines = [MARK]
    on_sale = (data.get("store") or {}).get("on_sale") or []
    below = [p for p in on_sale if p.get("cost") and p["price"] < price_floor(p["cost"])]
    lines.append(f"{len(on_sale)} products are on sale." + (" Below the floor: " + "; ".join(
        f"{p['name']} at {p['price']:,} KRW (floor {price_floor(p['cost']):,})" for p in below) + "." if below else
        " Every product with a recorded cost clears its floor."))
    open_drafts = data.get("drafts") or []
    if open_drafts:
        low = min(open_drafts, key=lambda d: d["margin_pct"])
        lines.append(f"{len(open_drafts)} drafts are pending or approved; the lowest margin is draft {low['id']} "
                     f"({low['title']}) at {low['price']:,} KRW, {low['margin_pct']}% (floor {low['floor']:,}).")
    tokens = data.get("llm_tokens") or {}
    lines.append(f"Orders counted: {data.get('orders_counted', 0)}. Tokens this week: {tokens.get('used_this_week', 0):,} "
                 f"of {tokens.get('weekly_cap', 0):,}.")
    return "\n".join(lines)


def answer_description(text):
    title = text.split("Our title:", 1)[-1].split("\n", 1)[0].strip()
    return "\n".join([title[:38], "겨울철에 쓰기 좋은 상품입니다", "(데모: LLM 없이 만든 예시 문구)"])


def answer_sourcing(text):
    keyword = re.search(r"Search keyword: (.*)", text).group(1).strip()
    count = int(re.search(r"Pick at most (\d+)", text).group(1))
    pool = []
    for line in text.split("Candidates:\n", 1)[-1].splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) == 4 and parts[0].isdigit():
            pool.append((int(parts[2]), int(parts[0]), parts[1]))
    picks = []
    for landed, no, name in sorted(pool)[:count]:
        title = name if keyword.replace(" ", "") in name.replace(" ", "") else f"{keyword} {name}"
        picks.append({"no": no, "reason": "Demo stand-in: the lowest landed cost among the items that passed.",
                      "title": title[:45], "tags": [keyword.replace(" ", ""), f"겨울{keyword.replace(' ', '')}"],
                      "description": f"{title[:38]}\n겨울철에 쓰기 좋은 상품입니다\n(데모: LLM 없이 만든 예시 문구)"})
    return json.dumps(picks, ensure_ascii=False)


def answer_ad_keywords(text):
    title = re.search(r"Product title: (.*)", text).group(1).strip()
    rows = []
    for line in text.split("competition):\n", 1)[-1].splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) == 3 and parts[1].isdigit():
            rows.append((parts[0], int(parts[1]), parts[2]))
    rank = {"낮음": 0, "중간": 1, "높음": 2}
    chosen = sorted((r for r in rows if r[1] >= 50), key=lambda r: (rank.get(r[2], 1), -r[1]))[:7]
    return json.dumps({"keywords": [r[0] for r in chosen], "headline": fit(title.split(), 15), "description": "",
                       "reason": "Demo stand-in: specific keywords with low or medium competition first."},
                      ensure_ascii=False)


ANSWERS = {"chat": answer_chat, "description": answer_description, "sourcing": answer_sourcing,
           "ad_keywords": answer_ad_keywords}


def install_stand_ins():
    """Replace every outside connection with an offline stand-in. Call after prepare(), before serving."""
    import dotenv
    import dotenv.main
    dotenv.load_dotenv = dotenv.main.load_dotenv = lambda *a, **k: False   # never read backend/.env

    import ads
    import ads_manage
    import db
    import drafts
    import listing
    import llm
    import naver
    import orders
    import products
    import server
    import social
    import sourcing
    import store
    from price import price_floor

    class NotConnected(listing.ListingError):
        pass

    def no_naver():
        raise NotConnected("Demo desk: the Naver Commerce API is not connected, so nothing was sent.")
    naver.get_token = no_naver

    shop = json.loads((SEED / "demo_store.json").read_text(encoding="utf-8"))["products"]

    def snapshot(max_age=60):
        products_now = json.loads(json.dumps(shop))
        counts = {}
        for p in products_now:
            counts[p["status"]] = counts.get(p["status"], 0) + 1
        return {"count_by_status": counts, "products": products_now, "fetched_at": time.strftime("%H:%M:%S")}
    store.snapshot = snapshot
    orders.sync = lambda con, force=False: None   # the seeded orders table is all there is

    def product_read(con, origin_no):
        p = next((x for x in shop if str(x["no"]) == str(origin_no)), None)
        if p is None:
            raise products.ProductError(f"Naver did not return product {origin_no}.")
        draft_id = products.desk_draft(con, origin_no)
        d = db.get_draft(con, draft_id) if draft_id else None
        cost = p.get("cost") or (d["cost"] + d["shipping"] if d else None)
        return {"no": p["no"], "channel_no": p["channel"], "name": p["name"], "price": p["price"], "stock": p["stock"],
                "status": "SALE" if p["status"] == "HIDDEN" else p["status"],
                "display": "SUSPENSION" if p["status"] == "HIDDEN" else "ON", "image": p.get("image"),
                "intro": (d["description"] or "") if d else "", "has_intro": bool(d and d["description"]), "videos": 0,
                "cost": cost, "floor": price_floor(cost) if cost else None, "draft_id": draft_id}
    products.read = product_read

    account = FakeAdAccount(json.loads((SEED / "demo_ads.json").read_text(encoding="utf-8")), ads, ads_manage.LAST_DAY)
    ads.configured = lambda: True
    ads.call = account.call

    sourcing.search, sourcing.detail = fake_search, fake_detail

    def no_supplier(params):
        raise sourcing.SourcingError("Demo desk: the supplier API is not connected.")
    sourcing.call = no_supplier

    listing.categories = lambda: [{"id": cid, "wholeCategoryName": name, "name": name.split(">")[-1], "last": True}
                                  for cid, name in CATEGORIES]
    listing.supplier_path = lambda item_id: ["생활/건강", "겨울용품"]

    def no_register(con, draft_id, category_id, by=None, dry_run=False, display="SUSPENSION"):
        listing.approved_draft(con, draft_id)
        listing.check_category(category_id)
        raise listing.ListingError("Demo desk: nothing is sent to Naver (on the real desk this registers the product)")
    listing.register = no_register

    def fake_chat(con, messages, purpose, max_tokens=400, model=None, usage_out=None):
        with llm._cap_lock:   # the same weekly cap check as llm.chat
            used = llm.used_this_week(con)
            estimate = sum(len(m["content"]) for m in messages) + max_tokens
            if used + estimate > llm.WEEKLY_CAP:
                raise llm.TokenCapReached(f"used {used} of {llm.WEEKLY_CAP} this week; this call may need up to {estimate}")
            text = ANSWERS.get(purpose, lambda _: "[]")(messages[-1]["content"])
            prompt = sum(len(m["content"]) for m in messages) // 3
            usage = {"prompt_tokens": prompt, "completion_tokens": max(1, len(text) // 2)}
            usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            db.log_tokens(con, llm.MODEL, purpose, usage)
            if usage_out is not None:
                usage_out.update(usage)
            return text
    llm.chat = fake_chat

    drafts.generate = lambda con, csv_path=None, use_llm=True: {"created": 0, "events": [
        {"kind": "notice", "item_id": "", "message": "Demo desk: drafting from candidates.csv is switched off; use Sourcing."}]}

    def no_social(draft_id, retry=False):
        db.log_action(db.connect(), "social_error", f"draft_id={draft_id} demo desk: social posting is switched off")
    social.start = no_social

    server.GET_ROUTES["/api/egress-ip"] = lambda _q, _b: {"ip": "demo desk (no outbound calls)"}
    return server


# ---------------------------------------------------------------- main
def main():
    parser = argparse.ArgumentParser(description="Offline demo desk with sample data")
    parser.add_argument("--port", type=int, help="port to listen on (default: PORT or 8001)")
    parser.add_argument("--host", help="address to listen on (default: HOST or 127.0.0.1)")
    parser.add_argument("--keep", action="store_true", help="keep the demo database from the last session")
    args = parser.parse_args()

    path = prepare(args)
    built = build_db(path, args.keep)
    server = install_stand_ins()
    if server.HOST not in LOCAL_HOSTS and not server.APP_PASSWORD:
        raise SystemExit("Refusing to start: HOST is public but APP_PASSWORD is not set.")
    lock = "password on" if server.APP_PASSWORD else "no password (local only)"
    print(f"Demo desk on http://{server.HOST}:{server.PORT} | {lock} | reviewer: {server.REVIEWER}", flush=True)
    print(f"Database {path} ({built}).", flush=True)
    print("Offline: no keys are read; Naver, Domeggook and the LLM are stand-ins. Store and ad changes are refused.",
          flush=True)
    ThreadingHTTPServer((server.HOST, server.PORT), server.Handler).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
