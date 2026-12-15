# Agentic desk (IMEN491W Advertising Engineering, Group 3)

A small web desk that ran our Naver Smart Store during the course project (team: Hyunjun, Clement).
An LLM agent finds products on a wholesale supplier, drafts the listings, picks ad keywords and answers
questions. Code does the arithmetic and enforces the rules, and a person approves every change before it
reaches the store or the ad account.

* Backend: Python 3.13 standard library (`http.server`, `sqlite3`) plus `requests`, `bcrypt` and `python-dotenv`.
* Frontend: one HTML page, plain CSS and JavaScript, no build step.
* Database: one SQLite file (`backend/agent.db`; schema in [`backend/schema.sql`](backend/schema.sql)).
* Operator manual: [OPERATOR_GUIDE.md](OPERATOR_GUIDE.md).
* Read-only public copy: https://hyunjun999.github.io/AE_project/frontend/
* End-to-end walkthrough video (3-5 min): **TODO: add the unlisted YouTube or Google Drive link here.**

![Dashboard of the demo desk](docs/screenshots/01-dashboard.png)

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[frontend/ index.html + js/app.js]
  end
  subgraph Desk["backend/server.py (JSON API under /api, HTTP Basic sign-in)"]
    SRC[sourcing.py] --> DR[drafts.py]
    DR --> LIST[listing.py]
    ST[store.py / products.py]
    ORD[orders.py]
    ADS[ads.py / ads_manage.py]
    AG[agent.py]
    PR[price.py]
    LLM[llm.py + weekly token cap]
    DB[(SQLite agent.db)]
  end
  UI <--> Desk
  SRC -->|search, item view| DOME[Domeggook Open API]
  LIST & ST & ORD -->|OAuth, 2 calls/s| NCA[Naver Commerce API]
  ADS -->|HMAC-signed| NSA[Naver Search Ad API]
  LLM -->|chat/completions| GPT[POSTECH GenAI proxy, OpenAI-compatible]
  PUB[publish.py] -->|git push snapshot.js| GHP[GitHub Pages read-only copy]
