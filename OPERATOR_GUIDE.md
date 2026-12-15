# Operator guide: running the Agentic desk day to day

For the merchandiser or marketer who uses the desk, not the developer. It covers signing in, the daily review of
the approval queue, the store and the Naver ads, the guardrails, restarting the services and fixing the usual
problems. Setup and architecture are in [README.md](README.md).

All screenshots are from the **demo desk** (`scripts/start_demo.sh`) with sample data, so every product, number and
name in them is made up. The real desk looks the same.

End-to-end walkthrough video (3-5 min): **TODO: add the unlisted YouTube or Google Drive link here.**

---

## 1. Sign in

1. Open the desk's address: `http://127.0.0.1:8000` on the desk PC, the `https://....trycloudflare.com` address the
   team shared, or `http://127.0.0.1:8001` for the demo.
2. The browser asks for a user name and password. Type **your own name** (it is written next to every decision in
   the Activity log) and the desk password (`APP_PASSWORD`). With no password set (desk PC only) there is no prompt.
3. The first letter of your name appears top right. The sidebar shows the orders counted so far and the agent's
   token budget for the week.

The read-only public copy (`https://hyunjun999.github.io/AE_project/frontend/`) needs no sign-in and cannot change anything.

## 2. Read the dashboard (every morning)

![Dashboard](docs/screenshots/01-dashboard.png)

Check, top to bottom:

* **Days left and orders so far**, with the 7-day average. **Drafts waiting** links to the approval queue.
* **Naver Ads, last 7 days**: spend, impressions, clicks, click rate, conversions, and how many campaigns run.
* **The belt**: drafted by the agent > waiting for a person > approved > listed in the store.
* **Priced below the floor** (red when not zero): a product on sale earns less than the 15 % minimum margin. Fix it
  on the Store page (section 5).
* **Tokens this week**: the agent's LLM budget (section 8).
* **Orders per day**, the first drafts in the queue, **Margin watch** (each product on sale against its floor; the
  cost is read from `원가<amount>` in a seller code field) and the latest activity.

## 3. Find products (Sourcing)

![Sourcing](docs/screenshots/02-sourcing.png)

1. Type what to look for (one product idea, e.g. `귀마개`). The desk refuses keywords the store already sells.
2. Choose **Where** (Domeggook bulk or Domemae single units), **Minimum order** and how many **Picks** (1-5).
3. Press **Ask the agent to pick** (about 1,000 tokens), or **Pick the cheapest, no tokens**.
4. The result lists every item looked at: **Picked**, **Passed over** or **Dropped** with the rule that dropped it
   (business-only, minimum order, images not reusable, resale forbidden, no longer on sale, already drafted).
5. Picks arrive in **Approvals** as pending drafts, priced at their floor (or the supplier's resale minimum if
   that is higher). Nothing is listed yet.

## 4. Review the approval queue (Approvals)

This is the main daily task. Nothing reaches the store until a person approves it here.

![Approval queue](docs/screenshots/03-approval-queue.png)

For each draft card:

