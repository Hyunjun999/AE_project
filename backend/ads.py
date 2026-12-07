"""Naver search ads (ads.naver.com): spend, impressions, clicks and conversions for the desk's dashboard.

Read-only. Uses the Naver Search Ad API (https://api.searchad.naver.com), signed the way Naver's own sample
does (naver/searchad-apidoc, python-sample/examples/signaturehelper.py). Keys come from the ads system:
Tools > API manager. Put them in backend/.env:

    NAVER_AD_API_KEY=...        # "access license"
    NAVER_AD_SECRET_KEY=...     # "secret key"
    NAVER_AD_CUSTOMER_ID=...    # the ad account's customer id
    NAVER_ADS_URL=https://ads.naver.com/manage/ad-accounts/<id>/dashboard   # optional: the dashboard link

Command line:
    python ads.py               # print today's and the last 7 days' figures
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import threading
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))
BASE = "https://api.searchad.naver.com"
FIELDS = ["impCnt", "clkCnt", "salesAmt", "ccnt"]   # impressions, clicks, spend (KRW), conversions
CACHE_SECONDS = 300
KST = dt.timezone(dt.timedelta(hours=9))
_cache = {"at": 0.0, "data": None}
_lock = threading.Lock()


class AdsError(Exception):
    pass


def configured():
    return all(os.getenv(k) for k in ("NAVER_AD_API_KEY", "NAVER_AD_SECRET_KEY", "NAVER_AD_CUSTOMER_ID"))


def signature(timestamp, method, uri, secret):
    """base64(HMAC-SHA256(secret, "{timestamp}.{method}.{uri}")), as in Naver's signaturehelper.py."""
    message = f"{timestamp}.{method}.{uri}"
    return base64.b64encode(hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()).decode()


def call(method, uri, params=None, body=None):
    timestamp = str(int(time.time() * 1000))
    headers = {"Content-Type": "application/json; charset=UTF-8", "X-Timestamp": timestamp,
               "X-API-KEY": os.environ["NAVER_AD_API_KEY"], "X-Customer": str(os.environ["NAVER_AD_CUSTOMER_ID"]),
               "X-Signature": signature(timestamp, method, uri, os.environ["NAVER_AD_SECRET_KEY"])}
    try:
        r = requests.request(method, BASE + uri, params=params, json=body, headers=headers, timeout=30)
    except requests.RequestException as e:   # the message would quote the request; keep only the kind
        raise AdsError(f"Naver Ads did not answer ({type(e).__name__})")
    if r.status_code >= 400:
        try:
            body = r.json()
            detail = body.get("title") or body.get("message") or body.get("detail") or str(body)[:160]
        except ValueError:
            detail = r.text[:160]
        raise AdsError(f"Naver Ads answered {r.status_code}: {detail}")
    return r.json() if r.content else {}


def campaigns():
    """[{'id', 'name', 'type', 'paused'}]. A campaign counts as paused when Naver says PAUSED or a person switched it off."""
    return [{"id": c["nccCampaignId"], "name": c.get("name"), "type": c.get("campaignTp"),
             # stopped for good until a person acts: switched off, or its period is over (a budget-limited one restarts)
             "paused": bool(c.get("userLock")) or c.get("statusReason") == "CAMPAIGN_ENDED",
             "user_off": bool(c.get("userLock")), "status": c.get("status"), "reason": c.get("statusReason"),
             "daily_budget": c.get("dailyBudget") if c.get("useDailyBudget") else None,
             "period_end": c.get("periodEndDt") if c.get("usePeriod") else None}
            for c in call("GET", "/ncc/campaigns") if c.get("nccCampaignId")]


def campaign_ids():
    return [c["id"] for c in campaigns()]


def by_campaign(ids, since, until):
    """{campaign id: {field: value}} for since..until (dates, inclusive)."""
    if not ids:
        return {}
    rows = call("GET", "/stats", params={"ids": ",".join(ids), "fields": json.dumps(FIELDS),
                                         "timeRange": json.dumps({"since": since.isoformat(), "until": until.isoformat()})})
    out = {}
    for row in (rows.get("data") if isinstance(rows, dict) else rows) or []:
        values = {}
        for k in FIELDS:
            try:
                values[k] = float(row.get(k) or 0)
            except (TypeError, ValueError):
                values[k] = 0.0
        out[row.get("id")] = values
    return out


