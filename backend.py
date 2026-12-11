"""Back end: synthetic orders, the sample refund policy and the mock complaint store.

Nothing in this file talks to the user. dialogue.py calls these functions.

Three parts:
  1. Orders          - load data/orders.json, validate order IDs, work out lateness
  2. Refund policy   - SYNTHETIC SAMPLE POLICY FOR ACADEMIC USE (not a real company's policy)
  3. Complaint store - save confirmed complaints to runtime/complaints.json
"""

import json
import os
import re
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
ORDERS_FILE = PROJECT_DIR / "data" / "orders.json"
COMPLAINTS_FILE = PROJECT_DIR / "runtime" / "complaints.json"

# Issue types the assistant handles
MISSING_ITEM = "MISSING_ITEM"
WRONG_ITEM = "WRONG_ITEM"
LATE_DELIVERY = "LATE_DELIVERY"
NOT_DELIVERED = "NOT_DELIVERED"
ITEM_ISSUES = (MISSING_ITEM, WRONG_ITEM)  # these need an item and a quantity

# Resolutions
REFUND = "REFUND"
REPLACEMENT = "REPLACEMENT"
ACCOUNT_CREDIT = "ACCOUNT_CREDIT"


# ---------------------------------------------------------------------------
# 1. Orders
# ---------------------------------------------------------------------------

ORDER_ID_PATTERN = re.compile(r"^ORD[0-9]{4}$")
REQUIRED_ORDER_KEYS = ("order_id", "items", "total", "status", "promised_at", "delivered_at")


def is_valid_order_id(order_id):
    """True for IDs like ORD1001 (ORD + exactly 4 digits)."""
    return bool(ORDER_ID_PATTERN.match(order_id))


