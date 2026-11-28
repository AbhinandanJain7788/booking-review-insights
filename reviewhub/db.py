"""SQLite storage. Dedup is enforced by a UNIQUE content fingerprint."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint     TEXT NOT NULL UNIQUE,
    property_slug   TEXT NOT NULL,
    reviewer_name   TEXT,
    reviewer_country TEXT,
    traveler_type   TEXT,
    room_name       TEXT,
    nights          INTEGER,
    stay_month      TEXT,          -- e.g. 2026-11 (month of stay)
    review_date     TEXT NOT NULL, -- ISO date the review was written
    score           REAL,          -- Booking.com score, 0-10
    title           TEXT,
    positive_text   TEXT,
    negative_text   TEXT,
    hotel_response  TEXT,
    first_seen_at   TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_prop_date ON reviews(property_slug, review_date);

CREATE TABLE IF NOT EXISTS scrape_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    property_slug   TEXT NOT NULL,
    mode            TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    status          TEXT NOT NULL,   -- ok | partial | failed
    pages_scraped   INTEGER DEFAULT 0,
    reviews_seen    INTEGER DEFAULT 0,
    reviews_new     INTEGER DEFAULT 0,
    expected_total  INTEGER,         -- count Booking.com advertises
    message         TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)


def fingerprint(slug: str, r: dict) -> str:
    """Booking.com exposes no public review id, so identify a review by its content."""
    parts = [
        slug,
        (r.get("reviewer_name") or "").strip().lower(),
        (r.get("reviewer_country") or "").strip().lower(),
        r.get("review_date") or "",
        str(r.get("score")),
        (r.get("title") or "").strip().lower(),
        (r.get("positive_text") or "").strip().lower()[:200],
        (r.get("negative_text") or "").strip().lower()[:200],
    ]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def upsert_review(conn, slug: str, r: dict) -> bool:
    """Insert review; returns True if it was new. Existing rows just get last_seen_at bumped
    (and the hotel response refreshed, since hotels reply after the review is published)."""
    fp = fingerprint(slug, r)
    ts = now_iso()
    cur = conn.execute("SELECT id FROM reviews WHERE fingerprint = ?", (fp,))
    row = cur.fetchone()
    if row:
        conn.execute(
            "UPDATE reviews SET last_seen_at = ?, hotel_response = COALESCE(?, hotel_response) WHERE id = ?",
            (ts, r.get("hotel_response"), row["id"]),
        )
        return False
    conn.execute(
        """INSERT INTO reviews (fingerprint, property_slug, reviewer_name, reviewer_country,
              traveler_type, room_name, nights, stay_month, review_date, score, title,
              positive_text, negative_text, hotel_response, first_seen_at, last_seen_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (fp, slug, r.get("reviewer_name"), r.get("reviewer_country"), r.get("traveler_type"),
         r.get("room_name"), r.get("nights"), r.get("stay_month"), r["review_date"], r.get("score"),
         r.get("title"), r.get("positive_text"), r.get("negative_text"), r.get("hotel_response"), ts, ts),
    )
    return True


def known_fingerprints(conn, slug: str) -> set:
    return {x[0] for x in conn.execute("SELECT fingerprint FROM reviews WHERE property_slug = ?", (slug,))}


def start_run(conn, slug: str, mode: str) -> int:
    cur = conn.execute(
        "INSERT INTO scrape_runs (property_slug, mode, started_at, status) VALUES (?,?,?, 'running')",
        (slug, mode, now_iso()),
    )
    return cur.lastrowid


def finish_run(conn, run_id: int, **fields):
    fields["finished_at"] = now_iso()
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE scrape_runs SET {cols} WHERE id = ?", (*fields.values(), run_id))


def export_json(path):
    """Dump the dataset (sample data deliverable)."""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM reviews ORDER BY review_date DESC, property_slug")]
    for r in rows:
        r.pop("fingerprint", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    return len(rows)
