"""Dialogue manager: remembers the conversation and decides every reply.

handle_turn() is the only function the interface (app.py) calls. In each turn:
  1. read the order ID first and look it up, so items can be matched to that order
  2. read the other details with nlu.parse_message()
  3. update the conversation state - a newer value always replaces an older one
  4. confirm, or ask for the next missing detail, or propose a resolution

A complaint is saved only when a proposal is on screen and the user says "yes".
"""

from __future__ import annotations

from dataclasses import dataclass, field

import backend
import nlu
from backend import ACCOUNT_CREDIT, ITEM_ISSUES, REFUND, REPLACEMENT

ISSUE_LABELS = {
    backend.MISSING_ITEM: "Missing item",
    backend.WRONG_ITEM: "Wrong item",
    backend.LATE_DELIVERY: "Late delivery",
    backend.NOT_DELIVERED: "Order not delivered",
    nlu.OTHER_PROBLEM: "Another kind of problem",
}
ITEM_VERBS = {backend.MISSING_ITEM: "missing", backend.WRONG_ITEM: "wrong"}
RESOLUTION_NAMES = {REFUND: "a refund", REPLACEMENT: "a replacement", ACCOUNT_CREDIT: "account credit"}

WELCOME_TEXT = (
    "Hello! I can help if an item was missing, you got the wrong item, your order was late, "
    "or it never arrived. Please tell me your order ID (for example ORD1001) and what went wrong."
)
NOT_HANDLED_TEXT = (
    "Sorry, I can only handle missing items, wrong items, late deliveries and orders that never "
    "arrived. For other problems, such as food quality, please contact customer support."
)


@dataclass
class ConversationState:
    order: dict | None = None        # the verified order
    issue: str | None = None         # e.g. "MISSING_ITEM"
    item: dict | None = None         # the affected item, taken from the order
    quantity: int | None = None
    resolution: str | None = None    # e.g. "REFUND"
    proposal: dict | None = None     # the complaint waiting for "yes" (None = nothing to confirm)
    asked_for: str | None = None     # the detail asked for last
    finished: bool = False           # submitted, cancelled, or nothing to file
    complaint_id: str | None = None
    transcript: list = field(default_factory=list)  # (speaker, text) pairs


def handle_turn(state, text, orders, store):
    """Process one user message and return the assistant's reply."""
    state.transcript.append(("user", text))
    reply = reply_to(state, text, orders, store)
    state.transcript.append(("assistant", reply))
    return reply


def reply_to(state, text, orders, store):
    if state.finished:
        if state.complaint_id:
            return (f"Complaint {state.complaint_id} has already been submitted. "
                    "Click New Conversation to report another problem.")
        return "This conversation has ended. Click New Conversation to start again."

    # 1. The order ID first.
    order_ids = nlu.extract_order_ids(text)
    order_changed = False
    if len(order_ids) > 1:
        return f"I see more than one order ID ({', '.join(order_ids)}). Which order is this about?"
    if order_ids:
        order_id = order_ids[0]
        if not backend.is_valid_order_id(order_id):
            return f"{order_id} doesn't look like an order ID. Order IDs look like ORD1001."
        if order_id not in orders:
            return f"I couldn't find an order with ID {order_id}. Please check the ID and try again."
        if state.order is None or state.order["order_id"] != order_id:
            state.order = orders[order_id]
            state.item = None  # the old item and quantity belonged to the old order
            state.quantity = None
            order_changed = True

    # 2. Everything else in the message.
    message = nlu.parse_message(text, state.order)
    if message["act"] == "CANCEL":
        state.finished = True
        state.proposal = None
        return "OK, I have cancelled this complaint. Nothing was submitted."

    # 3. Update the state. Any change makes the old proposal out of date.
    changed = update_state(state, message) or order_changed
    if changed:
        state.proposal = None

    # 4. A proposal is on screen and nothing changed: is this a "yes" or a "no"?
    if state.proposal is not None:
        if message["act"] == "AFFIRM":
            return submit(state, store)
        if message["act"] == "DENY":
            return ('No problem. Tell me what to change (for example "replacement instead" or '
                    '"actually 2 were missing"), or say "cancel".')

    # 5. Problems the assistant cannot decide on its own.
    if message["issue"] == nlu.OTHER_PROBLEM:
        return NOT_HANDLED_TEXT
    if message["issue_options"]:
        options = " or ".join(ISSUE_LABELS[issue].lower() for issue in message["issue_options"])
        return f"I'm not sure which problem you mean: {options}. I can handle one problem per complaint - which one?"
    if len(message["items"]) > 1 and state.issue in (None, *ITEM_ISSUES):
        return f"Which item do you mean: {' or '.join(message['items'])}?"

    # 6. Nothing useful in the message: say so, then repeat the question.
    has_content = bool(order_ids or message["issue"] or message["items"]
                       or message["quantity"] is not None or message["resolution"])
    prefix = ""
    if not has_content:
        if message["act"] == "GREETING":
            prefix = "Hello! "
        elif message["act"] in ("AFFIRM", "DENY"):
            prefix = "There is nothing to confirm yet. "
        elif state.asked_for == "item":
            prefix = f"I couldn't find that item in {state.order['order_id']}. "
        else:
            prefix = "Sorry, I can only help with problems with food delivery orders. "
    return prefix + next_step(state)


