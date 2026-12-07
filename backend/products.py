"""Edit or delete a product that is already in the store, from the desk (for teammates without store-centre access).

Every change is made by a signed-in person on the Store page and logged with their name. Reads and writes go
through the Naver Commerce API: GET, then PUT the whole product back with the edited fields; DELETE removes it.
"""
import html
import json
import re
import sqlite3
import time

import db
import drafts
import listing
import store
from price import price_floor

# The introduction block listing.intro_html() puts at the top of a product page. Naver keeps it as sent.
# Loose on spacing, in case an editor rewrote the style attribute; anchored at the start of the page.
INTRO = re.compile(r'^\s*<div[^>]*max-width:\s*860px[^>]*>.*?</ul>\s*</div>', re.S | re.I)
# One iframe at a time: self-closing, or up to its own closing tag without crossing into another iframe.
IFRAME = re.compile(r"<iframe\b[^>]*/>|<iframe\b[^>]*>(?:(?!<iframe\b).)*?</iframe>|<iframe\b[^>]*>", re.I | re.S)
MAX_NAME = 100   # Naver's limit for a product name
DISPLAY = ("ON", "SUSPENSION")


class ProductError(Exception):
    pass


def fetch(origin_no):
    data = listing.naver("GET", f"/v2/products/origin-products/{int(origin_no)}")
    if "originProduct" not in data:
        raise ProductError(f"Naver did not return product {origin_no}.")
    data.setdefault("smartstoreChannelProduct", {})
    return data


def desk_write(con, sql_and_args, action, detail):
    """Desk records after a store change. The store has changed either way, so a locked database is retried."""
    for attempt in range(4):
        try:
            for sql, args in sql_and_args:
                con.execute(sql, args)
            con.commit()
            db.log_action(con, action, detail)
            return True
        except sqlite3.OperationalError:
            con.rollback()
            time.sleep(2)
    return False


def discount_of(origin, price):
    """The immediate discount buyers get, in KRW (0 when there is none)."""
    policy = ((origin.get("customerBenefit") or {}).get("immediateDiscountPolicy") or {}).get("discountMethod") or {}
    value = policy.get("value") or 0
    if policy.get("unitType") == "PERCENT":
        return round(price * float(value) / 100)
    return int(value) if policy.get("unitType") == "WON" else 0


def channel_no_of(con, origin_no, data):
    """The store number (what the store centre shows). Naver's single-product answer leaves it out,
    so it comes from the store list, or from the desk draft the product was listed from."""
    number = data["smartstoreChannelProduct"].get("channelProductNo")
    if number:
        return number
    shop = store.snapshot()
    for product in shop.get("products") or []:
        if str(product.get("no")) == str(origin_no) and product.get("channel"):
            return product["channel"]
    draft_id = desk_draft(con, origin_no)
    if draft_id:
        row = con.execute("SELECT listing FROM drafts WHERE id = ?", (draft_id,)).fetchone()
        return json.loads(row["listing"]).get("channel_product_no")
    return None


def intro_lines(detail):
    match = INTRO.match(detail or "")
    if not match:
        return ""
    return "\n".join(html.unescape(re.sub(r"<[^>]+>", "", li)).strip()
                     for li in re.findall(r"<li[^>]*>(.*?)</li>", match.group(0), re.S))


def cost_of(origin):
    codes = origin.get("detailAttribute", {}).get("sellerCodeInfo", {})
    return store.cost_from_codes(codes)


def desk_draft(con, origin_no):
    """The desk draft this product was listed from, if any."""
    for row in con.execute("SELECT id, listing FROM drafts WHERE status = 'published' AND listing IS NOT NULL"):
        try:
            if str(json.loads(row["listing"]).get("origin_product_no")) == str(origin_no):
                return row["id"]
        except ValueError:
            continue
    return None


def read(con, origin_no):
    data = fetch(origin_no)
    origin, channel = data["originProduct"], data["smartstoreChannelProduct"]
    detail = origin.get("detailContent") or ""
    cost = cost_of(origin)
    return {
        "no": int(origin_no), "channel_no": channel_no_of(con, origin_no, data),
        "name": origin.get("name"), "price": origin.get("salePrice"), "stock": origin.get("stockQuantity"),
        "status": origin.get("statusType"), "display": channel.get("channelProductDisplayStatusType"),
        "image": ((origin.get("images") or {}).get("representativeImage") or {}).get("url"),
        "intro": intro_lines(detail), "has_intro": bool(INTRO.match(detail)),
        "videos": len(IFRAME.findall(detail)), "cost": cost, "floor": price_floor(cost) if cost else None,
        "draft_id": desk_draft(con, origin_no),
    }


