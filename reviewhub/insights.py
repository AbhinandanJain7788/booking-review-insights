"""Topic tagging and review analytics.

Methodology
-----------
Booking splits each review into a "liked" box and a "disliked" box. We exploit that:

  * complaints   = topics found in the *disliked* text (+ the title when the score is low)
  * praise       = topics found in the *liked* text
  * sentiment    = from the Booking score:   >= POSITIVE_MIN positive,  <= NEGATIVE_MAX negative

Topics are matched with keyword/regex dictionaries (English plus common French, Spanish, German,
Italian, Dutch and Danish words because a sizeable share of reviews are not in English).
It is transparent and tunable (edit TOPICS below), but it is not semantic: it cannot detect
sarcasm, and a mention is not a measure of severity. See README "Limitations".
"""
import re
from collections import Counter
from datetime import date, timedelta

from . import config

# topic id -> (label, regex alternatives). Word-ish matching; stems allowed with \w*.
TOPICS = {
    "cleanliness": ("Cleanliness", [
        r"clean\w*", r"dirt\w*", r"filth\w*", r"dust\w*", r"stain\w*", r"hair\b", r"mould\w*", r"mold\w*",
        r"smell\w*", r"stink\w*", r"odou?r", r"cockroach\w*", r"bed ?bug\w*", r"pests?\b", r"rats?\b", r"mice",
        r"sticky", r"grim\w*", r"unhygien\w*", r"hygien\w*", r"rubbish", r"propre\w*", r"sucio\w*",
        r"limpi\w*", r"schmutz\w*", r"sauber\w*", r"sporc\w*", r"pulit\w*", r"vies", r"beskidt\w*", r"snavs\w*",
        r"vuil\w*", r"schoon\w*",
    ]),
    "checkin": ("Check-in experience", [
        r"check[- ]?in\w*", r"check[- ]?out\w*", r"key ?(card|code)?s?\b", r"lock ?box", r"self[- ]check\w*",
        r"keypad", r"arriv\w*", r"waited", r"waiting", r"late arrival", r"early check", r"luggage", r"baggage",
        r"access\w* (the )?building", r"can'?t get in", r"locked out", r"entry code", r"instructions",
        r"outsourced", r"remote (reception|check)", r"registrat\w*", r"anmeld\w*", r"llegada", r"arriv[ée]e",
    ]),
    "staff": ("Staff & reception", [
        r"staff", r"receptionist\w*", r"reception\w*", r"manager\w*", r"owner\w*", r"host\b", r"service",
        r"rude\w*", r"unhelpful", r"helpful", r"friendly", r"welcom\w*", r"attitude", r"customer service",
        r"personal\b", r"personnel", r"accueil", r"personal\w*", r"mitarbeiter\w*", r"servizio", r"personale",
        r"medewerker\w*", r"betjening\w*", r"amable\w*",
    ]),
    "noise": ("Noise", [
        r"noisy", r"noise\w*", r"loud\w*", r"thin walls?", r"hear (everything|the|people|every)", r"party",
        r"partying", r"music", r"traffic", r"street noise", r"couldn'?t sleep", r"could not sleep",
        r"sleepless", r"snor\w*", r"construction", r"drilling", r"banging", r"slamming", r"bruit\w*", r"ruido\w*",
        r"l[äa]rm\w*", r"laut\w*", r"rumor\w*", r"lawaai\w*", r"st[øo]j\w*", r"bruyant\w*",
    ]),
    "facilities": ("Facilities & amenities", [
        r"wi-?fi", r"internet", r"lift\b", r"elevator", r"laundry", r"kitchen\w*", r"fridge", r"refrigerator",
        r"microwave", r"kettle", r"tv\b", r"television", r"parking", r"gym", r"pool", r"bar\b", r"lounge",
        r"breakfast", r"coffee", r"air[- ]?con\w*", r"a/c", r"\bac\b", r"heating", r"heater", r"hot water",
        r"water pressure", r"shower\w*", r"bathroom\w*", r"toilet\w*", r"towels?", r"amenit\w*", r"facilit\w*",
        r"hairdryer", r"hair dryer", r"iron\b", r"lockers?", r"luggage storage", r"climatisation", r"ducha",
        r"dusche", r"doccia", r"salle de (bain|douche)", r"ba[ñn]o", r"badezimmer", r"badev[æa]relse",
    ]),
    "location": ("Location", [
        r"location", r"located", r"close to", r"close\b", r"near\b", r"nearby", r"walking distance", r"walk\w*",
        r"central", r"convenient", r"stadium", r"station", r"train", r"bus\b", r"transport\w*", r"airport",
        r"neighbou?rhood", r"area\b", r"street", r"far from", r"position", r"emplacement", r"situ[ée]\w*",
        r"ubicaci[óo]n", r"lage\b", r"posizione", r"beliggenhed\w*", r"locatie", r"ligging", r"quartier",
        r"proche", r"cerca\b", r"nähe",
    ]),
    "room": ("Room condition & comfort", [
        r"bed\w*", r"mattress\w*", r"pillow\w*", r"sheets?\b", r"linen", r"blanket\w*", r"carpet\w*",
        r"old\b", r"outdated", r"dated", r"tired", r"worn", r"shabby", r"broken", r"damaged", r"leak\w*",
        r"tiny", r"small", r"cramped", r"cosy", r"cozy", r"window\w*", r"curtain\w*", r"paint\w*", r"walls?\b",
        r"furniture", r"renovat\w*", r"maintenance", r"uncomfortable", r"comfortable", r"comfort\w*",
        r"chambre\w*", r"habitaci[óo]n", r"zimmer", r"camera\b", r"kamer\w*", r"v[æa]relse\w*", r"literie",
        r"cama\b", r"bett\w*", r"lit\b", r"s[äa]ng\w*", r"seng\w*",
    ]),
    "value": ("Value for money", [
        r"value", r"price\w*", r"pric(e|ey)", r"expensive", r"overpriced", r"cheap\w*", r"affordable",
        r"worth", r"money", r"cost\w*", r"budget", r"\$\d+", r"rip[- ]?off", r"fees?\b", r"charge\w*",
        r"deposit", r"bond\b", r"refund\w*", r"prix", r"rapport qualit", r"precio", r"calidad[- ]precio",
        r"preis\w*", r"prezzo", r"qualit[àa]", r"pris\b", r"prijs",
    ]),
}

