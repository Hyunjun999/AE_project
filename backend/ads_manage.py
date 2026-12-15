"""Change the Naver search ads from the desk: campaigns, ad groups, keywords and shopping product ads.

Every change is made by a signed-in person on the Naver Ads page and logged with their name. Each update
reads the object first and sends it back with only the edited field (`?fields=...`), as Naver's API expects.
Money guards: a campaign can only run with a daily budget at or below NAVER_AD_MAX_DAILY_BUDGET (default
10,000 KRW), and no bid may exceed NAVER_AD_MAX_BID (default 1,000 KRW).
"""
import datetime as dt
import json
import os
import re

import ads
import db

MAX_DAILY_BUDGET = int(os.getenv("NAVER_AD_MAX_DAILY_BUDGET", "10000"))
MAX_BID = int(os.getenv("NAVER_AD_MAX_BID", "1000"))
MIN_BID = {"WEB_SITE": 70, "SHOPPING": 50}   # Naver's lowest bids (KRW)
STORE_URL = os.getenv("STORE_URL", "").rstrip("/")


class UnknownPath(Exception):
    """No route for this path (not LookupError: a KeyError inside a handler must not read as 'unknown path')."""


class AdsChangeError(Exception):
    pass


def _forget():
    """Figures on the page are cached; drop them after a change."""
    ads._reports.clear()
    ads._cache["data"] = None


def _log(action, detail, by):
    db.log_action(db.connect(), action, f"{detail} by={by}")


def _whole(value, what, low, high):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise AdsChangeError(f"The {what} must be a whole number of KRW.")
    if n % 10:
        raise AdsChangeError(f"The {what} must end in 0.")
    if not low <= n <= high:
        raise AdsChangeError(f"The {what} must be between {low:,} and {high:,} KRW.")
    return n


def _kst_midnight_utc(day):
    """Naver keeps campaign periods as UTC instants; a Korean day starts at 15:00 UTC the day before."""
    start = dt.datetime.combine(day, dt.time()) - dt.timedelta(hours=9)
    return start.strftime("%Y-%m-%dT%H:%M:%S.000Z")


# ---------------------------------------------------------------- money guards
def _weight(group):
    """Naver multiplies a bid by the network weight (10-500%); the highest one is what a click can cost."""
    return max(group.get("pcNetworkBidWeight") or 100, group.get("mobileNetworkBidWeight") or 100)


def _group_problems(group, include_children=True):
    """What in one ad group could cost more than MAX_BID a click."""
    problems, weight, name = [], _weight(group), group.get("name")
    if (group.get("bidAmt") or 0) * weight / 100 > MAX_BID:
        problems.append(f"ad group {name} bids {group.get('bidAmt'):,} KRW x {weight}%")
    if group.get("useCntsNetworkBidAmt") and (group.get("contentsNetworkBidAmt") or 0) > MAX_BID:
        problems.append(f"ad group {name} bids {group.get('contentsNetworkBidAmt'):,} KRW on the content network")
    if not include_children:
        return problems
    if group.get("adgroupType") == "WEB_SITE":
        for k in ads.call("GET", "/ncc/keywords", params={"nccAdgroupId": group["nccAdgroupId"]}):
            if not k.get("userLock") and not k.get("useGroupBidAmt") and (k.get("bidAmt") or 0) * weight / 100 > MAX_BID:
                problems.append(f"keyword {k.get('keyword')} bids {k.get('bidAmt'):,} KRW")
    else:
        for a in ads.call("GET", "/ncc/ads", params={"nccAdgroupId": group["nccAdgroupId"]}):
            attr = a.get("adAttr") or {}
            if not a.get("userLock") and attr.get("useGroupBidAmt") is False and (attr.get("bidAmt") or 0) * weight / 100 > MAX_BID:
                problems.append(f"a product ad in {name} bids {attr.get('bidAmt'):,} KRW")
    return problems


def _budget_problem(camp):
    if not camp.get("useDailyBudget") or (camp.get("dailyBudget") or 0) > MAX_DAILY_BUDGET:
        return f"campaign {camp.get('name')} needs a daily budget of at most {MAX_DAILY_BUDGET:,} KRW"
    return None


def _period_problem(camp):
    """A running campaign must end by the goal date, or whatever is added to it would spend after that."""
    if camp.get("userLock"):
        return None   # switched off: switching it on sets the period (set_campaign)
    limit = dt.datetime.combine(LAST_DAY + dt.timedelta(days=1), dt.time(), ads.KST)
    end = camp.get("periodEndDt") if camp.get("usePeriod") else None
    try:
        ends = dt.datetime.fromisoformat(str(end).replace("Z", "+00:00")) if end else None
    except ValueError:
        ends = None
    if ends is None or ends > limit:
        return f"campaign {camp.get('name')} runs past {LAST_DAY.isoformat()}; set its end date first (switch it off and on again)"
    return None


def _refuse(problems):
    if problems:
        raise AdsChangeError(f"Not changed, to stay within the caps ({MAX_DAILY_BUDGET:,} KRW a day, {MAX_BID:,} KRW a click): "
                             + "; ".join(problems[:6]) + (" …" if len(problems) > 6 else "") + ". Fix these first.")


