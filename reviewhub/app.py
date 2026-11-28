"""Flask API + static dashboard.  Run:  python -m reviewhub.app"""
import os
import shutil
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta

from flask import Flask, jsonify, request, send_from_directory

from . import config, db
from .insights import TOPIC_LABELS, avg, enrich, headline_insights, topic_breakdown, week_start

# Hosted demo mode (Vercel): the filesystem is read-only and there is no Chrome, so serve a copy of
# the bundled database and disable the scraper button.
READONLY = bool(os.environ.get("VERCEL"))
if READONLY:
    _tmp = "/tmp/reviews.db"
    if not os.path.exists(_tmp):
        shutil.copy(config.DB_PATH, _tmp)
    config.DB_PATH = type(config.DB_PATH)(_tmp)

app = Flask(__name__, static_folder=str(config.ROOT / "web"), static_url_path="")
PROPS = {p["slug"]: p for p in config.PROPERTIES}

_refresh = {"running": False, "started": None, "finished": None, "ok": None, "message": ""}


# ---------------------------------------------------------------- data access
def load_reviews():
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM reviews ORDER BY review_date DESC, id DESC")]
    for r in rows:
        r["property"] = PROPS.get(r["property_slug"], {}).get("short", r["property_slug"])
        r["date"] = date.fromisoformat(r["review_date"])
        enrich(r)
    return rows


def parse_filters():
    slug = request.args.get("property") or None
    d_from = request.args.get("from") or None
    d_to = request.args.get("to") or None
    asof = request.args.get("asof") or None
    return (slug if slug in PROPS else None,
            date.fromisoformat(d_from) if d_from else None,
            date.fromisoformat(d_to) if d_to else None,
            date.fromisoformat(asof) if asof else date.today())


def in_range(rows, slug=None, d_from=None, d_to=None):
    return [r for r in rows
            if (not slug or r["property_slug"] == slug)
            and (not d_from or r["date"] >= d_from)
            and (not d_to or r["date"] <= d_to)]


def share(rows, kind):
    return round(100 * sum(1 for r in rows if r["sentiment"] == kind) / len(rows)) if rows else None


def period_stats(rows):
    return {"avg": avg(r["score"] for r in rows), "count": len(rows),
            "positive": sum(1 for r in rows if r["sentiment"] == "positive"),
            "negative": sum(1 for r in rows if r["sentiment"] == "negative"),
            "negative_share": share(rows, "negative"), "positive_share": share(rows, "positive")}


def public(r):
    return {k: r[k] for k in (
        "id", "property", "property_slug", "reviewer_name", "reviewer_country", "traveler_type", "room_name",
        "nights", "stay_month", "review_date", "score", "title", "positive_text", "negative_text",
        "hotel_response", "sentiment", "issue_topics", "praise_topics")}


# ---------------------------------------------------------------- API
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/meta")
def meta():
    rows = load_reviews()
    with db.connect() as conn:
        last = conn.execute("SELECT MAX(finished_at) FROM scrape_runs WHERE status IN ('ok','partial')").fetchone()[0]
        runs = [dict(r) for r in conn.execute(
            "SELECT property_slug, mode, finished_at, status, reviews_new, expected_total, message "
            "FROM scrape_runs WHERE id IN (SELECT MAX(id) FROM scrape_runs GROUP BY property_slug) "
            "ORDER BY property_slug")]  # latest run per property
    return jsonify({
        "properties": [{"slug": p["slug"], "name": p["name"], "short": p["short"], "url": p["url"]}
                       for p in config.PROPERTIES],
        "topics": TOPIC_LABELS,
        "total_reviews": len(rows),
        "first_review": min((r["review_date"] for r in rows), default=None),
        "latest_review": max((r["review_date"] for r in rows), default=None),
        "last_updated": last,
        "recent_runs": runs,
        "readonly": READONLY,
        "thresholds": {"positive_min": config.POSITIVE_MIN, "negative_max": config.NEGATIVE_MAX},
    })


