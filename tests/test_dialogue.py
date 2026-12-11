"""Tests for dialogue.py (whole conversations) and app.py (the Streamlit page).

Every test saves complaints in a temporary file, never in the project's runtime folder.
"""

import json

import pytest
from streamlit.testing.v1 import AppTest

import backend
from dialogue import ConversationState, handle_turn

ORDERS = backend.load_orders()
FIRST_MESSAGE = "One Coke was missing from ORD1001 and I want a refund."


@pytest.fixture
def store(tmp_path):
    return backend.ComplaintStore(tmp_path / "complaints.json")


def chat(store, *messages):
    """Run a conversation and return (state, list of replies)."""
    state = ConversationState()
    replies = [handle_turn(state, text, ORDERS, store) for text in messages]
    return state, replies


# --- The five use cases ---------------------------------------------------------

def test_uc1_several_details_in_one_message(store):
    state, replies = chat(store, FIRST_MESSAGE)
    assert "Refund of INR 60" in replies[0]
    assert store.load_all() == []  # only a proposal so far

    handle_turn(state, "yes", ORDERS, store)
    [record] = store.load_all()
    assert record["complaint_id"] == "CMP-0001"
    assert (record["item"], record["quantity"], record["amount"]) == ("Coca-Cola (300 ml)", 1, 60)


def test_uc2_missing_details_are_asked_one_at_a_time(store):
    state, replies = chat(store, "Hi, there was a problem with my food.", "ORD1003",
                          "The naan was missing", "only one", "yes")
    assert "order ID" in replies[0]
    assert "What went wrong with ORD1003" in replies[1]
    assert "How many Butter Naan were missing" in replies[2]
    assert "Refund of INR 40" in replies[3]
    assert store.load_all()[0]["amount"] == 40


def test_uc3_quantity_correction_recalculates_the_amount(store):
    state, replies = chat(store, FIRST_MESSAGE, "Actually both were missing.", "yes")
    assert "Refund of INR 120" in replies[1]
    [record] = store.load_all()
    assert record["quantity"] == 2 and record["amount"] == 120


def test_uc4_wrong_item_and_change_to_replacement(store):
    state, replies = chat(store, "I got a Veg Burger instead of the Chicken Burger in ORD1002",
                          "Actually send a replacement instead", "yes")
    assert "Wrong item - 1 x Chicken Burger" in replies[0]
    assert "Replacement of 1 x Chicken Burger" in replies[1]
    [record] = store.load_all()
    assert record["resolution"] == "REPLACEMENT" and record["amount"] == 0


def test_uc5_late_delivery_uses_the_recorded_times(store):
    state, replies = chat(store, "My order ORD1004 arrived very late.", "yes")
    assert "delivered 45 minutes after the promised time" in replies[0]
    [record] = store.load_all()
    assert record["resolution"] == "ACCOUNT_CREDIT" and record["amount"] == 100


def test_failed_delivery_gets_a_full_refund(store):
    chat(store, "ORD1007 never arrived", "yes")
    assert store.load_all()[0]["amount"] == 534


# --- Confirmation and the complaint store -------------------------------------------

def test_nothing_is_saved_without_yes(store):
    chat(store, FIRST_MESSAGE, "Actually both were missing.", "replacement instead")
    assert store.load_all() == []


def test_yes_without_a_proposal_saves_nothing(store):
    state, replies = chat(store, "yes")
    assert "nothing to confirm" in replies[0]
    assert store.load_all() == []


def test_second_yes_does_not_create_a_duplicate(store):
    state, replies = chat(store, FIRST_MESSAGE, "yes", "yes")
    assert "already been submitted" in replies[2]
    assert len(store.load_all()) == 1


def test_cancel_saves_nothing(store):
    state, replies = chat(store, FIRST_MESSAGE, "cancel")
    assert "Nothing was submitted" in replies[1]
    assert state.finished and store.load_all() == []


def test_no_keeps_the_proposal_and_asks_what_to_change(store):
    state, replies = chat(store, FIRST_MESSAGE, "no", "yes")
    assert "Tell me what to change" in replies[1]
    assert len(store.load_all()) == 1


def test_service_outage_then_retry(store):
    state, replies = chat(store, FIRST_MESSAGE)
    store.simulate_failure = True
    reply = handle_turn(state, "yes", ORDERS, store)
    assert "temporarily unavailable" in reply and "Nothing was saved" in reply
    assert store.load_all() == []

    store.simulate_failure = False
    reply = handle_turn(state, "retry", ORDERS, store)
    assert "Complaint ID: CMP-0001" in reply