def guard_campaign(camp):
    """Everything a campaign can spend must be inside the caps before it runs: its budget and every live bid."""
    problems = [p for p in [_budget_problem(camp)] if p]
    for g in ads.call("GET", "/ncc/adgroups", params={"nccCampaignId": camp["nccCampaignId"]}):
        if not g.get("userLock"):   # a switched-off group spends nothing; switching it on is checked then
            problems += _group_problems(g)
    _refuse(problems)


def guard_parent(group):
    """Switching on or adding to an ad group: its campaign's budget must be capped and it must end by the goal date."""
    camp = ads.call("GET", f"/ncc/campaigns/{group['nccCampaignId']}")
    _refuse([p for p in [_budget_problem(camp), _period_problem(camp)] if p])
    return camp


# ---------------------------------------------------------------- reading
def adgroups(campaign_id):
    groups = ads.call("GET", "/ncc/adgroups", params={"nccCampaignId": campaign_id})
    out = []
    for g in groups:
        found = ads.call("GET", "/ncc/ads", params={"nccAdgroupId": g["nccAdgroupId"]})
        out.append({"id": g["nccAdgroupId"], "name": g.get("name"), "type": g.get("adgroupType"), "bid": g.get("bidAmt"),
                    "user_off": bool(g.get("userLock")), "status": g.get("status"), "reason": g.get("statusReason"),
                    "ads": [describe_ad(a) for a in found]})
    return out


def describe_ad(a):
    kind, ad, data = a.get("type"), a.get("ad") or {}, a.get("referenceData") or {}
    if kind == "SHOPPING_PRODUCT_AD":
        text, image = data.get("productName") or data.get("productTitle"), data.get("imageUrl")
    elif kind == "RSA_AD":
        heads = [x["assetData"].get("text") for x in a.get("assets") or [] if x.get("linkType") == "HEADLINE"]
        text, image = " / ".join(h for h in heads if h)[:80], None
    else:
        text, image = " — ".join(x for x in (ad.get("headline"), ad.get("description")) if x), None
    return {"id": a.get("nccAdId"), "type": kind, "text": text, "image": image, "user_off": bool(a.get("userLock")),
            "status": a.get("status"), "review": a.get("inspectStatus"), "product": data.get("mallProductId")}


def keywords(adgroup_id):
    rows = ads.call("GET", "/ncc/keywords", params={"nccAdgroupId": adgroup_id})
    return [{"id": k["nccKeywordId"], "keyword": k.get("keyword"), "bid": k.get("bidAmt"),
             "group_bid": bool(k.get("useGroupBidAmt")), "user_off": bool(k.get("userLock")),
             "status": k.get("status"), "reason": k.get("statusReason"), "review": k.get("inspectStatus")} for k in rows]


def _list_reply(reply, id_field, label_field):
    """Naver answers 200 to a list request even when single items fail: a failed item comes back without its id
    and with resultStatus {code, message}. Returns (created items, ['label: reason'])."""
    made, failed = [], []
    for x in reply if isinstance(reply, list) else []:
        status = x.get("resultStatus")
        if x.get(id_field) and not status:
            made.append(x)
        else:
            reason = (status or {}).get("message") or "not created"
            code = (status or {}).get("code")
            failed.append(f"{x.get(label_field)}: {reason}" + (f" (Naver code {code})" if code else ""))
    return made, failed


def _create_keywords(adgroup_id, words, bid):
    """Add keywords that follow the group's bid, then read the group back. Returns (added words, ['word: reason']).
    Naver needs bidAmt on every keyword even with useGroupBidAmt: without it each keyword fails with code 3916
    inside a 200 answer and nothing is made (the winter campaign of 8 Dec ran its whole period with no keywords)."""
    reply = ads.call("POST", "/ncc/keywords", params={"nccAdgroupId": adgroup_id},
                     body=[{"nccAdgroupId": adgroup_id, "keyword": w, "bidAmt": bid, "useGroupBidAmt": True}
                           for w in words])
    made, failed = _list_reply(reply, "nccKeywordId", "keyword")
    present = keywords(adgroup_id)
    ids, texts = {k["id"] for k in present}, {k["keyword"] for k in present}
    added = [x.get("keyword") for x in made if x["nccKeywordId"] in ids or x.get("keyword") in texts]
    failed += [f"{x.get('keyword')}: accepted but not in the group when read back" for x in made
               if x.get("keyword") not in added]
    return added, failed


def keyword_tool(hint, limit=40):
    """Related keywords with monthly searches and competition, from Naver's keyword tool."""
    words = [re.sub(r"[^0-9A-Za-z가-힣]", "", w) for w in re.split(r"[,\n]", hint or "")]   # Naver refuses symbols
    words = list(dict.fromkeys(w for w in words if w))[:5]
    if not words:
        raise AdsChangeError("Type a keyword to look up.")
    answer = ads.call("GET", "/keywordstool", params={"hintKeywords": ",".join(words), "showDetail": 1})

    def count(v):   # Naver writes "< 10" for very small numbers
        try:
            return int(v)
        except (TypeError, ValueError):
            return 5
    rows = [{"keyword": r.get("relKeyword"), "pc": count(r.get("monthlyPcQcCnt")), "mobile": count(r.get("monthlyMobileQcCnt")),
             "competition": r.get("compIdx"), "ad_depth": r.get("plAvgDepth"),
             "clicks": round(float(r.get("monthlyAvePcClkCnt") or 0) + float(r.get("monthlyAveMobileClkCnt") or 0), 1)}
            for r in answer.get("keywordList") or []]
    asked = set(words)
    rows.sort(key=lambda r: (r["keyword"] not in asked, -(r["pc"] + r["mobile"])))   # what was typed comes first
    return rows[:limit]


