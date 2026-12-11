# Food Delivery Complaint Assistant

Conversational AI (S1-26_AIMLCZG521) - Assignment 1, Phase I - Group 162

A chat assistant that **identifies the order, classifies the issue, applies a
sample refund policy, and proposes a resolution the user can accept or change**.
It uses synthetic data and mock services only.

## What it handles

| Problem | Sample policy (SYNTHETIC SAMPLE POLICY FOR ACADEMIC USE) | Resolutions |
|---|---|---|
| Missing item (MI-1) | unit price x quantity | refund (default) or replacement |
| Wrong item (WI-1) | unit price x quantity | refund (default) or replacement |
| Late delivery (LD-1) | under 30 min: nothing; 30 min or more: INR 100 credit | account credit |
| Order not delivered (ND-1) | full order total, if the delivery is recorded as failed | refund |
| Not delivered, but recorded as delivered (ND-2) | no automatic refund | contact support |

Lateness is always worked out from the recorded `promised_at` and
`delivered_at` times, never from what the user says. A complaint is saved only
after the user says "yes" to a proposal shown on screen.

## Files

| File | What it does |
|---|---|
| `backend.py` | Orders (load, validate IDs, lateness), the sample refund policy, the mock complaint store |
| `nlu.py` | Rule-based understanding of one message: order ID, issue, item, quantity, resolution, yes/no/cancel |
| `dialogue.py` | Conversation state and `handle_turn()`: asks for missing details, proposes, confirms, saves |
| `app.py` | Streamlit chat page (display only) |
| `evaluate.py` | Runs the scripted conversations in `eval/scenarios.json` and writes `docs/` |
| `data/orders.json` | 8 synthetic orders (ORD1001-ORD1008) |
| `tests/` | pytest tests: `test_backend.py`, `test_nlu.py`, `test_dialogue.py` |

## Setup and run (tested with Python 3.11)

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Run the tests:

```bash
python -m pytest -v
```

Run the evaluation (writes `docs/evaluation_results.md` and `docs/transcripts.md`):

```bash
python evaluate.py
```

Start the chat app:

```bash
streamlit run app.py
```

Saved complaints go to `runtime/complaints.json` (created automatically, not
committed). Tests and the evaluation use temporary files instead.

## Example

```
User: One Coke was missing from ORD1001 and I want a refund.
Assistant: Here is what I can offer ... Refund of INR 60 ... Reply "yes" to submit.
User: Actually both were missing.
Assistant: ... Refund of INR 120 ...
User: yes
Assistant: Your complaint has been submitted. Complaint ID: CMP-0001 ...
```

## Limitations

- One problem and one item per complaint.
- Rules cover common phrasings only; unusual wording may not be understood.
- Negations such as "I don't want a refund" are not understood.
- Data and services are mock files; nothing is sent to a real system.

## AI assistance

This project was developed with the help of Claude Code (an AI coding
assistant). The code has been reviewed, run and tested by the author; details
are given in the technical report.
