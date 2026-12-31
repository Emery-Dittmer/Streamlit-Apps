import streamlit as st

from statement_ui import render_statement_page

st.set_page_config(page_title="Credit Card Statements", page_icon="💳", layout="wide")
st.title("💳 Credit Card Statement Import")
st.caption(
    "Upload one or more credit card statements (CSV, XLSX, or text-based PDF). "
    "Each purchase is read with its date and cost; payments, refunds and interest-free credits are skipped. "
    "Card numbers are masked, but the rest of the statement text is sent to Google's Gemini API."
)

render_statement_page("cc", card=True)