def test_summary_is_read_back_from_the_store(store):
    state, replies = chat(store, FIRST_MESSAGE, "yes")
    record = store.get(state.complaint_id)
    assert f"Complaint ID: {record['complaint_id']}" in replies[1]
    assert f"Status: {record['status']}" in replies[1]


# --- Validation and error handling ------------------------------------------------------

def test_invalid_order_id_format(store):
    state, replies = chat(store, "My order ORD12 had a missing coke")
    assert "doesn't look like an order ID" in replies[0]


def test_order_that_does_not_exist(store):
    state, replies = chat(store, "ORD9999")
    assert "couldn't find an order with ID ORD9999" in replies[0]


def test_two_order_ids_are_not_guessed(store):
    state, replies = chat(store, "ORD1001 or maybe ORD1002")
    assert "more than one order ID" in replies[0] and state.order is None


def test_quantity_larger_than_ordered(store):
    state, replies = chat(store, "3 Cokes were missing from ORD1001")
    assert "has only 2 x Coca-Cola (300 ml)" in replies[0]
    assert state.quantity is None


def test_item_not_in_the_order(store):
    state, replies = chat(store, "The pizza from ORD1001 was missing", "pizza")
    assert "Which item was missing" in replies[0]
    assert "couldn't find that item in ORD1001" in replies[1]


def test_ambiguous_item_is_asked_about(store):
    state, replies = chat(store, "The burger from ORD1002 was missing", "the veg burger")
    assert "Veg Burger or Chicken Burger" in replies[0]
    assert "Refund of INR 150" in replies[1]


def test_two_problems_are_not_guessed(store):
    state, replies = chat(store, "ORD1001: my order was late and the curry spilled")
    assert "not sure which problem" in replies[0]


def test_problem_type_not_handled(store):
    state, replies = chat(store, "ORD1008 the food was cold")
    assert "contact customer support" in replies[0]


def test_out_of_scope_message_repeats_the_question(store):
    state, replies = chat(store, "The coke from ORD1001 was missing", "Book a flight for me.", "2", "yes")
    assert "only help with problems with food delivery orders" in replies[1]
    assert "How many Coca-Cola (300 ml) were missing" in replies[1]
    assert store.load_all()[0]["quantity"] == 2


def test_resolution_not_allowed_by_the_policy(store):
    state, replies = chat(store, FIRST_MESSAGE, "Can I get account credit instead?", "yes")
    assert "account credit is not available" in replies[1]
    assert store.load_all()[0]["resolution"] == "REFUND"


@pytest.mark.parametrize("message, rule", [
    ("ORD1003 was late", "LD-1"),                   # only 20 minutes late
    ("ORD1001 never arrived", "ND-2"),              # recorded as delivered
    ("The shawarma from ORD1007 was missing", "IT-1"),  # delivery failed
])
def test_not_eligible_cases_close_without_saving(store, message, rule):
    state, replies = chat(store, message)
    assert f"policy rule {rule}" in replies[0] and "Nothing was submitted" in replies[0]
    assert state.finished and store.load_all() == []


def test_changing_the_order_clears_the_old_item(store):
    state, replies = chat(store, FIRST_MESSAGE, "Sorry, it was order ORD1003")
    assert state.order["order_id"] == "ORD1003" and state.item is None
    assert "Which item was missing? ORD1003 has" in replies[1]


# --- Streamlit page (headless) ------------------------------------------------------------

@pytest.fixture
def app(tmp_path):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.session_state["store"] = backend.ComplaintStore(tmp_path / "complaints.json")
    at.run()
    return at


def send(at, text):
    at.chat_input[0].set_value(text).run()


def test_app_shows_the_welcome_message(app):
    assert not app.exception
    assert app.title[0].value == "Food Delivery Complaint Assistant"
    assert "Hello!" in app.chat_message[0].markdown[0].value


def test_app_keeps_state_and_saves_only_after_yes(app, tmp_path):
    path = tmp_path / "complaints.json"
    send(app, FIRST_MESSAGE)
    send(app, "Actually both were missing.")
    assert not path.exists()
    send(app, "yes")
    assert not app.exception
    assert len(json.loads(path.read_text())) == 1
    assert "Complaint ID: CMP-0001" in app.chat_message[-1].markdown[0].value


def test_app_new_conversation_button_resets_the_chat(app):
    send(app, FIRST_MESSAGE)
    app.sidebar.button[0].click().run()
    assert app.session_state["conversation"].transcript == []


def test_app_outage_checkbox_shows_the_error(app, tmp_path):
    app.sidebar.checkbox[0].check().run()
    send(app, FIRST_MESSAGE)
    send(app, "yes")
    assert not app.exception
    assert "temporarily unavailable" in app.chat_message[-1].markdown[0].value
    assert not (tmp_path / "complaints.json").exists()