1. **Title**: keep the search keyword in it, 50 characters at most (the counter turns red above). Edit freely.
2. **Supplier calls it / Why the agent picked it / tags**: check the item is what the title says.
3. **Price you set (KRW)**: approval is blocked below the *lowest allowed* price (the price floor, or the
   supplier's resale minimum if that is higher). The ruler and the three boxes show profit per sale, margin and the
   distance to the floor as you type.
4. **Flags**: a red flag (banned claim such as 최고 or 최저가, or a title that is too long) blocks approval until the
   title is edited. A yellow flag (e.g. `check category rules: 충전, 배터리, USB`) asks you to check the Naver category
   rules (certificates, children's goods) before approving. Grey notes come from the supplier page (origin, minimum
   order, missing safety certificate, tax invoice).
5. **Introduction on the product page**: three short lines above the supplier's pictures. Use **Write with the
   agent** (about 300-400 tokens) or type it; check every line is true of the product.
6. **Naver category**: the desk suggests leaf categories from the title and the supplier's category; choose one, or
   *Another category* and type its id.
7. **Show in the store right away**: untick to register it hidden.
8. Press **Approve and list** (the label changes to *Save changes, approve and list* when you edited something), or
   **Reject**. The trash icon deletes a draft (click twice). A toast says what happened.

![Ready to list](docs/screenshots/04-ready-to-list.png)

* **Ready to list**: approved but not in the store yet (registration failed, for example the Naver IP problem in
  section 10). Fix the cause, choose the category and press **Register in store**. If a card says a registration
  *got no clear answer*, look in the Naver store centre first; **Check the store and register** searches the store
  for the product before sending, so it never creates a second copy.
* **In the store**: drafts that were registered, with the store number and who registered them.

On the demo desk, approving works but registering stops with "Demo desk: nothing is sent to Naver", so approved
drafts wait under Ready to list.

## 5. Manage store products (Store)

![Store](docs/screenshots/05-store.png)

* The chips filter by status: on sale, hidden, out of stock, all.
* The status menu under each card switches a product between **On sale** and **Hidden** at once.
* **Delete…** removes the product from Naver for good: type its store number and press **Delete for good**.
* **Edit** opens the editor below the card:

![Edit a product](docs/screenshots/06-store-edit.png)

Change the title, price, stock or the introduction and press **Save changes**. A price below the product's floor
(after any store discount) is refused when its cost is recorded. Every change goes straight to Naver and is logged
with your name. The demo desk and any desk with `LISTING_DRY_RUN=1` refuse these changes.

**Price check** (sidebar) works out a floor and the profit for any cost, shipping, ad cost per sale and price,
without tokens:

![Price check](docs/screenshots/10-price-check.png)

## 6. Naver Ads

![Naver Ads](docs/screenshots/07-naver-ads.png)

* Range chips (today, 7, 30, 90 days); money left in the ad account (bizmoney), spend, clicks, conversions, and
  *what a sale costs in ads* at the current cost per click. Compare it with the profit per sale before spending more.
* **Daily budget**: type a new amount and press **Save** (at most the cap shown in the column title).
* **Switch off** stops a campaign at once. **Switch on** asks first how much it may spend a day and until when:

![Switch a campaign on](docs/screenshots/08-ads-switch-on.png)

  The end date cannot be later than the goal date. Before switching the campaign on, the desk checks that its daily
  budget and every live bid are inside the caps, and refuses otherwise.
* **Ad groups** opens a campaign: change a group's **Bid** (**Save bid**), switch a group or a single ad on or off,
  and open **Keywords** to change a keyword's own bid (empty = the group's bid), switch it off or **Remove** it. To add
  keywords, type a word and press **Look up** (Naver's monthly searches and competition), tick the ones you want,
  and press **Add the ticked keywords**.
* **Add ad groups for products** (power link campaigns) makes one ad group per product you tick.

**New campaign** (button top right):

![Campaign wizard](docs/screenshots/09-campaign-wizard.png)

1. Choose the type (power link search ads, or shopping product ads), a name, the daily budget, the bid per click
   and the last day.
2. Tick the products to advertise and press **Next: check N ads**. Each product gets a row with an ad group name,
   keywords, an ad title (15 characters) and a description (20-45 characters), filled in from its draft.
3. Press **Choose with the agent** on a row (or **Choose keywords with the agent for all**). The agent picks 5-10
   keywords from Naver's own keyword list (about 850 tokens a product); the chips show monthly searches and
   competition. Edit anything.
4. Shopping campaigns need each product's Naver Shopping number (8-14 digits, from Naver Ads or the product's Naver
   Shopping link).
5. Press **Make the campaign (switched off)**. It is created switched off; switch it on from the list when ready.

The demo desk shows a made-up ad account and refuses every change ("preview desk").

## 7. Guardrails and how to adjust them

The limits live in `backend/.env` (template: `backend/.env.example`). They are read when the server starts, so
**restart the desk after changing one** (section 9). Change them only as a team decision.

| Setting | Default | What it limits |
|---|---|---|
| `NAVER_AD_MAX_DAILY_BUDGET` | 10000 | Highest daily budget (KRW) a campaign may have and still run or be switched on. |
| `NAVER_AD_MAX_BID` | 1000 | Highest bid (KRW) for groups, keywords and product ads, network bid weight included. |
| `MISSION_DEADLINE` | 2026-12-15 | Last day any campaign may run; also the dashboard countdown. |
| `LLM_WEEKLY_TOKEN_CAP` | 15000 | LLM tokens the agent may use from Monday to Sunday. |
| `FEE_RATE`, `MIN_MARGIN` | 0.0636, 0.15 | Fees and minimum margin behind every price floor. |
| `SOURCING_MAX_MOQ` | 10 | Supplier items with a larger minimum order are dropped. |
| `LISTING_DRY_RUN` | 0 | 1 = preview desk: nothing is registered, edited or deleted in the store; ad changes refused. |
| `SOCIAL_AUTOPOST` | 0 | 1 = every newly listed product is posted to YouTube / Instagram automatically. |
| `APP_PASSWORD` | (set it) | The sign-in password. Required whenever the desk is reachable from outside. |

Always on, whatever the settings: a person approves every listing; new campaigns are created switched off; deleting
a product needs its store number; everything is logged with a name. There is no automatic stop-loss: watch the ad
spend on the dashboard and switch campaigns off by hand.

Social posting (YouTube & Instagram page) has **Pause all posting** for an emergency stop.

## 8. The token budget