def update_state(state, message):
    """Copy new details from the message into the state. Returns True if anything changed."""
    changed = False
    issue = message["issue"]
    if issue and issue != nlu.OTHER_PROBLEM and issue != state.issue:
        state.issue = issue
        changed = True
    if len(message["items"]) == 1:
        item = find_item(state.order, message["items"][0])
        if state.item is None or item["name"] != state.item["name"]:
            if state.item is not None:
                state.quantity = None  # a quantity belongs to one item
            state.item = item
            changed = True
    if message["quantity"] is not None and message["quantity"] != state.quantity:
        state.quantity = message["quantity"]
        changed = True
    if message["resolution"] and message["resolution"] != state.resolution:
        state.resolution = message["resolution"]
        changed = True
    return changed


def find_item(order, name):
    for item in order["items"]:
        if item["name"] == name:
            return item
    raise ValueError(f"{name} is not in {order['order_id']}")


def ask(state, detail, question):
    state.asked_for = detail
    return question


def next_step(state):
    """Ask for the next missing detail, or apply the policy and make a proposal."""
    if state.order is None:
        return ask(state, "order", "Could you tell me your order ID? It looks like ORD1001.")
    order_id = state.order["order_id"]
    if state.issue is None:
        return ask(state, "issue", f"What went wrong with {order_id}? For example: a missing item, "
                                   "a wrong item, a late delivery, or the order never arrived.")

    # Item problems: check the quantity against what was ordered.
    if state.issue in ITEM_ISSUES and state.item is not None:
        ordered = state.item["quantity"]
        if state.quantity is None and ordered == 1:
            state.quantity = 1  # only one was ordered, so there is nothing to ask
        if state.quantity is not None and not 1 <= state.quantity <= ordered:
            wrong_number = state.quantity
            state.quantity = None
            return ask(state, "quantity",
                       f"{order_id} has only {ordered} x {state.item['name']}, so {wrong_number} can't be right. "
                       f"How many were {ITEM_VERBS[state.issue]}?")

    decision = backend.apply_policy(state.order, state.issue, state.item, state.quantity)

    if decision is None:  # an item problem that still needs the item or the quantity
        verb = ITEM_VERBS[state.issue]
        if state.item is None:
            names = ", ".join(item["name"] for item in state.order["items"])
            return ask(state, "item", f"Which item was {verb}? {order_id} has: {names}.")
        return ask(state, "quantity", f"How many {state.item['name']} were {verb}? "
                                      f"You ordered {state.item['quantity']}.")

    if not decision["eligible"]:
        state.finished = True
        return (f"{decision['reason']} (policy rule {decision['rule']})\n\n"
                "Nothing was submitted. Click New Conversation if you want to report something else.")

    # Use the user's resolution if the policy allows it, otherwise the default one.
    note = ""
    if state.resolution not in decision["allowed"]:
        if state.resolution is not None:
            note = f"Sorry, {RESOLUTION_NAMES[state.resolution]} is not available for this problem under the policy.\n\n"
        state.resolution = decision["allowed"][0]

    item_issue = state.issue in ITEM_ISSUES
    state.proposal = {
        "order_id": order_id,
        "issue_type": state.issue,
        "item": state.item["name"] if item_issue else None,
        "quantity": state.quantity if item_issue else None,
        "resolution": state.resolution,
        "amount": backend.amount_for(decision, state.resolution),
        "currency": "INR",
        "policy_rule": decision["rule"],
    }
    state.asked_for = "confirmation"
    return note + format_proposal(state.proposal, decision)


def submit(state, store):
    """Save the confirmed proposal through the mock complaint store."""
    try:
        complaint_id = store.save(state.proposal)
    except backend.ComplaintStoreError as error:
        return (f"Sorry, I couldn't submit your complaint. {error} Nothing was saved. "
                'Say "retry" to try again, or "cancel" to stop.')
    record = store.get(complaint_id)  # read it back, so the summary shows what was really stored
    state.complaint_id = complaint_id
    state.proposal = None
    state.finished = True
    return format_record(record)


def describe_problem(complaint):
    text = ISSUE_LABELS[complaint["issue_type"]]
    if complaint["item"]:
        text += f" - {complaint['quantity']} x {complaint['item']}"
    return text


def describe_resolution(complaint):
    if complaint["resolution"] == REPLACEMENT:
        return f"Replacement of {complaint['quantity']} x {complaint['item']} (no money is paid)"
    if complaint["resolution"] == ACCOUNT_CREDIT:
        return f"Account credit of INR {complaint['amount']}"
    return f"Refund of INR {complaint['amount']}"


def format_proposal(proposal, decision):
    others = [RESOLUTION_NAMES[r] for r in decision["allowed"] if r != proposal["resolution"]]
    change_hint = f"You can also ask for {' or '.join(others)} instead, " if others else "You can "
    return (
        f"Here is what I can offer under the sample refund policy (rule {decision['rule']}):\n"
        f"- Order: {proposal['order_id']}\n"
        f"- Problem: {describe_problem(proposal)}\n"
        f"- Resolution: {describe_resolution(proposal)}\n"
        f"- Why: {decision['reason']}\n\n"
        f'Reply "yes" to submit this complaint. {change_hint}correct the details, or say "cancel".'
    )


def format_record(record):
    return (
        "Your complaint has been submitted.\n"
        f"- Complaint ID: {record['complaint_id']}\n"
        f"- Order: {record['order_id']}\n"
        f"- Problem: {describe_problem(record)}\n"
        f"- Resolution: {describe_resolution(record)}\n"
        f"- Status: {record['status']}\n\n"
        "This is a demo with synthetic data: no real money has been transferred."
    )