# ---------------------------------------------------------------- campaigns
LAST_DAY = dt.date.fromisoformat(os.getenv("MISSION_DEADLINE", "2026-12-15"))   # ads never run past the goal date


def set_campaign(campaign_id, on, by, until=None):
    camp = ads.call("GET", f"/ncc/campaigns/{campaign_id}")
    if not on:
        camp["userLock"] = True
        ads.call("PUT", f"/ncc/campaigns/{campaign_id}", params={"fields": "userLock"}, body=camp)
        _forget()
        _log("ads_campaign_off", f"campaign={camp.get('name')}", by)
        return f"{camp.get('name')} is off."

    today = dt.datetime.now(ads.KST).date()
    try:
        end = dt.date.fromisoformat(until) if until else LAST_DAY
    except ValueError:
        raise AdsChangeError("The end date must look like 2026-12-15.")
    if not today <= end <= LAST_DAY:
        raise AdsChangeError(f"The end date must be between today and {LAST_DAY.isoformat()}.")
    guard_campaign(camp)
    # Lock first: with userLock off, changing the period alone would restart spending even if the last step failed.
    if not camp.get("userLock"):
        camp["userLock"] = True
        ads.call("PUT", f"/ncc/campaigns/{campaign_id}", params={"fields": "userLock"}, body=camp)
    camp.update(usePeriod=True, periodStartDt=_kst_midnight_utc(today), periodEndDt=_kst_midnight_utc(end + dt.timedelta(days=1)))
    ads.call("PUT", f"/ncc/campaigns/{campaign_id}", params={"fields": "period"}, body=camp)
    camp["userLock"] = False
    ads.call("PUT", f"/ncc/campaigns/{campaign_id}", params={"fields": "userLock"}, body=camp)
    _forget()
    _log("ads_campaign_on", f"campaign={camp.get('name')} until={end.isoformat()} budget={camp.get('dailyBudget')}", by)
    return f"{camp.get('name')} is on, running until {end.isoformat()} with up to {camp.get('dailyBudget'):,} KRW a day."


def set_budget(campaign_id, amount, by):
    amount = _whole(amount, "daily budget", 100, MAX_DAILY_BUDGET)
    camp = ads.call("GET", f"/ncc/campaigns/{campaign_id}")
    camp.update(useDailyBudget=True, dailyBudget=amount)
    ads.call("PUT", f"/ncc/campaigns/{campaign_id}", params={"fields": "budget"}, body=camp)
    _forget()
    _log("ads_budget", f"campaign={camp.get('name')} daily_budget={amount}", by)
    return f"{camp.get('name')}: daily budget {amount:,} KRW."


# ---------------------------------------------------------------- ad groups
def set_adgroup(adgroup_id, on, by):
    group = ads.call("GET", f"/ncc/adgroups/{adgroup_id}")
    if on:
        guard_parent(group)
        _refuse(_group_problems(group))
    group["userLock"] = not on
    ads.call("PUT", f"/ncc/adgroups/{adgroup_id}", params={"fields": "userLock"}, body=group)
    _forget()
    _log("ads_adgroup_on" if on else "ads_adgroup_off", f"adgroup={group.get('name')}", by)
    return f"Ad group {group.get('name')} is {'on' if on else 'off'}."


def set_adgroup_bid(adgroup_id, bid, by):
    group = ads.call("GET", f"/ncc/adgroups/{adgroup_id}")
    bid = _whole(bid, "bid", MIN_BID.get(group.get("adgroupType"), 70), MAX_BID)
    if bid * _weight(group) / 100 > MAX_BID:
        raise AdsChangeError(f"With this group's {_weight(group)}% network weight, {bid:,} KRW would cost up to "
                             f"{bid * _weight(group) // 100:,} KRW a click, above the {MAX_BID:,} KRW cap.")
    group["bidAmt"] = bid
    ads.call("PUT", f"/ncc/adgroups/{adgroup_id}", params={"fields": "bidAmt"}, body=group)
    _forget()
    _log("ads_bid", f"adgroup={group.get('name')} bid={bid}", by)
    return f"Ad group {group.get('name')}: bid {bid:,} KRW."


def channels():
    found = ads.call("GET", "/ncc/channels")
    site = next((c["nccBusinessChannelId"] for c in found if c.get("channelTp") == "SITE"), None)
    mall = next((c["nccBusinessChannelId"] for c in found if c.get("channelTp") == "MALL"), None)
    return site, mall


def product_url(channel_no):
    if not STORE_URL:
        raise AdsChangeError("STORE_URL is not set in backend/.env, so the ad cannot link to the product.")
    if not str(channel_no or "").isdigit():
        raise AdsChangeError("Choose the store product the ad links to.")
    return f"{STORE_URL}/products/{int(channel_no)}"