_COMPILED = {k: re.compile(r"(?<!\w)(?:" + "|".join(pats) + r")", re.I) for k, (_, pats) in TOPICS.items()}
_NO_COMMENT = re.compile(r"^\W*(nothing|none|n/?a|no complaints?|all good|everything( was)? (good|great|fine)|"
                         r"nada|rien|nichts|niente|niets|intet)\W*$", re.I)

TOPIC_LABELS = {k: v[0] for k, v in TOPICS.items()}


def tag_text(text: str) -> list[str]:
    if not text or _NO_COMMENT.match(text.strip()):
        return []
    return [k for k, rx in _COMPILED.items() if rx.search(text)]


def sentiment(score) -> str:
    if score is None:
        return "neutral"
    if score >= config.POSITIVE_MIN:
        return "positive"
    if score <= config.NEGATIVE_MAX:
        return "negative"
    return "neutral"


def enrich(row: dict) -> dict:
    """Add sentiment and topic tags to a review row."""
    s = sentiment(row.get("score"))
    neg_src = row.get("negative_text") or ""
    # Titles mix praise and complaint ("Good location, but dirty"), so only fall back to the
    # title for a low-scoring review that left nothing in the disliked box.
    if s == "negative" and not neg_src.strip() and row.get("title"):
        neg_src = row["title"]
    row["sentiment"] = s
    row["issue_topics"] = tag_text(neg_src)
    row["praise_topics"] = tag_text(row.get("positive_text") or "")
    return row


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())  # Monday


def avg(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def topic_breakdown(reviews: list[dict], kind="issue") -> list[dict]:
    """Share of reviews (of the relevant sentiment) mentioning each topic.

    kind='issue' -> denominator = negative reviews, counted from issue_topics
    kind='praise' -> denominator = positive reviews, counted from praise_topics
    """
    want = "negative" if kind == "issue" else "positive"
    pool = [r for r in reviews if r["sentiment"] == want]
    key = "issue_topics" if kind == "issue" else "praise_topics"
    counts = Counter(t for r in pool for t in r[key])
    total = len(pool)
    out = [{"topic": t, "label": TOPIC_LABELS[t], "count": counts.get(t, 0),
            "share": round(100 * counts.get(t, 0) / total) if total else 0} for t in TOPICS]
    return sorted(out, key=lambda x: (-x["count"], x["label"]))


def headline_insights(reviews: list[dict], label: str) -> list[str]:
    """Plain-English sentences for non-technical readers."""
    out = []
    neg = [r for r in reviews if r["sentiment"] == "negative"]
    pos = [r for r in reviews if r["sentiment"] == "positive"]
    if neg:
        issues = [t for t in topic_breakdown(reviews, "issue") if t["count"]]
        for t in issues[:2]:
            out.append(f"{t['share']}% of negative reviews {label} mentioned "
                       f"{t['label'].lower()} ({t['count']} of {len(neg)}).")
    if pos:
        praise = [t for t in topic_breakdown(reviews, "praise") if t["count"]]
        if praise:
            t = praise[0]
            out.append(f"{t['share']}% of positive reviews {label} praised {t['label'].lower()}.")
    if not out:
        out.append(f"No reviews {label} yet.")
    return out
