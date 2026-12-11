"""Rule-based language understanding (NLU). No machine learning and no LLM.

parse_message() turns one user message into a dictionary of details:
order IDs, issue type, items, quantity, resolution and a dialogue act
(yes / no / cancel / greeting). Every rule is a regular expression, so the
same message always gives the same result and every decision can be explained.
"""

import re

from backend import (ACCOUNT_CREDIT, LATE_DELIVERY, MISSING_ITEM, NOT_DELIVERED,
                     REFUND, REPLACEMENT, WRONG_ITEM)

OTHER_PROBLEM = "OTHER_PROBLEM"  # a real complaint, but one this assistant does not handle

# Checked on cleaned text (lower case, no apostrophes): "didn't" becomes "didnt".
ISSUE_PATTERNS = {
    WRONG_ITEM: r"\bwrong\b|\binstead of\b|\bincorrect\b|\bnot what i ordered\b|\bdifferent (item|dish|food)\b",
    MISSING_ITEM: r"\bmissing\b|\bforgot\b|\bleft out\b|\bnot in the (bag|box|order)\b|\bwasnt in\b",
    LATE_DELIVERY: r"\blate\b|\bdelayed\b|\btook (too|so) long\b|\btook forever\b",
    NOT_DELIVERED: (r"\bnever (arrived|came|delivered|got|received)\b|\bnot (been )?delivered\b"
                    r"|\b(didnt|did not|hasnt|has not) (arrive|come|get|receive)\b|\bstill waiting\b"
                    r"|\bnot (arrived|received)\b"),
    OTHER_PROBLEM: (r"\bcold\b|\bstale\b|\bspill(ed|t)?\b|\bdamaged\b|\bcrushed\b|\bbroken\b|\bleak(ed|ing)?\b"
                    r"|\brude\b|\btaste[sd]?\b|\bquality\b|\braw\b|\bburnt\b|\bundercooked\b"),
}

RESOLUTION_PATTERNS = {
    REFUND: r"\brefund\b|\bmoney back\b",
    REPLACEMENT: r"\breplace(ment)?\b|\bresend\b|\bsend (another|it again|a new one)\b",
    ACCOUNT_CREDIT: r"\bcredit\b|\bvoucher\b|\bcoupon\b",
}

ACT_PATTERNS = [  # checked in this order; the first match wins
    ("CANCEL", r"\b(cancel|stop|quit|never mind|nevermind|forget it)\b"),
    ("AFFIRM", r"^(yes|y|yeah|yep|yup|sure|ok|okay|confirm|correct|go ahead|submit|retry|try again|please do)\b"),
    ("DENY", r"^(no|nope|nah|not really)\b"),
    ("GREETING", r"^(hi|hello|hey|good (morning|afternoon|evening))\b"),
]

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "both": 2}

# A number counts as a quantity unless a unit follows it ("45 minutes", "300 ml", "100 rupees").
QUANTITY_PATTERN = re.compile(
    r"\b([0-9]+|" + "|".join(NUMBER_WORDS) + r")\b(?!\s*(min|mins|minutes|hour|hours|ml|rs|rupees|inr)\b)"
)
ORDER_ID_IN_TEXT = re.compile(r"\bord\s*#?\s*([0-9]+)\b")


def clean(text):
    """Lower case, remove apostrophes, and turn every other symbol into a space."""
    text = text.lower().replace("'", "").replace("’", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def extract_order_ids(text):
    """All order IDs in the message, e.g. "ord 1001" -> ["ORD1001"]. Format is checked later."""
    found = []
    for digits in ORDER_ID_IN_TEXT.findall(text.lower()):
        order_id = "ORD" + digits
        if order_id not in found:
            found.append(order_id)
    return found


def item_terms(item):
    """Words that refer to an item: its full name, its aliases and the last word of its name."""
    name = clean(re.sub(r"\(.*?\)", "", item["name"]))  # "Coca-Cola (300 ml)" -> "coca cola"
    terms = {name, name.split()[-1]}
    for alias in item.get("aliases", []):
        terms.add(clean(alias))
    return terms


def extract_items(text, order):
    """Names of the order's items mentioned in the message.

    Longer terms are checked first and removed once found, so "veg burger" finds
    only the Veg Burger, while "burger" alone finds both burgers (ambiguous).
    In "I got X instead of Y", Y is the ordered item, so only the text after
    "instead of" is searched.
    """
    if order is None:
        return []
    text = clean(text)
    if "instead of" in text:
        text = text.split("instead of", 1)[1]

    items_by_term = {}
    for item in order["items"]:
        for term in item_terms(item):
            items_by_term.setdefault(term, []).append(item["name"])

    found = []
    for term in sorted(items_by_term, key=len, reverse=True):
        pattern = r"\b" + re.escape(term) + r"(s|es)?\b"  # also match simple plurals: "cokes"
        if re.search(pattern, text):
            for name in items_by_term[term]:
                if name not in found:
                    found.append(name)
            text = re.sub(pattern, " ", text)
    return found


def extract_quantity(text):
    """The first number in the message that is not part of an order ID, or None."""
    text = ORDER_ID_IN_TEXT.sub(" ", clean(text))
    match = QUANTITY_PATTERN.search(text)
    if match is None:
        return None
    word = match.group(1)
    return int(word) if word.isdigit() else NUMBER_WORDS[word]


def classify_issue(text, item_mentioned):
    """Return a list of the issue types whose rules match.

    One rule decides between "order not delivered" and "item missing":
    "my coke never came" mentions an item, so it is a missing item.
    """
    text = clean(text)
    matched = [issue for issue, pattern in ISSUE_PATTERNS.items() if re.search(pattern, text)]
    if NOT_DELIVERED in matched and item_mentioned:
        matched.remove(NOT_DELIVERED)
        if MISSING_ITEM not in matched:
            matched.append(MISSING_ITEM)
    return matched


def extract_resolution(text):
    """REFUND, REPLACEMENT or ACCOUNT_CREDIT. None if none - or more than one - is mentioned."""
    text = clean(text)
    found = [resolution for resolution, pattern in RESOLUTION_PATTERNS.items() if re.search(pattern, text)]
    return found[0] if len(found) == 1 else None


def detect_act(text):
    """CANCEL, AFFIRM, DENY, GREETING or None."""
    text = clean(text)
    for act, pattern in ACT_PATTERNS:
        if re.search(pattern, text):
            return act
    return None


def parse_message(text, order=None):
    """Read every detail from one message. `order` is the order being discussed (or None)."""
    items = extract_items(text, order)
    issues = classify_issue(text, item_mentioned=bool(items))
    return {
        "order_ids": extract_order_ids(text),
        "issue": issues[0] if len(issues) == 1 else None,
        "issue_options": issues if len(issues) > 1 else [],
        "items": items,
        "quantity": extract_quantity(text),
        "resolution": extract_resolution(text),
        "act": detect_act(text),
    }