def create_adgroup(campaign_id, form, by):
    """A new power link ad group: name and bid, keywords, and one text ad linking to a store product."""
    camp = ads.call("GET", f"/ncc/campaigns/{campaign_id}")
    if camp.get("campaignTp") != "WEB_SITE":
        raise AdsChangeError("New ad groups can be made here only in power link campaigns.")
    _refuse([p for p in [_budget_problem(camp), _period_problem(camp)] if p])
    name = " ".join(str(form.get("name") or "").split())
    if not 1 <= len(name) <= 30:
        raise AdsChangeError("The ad group name must be 1-30 characters.")
    bid = _whole(form.get("bid"), "bid", MIN_BID["WEB_SITE"], MAX_BID)
    words = [w.strip().replace(" ", "") for w in re.split(r"[,\n]", form.get("keywords") or "") if w.strip()][:30]
    headline = " ".join(str(form.get("headline") or "").split())
    description = " ".join(str(form.get("description") or "").split())
    if not words:
        raise AdsChangeError("Add at least one keyword.")
    if not 1 <= len(headline) <= 15:
        raise AdsChangeError("The ad title must be 1-15 characters.")
    if not 20 <= len(description) <= 45:
        raise AdsChangeError("The ad description must be 20-45 characters.")
    url = product_url(form.get("product"))
    site, _ = channels()
    if not site:
        raise AdsChangeError("The ad account has no website channel for the store.")

    # A new group cannot show anything until it has keywords and an ad; if either fails, the group is removed.
    group = ads.call("POST", "/ncc/adgroups", body={"nccCampaignId": campaign_id, "name": name, "adgroupType": "WEB_SITE",
                                                     "pcChannelId": site, "mobileChannelId": site, "bidAmt": bid,
                                                     "useDailyBudget": False})
    gid = group["nccAdgroupId"]
    try:
        added, not_added = _create_keywords(gid, words, bid)
        if not added:
            raise AdsChangeError("Naver made none of the keywords: " + "; ".join(not_added)[:200])
        ads.call("POST", "/ncc/ads", body={"nccAdgroupId": gid, "type": "TEXT_45", "ad": {
            "headline": headline, "description": description, "pc": {"final": url}, "mobile": {"final": url}}})
    except Exception as e:
        try:
            ads.call("DELETE", f"/ncc/adgroups/{gid}")
            undone = "and the half-made group was removed"
        except Exception:
            undone = f"and the half-made group {name} could not be removed: delete it in Naver Ads"
        _forget()
        _log("ads_adgroup_new_failed", f"campaign={camp.get('name')} adgroup={name} {undone}", by)
        raise AdsChangeError(f"The ad group was not made ({e}), {undone}.")
    _forget()
    missed = f" not_added={len(not_added)}" if not_added else ""
    _log("ads_adgroup_new", f"campaign={camp.get('name')} adgroup={name} bid={bid} keywords={len(added)}{missed}", by)
    note = f" Not added: {'; '.join(not_added)[:200]}." if not_added else ""
    return (f"Ad group {name} made with {len(added)} keyword{'s' if len(added) > 1 else ''} and one ad.{note} "
            "Naver reviews new ads before they run.")


# ---------------------------------------------------------------- keywords
def add_keywords(adgroup_id, words, by):
    words = [w.strip().replace(" ", "") for w in (words if isinstance(words, list) else re.split(r"[,\n]", words or "")) if str(w).strip()][:50]
    if not words:
        raise AdsChangeError("Choose at least one keyword.")
    group = ads.call("GET", f"/ncc/adgroups/{adgroup_id}")
    if group.get("adgroupType") != "WEB_SITE":
        raise AdsChangeError("Keywords belong to power link ad groups only.")
    guard_parent(group)
    _refuse(_group_problems(group, include_children=False))
    existing = {k["keyword"] for k in keywords(adgroup_id)}
    new = [w for w in dict.fromkeys(words) if w not in existing]
    if not new:
        return "Those keywords are already in this ad group."
    added, not_added = _create_keywords(adgroup_id, new, group.get("bidAmt") or MIN_BID["WEB_SITE"])
    _forget()
    if not added:
        _log("ads_keywords_failed", f"adgroup={group.get('name')} {'; '.join(not_added)[:120]}", by)
        raise AdsChangeError("Naver added none of the keywords: " + "; ".join(not_added)[:200])
    _log("ads_keywords_added", f"adgroup={group.get('name')} keywords={','.join(added)[:120]}"
         + (f" not_added={len(not_added)}" if not_added else ""), by)
    note = f" Not added: {'; '.join(not_added)[:200]}." if not_added else ""
    return f"Added {len(added)} keyword{'s' if len(added) > 1 else ''} to {group.get('name')}.{note}"


def set_keyword(keyword_id, action, value, by):
    k = ads.call("GET", f"/ncc/keywords/{keyword_id}")
    if action == "delete":
        ads.call("DELETE", f"/ncc/keywords/{keyword_id}")
        _forget()
        _log("ads_keyword_deleted", f"keyword={k.get('keyword')}", by)
        return f"Removed {k.get('keyword')}."
    if action in ("on", "off"):
        if action == "on":
            group = ads.call("GET", f"/ncc/adgroups/{k['nccAdgroupId']}")
            guard_parent(group)
            own = (k.get("bidAmt") or 0) if not k.get("useGroupBidAmt") else (group.get("bidAmt") or 0)
            if own * _weight(group) / 100 > MAX_BID:
                raise AdsChangeError(f"{k.get('keyword')} would bid {own:,} KRW x {_weight(group)}%, above the {MAX_BID:,} KRW cap; lower the bid first.")
        k["userLock"] = action == "off"
        ads.call("PUT", f"/ncc/keywords/{keyword_id}", params={"fields": "userLock"}, body=k)
        _forget()
        _log(f"ads_keyword_{action}", f"keyword={k.get('keyword')}", by)
        return f"{k.get('keyword')} is {action}."
    if action == "bid":
        if value in (None, "", "group"):
            k.update(useGroupBidAmt=True)
            label = "the group's bid"
        else:
            k.update(bidAmt=_whole(value, "bid", MIN_BID["WEB_SITE"], MAX_BID), useGroupBidAmt=False)
            group = ads.call("GET", f"/ncc/adgroups/{k['nccAdgroupId']}")
            if k["bidAmt"] * _weight(group) / 100 > MAX_BID:
                raise AdsChangeError(f"With the group's {_weight(group)}% network weight that bid is above the {MAX_BID:,} KRW cap.")
            label = f"{k['bidAmt']:,} KRW"
        ads.call("PUT", f"/ncc/keywords/{keyword_id}", params={"fields": "bidAmt"}, body=k)
        _forget()
        _log("ads_keyword_bid", f"keyword={k.get('keyword')} bid={label}", by)
        return f"{k.get('keyword')} now bids {label}."
    raise AdsChangeError(f"Unknown keyword action '{action}'.")