def load_orders(path=ORDERS_FILE):
    """Read the orders file and return a dictionary {order_id: order}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    orders = {}
    for order in data["orders"]:
        for key in REQUIRED_ORDER_KEYS:
            if key not in order:
                raise ValueError(f"An order in {path} has no '{key}' field.")
        orders[order["order_id"]] = order
    return orders


def delay_minutes(order):
    """Minutes between the promised and the actual delivery time (never negative).

    Returns None if the order was never delivered. Lateness always comes from the
    recorded times, never from what the user says.
    """
    if order["delivered_at"] is None:
        return None
    promised = datetime.fromisoformat(order["promised_at"])
    delivered = datetime.fromisoformat(order["delivered_at"])
    minutes = int((delivered - promised).total_seconds() // 60)
    return max(minutes, 0)


# ---------------------------------------------------------------------------
# 2. Refund policy - SYNTHETIC SAMPLE POLICY FOR ACADEMIC USE
# ---------------------------------------------------------------------------
#   MI-1  Missing item      -> unit price x quantity, refund or replacement
#   WI-1  Wrong item        -> unit price x quantity, refund or replacement
#   LD-1  Late delivery     -> under 30 minutes: nothing; 30 minutes or more: INR 100 credit
#   ND-1  Not delivered     -> full order total refunded, only if the delivery is recorded as failed
#   ND-2  Not delivered, but the order is recorded as delivered -> no automatic refund
#   IT-1  Item problems only apply to orders that were delivered

LATE_THRESHOLD_MINUTES = 30
LATE_CREDIT = 100  # whole rupees

ALLOWED_RESOLUTIONS = {
    MISSING_ITEM: [REFUND, REPLACEMENT],  # the first one is the default
    WRONG_ITEM: [REFUND, REPLACEMENT],
    LATE_DELIVERY: [ACCOUNT_CREDIT],
    NOT_DELIVERED: [REFUND],
}


def apply_policy(order, issue, item=None, quantity=None):
    """Apply the sample policy and return a decision dictionary.

    Returns None when an item problem still needs the item or the quantity.
    Otherwise returns {"eligible", "rule", "amount", "allowed", "reason"}.
    Amounts are whole rupees (int), so there are no rounding problems.
    """
    order_id = order["order_id"]

    if issue in ITEM_ISSUES:
        if order["status"] != "DELIVERED":
            return not_eligible("IT-1", f"{order_id} is recorded as {order['status']}, "
                                        "so no items from it were delivered.")
        if item is None or quantity is None:
            return None
        rule = "MI-1" if issue == MISSING_ITEM else "WI-1"
        return {
            "eligible": True,
            "rule": rule,
            "amount": item["unit_price"] * quantity,
            "allowed": ALLOWED_RESOLUTIONS[issue],
            "reason": f"{quantity} x {item['name']} at INR {item['unit_price']} each",
        }

    if issue == LATE_DELIVERY:
        delay = delay_minutes(order)
        if delay is None:
            return not_eligible("LD-1", f"{order_id} was not delivered, so it cannot be late.")
        if delay < LATE_THRESHOLD_MINUTES:
            return not_eligible("LD-1", f"{order_id} was delivered {delay} minutes after the promised time. "
                                        f"Compensation starts at {LATE_THRESHOLD_MINUTES} minutes.")
        return {
            "eligible": True,
            "rule": "LD-1",
            "amount": LATE_CREDIT,
            "allowed": ALLOWED_RESOLUTIONS[LATE_DELIVERY],
            "reason": f"delivered {delay} minutes after the promised time",
        }

    if issue == NOT_DELIVERED:
        if order["status"] == "DELIVERY_FAILED":
            return {
                "eligible": True,
                "rule": "ND-1",
                "amount": order["total"],
                "allowed": ALLOWED_RESOLUTIONS[NOT_DELIVERED],
                "reason": "the delivery is recorded as failed, so the full order total is refunded",
            }
        return not_eligible("ND-2", f"Our records show {order_id} as {order['status']}, "
                                    "so I can't offer an automatic refund. Please contact customer support.")

    raise ValueError(f"Unknown issue type: {issue}")


def not_eligible(rule, reason):
    return {"eligible": False, "rule": rule, "amount": 0, "allowed": [], "reason": reason}


def amount_for(decision, resolution):
    """Money for the chosen resolution. A replacement sends the item again, so no money is paid."""
    return 0 if resolution == REPLACEMENT else decision["amount"]


# ---------------------------------------------------------------------------
# 3. Mock complaint store
# ---------------------------------------------------------------------------

class ComplaintStoreError(Exception):
    """The complaint could not be read or saved."""


class ComplaintStore:
    """Saves complaints as a JSON list in one file.

    simulate_failure=True makes save() fail before anything is written, so the
    demo can show how the assistant handles a back-end error.
    """

    def __init__(self, path=COMPLAINTS_FILE, simulate_failure=False):
        self.path = Path(path)
        self.simulate_failure = simulate_failure

    def save(self, complaint):
        """Store a confirmed complaint and return its new ID (CMP-0001, CMP-0002, ...)."""
        if self.simulate_failure:
            raise ComplaintStoreError("The complaint service is temporarily unavailable.")
        records = self.load_all()
        record = dict(complaint)
        record["complaint_id"] = f"CMP-{len(records) + 1:04d}"
        record["status"] = "SUBMITTED"
        record["created_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        records.append(record)
        self._write(records)
        return record["complaint_id"]

    def get(self, complaint_id):
        """Read one complaint back from the file (None if it does not exist)."""
        for record in self.load_all():
            if record["complaint_id"] == complaint_id:
                return record
        return None

    def load_all(self):
        if not self.path.exists():
            return []
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ComplaintStoreError(f"The complaint file could not be read ({error}).") from error

    def _write(self, records):
        # Write a temporary file first, then swap it in with one os.replace() call.
        # If anything fails, the old file is still complete.
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp_path = self.path.with_suffix(".tmp")
            temp_path.write_text(json.dumps(records, indent=2), encoding="utf-8")
            os.replace(temp_path, self.path)
        except OSError as error:
            raise ComplaintStoreError(f"The complaint file could not be saved ({error}).") from error
