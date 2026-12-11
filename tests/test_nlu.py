"""Tests for nlu.py: the rule-based reading of one message."""

import pytest

import backend
import nlu
from backend import (ACCOUNT_CREDIT, LATE_DELIVERY, MISSING_ITEM, NOT_DELIVERED,
                     REFUND, REPLACEMENT, WRONG_ITEM)

ORDERS = backend.load_orders()


@pytest.mark.parametrize("text, expected", [
    ("My order ORD1001 was late", ["ORD1001"]),
    ("ord 1002", ["ORD1002"]),
    ("order ORD#1003 please", ["ORD1003"]),
    ("ORD1001 and ORD1002", ["ORD1001", "ORD1002"]),
    ("ORD1001, I said ORD1001", ["ORD1001"]),
    ("ORD12", ["ORD12"]),  # found here; the dialogue says the format is wrong
    ("no order id here", []),
])
def test_extract_order_ids(text, expected):
    assert nlu.extract_order_ids(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("The coke was missing", [MISSING_ITEM]),
    ("They forgot my naan", [MISSING_ITEM]),
    ("I got the wrong item", [WRONG_ITEM]),
    ("I got fries instead of a burger", [WRONG_ITEM]),
    ("My order arrived very late", [LATE_DELIVERY]),
    ("Delivery was delayed", [LATE_DELIVERY]),
    ("It took forever", [LATE_DELIVERY]),
    ("My order never arrived", [NOT_DELIVERED]),
    ("I didn't receive my order", [NOT_DELIVERED]),
    ("Still waiting for my food", [NOT_DELIVERED]),
    ("The food was cold", [nlu.OTHER_PROBLEM]),
    ("There was a problem with my food", []),
])
def test_classify_issue(text, expected):
    assert nlu.classify_issue(text, item_mentioned=False) == expected


def test_never_came_with_an_item_is_a_missing_item():
    assert nlu.classify_issue("My coke never came", item_mentioned=True) == [MISSING_ITEM]


def test_two_problems_are_both_returned():
    assert nlu.classify_issue("It was late and the curry spilled", item_mentioned=False) == [
        LATE_DELIVERY, nlu.OTHER_PROBLEM]


@pytest.mark.parametrize("text, order_id, expected", [
    ("one coke was missing", "ORD1001", ["Coca-Cola (300 ml)"]),           # alias
    ("2 Cokes were missing", "ORD1001", ["Coca-Cola (300 ml)"]),           # plural
    ("the chicken biryani", "ORD1001", ["Chicken Biryani"]),               # full name
    ("the naan", "ORD1003", ["Butter Naan"]),                              # alias
    ("the veg burger was missing", "ORD1002", ["Veg Burger"]),             # longer term wins
    ("the burger was missing", "ORD1002", ["Veg Burger", "Chicken Burger"]),  # ambiguous
    ("got a veg burger instead of the chicken burger", "ORD1002", ["Chicken Burger"]),
    ("the pizza", "ORD1001", []),                                          # not in this order
])
def test_extract_items(text, order_id, expected):
    assert nlu.extract_items(text, ORDERS[order_id]) == expected


def test_no_items_without_an_order():
    assert nlu.extract_items("the coke", None) == []


@pytest.mark.parametrize("text, expected", [
    ("2 were missing", 2),
    ("only one", 1),
    ("Actually both were missing", 2),
    ("three cokes", 3),
    ("ORD1001 had a missing coke", None),      # digits of the order ID are not a quantity
    ("it came 45 minutes late", None),         # a time, not a quantity
    ("the 300 ml coke", None),                 # a size, not a quantity
    ("the coke was missing", None),
])
def test_extract_quantity(text, expected):
    assert nlu.extract_quantity(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("I want a refund", REFUND),
    ("Can I have my money back", REFUND),
    ("send a replacement instead", REPLACEMENT),
    ("please resend it", REPLACEMENT),
    ("account credit is fine", ACCOUNT_CREDIT),
    ("refund or replacement, whichever", None),  # two choices: unclear
    ("the coke was missing", None),
])
def test_extract_resolution(text, expected):
    assert nlu.extract_resolution(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("yes", "AFFIRM"), ("Yes please", "AFFIRM"), ("ok", "AFFIRM"), ("retry", "AFFIRM"),
    ("no", "DENY"), ("Nope", "DENY"),
    ("cancel", "CANCEL"), ("never mind", "CANCEL"),
    ("Hi there", "GREETING"),
    ("the coke was missing", None),
])
def test_detect_act(text, expected):
    assert nlu.detect_act(text) == expected


def test_parse_message_reads_several_details_at_once():
    result = nlu.parse_message("One Coke was missing from ORD1001 and I want a refund.", ORDERS["ORD1001"])
    assert result == {
        "order_ids": ["ORD1001"],
        "issue": MISSING_ITEM,
        "issue_options": [],
        "items": ["Coca-Cola (300 ml)"],
        "quantity": 1,
        "resolution": REFUND,
        "act": None,
    }