* The sidebar meter shows tokens used this week out of the cap; it turns red at 90 %. It resets on Monday.
* What spends tokens: *Ask the agent to pick* (about 1,000), *Write with the agent* (300-400), a question to the
  agent (about 1,000), agent keywords for one ad (about 850), social captions when `SOCIAL_USE_LLM=1`.
* Every call is checked against the cap first, with a worst-case estimate. When it would pass the cap the desk says
  **"Weekly token cap reached"** and makes no call.
* Without tokens you can still: *Pick the cheapest, no tokens* on Sourcing, write introductions yourself, type ad
  keywords by hand (Look up uses Naver, not the LLM), and use Price check.

## 9. Restart the services

**The desk (on the desk PC).** Needed after changing `backend/.env` or pulling new code.

```bash
ss -ltnp | grep ':8000 '                 # shows the server's pid
kill <pid>                               # stop it
scripts/start.sh --background            # start it again; output in backend/server.log
curl -s http://127.0.0.1:8000/healthz    # {"ok": true} when it is up
```

Then reload the page in the browser (Ctrl+Shift+R after a code update).

**The Cloudflare tunnel.** The tunnel does not need restarting when only the desk restarts. If the shared address
stops answering:

```bash
pgrep -af cloudflared                    # is it running?
kill <pid>
nohup scripts/tunnel.sh > backend/tunnel.log 2>&1 &
grep -o 'https://[-a-z0-9]*\.trycloudflare\.com' backend/tunnel.log | tail -1   # the NEW address
```

A quick tunnel gets a new address every time it starts: send the new one to the team.

**Docker.** `docker compose restart desk` (after editing `backend/.env`), `docker compose logs -f desk` to watch it.

**Demo desk.** Stop it with Ctrl+C and run `scripts/start_demo.sh` again; the sample data is rebuilt.

## 10. Troubleshooting

| What you see | Cause and fix |
|---|---|
| Store page or dashboard: `store data unavailable`, `Commerce API returned 403` or `401`; registering fails | The Naver Commerce API accepts calls only from IP addresses registered on the application. Find the desk PC's current public IP (`curl https://api.ipify.org`, or open `/api/egress-ip` on the desk) and add it in the Commerce API Center. Home and mobile connections change IP; check this first after a router restart. Also check the two `NAVER_COMMERCE_*` keys. |
| `Weekly token cap reached` | The week's LLM budget is used up. Use the no-token paths (section 8), wait for Monday, or raise `LLM_WEEKLY_TOKEN_CAP` and restart, if the team agrees. |
| `Unknown API path` | The page asked for a route the running server does not have: the code was updated (git pull) but the server was not restarted. Restart the desk (section 9) and reload the page with Ctrl+Shift+R. |
| `The backend is not answering` | The desk process stopped or the tunnel lost it. Check `curl http://127.0.0.1:8000/healthz` on the desk PC and restart. |
| The browser keeps asking for the password | Wrong password: it is `APP_PASSWORD` in `backend/.env` on the desk PC. The user name can be anything. |
| `Refusing to start: HOST is public but APP_PASSWORD is not set` | Set `APP_PASSWORD` (always needed in Docker or on a cloud host). |
| Naver Ads page: *The ad account is not connected* | Add `NAVER_AD_API_KEY`, `NAVER_AD_SECRET_KEY`, `NAVER_AD_CUSTOMER_ID` and restart. |
| Ad change refused: `Not changed, to stay within the caps ...` or `The daily budget / bid must be between ...` | A budget or bid is above `NAVER_AD_MAX_DAILY_BUDGET` / `NAVER_AD_MAX_BID`, or the campaign runs past the goal date. Lower it, or switch the campaign off and on again to set its end date. |
| `This is a preview desk (LISTING_DRY_RUN=1)` | The desk runs in preview mode (or it is the demo desk). Set `LISTING_DRY_RUN=0` on the real desk and restart. |
| Sourcing: `DOMEGGOOK_API_KEY is missing` | Add the Domeggook key to `backend/.env` and restart. |
| The public github.io page is out of date | Auto-publish is off (`AUTO_PUBLISH_MINUTES=0`) or its push failed (see `backend/server.log`). Run `python publish.py` in `backend/`. |

## 11. Daily routine (checklist)

1. Morning: dashboard (orders, ad spend, below-the-floor alarm, token meter).
2. Approvals: decide every pending draft; register anything under Ready to list.
3. Store: fix prices below the floor, hide what is out of stock at the supplier.
4. Naver Ads: compare cost per sale with profit per sale; adjust budgets and bids, switch off what does not convert.
5. Sourcing: one or two new ideas if the queue is empty and tokens allow.
6. Evening: Activity log (below) for anything unexpected.

![Activity](docs/screenshots/11-activity.png)
