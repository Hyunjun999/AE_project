"""What the desk's YouTube & Instagram page shows: what is set up, and each product in the store with its posts.

Reads through Clem's social.py (enabled_platforms, configured, is_paused, posts_for) and changes nothing in it;
posting itself stays in social.py (POST /api/drafts/<id>/social).
"""
import os
import shutil

import db
import drafts
import social


def readiness(con):
    """Says only whether each key is there, never its value."""
    return {
        "platforms": social.enabled_platforms(),
        "youtube": {"client": bool(os.getenv("YT_CLIENT_ID") and os.getenv("YT_CLIENT_SECRET")),
                    "login": bool(os.getenv("YT_REFRESH_TOKEN")), "privacy": os.getenv("YT_PRIVACY", "private")},
        "instagram": {"token": social.configured("instagram")},
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "autopost": os.getenv("SOCIAL_AUTOPOST") == "1",
        "paused": social.is_paused(con),
        "store_url": bool(os.getenv("STORE_URL")),
    }


def overview(con):
    products = []
    for d in db.drafts_by_status(con, "published"):
        v = drafts.to_view(d)
        info = v["listing"] or {}
        products.append({"id": v["id"], "title": v["title"], "thumb": v["extra"].get("thumb"),
                         "store_no": info.get("channel_product_no"), "display": info.get("display"),
                         "listed_at": info.get("listed_at"),
                         "posts": {p["platform"]: p for p in social.posts_for(con, v["id"])}})
    return {"ready": readiness(con), "products": products[::-1]}


def set_paused(con, paused, by):
    db.set_setting(con, "social_paused", "1" if paused else "0")
    db.log_action(con, "social_paused" if paused else "social_resumed", f"by={by}")
    return social.is_paused(con)


# ---------------------------------------------------------------- handlers for server.py (query, body)
def api_overview(_query, _body):
    return overview(db.connect())


def api_pause(_query, body):
    return {"paused": set_paused(db.connect(), bool(body.get("paused")), body.get("_user") or "desk")}
