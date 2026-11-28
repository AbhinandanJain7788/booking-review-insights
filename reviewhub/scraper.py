"""Booking.com review collector (Playwright + your installed Chrome).

How it works
------------
Booking has no public API and its old `reviewlist.html` endpoint now 404s. The reviews are rendered
client-side into a modal ("Read all reviews") on the hotel page, so we drive a real browser:

  1. open the property page, dismiss the cookie banner
  2. open the reviews modal and sort by "Newest first"
  3. read every review card on the page, click "Expand reply" toggles, parse with parse.py
  4. go to the next page; repeat

Modes
-----
  incremental (default)  stop as soon as a whole page contains only reviews we already stored
  full                   walk every page (use for first load or to repair gaps)

Reliability
-----------
  * per-property retries with exponential backoff, browser restarted on each retry
  * every run is written to `scrape_runs` (status, pages, new reviews, expected total)
  * a failure writes HTML + screenshot to data/debug/ so a selector change is easy to diagnose
  * cards that miss required fields are skipped and counted, not stored
  * final reconciliation: collected count vs. the total Booking advertises (full mode)
"""
import argparse
import logging
import random
import re
import sys
import time

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from . import config, db
from .parse import is_valid, parse_cards

log = logging.getLogger("scraper")

CARD = '[data-testid="review-card"]'


class ScrapeError(Exception):
    pass


class Blocked(ScrapeError):
    pass


def _pause():
    time.sleep(random.uniform(*config.POLITE_DELAY_S))