```

**Data connectors**

| Module | Service | What it does |
|---|---|---|
| `naver.py`, `store.py`, `orders.py` | Naver Commerce API | Token (bcrypt-signed client credentials, cached in `.token.json`), product list, order line statuses. Orders are stored as id, status and dates only: no buyer details. |
| `listing.py`, `products.py` | Naver Commerce API | Register an approved draft (images copied to Naver, seller code `G3-<supplier item>` so a retry never creates a duplicate); edit or delete a product. |
| `ads.py`, `ads_manage.py` | Naver Search Ad API | Spend, impressions, clicks and conversions; campaigns, ad groups, keywords and shopping product ads, behind the money caps below. |
| `sourcing.py` | Domeggook / Domemae Open API | Keyword search and item details (resale rules, image licence, minimum order, origin). |
| `llm.py` | POSTECH GenAI (OpenAI-compatible `/chat/completions`) | Every agent call, with the weekly token cap and a token ledger. |
| `social.py` | YouTube Data API, Instagram Graph API | Optional: a 15-second Short and an Instagram post per listed product. |
| `publish.py` | GitHub | Writes `frontend/js/snapshot.js` (no keys, no buyer data) and pushes it for the read-only page. |

**Quantitative logic (code, no LLM)**

* `price.py`: price floor = (landed cost + ad cost per sale) / (1 - fee - minimum margin), rounded up to 10 KRW, with
  fee 6.36 % and minimum margin 15 % by default (`FEE_RATE`, `MIN_MARGIN`); contribution = price x (1 - fee) - cost - ad.
  Example: cost 2,900 + shipping 3,000 gives a floor of 7,510 KRW; selling at 8,900 KRW earns 2,434 KRW (27.3 %).
* The floor is enforced when drafts are made, when a draft is approved (never below the floor or the supplier's
  resale minimum) and when a store price is edited. The dashboard's margin watch flags products on sale below it.
* Sourcing rules drop business-only and adult items, items whose minimum order is above `SOURCING_MAX_MOQ`, items whose
  images may not be reused or whose supplier forbids open-market resale, items no longer on sale, and anything the
  store already carries or has drafted.
* Title rules: at most 50 characters; banned claims (최고, 1위, 최저가, 특가, 정품, 100%) block approval; regulated words
  (children, food, health, charging, batteries, ...) are flagged for a person.
* Ads: the Naver Ads page shows what one sale costs in ads at the current cost per click (assuming 2 % of clicks buy).

**LLM reasoning (agent)**

* Sourcing picks: from the items that passed the rules, the agent picks the most sellable ones and writes a title,
  tags and a three-line introduction for each. Picks become pending drafts; nothing is listed.
* Product introductions: "Write with the agent" on a pending draft; checked for banned claims and length.
* Ad keyword selection: the desk asks Naver's keyword tool for real monthly searches and competition; the agent
  chooses 5-10 specific keywords from that list (anything not on it is discarded) and writes the ad title and text.
* Ask the agent: questions about the store, drafts and margins, answered from data the code gathers. Read-only.

## Guardrails

* A person approves every listing; the agent never writes to the store or the ad account. Every decision is logged
  with the signed-in name (Activity page).
* Ad money caps (`ads_manage.py`): no daily budget above `NAVER_AD_MAX_DAILY_BUDGET` (default 10,000 KRW), no bid above
  `NAVER_AD_MAX_BID` (default 1,000 KRW, network bid weight included); a campaign switches on only when its budget and
  every live bid are inside the caps; new campaigns are created switched off; no campaign may run past
  `MISSION_DEADLINE`; switching on asks for confirmation.
* Weekly LLM token cap (`LLM_WEEKLY_TOKEN_CAP`, default 15,000): checked before every call with a worst-case estimate,
  one call at a time; the meter is in the sidebar.
* Preview desk: `LISTING_DRY_RUN=1` builds store requests but sends nothing and refuses store and ad changes.
* Deleting a store product requires typing its store number. Social posting can be paused and is off by default.
* The server refuses to listen on a public address without `APP_PASSWORD`; POSTs must be JSON (blocks cross-site
  form posts); keys are redacted from error messages.
* There is no automatic stop-loss rule that pauses keywords or campaigns: spending decisions stay with a person,
  inside the caps above.

## Quick start

All commands run from the repository root on Linux, macOS or WSL (the team ran it in WSL Ubuntu).

### 1. Demo desk: no keys, sample data (start here)

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.lock
scripts/start_demo.sh            # then open http://127.0.0.1:8001
```

`backend/demo_server.py` runs the real web app against a database built from `backend/schema.sql` and
`backend/seed/seed.sql` (winter goods: 넥워머, 털실내화, 무릎담요, 수면바지, 머그컵, ...; drafts in every status,
sourcing runs, activity, token usage, synthetic orders). Naver, Domeggook and the LLM are replaced by offline
stand-ins (`backend/seed/demo_store.json`, `backend/seed/demo_ads.json`, a made-up supplier catalogue and rule-based
answers marked "demo"). It never reads `backend/.env`, sends nothing anywhere, refuses store and ad changes, and
rebuilds its database (`.demo/desk.db`) at every start; `--keep` keeps the last session. All figures are made up.

### 2. Real desk

```bash
cp backend/.env.example backend/.env    # fill in your keys (see the comments in the file)
scripts/start.sh                        # http://127.0.0.1:8000 ; --background writes backend/server.log
```

* Register this machine's public IP in the Naver Commerce API Center (`curl https://api.ipify.org`).
* The database is created on first start; `db.connect()` also migrates older files.
* Only the Commerce keys are required; the Naver Ads, Sourcing, agent and social features each switch on when
  their keys are present. `pip install -r backend/requirements.txt` also works (looser version ranges).

### 3. Docker (Deployment Option A)

```bash
docker compose --profile demo up demo   # demo desk on http://localhost:8001 (any user name, password "demo")
cp backend/.env.example backend/.env    # real desk only: fill in the keys and APP_PASSWORD
docker compose up -d desk               # real desk on http://localhost:8000, keys from backend/.env
```