@app.get("/api/dashboard")
def dashboard():
    slug, d_from, d_to, asof = parse_filters()
    rows = load_reviews()

    # --- Weekly KPIs (Mon-Sun weeks relative to 'as of' date; respect property filter only)
    this_start = week_start(asof)
    last_start = this_start - timedelta(days=7)
    scoped = in_range(rows, slug)
    this_week = [r for r in scoped if this_start <= r["date"] <= asof]
    last_week = [r for r in scoped if last_start <= r["date"] < this_start]
    t, l = period_stats(this_week), period_stats(last_week)
    delta = round(t["avg"] - l["avg"], 2) if t["avg"] is not None and l["avg"] is not None else None
    last30 = period_stats([r for r in scoped if r["date"] > asof - timedelta(days=30)])
    all_time = period_stats(scoped)

    # --- Filtered window drives trends, topics, breakdown
    window = in_range(rows, slug, d_from, d_to)

    # property breakdown
    breakdown = []
    for p in config.PROPERTIES:
        if slug and p["slug"] != slug:
            continue
        prows = [r for r in rows if r["property_slug"] == p["slug"]]
        w = [r for r in prows if (not d_from or r["date"] >= d_from) and (not d_to or r["date"] <= d_to)]
        tw = [r for r in prows if this_start <= r["date"] <= asof]
        lw = [r for r in prows if last_start <= r["date"] < this_start]
        issues = [x for x in topic_breakdown(w, "issue") if x["count"]]
        breakdown.append({
            "slug": p["slug"], "name": p["name"], "short": p["short"],
            "period": period_stats(w), "this_week": period_stats(tw), "last_week": period_stats(lw),
            "all_time_avg": avg(r["score"] for r in prows),
            "top_issue": issues[0] if issues else None,
        })

    # weekly trend (positive / neutral / negative counts + avg score)
    # A single week is not a trend, so always show at least the last 12 weeks.
    min_from = asof - timedelta(weeks=12)
    t_from = min(d_from, min_from) if d_from else None
    trend_rows = in_range(rows, slug, t_from, d_to)
    trend = []
    if trend_rows:
        first = week_start(min(r["date"] for r in trend_rows))
        last = week_start(max(max(r["date"] for r in trend_rows), asof if not d_to else d_to))
        weekly = (last - first).days // 7 <= 30   # beyond ~30 weeks bars get unreadable -> bucket by month
        cur = first
        while cur <= last:
            if weekly:
                end = cur + timedelta(days=7)
                nxt = end
            else:
                cur = cur.replace(day=1) if cur == first else cur
                nxt = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
            wk = [r for r in trend_rows if cur <= r["date"] < nxt]
            s = period_stats(wk)
            trend.append({"week_start": cur.isoformat(), **s,
                          "neutral": s["count"] - s["positive"] - s["negative"]})
            cur = nxt

    # score distribution
    buckets = {"Superb (9+)": 0, "Good (7-9)": 0, "Passable (5-7)": 0, "Poor (<5)": 0}
    for r in window:
        sc = r["score"] or 0
        buckets["Superb (9+)" if sc >= 9 else "Good (7-9)" if sc >= 7 else "Passable (5-7)" if sc >= 5 else "Poor (<5)"] += 1

    label = "in this period"
    return jsonify({
        "asof": asof.isoformat(),
        "week": {"start": this_start.isoformat(), "prev_start": last_start.isoformat(),
                 "this": t, "last": l, "delta": delta, "last30": last30, "all_time": all_time},
        "week_insights": headline_insights(this_week, "this week"),
        "period_insights": headline_insights(window, label),
        "breakdown": breakdown,
        "trend": trend,
        "distribution": [{"label": k, "count": v} for k, v in buckets.items()],  # list keeps band order
        "topics_issue": topic_breakdown(window, "issue"),
        "topics_praise": topic_breakdown(window, "praise"),
        "period": period_stats(window),
    })


@app.get("/api/reviews")
def reviews():
    slug, d_from, d_to, _ = parse_filters()
    rows = in_range(load_reviews(), slug, d_from, d_to)
    sent = request.args.get("sentiment")
    topic = request.args.get("topic")
    q = (request.args.get("q") or "").strip().lower()
    if sent in ("positive", "neutral", "negative"):
        rows = [r for r in rows if r["sentiment"] == sent]
    if topic in TOPIC_LABELS:
        rows = [r for r in rows if topic in r["issue_topics"] or topic in r["praise_topics"]]
    if q:
        rows = [r for r in rows if q in " ".join(filter(None, (
            r["title"], r["positive_text"], r["negative_text"], r["reviewer_name"], r["reviewer_country"]))).lower()]
    sort = request.args.get("sort", "newest")
    if sort == "lowest":
        rows.sort(key=lambda r: (r["score"] or 0, r["review_date"]))
    elif sort == "highest":
        rows.sort(key=lambda r: (-(r["score"] or 0), r["review_date"]))
    page = max(1, int(request.args.get("page", 1)))
    size = min(50, int(request.args.get("size", 10)))
    return jsonify({"total": len(rows), "page": page, "size": size,
                    "items": [public(r) for r in rows[(page - 1) * size: page * size]]})


@app.post("/api/refresh")
def refresh():
    if READONLY:
        return jsonify({"error": "read-only demo"}), 403
    if _refresh["running"]:
        return jsonify(_refresh), 409

    def work():
        _refresh.update(running=True, started=datetime.now().isoformat(timespec="seconds"), ok=None, message="")
        try:
            proc = subprocess.run([sys.executable, "-m", "reviewhub.scraper", "--mode", "incremental"],
                                  cwd=config.ROOT, capture_output=True, text=True, timeout=1500)
            _refresh.update(ok=proc.returncode == 0, message=(proc.stdout + proc.stderr)[-400:])
        except Exception as e:  # timeout etc.
            _refresh.update(ok=False, message=str(e))
        finally:
            _refresh.update(running=False, finished=datetime.now().isoformat(timespec="seconds"))

    threading.Thread(target=work, daemon=True).start()
    return jsonify({"started": True}), 202


@app.get("/api/refresh")
def refresh_status():
    return jsonify(_refresh)


def main():
    db.init_db()
    print("Dashboard running at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)


if __name__ == "__main__":
    main()