# ---------------------------------------------------------------- new campaigns with several products
def _fit(words, limit):
    """Join words until the limit; never cut a word in half."""
    out = ""
    for w in words:
        nxt = f"{out} {w}".strip()
        if len(nxt) > limit:
            break
        out = nxt
    return out


def product_suggestions(channel_nos):
    """Starting values for ads about these store products: group name, keywords, ad title and description,
    taken from the desk draft each product was listed from (its search keyword, tags and introduction)."""
    import json as _json
    import store
    shop = store.snapshot()
    by_channel = {str(p.get("channel")): p for p in shop.get("products") or []}
    con = db.connect()
    drafts_by_channel = {}
    for row in con.execute(db.DRAFT_SELECT + "WHERE d.status = 'published'"):
        try:
            drafts_by_channel[str(_json.loads(row["listing"]).get("channel_product_no"))] = row
        except (TypeError, ValueError):
            pass
    out = []
    for no in [str(n) for n in channel_nos][:20]:
        p, d = by_channel.get(no), drafts_by_channel.get(no)
        if not p:
            continue
        title = p.get("name") or ""
        words = title.split()
        tags = _json.loads(d["tags"]) if d and d["tags"] else []
        main = (d["keyword1"] or "").replace(" ", "") if d else ""
        # The search keyword, the word before it in the title joined to it (극세사+수면바지), and tags of 3+ letters:
        # one-word tags such as 여성 or 겨울 are broad and dear.
        pairs = [words[i - 1] + w for i, w in enumerate(words) if i and main and main in w]
        keywords = list(dict.fromkeys(k for k in [main] + pairs + [t.replace(" ", "") for t in tags if len(t.replace(" ", "")) >= 3] if k))
        intro = [x.strip() for x in ((d["description"] if d else "") or "").splitlines() if x.strip()]
        description = _fit(", ".join(intro).replace(",", " ").split(), 45) if intro else _fit(words, 45)
        if len(description) < 20:
            description = _fit((description + " 스마트스토어 무료배송 상품").split(), 45)
        out.append({"channel": no, "name": title, "price": p.get("price"), "image": p.get("image"),
                    "group_name": _fit(words, 20) or title[:20], "keywords": keywords[:10],
                    "headline": _fit(words, 15) or title[:15], "description": description})
    return out


BROAD_WORDS = {
    "겨울", "여름", "봄", "가을", "사계절", "방한", "보온", "여성", "남성", "여자", "남자", "남녀", "남녀공용", "공용", "아동",
    "키즈", "간편", "예쁜", "귀여운", "감성", "따뜻한", "신상", "인기", "대용량", "미니", "데일리", "고급", "실내", "실외", "홈",
    "세트", "무료배송", "초경량", "사무실", "캠핑", "선물", "정품", "빅사이즈", "오버핏", "국내", "카페", "가정용", "휴대용",
}

AGENT_SYSTEM = (
    "You choose Naver search ad keywords and write the ad for one product of a small Korean smartstore. "
    "From the candidate list, pick 5 to 10 keywords that a shopper looking for exactly this product would type. "
    "Prefer specific, longer keywords that still have real monthly searches and low or medium competition (낮음 or 중간) "
    "over broad, very competitive ones (높음). Never pick brand names, other kinds of products, or keywords about a "
    "different item. Then write a Korean ad title of at most 15 characters and a Korean ad description of 20 to 45 "
    "characters that say what the product is and one real benefit from the title or introduction. No superlatives, no "
    "price, and none of 최고, 1위, 최저가, 특가, 정품, 100%. "
    'Answer with JSON only: {"keywords": ["..."], "headline": "...", "description": "...", "reason": "one short English sentence"}'
)