The image (`Dockerfile`, python:3.13-slim) installs `backend/requirements.lock`, keeps the database on the `desk-data`
volume (`DESK_DB=/data/agent.db`) and restarts unless stopped. Inside a container the server listens on 0.0.0.0, so
`APP_PASSWORD` must be set in `backend/.env`. Keep the Commerce secret in single quotes, as in `.env.example`
(Compose expands `$` in unquoted values); `HOST`, `PORT` and `DESK_DB` in the file are overridden by
`docker-compose.yml`. `.dockerignore` keeps `.env`, tokens and databases out of the image.
GitHub Actions (`.github/workflows/docker.yml`) builds the image on every push, starts the demo profile with
`docker compose`, runs `scripts/smoke_demo.py` against it and checks that the real desk asks for the password.
Each passing run attaches the built image as the artifact `agentic-desk-image` (Actions tab > the run > Artifacts);
load it with `gunzip -c agentic-desk-image.tar.gz | docker load` and `docker compose` uses it without rebuilding.

## Deployment Option B: live desk through a Cloudflare tunnel

During the project the desk ran on a team PC (`python server.py`, port 8000, bound to 127.0.0.1) and was shared
with a Cloudflare quick tunnel:

```bash
scripts/tunnel.sh        # = cloudflared tunnel --no-autoupdate --url http://localhost:8000
```

cloudflared prints a `https://<random>.trycloudflare.com` address that changes whenever the tunnel restarts. Set
`APP_PASSWORD` first: the tunnel makes the desk public, and the browser then asks for a user name (any; it is
logged with each decision) and the password. Keys stay in `backend/.env` on the desk PC; they are not entered in
the browser. For a permanent host (a cloud VM with a static IP, which the Commerce API whitelist needs), run the
Docker image there with `HOST=0.0.0.0` and `APP_PASSWORD`, behind HTTPS.

**GitHub Pages read-only copy.** Pages cannot run Python, so `publish.py` saves the desk's data (overview, drafts,
the last 100 activity rows, agent answers, sourcing runs; no keys, no buyer data) to `frontend/js/snapshot.js` and
pushes it. On `*.github.io` the page reads that file and switches every action off:
https://hyunjun999.github.io/AE_project/frontend/

## Scheduler

There is no cron; everything runs inside the server process.

* Auto-publish: with `AUTO_PUBLISH_MINUTES` > 0 a background thread (first run 10 s after start, then every N minutes)
  rebuilds the snapshot and commits and pushes `frontend/js/snapshot.js` only when the data changed, pulling with
  `--rebase` first. 0 (the default) means publish by hand with `python publish.py`. It needs git push rights, so it
  is off in Docker.
* Order sync: `orders.sync()` runs when the dashboard data is requested (a page load or an auto-publish tick) and
  calls Naver at most once every 300 seconds.
* Caches: store products 60 s, product costs 10 min, ad figures 300 s, Naver categories 7 days (`backend/exports/`).

## Repository layout

```
backend/
  server.py          web server and JSON API          demo_server.py   offline demo desk
  db.py, schema.sql  SQLite access and schema          seed/            demo seed data and fixtures
  price.py           floor and margin arithmetic      drafts.py        draft rules and approval
  sourcing.py        Domeggook search + agent picks   listing.py       register approved drafts
  store.py, products.py, orders.py   Naver store      ads.py, ads_manage.py   Naver Ads
  llm.py, agent.py   LLM calls, token cap, Q&A        social.py, social_view.py   YouTube / Instagram
  publish.py         GitHub Pages snapshot            .env.example     every setting, with comments
  requirements.txt / requirements.lock
frontend/            index.html, css/style.css, js/app.js, js/snapshot.js
scripts/             start.sh, start_demo.sh, tunnel.sh
docs/screenshots/    screenshots used in OPERATOR_GUIDE.md (taken from the demo desk)
Dockerfile, docker-compose.yml, .dockerignore
```

Never commit `backend/.env`, `backend/agent.db*`, `backend/.token.json` or `backend/exports/` (all in `.gitignore`).
