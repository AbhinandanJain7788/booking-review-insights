import unittest

from bs4 import BeautifulSoup

from reviewhub.insights import sentiment, tag_text
from reviewhub.parse import parse_card, parse_date, parse_stay_month

CARD = """
<div data-testid="review-card"><div data-testid="review">
 <div data-testid="review-avatar"><h4>Justine</h4><img src="x/flags/Au.png"><span> Australia</span></div>
 <span data-testid="review-room-name">Superior Double Room (Ensuite)</span>
 <span data-testid="review-num-nights">1 night&nbsp;·&nbsp;</span><span data-testid="review-stay-date">November 2026</span>
 <span data-testid="review-traveler-type">Couple</span>
 <span data-testid="review-date">Reviewed: 25 November 2026</span>
 <h4 data-testid="review-title">Good location</h4>
 <div data-testid="review-score">Scored 5.0 5.0</div>
 <div data-testid="review-positive-text">Great location</div>
 <div data-testid="review-negative-text">Aircon very loud. Difficulty accessing building.</div>
</div></div>"""


class ParseTests(unittest.TestCase):
    def test_card(self):
        r = parse_card(BeautifulSoup(CARD, "html.parser").select_one('[data-testid="review-card"]'))
        self.assertEqual(r["score"], 5.0)
        self.assertEqual(r["review_date"], "2026-11-25")
        self.assertEqual(r["stay_month"], "2026-11")
        self.assertEqual(r["nights"], 1)
        self.assertEqual(r["reviewer_country"], "Australia")
        self.assertEqual(r["traveler_type"], "Couple")

    def test_dates(self):
        self.assertEqual(parse_date("Reviewed: 3 March 2025"), "2025-03-03")
        self.assertIsNone(parse_date("garbage"))
        self.assertEqual(parse_stay_month("Mar 2025"), "2025-03")


class InsightTests(unittest.TestCase):
    def test_sentiment(self):
        self.assertEqual(sentiment(9.0), "positive")
        self.assertEqual(sentiment(6.0), "negative")
        self.assertEqual(sentiment(7.0), "neutral")

    def test_topics(self):
        self.assertIn("cleanliness", tag_text("The bathroom was dirty and smelly"))
        self.assertIn("noise", tag_text("Very noisy at night, couldn't sleep"))
        self.assertIn("checkin", tag_text("Check in was outsourced overseas"))
        self.assertIn("value", tag_text("Overpriced for what you get"))
        self.assertEqual(tag_text("Nothing"), [])
        self.assertEqual(tag_text(""), [])


if __name__ == "__main__":
    unittest.main()