def _first_object(text):
    """The first JSON object in a reply, ignoring words or code fences around it."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text or ""):
        if ch == "{":
            try:
                found, _ = decoder.raw_decode(text, i)
            except ValueError:
                continue
            if isinstance(found, dict):
                return found
    return None


def agent_ad(channel_no, by):
    """Keywords chosen by the agent from Naver's keyword tool (real monthly searches and competition), with an ad
    title and description. Spends about 700-1,000 LLM tokens; changes nothing in the ad account."""
    import json as _json
    import llm
    found = product_suggestions([channel_no])
    if not found:
        raise AdsChangeError("That product is not on sale in the store.")
    s = found[0]
    title, intro = s["name"], s["description"]
    words = list(dict.fromkeys(w for w in (re.sub(r"[^0-9A-Za-z가-힣]", "", x) for x in title.split())
                               if len(w) >= 2 and not re.search(r"\d", w)))   # sizes like 80x135 or 320ml are not searched
    # The product's own words: its draft keywords (the sourcing search word first) and the title's product words.
    # Season, gender, place and praise words (겨울, 여성, 사무실, 예쁜) are broad and count for little.
    own = [k.lower() for k in s["keywords"][:3]]
    terms = [w.lower() for w in words if w.lower() not in BROAD_WORDS]
    broad = [w.lower() for w in words if w.lower() in BROAD_WORDS]
    pairs = [(a + b).lower() for a, b in zip(words, words[1:])]
    # Korean titles end with the product noun, and longer words are more specific: those go to Naver as hints.
    hints = list(dict.fromkeys(own + [w for w in terms[::-1] if len(w) >= 3] + terms[::-1]))[:5]
    found_rows = keyword_tool(",".join(hints), limit=1000)

    def score(row):
        k = row["keyword"].lower()
        return 2 * any(o in k for o in own) + sum(1 for t in terms if t in k) + 0.3 * sum(1 for b in broad if b in k)
    def searches(row):
        return row["pc"] + row["mobile"]
    # Naver returns hundreds of related words, the biggest of them broad (겨울 brings 겨울패딩): a word must name the
    # product or share its words. The product's exact words and title word pairs Naver knows come first.
    exact = sorted((r for r in found_rows if r["keyword"].lower() in set(own + terms + pairs)), key=searches, reverse=True)[:10]
    related = sorted((r for r in found_rows if score(r) >= 1), key=lambda r: (-int(score(r)), -searches(r)))
    candidates = list({r["keyword"]: r for r in exact + related}.values())[:30]
    if len(candidates) < 5:
        raise AdsChangeError("Naver's keyword tool found too few keywords for this product; fill them in by hand.")
    lines = "\n".join(f"{c['keyword']} | {c['pc'] + c['mobile']} | {c['competition'] or '-'}" for c in candidates)
    con = db.connect()
    usage = {}
    try:
        text = llm.chat(con, [{"role": "system", "content": AGENT_SYSTEM},
                              {"role": "user", "content": f"Product title: {title}\nIntroduction: {intro}\n"
                                                          f"Candidates (keyword | monthly searches | competition):\n{lines}"}],
                        purpose="ad_keywords", max_tokens=350, usage_out=usage)
    except llm.TokenCapReached as e:
        raise AdsChangeError(f"Weekly token cap reached. ({e})")
    except Exception as e:   # network trouble or an empty answer
        raise AdsChangeError(f"The agent could not answer ({type(e).__name__}). Fill the keywords in by hand.")
    used = int(usage.get("total_tokens") or (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0))
    answer = _first_object(text)
    by_word = {c["keyword"].lower(): c for c in candidates}
    raw = answer.get("keywords") if answer else None
    if isinstance(raw, str):
        raw = re.split(r"[,\n]", raw)
    picked = []
    for k in raw if isinstance(raw, list) else []:
        word = str(k).split("|")[0].replace(" ", "").lower()   # the model may copy a whole candidate line
        if word in by_word and by_word[word]["keyword"] not in picked:
            picked.append(by_word[word]["keyword"])   # only words Naver knows, with their figures
    picked = picked[:10]
    if not picked:
        _log("ads_agent_keywords", f"product={channel_no} keywords=0 tokens={used} (unusable answer)", by)
        raise AdsChangeError(f"The agent's answer had no keywords from Naver's list ({used} tokens). "
                             "The suggested keywords are kept; ask again or edit them by hand.")
    banned = ["최고", "1위", "최저가", "특가", "정품", "100%"]
    headline = " ".join(str(answer.get("headline") or "").split())
    description = " ".join(str(answer.get("description") or "").split())
    reason = str(answer.get("reason") or "")[:200]
    if not headline or len(headline) > 15 or any(b in headline for b in banned):
        headline = s["headline"]
    if not 20 <= len(description) <= 45 or any(b in description for b in banned):
        description = s["description"]
    _log("ads_agent_keywords", f"product={channel_no} keywords={len(picked)} tokens={used}", by)
    return {"keywords": [{"keyword": k, "searches": by_word[k.lower()]["pc"] + by_word[k.lower()]["mobile"],
                          "competition": by_word[k.lower()]["competition"]} for k in picked],
            "headline": headline, "description": description, "reason": reason,
            "tokens": used, "week": llm.used_this_week(con), "cap": llm.WEEKLY_CAP}


def create_campaign(form, by):
    """A new campaign with one ad group per chosen product (power link) or one group with all products (shopping).
    It is made switched off; a person switches it on with the usual confirmation."""
    kind = form.get("type")
    if kind not in ("WEB_SITE", "SHOPPING"):
        raise AdsChangeError("Choose power link or shopping.")
    name = " ".join(str(form.get("name") or "").split())
    if not 1 <= len(name) <= 30:
        raise AdsChangeError("The campaign name must be 1-30 characters.")
    budget = _whole(form.get("daily_budget"), "daily budget", 100, MAX_DAILY_BUDGET)
    bid = _whole(form.get("bid"), "bid", MIN_BID[kind], MAX_BID)
    today = dt.datetime.now(ads.KST).date()
    try:
        end = dt.date.fromisoformat(form.get("until") or LAST_DAY.isoformat())
    except ValueError:
        raise AdsChangeError("The end date must look like 2026-12-15.")
    if not today <= end <= LAST_DAY:
        raise AdsChangeError(f"The end date must be between today and {LAST_DAY.isoformat()}.")
    items = [x for x in (form.get("products") or []) if isinstance(x, dict)][:20]
    if not items:
        raise AdsChangeError("Choose at least one product.")
    if kind == "SHOPPING":
        keys = [str(x.get("reference_key") or "").strip() for x in items]
        if not all(k.isdigit() and 8 <= len(k) <= 14 for k in keys):
            raise AdsChangeError("Every product needs its Naver Shopping number (8-14 digits).")
    site, mall = channels()
    if (kind == "WEB_SITE" and not site) or (kind == "SHOPPING" and not mall):
        raise AdsChangeError("The ad account has no store channel for this kind of campaign.")

    camp = ads.call("POST", "/ncc/campaigns", body={
        "customerId": int(os.getenv("NAVER_AD_CUSTOMER_ID", "0")), "name": name, "campaignTp": kind,
        "useDailyBudget": True, "dailyBudget": budget, "deliveryMethod": "STANDARD", "usePeriod": True,
        "periodStartDt": _kst_midnight_utc(today), "periodEndDt": _kst_midnight_utc(end + dt.timedelta(days=1))})
    cid = camp["nccCampaignId"]
    try:   # switched off before anything that could show is added
        fresh = ads.call("GET", f"/ncc/campaigns/{cid}")
        fresh["userLock"] = True
        ads.call("PUT", f"/ncc/campaigns/{cid}", params={"fields": "userLock"}, body=fresh)
    except Exception as e:
        try:
            ads.call("DELETE", f"/ncc/campaigns/{cid}")
        except Exception:
            _log("ads_campaign_new_failed", f"campaign={name} left in the account: could not switch it off or remove it", by)
            raise AdsChangeError(f"Campaign {name} was made but could not be switched off or removed ({e}). It has no ads, "
                                 "so it spends nothing, but switch it off or delete it in Naver Ads before trying again.")
        raise AdsChangeError(f"The campaign was not made: it could not be switched off first ({e}).")

    made, failed = 0, []
    if kind == "WEB_SITE":
        for item in items:
            try:
                create_adgroup(cid, {**item, "bid": bid}, by)
                made += 1
            except (AdsChangeError, ads.AdsError) as e:
                failed.append(f"{item.get('name') or item.get('product')}: {str(e).rstrip('.')}")
    else:
        try:
            group = ads.call("POST", "/ncc/adgroups", body={"nccCampaignId": cid, "name": _fit(name.split(), 30) or name,
                                                             "adgroupType": "SHOPPING", "pcChannelId": mall,
                                                             "mobileChannelId": mall, "bidAmt": bid, "useDailyBudget": False})
            try:
                reply = ads.call("POST", "/ncc/ads", params={"isList": "true"}, body=[
                    {"nccAdgroupId": group["nccAdgroupId"], "type": "SHOPPING_PRODUCT_AD", "referenceKey": k, "ad": {},
                     "adAttr": {"bidAmt": bid, "useGroupBidAmt": True}} for k in keys])
                added, not_added = _list_reply(reply, "nccAdId", "referenceKey")   # 200 can carry failed items
                if not added:
                    raise AdsChangeError("Naver added none of the products: " + ("; ".join(not_added) or "no answer")[:200])
                made = len(added)
                failed += not_added
            except Exception:
                ads.call("DELETE", f"/ncc/adgroups/{group['nccAdgroupId']}")
                raise
        except (AdsChangeError, ads.AdsError) as e:
            failed.append(str(e))
    _forget()
    _log("ads_campaign_new", f"campaign={name} type={kind} budget={budget} until={end.isoformat()} products={made}/{len(items)}", by)
    note = f" Not added: {'; '.join(failed)[:300]}." if failed else ""
    return (f"Made campaign {name}, switched off, with {made} of {len(items)} products.{note} "
            "Switch it on from the list when you are ready; Naver reviews new ads first.")


# ---------------------------------------------------------------- shopping product ads
def add_product_ad(adgroup_id, reference_key, by):
    """Advertise one store product in a shopping ad group. Naver's API cannot look up a product's Naver Shopping
    number (nvMid) from the store's product number, so a person copies it from Naver Ads or Naver Shopping."""
    key = str(reference_key or "").strip()
    if not key.isdigit() or not 8 <= len(key) <= 14:
        raise AdsChangeError("Type the product's Naver Shopping number (8-14 digits).")
    group = ads.call("GET", f"/ncc/adgroups/{adgroup_id}")
    if group.get("adgroupType") != "SHOPPING":
        raise AdsChangeError("Product ads belong to shopping ad groups only.")
    guard_parent(group)
    _refuse(_group_problems(group, include_children=False))
    existing = ads.call("GET", "/ncc/ads", params={"nccAdgroupId": adgroup_id})
    if any(str(a.get("referenceKey")) == key for a in existing):
        return "That product is already advertised in this group."
    reply = ads.call("POST", "/ncc/ads", params={"isList": "true"},   # Naver takes shopping ads only as a list
                     body=[{"nccAdgroupId": adgroup_id, "type": "SHOPPING_PRODUCT_AD", "referenceKey": key, "ad": {},
                            "adAttr": {"bidAmt": group.get("bidAmt") or MIN_BID["SHOPPING"], "useGroupBidAmt": True}}])
    made, failed = _list_reply(reply, "nccAdId", "referenceKey")   # a 200 answer can still carry a failed item
    if not made:
        _forget()
        raise AdsChangeError("Naver did not add the product: " + ("; ".join(failed) or "no answer")[:200])
    title = (made[0].get("referenceData") or {}).get("productName") or key
    _forget()
    _log("ads_product_ad_added", f"adgroup={group.get('name')} product={key} {title[:40]}", by)
    return f"Added {title} to {group.get('name')}. Naver reviews it before it shows."


