# Guest Review Insights — Azzurro Hotels

A small, self-contained system that **collects public Booking.com reviews** for four Azzurro Hotels
properties and shows them in a calm **operations dashboard** with week-over-week ratings, sentiment
trends and recurring-issue insights.

| Property (as named in the brief) | Booking.com page |
|---|---|
| Olympic Hotel Paddington | `/hotel/au/olympic-paddington.html` |
| Potts Point | `/hotel/au/venus-potts-point-sydney.html` |
| Central Sydney | `/hotel/au/venus-surry-hills.html` |
| Darling Harbour | `/hotel/au/chateau-de-venus.html` |

Stack: **Python 3.10+**, Playwright (drives your installed Google Chrome), SQLite, Flask, and a
dependency-free HTML/CSS/JS frontend (charts are hand-written SVG, so nothing is loaded from a CDN).

---

## Quick start

```powershell
# 1. install dependencies (once)
python -m pip install -r requirements.txt -r requirements-scraper.txt

# 2. start the dashboard  ->  http://127.0.0.1:5000
python -m reviewhub.app
```

The repo ships with a **ready-made dataset** (`data/reviews.db`, plus `data/sample_reviews.json`), so
the dashboard works immediately. Google Chrome must be installed to run the scraper (if it isn't,
the scraper falls back to Playwright's bundled Chromium: `python -m playwright install chromium`).

### Collecting / updating reviews

```powershell
python -m reviewhub.scraper --mode full          # first load: walk every review page (~5 min, all 4 hotels)
python -m reviewhub.scraper                      # daily update: stops once it reaches reviews it already has
python -m reviewhub.scraper --property chateau-de-venus --mode full   # one property
python -m reviewhub.scraper --export data/sample_reviews.json         # also dump JSON
```

Options: `--max-pages N` (testing), `--headless` (see limitations — not recommended).
Operations staff can also click **"Check for new reviews"** in the dashboard, which runs the incremental
update in the background. A Chrome window opens for a few minutes and closes by itself.

Schedule it with Windows Task Scheduler (daily) by running `python -m reviewhub.scraper` from the project folder.

### Tests

```powershell
python -m unittest discover tests
```

---

## Architecture

```
reviewhub/
  config.py     properties, thresholds, retry/delay settings
  scraper.py    Playwright browser automation + retries + run logging
  parse.py      pure HTML -> dict parsing of one review card (unit-testable, one place to fix if markup changes)
  db.py         SQLite schema, dedup fingerprint, upserts, scrape-run log
  insights.py   sentiment + topic tagging, topic share maths, plain-English headline sentences
  app.py        Flask JSON API + serves the dashboard
web/            index.html, style.css, app.js   (no build step)
data/           reviews.db (SQLite), sample_reviews.json, debug/ (HTML+screenshot dumps on failures)
tests/          parser and insight tests
```

```
Booking.com page ──Playwright/Chrome──> scraper.py ──parse.py──> SQLite ──> app.py (API) ──> dashboard
                                          └── scrape_runs table (status, counts, advertised total)
```

## How review collection works

Booking.com offers no API, and its former `reviewlist.html` endpoint now returns 404. The reviews are
rendered client-side into a **"Read all reviews" modal**, so the scraper uses a real browser:

1. Open the hotel page (English locale), wait for the page to finish hydrating, decline non-essential cookies.
2. Open the reviews modal and sort by **Newest first**.
3. For each page of 10 reviews: expand collapsed hotel replies, read each `review-card`, parse, store.
4. Click *Next page* and repeat until the end (full mode) or until a page contains no unseen reviews (incremental mode).

I anchor on Booking's `data-testid` attributes (`review-score`, `review-date`, `review-positive-text`…).
They are semantic and far more stable than the obfuscated CSS class names, which change every deploy.

**Fields collected:** reviewer first name & country, traveller type, room type, nights, month of stay,
review date, score (0–10), title, "liked" text, "disliked" text, hotel reply, property.

**De-duplication.** Booking exposes no public review ID, so each review gets a SHA-1 *fingerprint* of
`property + reviewer + country + date + score + title + start of liked/disliked text`, with a `UNIQUE`
constraint in SQLite. Re-running never creates duplicates; existing rows just refresh `last_seen_at`
and pick up hotel replies added later.

**Reliability measures**
- Retries (3×, exponential back-off) per property with a fresh browser context each time.
- Click-retry on the reviews button (clicks before React hydration are silently ignored).
- Cards missing a date or score are rejected and counted, not stored.
- Every run is logged in `scrape_runs` (status `ok/partial/failed`, pages, new reviews, and the review
  count Booking advertises). A run is flagged `partial` only if it collects nothing; a shortfall against the
  advertised count is just logged (see limitations), and the dashboard shows a heads-up banner for failed/partial runs.
- The "Next page" button is re-checked a few times before the scraper concludes it has reached the last page.
- On failure the page HTML and a screenshot are written to `data/debug/` to make selector breakage quick to diagnose.
- Polite pacing: random 1–3 s pauses between pages, one property at a time, one browser.
- Bot-check pages (captcha / access denied) are detected and stop the run rather than hammering the site.

## Insights methodology

- **Sentiment** comes from the guest's own score: **positive ≥ 8**, **negative ≤ 6**, otherwise "in between"
  (thresholds in `config.py`). It is language-independent and unambiguous.
- **Topics** are assigned by keyword/regex dictionaries (`insights.py → TOPICS`): cleanliness, check-in, staff &
  reception, noise, facilities, location, room condition, value for money. Dictionaries include common
  French/Spanish/German/Italian/Dutch/Danish words because many reviews are not in English.
- Booking separates "liked" and "disliked" text, so **complaints are read only from the disliked text** (plus the
  title for negative reviews) and **praise only from the liked text**. This avoids the classic keyword error of
  counting "the staff were great" as a staff problem.
- Example output: *"40% of negative reviews this week mentioned cleanliness (4 of 10)."* The denominator is the
  number of negative reviews in the selected scope, so shares always add up sensibly (a review can have several topics).
- Weeks run **Monday–Sunday**. "This week" = Monday to today; "last week" = the full previous week.

## Known limitations & assumptions

- **Scraping is inherently fragile.** If Booking changes its modal markup, `parse.py` / selectors in `scraper.py` need an
  update. Failures are loud (run marked `failed`, debug dump saved) rather than silent.
- **Headless Chrome is not reliable.** Booking serves a degraded page to headless browsers, so the scraper runs a normal
  (visible) Chrome window. I deliberately did *not* add stealth/anti-detection tricks. For an unattended server use,
  run it in a desktop session or virtual display, or ask Booking about their Connectivity/Partner API.
- **Terms of service.** Booking.com's terms restrict automated access. This is built for the trial's brief (public reviews,
  low volume, polite pacing). For production use, the official partner API is the right route.
- **Only written reviews are collected.** Booking's headline count includes guests who left a score but no text, and
  its list only reaches back about three years. In the bundled sample (collected 28 Nov 2026) that gives 6,429 reviews:
  Potts Point 2,359, Darling Harbour 2,525, Central Sydney 1,471, Paddington 74 (of 134 advertised ratings).
  The difference is shown in the run log (`scrape_runs.message`).
- **No public review ID** → fingerprint dedup. If a guest edits a review, it would appear as a new row.
- **Dates:** `review_date` is the day the review was *written*, not the stay date (`stay_month` is stored separately).
- **Non-English reviews** are stored in their original language. Sentiment still works (score-based); topic tagging
  covers common words in 6 other languages but is weaker there.
- **Keyword topics are not semantic.** No sarcasm/negation understanding, and "mention" ≠ "severity". With small
  weekly volumes (a property may get 1–3 reviews a week) percentages swing; the UI always shows counts and warns on small samples.
  A next step would be an LLM or embedding classifier evaluated against a hand-labelled sample.
- "Current week" is based on the machine's date. If the dataset is stale, use *Check for new reviews* or the
  *Last 30 / 90 days* ranges.
- Reviewer first names are public on Booking; no emails or other personal identifiers are collected. No credentials or cookies are stored.

## API (for reference)

`GET /api/meta` · `GET /api/dashboard?property=&from=&to=` · `GET /api/reviews?property=&from=&to=&sentiment=&topic=&q=&sort=&page=` ·
`POST /api/refresh` · `GET /api/refresh`

## Hosted demo (Vercel)

`index.py` deploys the dashboard as a **read-only demo** on Vercel using the bundled
`data/reviews.db`. A hosted server cannot open Chrome, so the "Check for new reviews" button is hidden there;
collecting new data is done locally (`python -m reviewhub.scraper`) and the updated database is redeployed.
`requirements.txt` holds only the runtime dependency (Flask); the scraper's are in `requirements-scraper.txt`.
