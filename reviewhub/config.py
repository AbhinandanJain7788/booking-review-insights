"""Central configuration: properties, paths and tunables."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "reviews.db"
DEBUG_DIR = DATA_DIR / "debug"  # HTML/screenshot dumps written when a scrape fails

# Slug -> display info. "short" is the label used on charts/filters.
PROPERTIES = [
    {
        "slug": "olympic-paddington",
        "name": "Olympic Hotel Paddington",
        "short": "Paddington",
        "url": "https://www.booking.com/hotel/au/olympic-paddington.en-gb.html",
    },
    {
        "slug": "venus-potts-point-sydney",
        "name": "Potts Point",
        "short": "Potts Point",
        "url": "https://www.booking.com/hotel/au/venus-potts-point-sydney.en-gb.html",
    },
    {
        "slug": "venus-surry-hills",
        "name": "Central Sydney",
        "short": "Central Sydney",
        "url": "https://www.booking.com/hotel/au/venus-surry-hills.en-gb.html",
    },
    {
        "slug": "chateau-de-venus",
        "name": "Darling Harbour",
        "short": "Darling Harbour",
        "url": "https://www.booking.com/hotel/au/chateau-de-venus.en-gb.html",
    },
]

# Sentiment buckets on Booking's 0-10 scale (Booking scores run 2.5 - 10).
POSITIVE_MIN = 8.0   # score >= 8   -> positive review
NEGATIVE_MAX = 6.0   # score <= 6   -> negative review (between = neutral)

# Scraper behaviour
MAX_RETRIES = 3
PAGE_TIMEOUT_MS = 30_000
POLITE_DELAY_S = (1.2, 2.6)       # random pause between page turns
INCREMENTAL_STOP_AFTER_KNOWN_PAGES = 1  # stop when this many full pages contain only known reviews