# ---------------------------------------------------------------- ads (on/off)
def set_ad(ad_id, on, by):
    a = ads.call("GET", f"/ncc/ads/{ad_id}")
    if on:
        group = ads.call("GET", f"/ncc/adgroups/{a['nccAdgroupId']}")
        guard_parent(group)
        attr = a.get("adAttr") or {}
        own = attr.get("bidAmt") if attr.get("useGroupBidAmt") is False else group.get("bidAmt")
        if (own or 0) * _weight(group) / 100 > MAX_BID:
            raise AdsChangeError(f"This ad would bid {own:,} KRW x {_weight(group)}%, above the {MAX_BID:,} KRW cap; lower the bid first.")
    a["userLock"] = not on
    ads.call("PUT", f"/ncc/ads/{ad_id}", params={"fields": "userLock"}, body=a)
    _forget()
    _log("ads_ad_on" if on else "ads_ad_off", f"ad={ad_id} type={a.get('type')}", by)
    return f"Ad {'on' if on else 'off'}."


# ---------------------------------------------------------------- one entry point for server.py
ROUTES_GET = [
    (re.compile(r"^/api/ads/campaigns/([\w-]+)/adgroups$"), lambda m, q, b: adgroups(m[1])),
    (re.compile(r"^/api/ads/adgroups/([\w-]+)/keywords$"), lambda m, q, b: keywords(m[1])),
    (re.compile(r"^/api/ads/keyword-tool$"), lambda m, q, b: keyword_tool((q.get("hint") or [""])[0])),
    (re.compile(r"^/api/ads/product-suggestions$"), lambda m, q, b: product_suggestions((q.get("channels") or [""])[0].split(","))),
]