def update(con, origin_no, changes, by):
    """Apply the edited fields. Returns (message, the product as read back)."""
    data = fetch(origin_no)
    origin, channel = data["originProduct"], data["smartstoreChannelProduct"]
    detail = origin.get("detailContent") or ""
    done = []

    name = changes.get("name")
    if name is not None and " ".join(str(name).split()) != origin.get("name"):
        name = " ".join(str(name).split())
        if not name or len(name) > MAX_NAME:
            raise ProductError(f"The title must be 1-{MAX_NAME} characters.")
        banned = [w for w in drafts.BANNED if w in name]
        if banned:
            raise ProductError("The title uses a banned claim: " + ", ".join(banned))
        origin["name"] = name
        done.append("title")

    if changes.get("price") not in (None, ""):
        try:
            price = int(changes["price"])
        except (TypeError, ValueError):
            raise ProductError("The price must be a whole number of KRW.")
        cost = cost_of(origin)
        paid = price - discount_of(origin, price)   # what a buyer pays after the store's immediate discount
        if cost and paid < price_floor(cost):
            raise ProductError(f"{paid} KRW (after any discount) is below this product's floor of "
                               f"{price_floor(cost)} KRW (cost {cost}).")
        if price < 100 or price % 10:
            raise ProductError("The price must be at least 100 KRW and end in 0.")
        if price != origin.get("salePrice"):
            origin["salePrice"] = price
            done.append("price")

    if changes.get("stock") not in (None, ""):
        try:
            stock = int(changes["stock"])
        except (TypeError, ValueError):
            raise ProductError("The stock must be a whole number.")
        if not 0 <= stock <= 99999:
            raise ProductError("The stock must be between 0 and 99,999.")
        if stock != origin.get("stockQuantity"):
            origin["stockQuantity"] = stock
            done.append("stock")

    display = changes.get("display")
    if display is not None:
        if display not in DISPLAY:
            raise ProductError(f"Unknown display setting '{display}'.")
        if display != channel.get("channelProductDisplayStatusType"):
            channel["channelProductDisplayStatusType"] = display
            done.append("shown" if display == "ON" else "hidden")

    body = INTRO.sub("", detail, count=1)
    intro = changes.get("intro")
    if intro is not None:
        intro = "\n".join(line.strip() for line in str(intro).splitlines() if line.strip())
        problems = drafts.check_description(intro)
        if problems:
            raise ProductError("The introduction breaks a rule: " + "; ".join(problems))
    else:
        intro = intro_lines(detail)
    if changes.get("remove_videos") and IFRAME.search(body):
        body = IFRAME.sub("", body)
        done.append("videos removed")
    new_detail = listing.intro_html(origin["name"], intro) + body
    if new_detail != detail:
        origin["detailContent"] = new_detail
        if changes.get("intro") is not None and intro != intro_lines(detail):
            done.append("introduction")

    if not done:
        return "Nothing to change.", read(con, origin_no)
    listing.naver("PUT", f"/v2/products/origin-products/{int(origin_no)}", json=data)   # the whole answer, edited
    store._cache["data"] = None   # the Store page reads Naver again
    writes = []
    draft_id = desk_draft(con, origin_no)
    if draft_id:   # keep the desk's copy in step with the store
        writes.append(("UPDATE drafts SET title = ?, price = ? WHERE id = ?", (origin["name"], origin["salePrice"], draft_id)))
        if "introduction" in done:
            writes.append(("UPDATE drafts SET description = ? WHERE id = ?", (intro or None, draft_id)))
        if any(x in done for x in ("shown", "hidden")):
            row = con.execute("SELECT listing FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            info = json.loads(row["listing"])
            info["display"] = channel["channelProductDisplayStatusType"]
            writes.append(("UPDATE drafts SET listing = ? WHERE id = ?", (json.dumps(info, ensure_ascii=False), draft_id)))
    logged = desk_write(con, writes, "product_edited", f"product={origin_no} changed={','.join(done)} by={by}")
    note = "" if logged else " (saved in the store, but the desk could not record it)"
    return "Saved: " + ", ".join(done) + "." + note, read(con, origin_no)


def delete(con, origin_no, confirm, by):
    """Remove the product from the store for good. `confirm` must be the store number shown on the page."""
    data = fetch(origin_no)
    channel_no = channel_no_of(con, origin_no, data)
    if not channel_no:
        raise ProductError("The store number of this product could not be found, so it was not deleted.")
    if str(confirm).strip() != str(channel_no):
        raise ProductError(f"Type the store number {channel_no} to confirm.")
    name = data["originProduct"].get("name", "")
    draft_id = desk_draft(con, origin_no)
    listing.naver("DELETE", f"/v2/products/origin-products/{int(origin_no)}")
    store._cache["data"] = None
    writes = []
    if draft_id:
        row = con.execute("SELECT listing FROM drafts WHERE id = ?", (draft_id,)).fetchone()
        info = json.loads(row["listing"])
        info.update(removed_at=db.now(), removed_by=by)
        writes.append(("UPDATE drafts SET status = 'removed', listing = ? WHERE id = ?",
                       (json.dumps(info, ensure_ascii=False), draft_id)))
    logged = desk_write(con, writes, "product_deleted", f"product={origin_no} store_no={channel_no} title={name[:40]} by={by}")
    return f"Deleted store no. {channel_no} from the store." + ("" if logged else " The desk could not record it.")