def totals(ids, since, until):
    """Sum the fields over all campaigns for since..until (dates, inclusive)."""
    sums = {k: 0.0 for k in FIELDS}
    for values in by_campaign(ids, since, until).values():
        for k in FIELDS:
            sums[k] += values[k]
    return {k: round(v) for k, v in sums.items()}


def shaped(t):
    clicks, shows, spend = t["clkCnt"], t["impCnt"], t["salesAmt"]
    return {"impressions": shows, "clicks": clicks, "spend": spend, "conversions": t["ccnt"],
            "ctr": round(clicks / shows * 100, 2) if shows else 0.0, "cpc": round(spend / clicks) if clicks else 0}


def summary(max_age=CACHE_SECONDS):
    """{'configured', 'url', 'today', 'week', 'campaigns', 'fetched_at'} or with 'error'. Never raises."""
    url = os.getenv("NAVER_ADS_URL", "")
    if not configured():
        return {"configured": False, "url": url}
    with _lock:
        if _cache["data"] is not None and time.time() - _cache["at"] < max_age:
            return _cache["data"]
        try:
            found = campaigns()
            ids = [c["id"] for c in found]
            today = dt.datetime.now(KST).date()
            since = dt.date.fromisoformat((os.getenv("ORDERS_SINCE") or "2026-11-10")[:10])   # same start as the order count
            data = {"configured": True, "url": url, "campaigns": len(ids),
                    "running": sum(1 for c in found if not c["paused"]),
                    "today": shaped(totals(ids, today, today)),
                    "week": shaped(totals(ids, today - dt.timedelta(days=6), today)),
                    "since": since.isoformat(), "period": shaped(totals(ids, since, today)),
                    "fetched_at": time.strftime("%H:%M")}
        except (AdsError, KeyError, TypeError, ValueError) as e:
            return {"configured": True, "url": url, "error": str(e) if isinstance(e, AdsError) else f"Unexpected answer ({type(e).__name__})"}
        _cache.update(at=time.time(), data=data)
        return data


RANGES = {"today": (0, "Today"), "week": (6, "Last 7 days"), "month": (29, "Last 30 days"), "quarter": (89, "Last 90 days")}
_reports = {}


def report(key="week", max_age=CACHE_SECONDS):
    """The Naver Ads page: every campaign with its figures for one period, and the totals. Never raises."""
    url = os.getenv("NAVER_ADS_URL", "")
    if key not in RANGES:
        key = "week"
    if not configured():
        return {"configured": False, "url": url}
    hit = _reports.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    days, label = RANGES[key]
    try:
        found = campaigns()
        until = dt.datetime.now(KST).date()
        since = until - dt.timedelta(days=days)
        stats = by_campaign([c["id"] for c in found], since, until)
        rows, sums = [], {k: 0.0 for k in FIELDS}
        for c in found:
            values = stats.get(c["id"], {k: 0.0 for k in FIELDS})
            for k in FIELDS:
                sums[k] += values[k]
            rows.append({**c, **shaped({k: round(v) for k, v in values.items()})})
        try:
            money = call("GET", "/billing/bizmoney").get("bizmoney")
        except AdsError:
            money = None
        data = {"configured": True, "url": url, "range": key, "label": label, "since": since.isoformat(),
                "bizmoney": round(money) if money is not None else None,
                "max_budget": int(os.getenv("NAVER_AD_MAX_DAILY_BUDGET", "10000")),
                "until": until.isoformat(), "campaigns": rows, "running": sum(1 for c in found if not c["paused"]),
                "total": shaped({k: round(v) for k, v in sums.items()}), "fetched_at": time.strftime("%H:%M")}
    except (AdsError, KeyError, TypeError, ValueError) as e:
        return {"configured": True, "url": url, "error": str(e) if isinstance(e, AdsError) else f"Unexpected answer ({type(e).__name__})"}
    _reports[key] = (time.time(), data)
    return data


def api_report(query, _body):
    """GET /api/ads?range=today|week|month|quarter"""
    return report((query.get("range") or ["week"])[0])


if __name__ == "__main__":
    print(json.dumps(summary(max_age=0), ensure_ascii=False, indent=2))