def _campaign_post(m, q, b):
    action, by = b.get("action"), b["_user"]
    if action in ("on", "off"):
        return set_campaign(m[1], action == "on", by, b.get("until") or None)
    if action == "budget":
        return set_budget(m[1], b.get("amount"), by)
    raise AdsChangeError(f"Unknown campaign action '{action}'.")


def _adgroup_post(m, q, b):
    action, by = b.get("action"), b["_user"]
    if action in ("on", "off"):
        return set_adgroup(m[1], action == "on", by)
    if action == "bid":
        return set_adgroup_bid(m[1], b.get("bid"), by)
    raise AdsChangeError(f"Unknown ad group action '{action}'.")


ROUTES_POST = [
    (re.compile(r"^/api/ads/campaigns$"), lambda m, q, b: create_campaign(b, b["_user"])),
    (re.compile(r"^/api/ads/campaigns/([\w-]+)$"), _campaign_post),
    (re.compile(r"^/api/ads/campaigns/([\w-]+)/adgroups$"), lambda m, q, b: create_adgroup(m[1], b, b["_user"])),
    (re.compile(r"^/api/ads/adgroups/([\w-]+)$"), _adgroup_post),
    (re.compile(r"^/api/ads/adgroups/([\w-]+)/keywords$"), lambda m, q, b: add_keywords(m[1], b.get("keywords"), b["_user"])),
    (re.compile(r"^/api/ads/keywords/([\w-]+)$"), lambda m, q, b: set_keyword(m[1], b.get("action"), b.get("bid"), b["_user"])),
    (re.compile(r"^/api/ads/ads/([\w-]+)$"), lambda m, q, b: set_ad(m[1], b.get("action") == "on", b["_user"])),
    (re.compile(r"^/api/ads/adgroups/([\w-]+)/products$"), lambda m, q, b: add_product_ad(m[1], b.get("reference_key"), b["_user"])),
]


# POST routes that change nothing in the ad account (they only spend LLM tokens): allowed on a preview desk too.
ROUTES_POST_SAFE = [
    (re.compile(r"^/api/ads/agent-keywords$"), lambda m, q, b: agent_ad(b.get("channel"), b["_user"])),
]


def dispatch(method, path, query, body, dry_run=False):
    """Run the matching route. Returns {"result"} or {"message"}; raises AdsChangeError / ads.AdsError / UnknownPath."""
    if not ads.configured():
        raise AdsChangeError("The ad account is not connected (NAVER_AD_* keys in backend/.env).")
    for pattern, handler in (ROUTES_GET if method == "GET" else ROUTES_POST_SAFE):
        m = pattern.match(path)
        if m:
            out = handler(m, query, body)
            return {"message": out} if isinstance(out, str) else {"result": out}
    for pattern, handler in ([] if method == "GET" else ROUTES_POST):
        m = pattern.match(path)
        if m:
            if dry_run:
                raise AdsChangeError("This is a preview desk (LISTING_DRY_RUN=1): ad changes are switched off.")
            out = handler(m, query, body)
            return {"message": out} if isinstance(out, str) else {"result": out}
    raise UnknownPath(path)
