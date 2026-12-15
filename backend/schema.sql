-- SQLite schema of the Agentic desk (backend/agent.db).
--
-- The server creates and migrates these tables by itself: db.connect() runs the same CREATE TABLE IF NOT
-- EXISTS statements (db.SCHEMA) and adds the columns listed in db.ADDED_COLUMNS to an older database.
-- This file is the same schema written out in one place, for review and for building a database by hand:
--
--     sqlite3 my.db < backend/schema.sql
--     sqlite3 my.db < backend/seed/seed.sql      # optional sample rows (what the demo desk uses)
--
-- Keep it in step with db.py. No buyer details are stored anywhere: an order is only its line id,
-- status and dates.

-- Supplier items the desk has looked at closely (one row per supplier item).
CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier TEXT NOT NULL,                  -- 'domeggook' or 'domeme' (listable), or another source
    item_id TEXT NOT NULL,                   -- the supplier's item number
    name TEXT NOT NULL,                      -- the supplier's title
    cost INTEGER NOT NULL,                   -- unit cost in KRW
    shipping INTEGER NOT NULL DEFAULT 0,     -- shipping we pay per order, KRW
    material TEXT, size TEXT, options TEXT,
    keyword1 TEXT, keyword2 TEXT, keyword3 TEXT,   -- keyword1 is the search keyword
    target_price INTEGER,
    created_at TEXT NOT NULL,
    extra TEXT,                              -- JSON: thumb, url, moq, resale_min, market, notes
    UNIQUE (supplier, item_id)
);

-- Listing proposals. Nothing reaches the store unless a person approves one.
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id),
    title TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',         -- JSON list of search tags
    price INTEGER NOT NULL,                  -- the price the reviewer set (or the starting price)
    floor INTEGER NOT NULL,                  -- price.price_floor(cost + shipping)
    source TEXT NOT NULL,                    -- 'llm' or 'formula'
    flags TEXT NOT NULL DEFAULT '',          -- things a person should look at, '; '-separated
    status TEXT NOT NULL DEFAULT 'pending',  -- pending / approved / rejected / published / removed
    decided_by TEXT, decided_at TEXT,
    created_at TEXT NOT NULL,
    reason TEXT,                             -- why the agent picked it
    listing TEXT,                            -- JSON: Naver product numbers once registered, or a 'sending' marker
    description TEXT                         -- short introduction shown at the top of the product page
);

-- Every LLM call and its token usage; the weekly cap (LLM_WEEKLY_TOKEN_CAP) is checked against this.
CREATE TABLE IF NOT EXISTS token_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, model TEXT, purpose TEXT,
    prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER
);

-- Every decision and agent run, with who did it (the Activity page).
CREATE TABLE IF NOT EXISTS action_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, action TEXT NOT NULL, detail TEXT
);

-- Order lines counted toward the sales goal.
CREATE TABLE IF NOT EXISTS orders (
    product_order_id TEXT PRIMARY KEY,   -- Naver's id for one ordered line; no buyer details are stored
    status TEXT, paid_at TEXT, last_changed TEXT
);

-- Small key/value state: orders_since, orders_synced_to, social_paused, ...
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

-- One row per sourcing search (the Sourcing page shows the latest five).
CREATE TABLE IF NOT EXISTS sourcing_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, keyword TEXT NOT NULL, market TEXT NOT NULL,
    result TEXT NOT NULL                 -- JSON: items (with outcome and reason), created, total, looked, used_llm
);

-- Questions asked to the agent and its answers.
CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL
);

-- Social posts: one row per draft and platform; UNIQUE prevents double posts.
CREATE TABLE IF NOT EXISTS social_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL REFERENCES drafts(id),
    platform TEXT NOT NULL,                     -- 'instagram' or 'youtube'
    status TEXT NOT NULL,                       -- posting / posted / failed
    external_id TEXT, url TEXT, error TEXT, caption TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE (draft_id, platform)
);
