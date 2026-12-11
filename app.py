"""Streamlit chat interface for the Food Delivery Complaint Assistant.

Run with:  streamlit run app.py

This file only shows messages. Every decision is made in dialogue.handle_turn().
Streamlit runs this whole script again after every user action, so anything that
must be remembered between messages is kept in st.session_state.
"""

import streamlit as st

import backend
from dialogue import WELCOME_TEXT, ConversationState, handle_turn


def start_new_conversation():
    """Forget the current conversation. Saved complaints are not touched."""
    st.session_state.conversation = ConversationState()


def show_message(speaker, text):
    with st.chat_message(speaker):
        # Markdown joins single lines; two spaces before "\n" keep each line break.
        st.markdown(text.replace("\n", "  \n"))


# --- Created once per browser session ------------------------------------------
if "orders" not in st.session_state:
    st.session_state.orders = backend.load_orders()
if "store" not in st.session_state:
    st.session_state.store = backend.ComplaintStore()
if "conversation" not in st.session_state:
    start_new_conversation()

# --- Page ------------------------------------------------------------------------
st.set_page_config(page_title="Food Delivery Complaint Assistant")
st.title("Food Delivery Complaint Assistant")
st.info("Academic demonstration using synthetic data and mock services.")

with st.sidebar:
    st.button("New Conversation", on_click=start_new_conversation)
    st.markdown(
        "**You can type:**  \n"
        "- `yes` to confirm a proposal  \n"
        "- `actually 2 were missing` to change the quantity  \n"
        "- `replacement instead` to change the resolution  \n"
        "- `cancel` to stop"
    )
    # Lets the demo show how a back-end failure is handled.
    st.session_state.store.simulate_failure = st.checkbox("Simulate complaint-service outage")

# --- Handle a new message ----------------------------------------------------------
user_text = st.chat_input("Describe the problem with your order")
if user_text:
    conversation = st.session_state.conversation
    try:
        handle_turn(conversation, user_text, st.session_state.orders, st.session_state.store)
    except Exception as error:  # keep the page alive if something unexpected happens
        conversation.transcript.append(("assistant", f"Sorry, something went wrong ({error}). Please try again."))

# --- Show the conversation -----------------------------------------------------------
show_message("assistant", WELCOME_TEXT)
for speaker, text in st.session_state.conversation.transcript:
    show_message(speaker, text)
