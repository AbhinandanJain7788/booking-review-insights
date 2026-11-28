"""Pure HTML -> dict parsing for one Booking.com review card.

Kept separate from browser code so it can be unit-tested against saved HTML and so that a
change to Booking's markup only requires touching this file. Booking exposes stable
`data-testid` attributes (unlike its obfuscated CSS class names), so we anchor on those.
"""
import re
from datetime import datetime

from bs4 import BeautifulSoup

REQUIRED_FIELDS = ("review_date", "score")


def _txt(node):
    if node is None:
        return None
    t = re.sub(r"\s+", " ", node.get_text(" ", strip=True).replace("\xa0", " ")).strip()
    return t or None


def _tid(card, tid):
    return card.select_one(f'[data-testid="{tid}"]')


def parse_date(text):
    if not text:
        return None
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if not m:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(" ".join(m.groups()), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_stay_month(text):
    if not text:
        return None
    for fmt in ("%B %Y", "%b %Y"):
        try:
            return datetime.strptime(text.strip(), fmt).strftime("%Y-%m")
        except ValueError:
            continue
    return None


def parse_card(card) -> dict:
    """card: a BeautifulSoup element for one review-card."""
    # Booking's "no comment" placeholders should not count as text.
    def body(tid):
        t = _txt(_tid(card, tid))
        if t and t.lower().strip(". ") in {"", "n/a", "na"}:
            return None
        return t

    score_txt = _txt(_tid(card, "review-score"))
    score = None
    if score_txt:
        m = re.search(r"(\d+(?:[.,]\d+)?)", score_txt)
        if m:
            score = float(m.group(1).replace(",", "."))

    nights_txt = _txt(_tid(card, "review-num-nights"))
    nights = None
    if nights_txt:
        m = re.search(r"(\d+)", nights_txt)
        nights = int(m.group(1)) if m else None

    avatar = _tid(card, "review-avatar")
    name = country = None
    if avatar:
        name = _txt(avatar.find("h4"))
        # country sits in the sibling span next to the flag image
        span = avatar.select_one("img[src*='flags'] + span") or avatar.select_one("span")
        country = _txt(span)

    # Hotel reply (collapsed behind "Continue reading" in the UI; the scraper expands it first)
    response = None
    for node in card.find_all(string=re.compile(r"Hotel response", re.I)):
        block = node.find_parent("div")
        if block and block.parent:
            raw = _txt(block.parent)
            if raw:
                response = re.sub(r"^Hotel response:?\s*", "", raw, flags=re.I)
                response = re.sub(r"\s*Continue reading$|\s*Show less$", "", response).strip() or None
        break

    return {
        "reviewer_name": name,
        "reviewer_country": country,
        "traveler_type": _txt(_tid(card, "review-traveler-type")),
        "room_name": _txt(_tid(card, "review-room-name")),
        "nights": nights,
        "stay_month": parse_stay_month(_txt(_tid(card, "review-stay-date"))),
        "review_date": parse_date(_txt(_tid(card, "review-date"))),
        "score": score,
        "title": _txt(_tid(card, "review-title")),
        "positive_text": body("review-positive-text"),
        "negative_text": body("review-negative-text"),
        "hotel_response": response,
    }


def parse_cards(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    return [parse_card(c) for c in soup.select('[data-testid="review-card"]')]


def is_valid(review: dict) -> bool:
    return all(review.get(f) is not None for f in REQUIRED_FIELDS)
