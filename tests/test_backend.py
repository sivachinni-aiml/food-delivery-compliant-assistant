"""Tests for backend.py: orders, the sample refund policy and the complaint store.

Every store test uses pytest's tmp_path, never the project's runtime folder.
"""

import json

import pytest

import backend
from backend import (ACCOUNT_CREDIT, LATE_DELIVERY, MISSING_ITEM, NOT_DELIVERED,
                     REFUND, REPLACEMENT, WRONG_ITEM)

ORDERS = backend.load_orders()


def item(order_id, name):
    return next(i for i in ORDERS[order_id]["items"] if i["name"] == name)


# --- Orders -------------------------------------------------------------------

def test_all_eight_synthetic_orders_are_loaded():
    assert sorted(ORDERS) == [f"ORD100{n}" for n in range(1, 9)]


def test_orders_file_is_marked_synthetic():
    data = json.loads(backend.ORDERS_FILE.read_text())
    assert "SYNTHETIC" in data["_meta"]["description"]


def test_order_without_a_required_field_is_rejected(tmp_path):
    bad_file = tmp_path / "orders.json"
    bad_file.write_text(json.dumps({"orders": [{"order_id": "ORD0001", "items": []}]}))
    with pytest.raises(ValueError, match="no 'total' field"):
        backend.load_orders(bad_file)


@pytest.mark.parametrize("order_id, valid", [
    ("ORD1001", True), ("ORD0000", True),
    ("ORD12", False), ("ORD12345", False), ("ord1001", False), ("1001", False),
])
def test_order_id_format(order_id, valid):
    assert backend.is_valid_order_id(order_id) is valid


@pytest.mark.parametrize("order_id, minutes", [
    ("ORD1001", 0),     # delivered 5 minutes early -> 0, never negative
    ("ORD1003", 20),
    ("ORD1004", 45),
    ("ORD1005", 75),
    ("ORD1007", None),  # never delivered
])
def test_delay_comes_from_the_recorded_times(order_id, minutes):
    assert backend.delay_minutes(ORDERS[order_id]) == minutes


# --- Refund policy --------------------------------------------------------------

def test_missing_item_is_unit_price_times_quantity():
    decision = backend.apply_policy(ORDERS["ORD1001"], MISSING_ITEM, item("ORD1001", "Coca-Cola (300 ml)"), 2)
    assert decision["eligible"] and decision["rule"] == "MI-1"
    assert decision["amount"] == 120
    assert decision["allowed"] == [REFUND, REPLACEMENT]


def test_wrong_item_uses_rule_wi1():
    decision = backend.apply_policy(ORDERS["ORD1002"], WRONG_ITEM, item("ORD1002", "Chicken Burger"), 1)
    assert decision["rule"] == "WI-1" and decision["amount"] == 180


def test_item_problem_without_item_or_quantity_needs_more_details():
    assert backend.apply_policy(ORDERS["ORD1001"], MISSING_ITEM) is None
    assert backend.apply_policy(ORDERS["ORD1001"], MISSING_ITEM, item("ORD1001", "Chicken Biryani")) is None


def test_item_problem_on_a_failed_delivery_is_not_eligible():
    decision = backend.apply_policy(ORDERS["ORD1007"], MISSING_ITEM)
    assert not decision["eligible"] and decision["rule"] == "IT-1"
    assert "DELIVERY_FAILED" in decision["reason"]


@pytest.mark.parametrize("order_id, eligible, amount", [
    ("ORD1003", False, 0),    # 20 minutes: below the 30-minute threshold
    ("ORD1004", True, 100),   # 45 minutes
    ("ORD1005", True, 100),   # 75 minutes: still the same flat credit
    ("ORD1001", False, 0),    # on time
])
def test_late_delivery_tiers(order_id, eligible, amount):
    decision = backend.apply_policy(ORDERS[order_id], LATE_DELIVERY)
    assert decision["eligible"] is eligible
    assert decision["amount"] == amount
    if eligible:
        assert decision["allowed"] == [ACCOUNT_CREDIT]


def test_late_delivery_for_an_undelivered_order_is_not_eligible():
    assert backend.apply_policy(ORDERS["ORD1007"], LATE_DELIVERY)["eligible"] is False


def test_failed_delivery_refunds_the_full_total():
    decision = backend.apply_policy(ORDERS["ORD1007"], NOT_DELIVERED)
    assert decision["eligible"] and decision["rule"] == "ND-1"
    assert decision["amount"] == 534


def test_not_delivered_claim_for_a_delivered_order_gets_no_automatic_refund():
    decision = backend.apply_policy(ORDERS["ORD1001"], NOT_DELIVERED)
    assert not decision["eligible"] and decision["rule"] == "ND-2"


def test_unknown_issue_type_is_an_error():
    with pytest.raises(ValueError):
        backend.apply_policy(ORDERS["ORD1001"], "FOOD_TOO_SPICY")


def test_replacement_pays_no_money():
    decision = backend.apply_policy(ORDERS["ORD1001"], MISSING_ITEM, item("ORD1001", "Coca-Cola (300 ml)"), 1)
    assert backend.amount_for(decision, REFUND) == 60
    assert backend.amount_for(decision, REPLACEMENT) == 0


# --- Complaint store ---------------------------------------------------------------

COMPLAINT = {"order_id": "ORD1001", "issue_type": MISSING_ITEM, "item": "Coca-Cola (300 ml)",
             "quantity": 1, "resolution": REFUND, "amount": 60, "currency": "INR", "policy_rule": "MI-1"}


def test_save_gives_increasing_ids_and_get_reads_back(tmp_path):
    store = backend.ComplaintStore(tmp_path / "complaints.json")
    assert store.save(COMPLAINT) == "CMP-0001"
    assert store.save(COMPLAINT) == "CMP-0002"
    record = store.get("CMP-0001")
    assert record["amount"] == 60 and record["status"] == "SUBMITTED"
    assert store.get("CMP-9999") is None


def test_save_writes_a_complete_file_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "complaints.json"
    backend.ComplaintStore(path).save(COMPLAINT)
    assert len(json.loads(path.read_text())) == 1
    assert not path.with_suffix(".tmp").exists()


def test_simulated_failure_writes_nothing(tmp_path):
    path = tmp_path / "complaints.json"
    store = backend.ComplaintStore(path, simulate_failure=True)
    with pytest.raises(backend.ComplaintStoreError, match="temporarily unavailable"):
        store.save(COMPLAINT)
    assert not path.exists()


def test_unreadable_file_is_reported(tmp_path):
    path = tmp_path / "complaints.json"
    path.write_text("not json")
    with pytest.raises(backend.ComplaintStoreError, match="could not be read"):
        backend.ComplaintStore(path).save(COMPLAINT)
    assert path.read_text() == "not json"  # nothing was overwritten