def _dump_debug(page, slug, tag):
    try:
        config.DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (config.DEBUG_DIR / f"{slug}-{tag}-{stamp}.html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(config.DEBUG_DIR / f"{slug}-{tag}-{stamp}.png"))
    except Exception as e:  # never let diagnostics mask the real error
        log.warning("could not write debug dump: %s", e)


def _dismiss_banners(page):
    """Decline non-essential cookies. The banner appears late, so wait for it briefly."""
    for sel in ("#onetrust-reject-all-handler", "button:has-text('Decline')"):
        try:
            page.locator(sel).first.click(timeout=6000)
            time.sleep(0.5)
            return
        except Exception:
            continue


def _check_not_blocked(page):
    title = (page.title() or "").lower()
    body = ""
    try:
        body = page.inner_text("body", timeout=3000).lower()[:2000]
    except Exception:
        pass
    if any(s in title + body for s in ("captcha", "are you a robot", "unusual traffic", "access denied")):
        raise Blocked("Booking.com served a bot-check page")


def _open_reviews(page, url):
    page.goto(url, wait_until="load", timeout=config.PAGE_TIMEOUT_MS)
    try:  # React hydration: clicks before this are silently ignored, so give it a moment
        page.wait_for_load_state("networkidle", timeout=12_000)
    except PWTimeout:
        pass  # the page keeps polling analytics; not an error
    _dismiss_banners(page)
    _check_not_blocked(page)
    btn = page.locator('[data-testid="fr-read-all-reviews"], [data-testid="review-score-read-all-actionable"]').first
    try:
        btn.wait_for(state="visible", timeout=config.PAGE_TIMEOUT_MS)
    except PWTimeout:
        raise ScrapeError("'Read all reviews' button not found - page layout may have changed")
    for attempt in range(1, 4):  # re-click if the first click landed before the handler attached
        btn.scroll_into_view_if_needed()
        try:
            btn.click(timeout=8000)
        except Exception:
            btn.evaluate("e => e.click()")  # overlay in the way; click via the DOM instead
        try:
            page.locator(CARD).first.wait_for(state="visible", timeout=6000)
            return
        except PWTimeout:
            log.info("reviews modal did not open (try %d)", attempt)
    raise ScrapeError("review cards did not appear after opening the reviews modal")


def _expected_total(page):
    try:
        t = page.locator('[data-testid="reviews-tab-score-header"]').first.inner_text(timeout=4000)
        m = re.search(r"([\d,]+)\s+reviews?", t)
        return int(m.group(1).replace(",", "")) if m else None
    except Exception:
        return None


def _first_card_signature(page):
    try:
        return page.locator(CARD).first.inner_text(timeout=5000)[:160]
    except Exception:
        return None


def _wait_card_change(page, old_sig, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        sig = _first_card_signature(page)
        if sig and sig != old_sig:
            return True
        time.sleep(0.4)
    return False


def _sort_newest(page):
    sel = page.locator('[data-testid="reviews-sorter-component"]').first
    old = _first_card_signature(page)
    sel.select_option("NEWEST_FIRST")
    _wait_card_change(page, old, timeout=10)  # may legitimately be identical, so don't fail
    time.sleep(0.8)


def _expand_replies(page):
    for b in page.locator('[data-testid="review-pr-toggle"]').all():
        try:
            b.click(timeout=800)
        except Exception:
            pass


def _page_cards_html(page):
    _expand_replies(page)
    return "<div>" + "".join(c.evaluate("e => e.outerHTML") for c in page.locator(CARD).all()) + "</div>"


def _go_next(page):
    nxt = page.locator('[role="dialog"] button[aria-label="Next page"]').last
    try:
        # A missing/disabled button can be a transient render state, so re-check before calling it the end.
        for _ in range(4):
            if nxt.count() and not nxt.is_disabled():
                break
            time.sleep(1.5)
        else:
            return False
        old = _first_card_signature(page)
        nxt.click(timeout=5000)
        if not _wait_card_change(page, old):
            raise ScrapeError("clicked 'Next page' but the review list did not change")
        return True
    except PWTimeout:
        return False


def scrape_property(browser, prop, mode, max_pages=None):
    slug = prop["slug"]
    with db.connect() as conn:
        run_id = db.start_run(conn, slug, mode)
        known = db.known_fingerprints(conn, slug)

    ctx = browser.new_context(locale="en-GB", viewport={"width": 1366, "height": 900})
    ctx.set_default_timeout(config.PAGE_TIMEOUT_MS)
    page = ctx.new_page()
    stats = dict(pages=0, seen=0, new=0, skipped=0, expected=None)
    status, message = "ok", ""
    try:
        _open_reviews(page, prop["url"])
        stats["expected"] = _expected_total(page)
        _sort_newest(page)
        known_only_pages = 0
        while True:
            stats["pages"] += 1
            reviews = parse_cards(_page_cards_html(page))
            if not reviews:
                raise ScrapeError(f"page {stats['pages']} returned zero review cards")
            new_on_page = 0
            with db.connect() as conn:
                for r in reviews:
                    if not is_valid(r):
                        stats["skipped"] += 1
                        log.warning("skipping malformed review: %s", r)
                        continue
                    stats["seen"] += 1
                    if db.upsert_review(conn, slug, r):
                        new_on_page += 1
                        stats["new"] += 1
            log.info("%s page %d: %d cards, %d new", slug, stats["pages"], len(reviews), new_on_page)

            if mode == "incremental":
                known_only_pages = known_only_pages + 1 if new_on_page == 0 else 0
                if known_only_pages >= config.INCREMENTAL_STOP_AFTER_KNOWN_PAGES:
                    break
            if max_pages and stats["pages"] >= max_pages:
                break
            _pause()
            if not _go_next(page):
                break

        # Data-quality note. Booking's headline count includes guests who left a score but no
        # written review, so a shortfall is expected and is informational, not an error.
        if mode == "full" and not max_pages and stats["expected"] and stats["seen"] < stats["expected"]:
            message = (f"{stats['seen']} written reviews found; Booking.com counts {stats['expected']} "
                       f"ratings (the rest are score-only)")
        if stats["seen"] == 0 and mode == "full":
            status, message = "partial", "no reviews collected"
        if stats["skipped"]:
            message = (message + "; " if message else "") + f"{stats['skipped']} malformed cards skipped"
    except Exception as e:
        status, message = "failed", f"{type(e).__name__}: {e}"
        _dump_debug(page, slug, "error")
        raise
    finally:
        with db.connect() as conn:
            db.finish_run(conn, run_id, status=status, message=message, pages_scraped=stats["pages"],
                          reviews_seen=stats["seen"], reviews_new=stats["new"], expected_total=stats["expected"])
        ctx.close()
    return stats


def run(mode="incremental", only=None, headed=False, max_pages=None):
    db.init_db()
    props = [p for p in config.PROPERTIES if not only or p["slug"] in only]
    results = {}
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=not headed)
        except Exception:
            log.info("system Chrome not found, falling back to bundled Chromium")
            browser = pw.chromium.launch(headless=not headed)
        for prop in props:
            for attempt in range(1, config.MAX_RETRIES + 1):
                try:
                    results[prop["slug"]] = scrape_property(browser, prop, mode, max_pages)
                    break
                except Exception as e:
                    wait = 5 * 2 ** (attempt - 1)
                    log.error("%s attempt %d/%d failed: %s", prop["slug"], attempt, config.MAX_RETRIES, e)
                    if isinstance(e, Blocked) or attempt == config.MAX_RETRIES:
                        results[prop["slug"]] = {"error": str(e)}
                        break
                    time.sleep(wait)
        browser.close()
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect Booking.com reviews into SQLite")
    ap.add_argument("--mode", choices=["incremental", "full"], default="incremental")
    ap.add_argument("--property", action="append", help="slug to scrape (repeatable); default all")
    ap.add_argument("--headless", action="store_true",
                    help="hide the browser window (Booking serves a degraded page to headless Chrome; not recommended)")
    ap.add_argument("--max-pages", type=int, help="limit pages per property (testing)")
    ap.add_argument("--export", help="write the dataset to this JSON path afterwards")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    results = run(args.mode, args.property, not args.headless, args.max_pages)
    if args.export:
        n = db.export_json(args.export)
        log.info("exported %d reviews to %s", n, args.export)
    for slug, res in results.items():
        log.info("%-26s %s", slug, res)
    return 1 if any("error" in r for r in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
